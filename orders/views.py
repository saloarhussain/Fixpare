from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required, user_passes_test
from django.contrib import messages
from django.conf import settings
from django.core.cache import cache
from django.http import JsonResponse
from django.db import OperationalError, ProgrammingError
from django.db.models import Sum, Count, Q
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from catalog.models import Product
from accounts.models import Address, CustomUser
from .models import Order, OrderItem, OrderStatusUpdate, Coupon, ensure_orders_migrated
from .shiprocket import (
    ShiprocketError,
    cancel_shiprocket_order,
    fetch_shiprocket_tracking,
    generate_shiprocket_label,
    generate_shiprocket_manifest,
    is_shiprocket_configured,
    process_shiprocket_webhook,
    sync_order_to_shiprocket,
)
import datetime
import hmac
import json
import logging

logger = logging.getLogger(__name__)

# --- Shopping Cart Views ---

def cart_view(request):
    return render(request, 'orders/cart.html', {
        'meta_title': 'Parts Cart & Wholesale Quote | Fixpare',
        'meta_description': 'Review your phone replacement parts, apply wholesale promo codes, and schedule same-day dispatch.',
    })

def add_to_cart(request, product_id):
    product = get_object_or_404(Product, id=product_id, is_available=True)
    cart = request.session.get('cart', {})
    
    qty = max(1, int(request.POST.get('quantity', 1)))
    size = request.POST.get('size', 'Single Unit (1 pc)')
    material = request.POST.get('material', product.karat_metal)

    pid_str = str(product_id)
    if pid_str in cart:
        cart[pid_str]['quantity'] += qty
        cart[pid_str]['size'] = size
        cart[pid_str]['material'] = material
    else:
        cart[pid_str] = {
            'quantity': qty,
            'size': size,
            'material': material,
        }

    request.session['cart'] = cart
    request.session.modified = True

    msg = f"Added {qty}x {product.title} to your parts cart."
    if request.headers.get('x-requested-with') == 'XMLHttpRequest':
        return JsonResponse({'status': 'ok', 'message': msg, 'cart_count': sum(item['quantity'] for item in cart.values())})

    messages.success(request, msg)
    return redirect('orders:cart')

def update_cart(request, product_id):
    cart = request.session.get('cart', {})
    pid_str = str(product_id)

    if request.method == 'POST':
        action = request.POST.get('action')
        if pid_str in cart:
            if action == 'increase':
                cart[pid_str]['quantity'] += 1
            elif action == 'decrease':
                cart[pid_str]['quantity'] -= 1
                if cart[pid_str]['quantity'] <= 0:
                    del cart[pid_str]
            elif action == 'remove':
                del cart[pid_str]

    request.session['cart'] = cart
    request.session.modified = True
    return redirect('orders:cart')

def remove_from_cart(request, product_id):
    cart = request.session.get('cart', {})
    pid_str = str(product_id)
    if pid_str in cart:
        del cart[pid_str]
        request.session['cart'] = cart
        request.session.modified = True
        messages.info(request, "Item removed from shopping bag.")
    return redirect('orders:cart')

def apply_coupon(request):
    if request.method == 'POST':
        code = request.POST.get('coupon_code', '').strip().upper()
        try:
            coupon = Coupon.objects.get(code=code, active=True)
            request.session['coupon_code'] = coupon.code
            request.session['coupon_discount_percent'] = coupon.discount_percent if coupon.is_percent else 0
            request.session['coupon_discount_amount'] = float(coupon.discount_amount) if not coupon.is_percent else 0
            messages.success(request, f"Coupon '{coupon.code}' applied successfully!")
        except Coupon.DoesNotExist:
            messages.error(request, "Invalid or expired promotional code.")
    return redirect('orders:cart')

def remove_coupon(request):
    if 'coupon_code' in request.session:
        del request.session['coupon_code']
    if 'coupon_discount_percent' in request.session:
        del request.session['coupon_discount_percent']
    if 'coupon_discount_amount' in request.session:
        del request.session['coupon_discount_amount']
    request.session.modified = True
    messages.info(request, "Promotional code removed.")
    return redirect('orders:cart')


# --- Checkout Views ---

def checkout(request):
    cart = request.session.get('cart', {})
    if not cart:
        messages.warning(request, "Your shopping bag is empty.")
        return redirect('catalog:product_list')

    # Saved addresses for logged-in user
    if request.user.is_authenticated:
        saved_addresses = Address.objects.filter(user=request.user)
        default_address = saved_addresses.filter(is_default=True).first() or saved_addresses.first()
    else:
        saved_addresses = Address.objects.none()
        default_address = None

    if request.method == 'POST':
        # Retrieve customer contact
        if request.user.is_authenticated:
            email = request.user.email
            full_name = request.POST.get('full_name') or request.user.get_full_name() or request.user.username
            phone = request.POST.get('phone') or request.user.phone_number or ''
            shop_name = request.POST.get('shop_name', '').strip() or getattr(request.user, 'shop_name', '')
            gst_number = request.POST.get('gst_number', '').strip() or getattr(request.user, 'gst_number', '')
        else:
            email = request.POST.get('email', '').strip().lower()
            full_name = request.POST.get('full_name', '').strip()
            phone = request.POST.get('phone', '').strip()
            shop_name = request.POST.get('shop_name', '').strip()
            gst_number = request.POST.get('gst_number', '').strip()

        # Shipping Address
        street = request.POST.get('street_address', '').strip()
        apt = request.POST.get('apartment_suite', '').strip()
        city = request.POST.get('city', '').strip()
        state = request.POST.get('state_province', '').strip()
        zip_code = request.POST.get('postal_code', '').strip()
        country = request.POST.get('country', 'India').strip()
        
        gift_wrapping = request.POST.get('gift_wrapping') == 'on'
        gift_message = request.POST.get('gift_message', '').strip()
        payment_method = request.POST.get('payment_method', 'B2B UPI / NetBanking / Card')

        if not email or not full_name or not street or not city or not state or not zip_code:
            messages.error(request, "Please fill in all required shipping and contact details.")
            return render(request, 'orders/checkout.html', {
                'saved_addresses': saved_addresses,
                'default_address': default_address,
            })

        # Calculate Totals
        product_ids = [int(pid) for pid in cart.keys() if pid.isdigit()]
        products = {p.id: p for p in Product.objects.filter(id__in=product_ids)}
        
        subtotal = 0.00
        order_items_to_create = []

        for pid_str, item_info in cart.items():
            if not pid_str.isdigit():
                continue
            p = products.get(int(pid_str))
            if p:
                qty = item_info.get('quantity', 1)
                unit_price = float(p.price)
                line_total = unit_price * qty
                subtotal += line_total
                order_items_to_create.append({
                    'product': p,
                    'name': p.title,
                    'sku': p.sku,
                    'image': p.primary_image,
                    'size': item_info.get('size', 'Single Unit (1 pc)'),
                    'material': item_info.get('material', p.karat_metal),
                    'unit_price': unit_price,
                    'qty': qty,
                })
                # Decrement inventory
                p.inventory = max(0, p.inventory - qty)
                p.save(update_fields=['inventory'])

        # Discounts
        coupon_obj = None
        discount_amount = 0.00
        coupon_code = request.session.get('coupon_code')
        if coupon_code:
            try:
                coupon_obj = Coupon.objects.get(code=coupon_code, active=True)
                if coupon_obj.is_percent:
                    discount_amount = round((subtotal * coupon_obj.discount_percent) / 100.0, 2)
                else:
                    discount_amount = min(subtotal, float(coupon_obj.discount_amount))
            except Coupon.DoesNotExist:
                pass

        total_amount = max(0.00, subtotal - discount_amount)

        matched_warehouse = None
        try:
            from core.models import Warehouse
            req_items = [(it['product'].id, it['qty']) for it in order_items_to_create]
            matched_warehouse, _, _ = Warehouse.resolve_for_order(
                zip_code, city=city, state=state, required_items=req_items
            )
        except Exception:
            matched_warehouse = None

        # Create Order
        order = Order.objects.create(
            user=request.user if request.user.is_authenticated else None,
            email=email,
            full_name=full_name,
            shop_name=shop_name,
            gst_number=gst_number,
            phone=phone,
            shipping_street=street,
            shipping_apartment=apt,
            shipping_city=city,
            shipping_state=state,
            shipping_zip=zip_code,
            shipping_country=country,
            status='PENDING',
            payment_status='PAID',
            payment_method=payment_method,
            warehouse=matched_warehouse,
            carrier='Fixpare Express B2B Courier',
            subtotal=subtotal,
            shipping_cost=0.00,
            discount_amount=discount_amount,
            total_amount=total_amount,
            coupon=coupon_obj,
            gift_wrapping=gift_wrapping,
            gift_message=gift_message,
        )

        for item_data in order_items_to_create:
            OrderItem.objects.create(
                order=order,
                product=item_data['product'],
                product_name=item_data['name'],
                product_sku=item_data['sku'],
                product_image=item_data['image'],
                selected_size=item_data['size'],
                selected_material=item_data['material'],
                unit_price=item_data['unit_price'],
                quantity=item_data['qty']
            )

        # Create Initial Order Status Milestone
        hub_loc = matched_warehouse.name if matched_warehouse else 'Fixpare Central Parts Hub'
        OrderStatusUpdate.objects.create(
            order=order,
            status='PENDING',
            title='Wholesale Order Confirmed & Queued for QC',
            description='Order logged into Fixpare warehouse queue for bench testing and ESD anti-static packing.',
            location=hub_loc
        )

        # Automated Shiprocket Dispatch (create order + assign AWB + label + pickup)
        if getattr(settings, 'SHIPROCKET_AUTO_CREATE', True) and is_shiprocket_configured():
            try:
                sync_order_to_shiprocket(order)
            except Exception as exc:
                logger.warning("Auto Shiprocket sync failed for %s: %s", order.order_number, exc)
                if not order.shiprocket_last_error:
                    order.shiprocket_last_error = str(exc)
                    order.save(update_fields=['shiprocket_last_error', 'updated_at'])

        # Clear cart and coupon from session
        request.session['cart'] = {}
        if 'coupon_code' in request.session:
            del request.session['coupon_code']
        request.session.modified = True

        return redirect('orders:order_success', order_number=order.order_number)

    initial_warehouse = None
    initial_reason = 'none'
    initial_is_rapid = False
    try:
        from core.models import Warehouse
        init_pin = getattr(default_address, 'postal_code', '') or ''
        init_city = getattr(default_address, 'city', '') or ''
        init_state = getattr(default_address, 'state_province', '') or ''
        initial_warehouse, initial_reason, initial_is_rapid = Warehouse.resolve_for_order(
            init_pin, city=init_city, state=init_state
        )
    except Exception:
        pass

    return render(request, 'orders/checkout.html', {
        'saved_addresses': saved_addresses,
        'default_address': default_address,
        'initial_warehouse': initial_warehouse,
        'initial_reason': initial_reason,
        'initial_is_rapid': initial_is_rapid,
        'meta_title': 'B2B Express Checkout | Fixpare',
    })


def resolve_checkout_warehouse(request):
    """JSON endpoint returning the assigned warehouse and 60-min dispatch eligibility."""
    pin = (request.GET.get('pincode') or '').strip()
    city = (request.GET.get('city') or '').strip()
    state = (request.GET.get('state') or '').strip()
    try:
        from core.models import Warehouse
        wh, reason, is_rapid = Warehouse.resolve_for_order(pin, city=city, state=state)
    except Exception:
        wh, reason, is_rapid = None, 'none', False

    if not wh:
        return JsonResponse({'status': 'ok', 'warehouse': None, 'reason': reason, 'is_rapid_60_min': False})

    return JsonResponse({
        'status': 'ok',
        'reason': reason,
        'is_rapid_60_min': is_rapid,
        'warehouse': {
            'id': wh.pk,
            'name': wh.name,
            'code': wh.code,
            'city': wh.city,
            'state': wh.state,
            'pincode': wh.pincode,
            'cutoff_time': wh.cutoff_time or '5:00 PM IST',
            'supports_60_min_dispatch': wh.supports_60_min_dispatch,
        },
    })

def order_success(request, order_number):
    order = get_object_or_404(Order, order_number=order_number)
    is_guest = order.user is None
    return render(request, 'orders/order_success.html', {
        'order': order,
        'is_guest': is_guest,
        'meta_title': f"Dispatch Order Confirmed #{order.order_number} | Fixpare",
    })

def order_detail(request, order_number):
    order = get_object_or_404(Order, order_number=order_number)
    # Check permissions if user is logged in
    if order.user and request.user.is_authenticated and order.user != request.user and not request.user.is_staff:
        messages.error(request, "You are not authorized to view this order.")
        return redirect('accounts:profile')

    return render(request, 'orders/order_detail.html', {
        'order': order,
        'meta_title': f"Order #{order.order_number} Details | Fixpare",
    })


def order_invoice(request, order_number):
    """Render printable B2B Tax Invoice for any real order with sequential invoice series."""
    order = get_object_or_404(Order.objects.select_related('warehouse', 'user'), order_number=order_number)
    if order.user:
        if not request.user.is_authenticated or (order.user != request.user and not request.user.is_staff):
            messages.error(request, "Please sign in as the order owner or staff to view this Tax Invoice.")
            return redirect('accounts:login')
    if not order.invoice_number:
        order.save()
    return render(request, 'orders/order_invoice.html', {
        'order': order,
        'meta_title': f"Tax Invoice {order.invoice_number} | Fixpare",
    })


# --- Customer Real-Time Order Tracking Portal ---

def order_tracking(request, order_number=None):
    order = None
    searched = False
    error_msg = None
    input_order_number = order_number or ''
    input_email = ''

    if order_number:
        try:
            order = Order.objects.get(order_number=order_number)
            searched = True
            input_order_number = order_number
            input_email = order.email
        except Order.DoesNotExist:
            error_msg = f"Order #{order_number} could not be located."
    elif request.method == 'POST' or request.GET.get('order_number'):
        num = (request.POST.get('order_number') or request.GET.get('order_number', '')).strip().upper()
        email = (request.POST.get('email') or request.GET.get('email', '')).strip().lower()
        input_order_number = num
        input_email = email
        searched = True

        if num and email:
            try:
                order = Order.objects.get(order_number=num, email=email)
            except Order.DoesNotExist:
                error_msg = "No order found matching that Order Number and Email address. Please verify your confirmation email."
        elif num:
            # If user is logged in or provided order number directly
            try:
                order = Order.objects.get(order_number=num)
            except Order.DoesNotExist:
                error_msg = f"No order found with number '{num}'."
        else:
            error_msg = "Please provide both your Order Number and Email address."

    # Optional live Shiprocket tracking refresh (throttled every 120s per order, or forced with ?refresh=1)
    if (
        order
        and order.has_shiprocket_shipment
        and (order.shiprocket_awb_code or order.tracking_number)
        and order.status not in ['DELIVERED', 'CANCELLED']
        and is_shiprocket_configured()
    ):
        cache_key = f"sr_track_throttle_{order.order_number}"
        force_refresh = request.GET.get('refresh') == '1'
        if force_refresh or not cache.get(cache_key):
            try:
                fetch_shiprocket_tracking(order)
                cache.set(cache_key, True, 120)
            except Exception as exc:
                logger.debug("Live Shiprocket tracking refresh skipped for %s: %s", order.order_number, exc)

    return render(request, 'orders/order_tracking.html', {
        'order': order,
        'searched': searched,
        'error_msg': error_msg,
        'input_order_number': input_order_number,
        'input_email': input_email,
        'meta_title': 'Real-Time Dispatch Tracking | Fixpare',
        'meta_description': 'Track your Fixpare wholesale phone parts shipment from bench QC to your repair shop.',
    })


# --- Admin / Staff Centralized OMS Dashboard ---

def is_staff_check(user):
    return user.is_authenticated and user.is_staff

@user_passes_test(is_staff_check, login_url='accounts:login')
def oms_dashboard(request):
    status_filter = request.GET.get('status')
    search_q = request.GET.get('q', '').strip()

    orders_qs = Order.objects.all().select_related('user').prefetch_related('items')

    if status_filter:
        orders_qs = orders_qs.filter(status=status_filter)

    if search_q:
        orders_qs = orders_qs.filter(
            Q(order_number__icontains=search_q) |
            Q(full_name__icontains=search_q) |
            Q(email__icontains=search_q) |
            Q(tracking_number__icontains=search_q)
        )

    # Metrics (exclude cancelled orders from paid revenue)
    total_orders = Order.objects.count()
    total_revenue = Order.objects.filter(payment_status='PAID').exclude(status='CANCELLED').aggregate(Sum('total_amount'))['total_amount__sum'] or 0.00
    pending_count = Order.objects.filter(status='PENDING').count()
    processing_count = Order.objects.filter(status='PROCESSING').count()
    shipped_count = Order.objects.filter(status='SHIPPED').count()
    delivered_count = Order.objects.filter(status='DELIVERED').count()

    # Inventory alerts
    low_inventory_products = Product.objects.filter(inventory__lte=10).order_by('inventory')[:10]

    # Handle Shiprocket action POST from OMS
    if request.method == 'POST' and request.POST.get('shiprocket_action'):
        ord_num = request.POST.get('order_number')
        action = request.POST.get('shiprocket_action')
        ord_target = get_object_or_404(Order, order_number=ord_num)
        try:
            _execute_shiprocket_action(ord_target, action)
            messages.success(request, f"Shiprocket action '{action}' completed for #{ord_target.order_number}.")
        except ShiprocketError as exc:
            messages.error(request, f"Shiprocket error for #{ord_target.order_number}: {exc}")
        return redirect('orders:oms_dashboard')

    # Handle quick status update POST
    if request.method == 'POST' and 'update_order_status' in request.POST:
        ord_num = request.POST.get('order_number')
        new_status = request.POST.get('new_status')
        new_carrier = request.POST.get('carrier')
        new_tracking = request.POST.get('tracking_number')
        est_delivery = request.POST.get('estimated_delivery')
        log_note = request.POST.get('log_note')
        log_location = request.POST.get('log_location', 'Fixpare Central Hub')

        ord_target = get_object_or_404(Order, order_number=ord_num)
        old_status = ord_target.status
        ord_target.status = new_status
        if new_carrier:
            ord_target.carrier = new_carrier
        if new_tracking:
            ord_target.tracking_number = new_tracking
        if est_delivery:
            try:
                ord_target.estimated_delivery = datetime.datetime.strptime(est_delivery, '%Y-%m-%d').date()
            except ValueError:
                pass
        ord_target.save()

        # Add timeline update
        title_map = {
            'PENDING': 'Order Verification',
            'PROCESSING': 'Bench QC & ESD Packing',
            'SHIPPED': 'Dispatched with Express Courier',
            'DELIVERED': 'Delivered to Repair Shop',
            'CANCELLED': 'Order Cancelled',
        }
        title = title_map.get(new_status, f"Status updated to {new_status}")
        desc = log_note or f"Order status updated from {old_status} to {new_status} by hub staff."

        OrderStatusUpdate.objects.create(
            order=ord_target,
            status=new_status,
            title=title,
            description=desc,
            location=log_location
        )
        messages.success(request, f"Order #{ord_target.order_number} updated to {new_status}.")
        return redirect('orders:oms_dashboard')

    from core.telemetry import format_indian_number, USD_TO_INR
    total_revenue_inr = format_indian_number(int(round(float(total_revenue or 0) * USD_TO_INR)))

    return render(request, 'orders/oms/dashboard.html', {
        'orders': orders_qs[:30],
        'total_orders': total_orders,
        'total_revenue': total_revenue,
        'total_revenue_inr': total_revenue_inr,
        'pending_count': pending_count,
        'processing_count': processing_count,
        'shipped_count': shipped_count,
        'delivered_count': delivered_count,
        'low_inventory_products': low_inventory_products,
        'selected_status': status_filter,
        'search_q': search_q,
        'shiprocket_configured': is_shiprocket_configured(),
        'meta_title': 'Fixpare OMS Fulfillment Console | Fixpare',
    })


def _execute_shiprocket_action(order, action):
    """Execute a named Shiprocket fulfillment action on an Order."""
    if action == 'dispatch':
        return sync_order_to_shiprocket(order)
    if action == 'sync_tracking':
        return fetch_shiprocket_tracking(order)
    if action == 'generate_label':
        return {'label_url': generate_shiprocket_label(order)}
    if action == 'generate_manifest':
        return {'manifest_url': generate_shiprocket_manifest(order)}
    if action == 'cancel':
        return cancel_shiprocket_order(order)
    raise ShiprocketError(f"Unsupported Shiprocket action: {action}")


@user_passes_test(is_staff_check, login_url='accounts:login')
@require_POST
def shiprocket_order_action(request, order_number):
    """Staff endpoint (Admin & OMS) to trigger Shiprocket dispatch, label, tracking, or cancellation."""
    order = get_object_or_404(Order, order_number=order_number)
    action = (request.POST.get('action') or '').strip()
    is_ajax = request.headers.get('X-Requested-With') == 'XMLHttpRequest'

    try:
        result = _execute_shiprocket_action(order, action)
        order.refresh_from_db()
        if is_ajax:
            return JsonResponse({
                'status': 'ok',
                'action': action,
                'order_number': order.order_number,
                'order_status': order.status,
                'carrier': order.carrier,
                'tracking_number': order.tracking_number or '',
                'tracking_url': order.tracking_url or '',
                'shiprocket_order_id': order.shiprocket_order_id or '',
                'shiprocket_shipment_id': order.shiprocket_shipment_id or '',
                'shiprocket_awb_code': order.shiprocket_awb_code or '',
                'shiprocket_label_url': order.shiprocket_label_url or '',
                'shiprocket_manifest_url': order.shiprocket_manifest_url or '',
                'shiprocket_status': order.shiprocket_status or '',
                'result': result if isinstance(result, dict) else {},
            })
        messages.success(request, f"Shiprocket '{action}' completed for #{order.order_number}.")
    except ShiprocketError as exc:
        if is_ajax:
            return JsonResponse({'status': 'error', 'message': str(exc)}, status=400)
        messages.error(request, f"Shiprocket error: {exc}")

    next_url = request.POST.get('next') or request.META.get('HTTP_REFERER')
    if next_url:
        return redirect(next_url)
    return redirect('orders:oms_dashboard')


@csrf_exempt
def shiprocket_webhook(request):
    """
    Public webhook receiver for real-time Shiprocket tracking scans.
    Accepts POST tracking payloads (and GET/HEAD health probes) and verifies
    SHIPROCKET_WEBHOOK_TOKEN (if configured) via X-Api-Key,
    Authorization Bearer header, or ?token= query parameter.
    """
    if request.method in ('GET', 'HEAD'):
        return JsonResponse({'status': 'ok', 'ready': True})
    if request.method != 'POST':
        return JsonResponse({'status': 'error', 'message': 'Method not allowed'}, status=405)

    expected_token = (getattr(settings, 'SHIPROCKET_WEBHOOK_TOKEN', '') or '').strip()
    if expected_token:
        provided = (
            request.headers.get('X-Api-Key')
            or request.headers.get('X-Shiprocket-Token')
            or request.GET.get('token')
            or ''
        ).strip()
        if not provided:
            auth_hdr = (request.headers.get('Authorization') or '').strip()
            if auth_hdr.lower().startswith('bearer '):
                provided = auth_hdr[7:].strip()
        if not provided or not hmac.compare_digest(provided, expected_token):
            return JsonResponse({'status': 'error', 'message': 'Invalid webhook token'}, status=403)

    raw_body = request.body.decode('utf-8', errors='replace').strip() if request.body else ''
    if raw_body:
        try:
            payload = json.loads(raw_body)
        except ValueError:
            if request.POST:
                payload = request.POST.dict()
            else:
                return JsonResponse({'status': 'error', 'message': 'Invalid JSON payload'}, status=400)
    elif request.POST:
        payload = request.POST.dict()
    else:
        payload = {}

    if not isinstance(payload, dict):
        payload = {}

    try:
        order = process_shiprocket_webhook(payload)
    except (OperationalError, ProgrammingError):
        ensure_orders_migrated()
        order = process_shiprocket_webhook(payload)

    if not order:
        return JsonResponse({'status': 'ok', 'matched': False})

    return JsonResponse({
        'status': 'ok',
        'matched': True,
        'order_number': order.order_number,
        'order_status': order.status,
        'shiprocket_status': order.shiprocket_status or '',
    })
