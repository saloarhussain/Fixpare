"""
Shared real-time database telemetry helpers for the Fixpare B2B Admin & OMS Console.
"""

import datetime
from django.contrib.admin.models import ADDITION, CHANGE, DELETION, LogEntry
from django.db.models import Count, Q, Sum
from django.db.models.functions import TruncDay, TruncMonth, TruncWeek
from django.utils import timezone
from django.utils.timesince import timesince

USD_TO_INR = 83.1527


def format_indian_number(value):
    """Formats an integer using Indian comma grouping (e.g. 928399 -> '9,28,399')."""
    try:
        num = int(round(float(value or 0)))
    except (TypeError, ValueError):
        return "0"
    sign = "-" if num < 0 else ""
    s = str(abs(num))
    if len(s) <= 3:
        return f"{sign}{s}"
    last3 = s[-3:]
    rest = s[:-3]
    groups = []
    while len(rest) > 2:
        groups.append(rest[-2:])
        rest = rest[:-2]
    if rest:
        groups.append(rest)
    return f"{sign}{','.join(reversed(groups))},{last3}"


def serialize_order_summary(order):
    """Serializes an Order model instance into a unified dict for templates and live polling."""
    items = list(order.items.all())
    first_item = items[0] if items else None
    primary_item_title = first_item.product_name if first_item else "Wholesale Parts Order"
    item_count = sum((it.quantity or 1) for it in items) if items else 0
    skus = []
    for it in items:
        sku_val = (it.product_sku or '').strip()
        if not sku_val and it.product_id and getattr(it, 'product', None):
            sku_val = (it.product.sku or '').strip()
        if sku_val and sku_val not in skus:
            skus.append(sku_val)
    primary_sku = skus[0] if skus else ''
    extra_sku_count = max(0, len(skus) - 1)
    skus_display = ', '.join(skus)
    total_usd_num = float(order.total_amount or 0)
    total_inr_num = int(round(total_usd_num * USD_TO_INR))

    display_name = order.shop_name.strip() if getattr(order, 'shop_name', '') else (order.full_name or '')
    name_parts = [p for p in display_name.split() if p]
    if len(name_parts) >= 2:
        initials = (name_parts[0][0] + name_parts[-1][0]).upper()
    elif len(name_parts) == 1:
        initials = name_parts[0][:2].upper()
    else:
        initials = "FX"

    status_meta = {
        'PENDING': ('unfulfilled', 'Unfulfilled'),
        'PROCESSING': ('qc', 'In Bench QC'),
        'SHIPPED': ('transit', 'In Transit'),
        'DELIVERED': ('delivered', 'Delivered'),
        'CANCELLED': ('cancelled', 'Cancelled'),
    }
    filter_key, status_label = status_meta.get(order.status, ('unfulfilled', order.get_status_display()))

    payment_labels = {
        'PAID': 'Paid',
        'PENDING': 'Pending',
        'REFUNDED': 'Refunded',
    }
    payment_label = payment_labels.get(order.payment_status, order.get_payment_status_display())

    created_local = order.created_at
    date_display = created_local.strftime('%b %d, %Y') if created_local else ''
    time_display = created_local.strftime('%H:%M') if created_local else ''

    return {
        'id': order.id,
        'order_number': order.order_number,
        'invoice_number': getattr(order, 'invoice_number', '') or '',
        'invoice_url': f"/order/invoice/{order.order_number}/",
        'date_display': date_display,
        'time_display': time_display,
        'full_name': display_name or order.full_name,
        'shop_name': getattr(order, 'shop_name', '') or '',
        'email': order.email,
        'phone': order.phone or '',
        'initials': initials,
        'payment_status': order.payment_status,
        'payment_label': payment_label,
        'status': order.status,
        'filter_key': filter_key,
        'status_label': status_label,
        'carrier': order.carrier or '',
        'tracking_number': order.tracking_number or '',
        'total_usd_num': total_usd_num,
        'total_usd': f"{total_usd_num:,.2f}",
        'total_inr_num': total_inr_num,
        'total_inr': format_indian_number(total_inr_num),
        'primary_item_title': primary_item_title,
        'skus': skus,
        'primary_sku': primary_sku,
        'extra_sku_count': extra_sku_count,
        'skus_display': skus_display,
        'item_count': item_count,
        'edit_url': f"/admin/orders/order/{order.id}/change/",
        'search_blob': f"{order.full_name} {getattr(order, 'shop_name', '')} {order.email} {order.order_number} {getattr(order, 'invoice_number', '') or ''} {primary_item_title} {skus_display} {order.tracking_number or ''}".lower(),
    }


def get_order_counts():
    """Returns real-time order counts grouped by fulfillment status."""
    from orders.models import Order

    agg = Order.objects.aggregate(
        all_count=Count('id'),
        unfulfilled=Count('id', filter=Q(status='PENDING')),
        qc=Count('id', filter=Q(status='PROCESSING')),
        transit=Count('id', filter=Q(status='SHIPPED')),
        delivered=Count('id', filter=Q(status='DELIVERED')),
        cancelled=Count('id', filter=Q(status='CANCELLED')),
    )
    return {
        'all': agg['all_count'] or 0,
        'unfulfilled': agg['unfulfilled'] or 0,
        'qc': agg['qc'] or 0,
        'transit': agg['transit'] or 0,
        'delivered': agg['delivered'] or 0,
        'cancelled': agg['cancelled'] or 0,
    }


def _to_date(val):
    if val is None:
        return None
    if isinstance(val, datetime.datetime):
        return val.date()
    return val


def _shift_months(anchor_date, delta_months):
    month_idx = (anchor_date.year * 12 + (anchor_date.month - 1)) + delta_months
    year, month0 = divmod(month_idx, 12)
    return datetime.date(year, month0 + 1, 1)


def get_sales_series():
    """Return continuous daily (14d), weekly (12w), and monthly (12m) paid sales series in INR."""
    from orders.models import Order

    valid_paid_q = Q(payment_status='PAID') & ~Q(status='CANCELLED')
    today = timezone.localdate()

    def _aggregate_buckets(trunc_expr, start_dt):
        rows = (
            Order.objects.filter(valid_paid_q, created_at__gte=start_dt)
            .annotate(bucket=trunc_expr)
            .values('bucket')
            .annotate(rev=Sum('total_amount'), orders=Count('id'))
            .order_by('bucket')
        )
        out = {}
        for row in rows:
            d = _to_date(row['bucket'])
            if d:
                rev_inr = int(round(float(row['rev'] or 0) * USD_TO_INR))
                out[d] = (rev_inr, int(row['orders'] or 0))
        return out

    # 1. Daily: last 14 days
    daily_start = today - datetime.timedelta(days=13)
    daily_map = _aggregate_buckets(
        TruncDay('created_at'),
        timezone.make_aware(datetime.datetime.combine(daily_start, datetime.time.min)),
    )
    daily_points = []
    for offset in range(14):
        d = daily_start + datetime.timedelta(days=offset)
        rev_inr, cnt = daily_map.get(d, (0, 0))
        daily_points.append({
            'label': d.strftime('%d %b'),
            'short_label': d.strftime('%d'),
            'full_label': d.strftime('%a, %d %b %Y'),
            'revenue_inr': rev_inr,
            'revenue_formatted': format_indian_number(rev_inr),
            'orders': cnt,
        })

    # 2. Weekly: last 12 ISO/Monday weeks
    current_week_start = today - datetime.timedelta(days=today.weekday())
    weekly_start = current_week_start - datetime.timedelta(weeks=11)
    weekly_map = _aggregate_buckets(
        TruncWeek('created_at'),
        timezone.make_aware(datetime.datetime.combine(weekly_start, datetime.time.min)),
    )
    weekly_points = []
    for offset in range(12):
        w_start = weekly_start + datetime.timedelta(weeks=offset)
        w_end = w_start + datetime.timedelta(days=6)
        rev_inr, cnt = weekly_map.get(w_start, (0, 0))
        weekly_points.append({
            'label': w_start.strftime('%d %b'),
            'short_label': f"W{w_start.isocalendar()[1]}",
            'full_label': f"{w_start.strftime('%d %b')} – {w_end.strftime('%d %b %Y')}",
            'revenue_inr': rev_inr,
            'revenue_formatted': format_indian_number(rev_inr),
            'orders': cnt,
        })

    # 3. Monthly: last 12 months
    current_month_start = today.replace(day=1)
    monthly_start = _shift_months(current_month_start, -11)
    monthly_map = _aggregate_buckets(
        TruncMonth('created_at'),
        timezone.make_aware(datetime.datetime.combine(monthly_start, datetime.time.min)),
    )
    monthly_points = []
    for offset in range(12):
        m_start = _shift_months(monthly_start, offset)
        rev_inr, cnt = monthly_map.get(m_start, (0, 0))
        monthly_points.append({
            'label': m_start.strftime('%b %y'),
            'short_label': m_start.strftime('%b'),
            'full_label': m_start.strftime('%B %Y'),
            'revenue_inr': rev_inr,
            'revenue_formatted': format_indian_number(rev_inr),
            'orders': cnt,
        })

    def _summarize(points):
        total_rev = sum(p['revenue_inr'] for p in points)
        total_ord = sum(p['orders'] for p in points)
        return {
            'points': points,
            'total_inr': format_indian_number(total_rev),
            'total_inr_num': total_rev,
            'total_orders': total_ord,
        }

    return {
        'daily': _summarize(daily_points),
        'weekly': _summarize(weekly_points),
        'monthly': _summarize(monthly_points),
    }


def get_warehouse_performance():
    """Return earnings, order counts, and fulfillment performance per warehouse."""
    from core.models import Warehouse
    from orders.models import Order

    valid_paid_q = Q(orders__payment_status='PAID') & ~Q(orders__status='CANCELLED')
    non_cancelled_q = ~Q(orders__status='CANCELLED')
    fulfilled_q = Q(orders__status__in=['SHIPPED', 'DELIVERED'])
    pending_q = Q(orders__status__in=['PENDING', 'PROCESSING'])

    warehouses = Warehouse.objects.annotate(
        earnings_usd=Sum('orders__total_amount', filter=valid_paid_q),
        orders_count=Count('orders', filter=non_cancelled_q),
        fulfilled_count=Count('orders', filter=fulfilled_q),
        pending_count=Count('orders', filter=pending_q),
    )

    items = []
    total_wh_earnings = 0
    for wh in warehouses:
        earnings_inr_num = int(round(float(wh.earnings_usd or 0) * USD_TO_INR))
        orders_cnt = int(wh.orders_count or 0)
        fulfilled_cnt = int(wh.fulfilled_count or 0)
        pending_cnt = int(wh.pending_count or 0)
        fulfillment_rate = int(round((fulfilled_cnt / orders_cnt) * 100)) if orders_cnt > 0 else 0
        total_wh_earnings += earnings_inr_num
        items.append({
            'id': wh.pk,
            'name': wh.name,
            'code': wh.code,
            'city': wh.city,
            'pincode': wh.pincode,
            'is_active': wh.is_active,
            'is_primary': wh.is_primary,
            'supports_60_min': wh.supports_60_min_dispatch,
            'earnings_inr_num': earnings_inr_num,
            'earnings_inr': format_indian_number(earnings_inr_num),
            'orders_count': orders_cnt,
            'fulfilled_count': fulfilled_cnt,
            'pending_count': pending_cnt,
            'fulfillment_rate': fulfillment_rate,
            'edit_url': f"/admin/core/warehouse/{wh.pk}/change/",
            'orders_url': f"/admin/orders/order/?warehouse__id__exact={wh.pk}",
        })

    items.sort(
        key=lambda x: (
            -x['earnings_inr_num'],
            -x['orders_count'],
            -(1 if x['is_primary'] else 0),
            x['name'],
        )
    )

    max_earning = max((it['earnings_inr_num'] for it in items), default=0)
    for it in items:
        it['share_pct'] = int(round((it['earnings_inr_num'] / total_wh_earnings) * 100)) if total_wh_earnings > 0 else 0
        it['bar_pct'] = int(round((it['earnings_inr_num'] / max_earning) * 100)) if max_earning > 0 else 0

    unassigned_agg = Order.objects.filter(warehouse__isnull=True).aggregate(
        rev=Sum('total_amount', filter=Q(payment_status='PAID') & ~Q(status='CANCELLED')),
        cnt=Count('id', filter=~Q(status='CANCELLED')),
    )
    unassigned_inr = int(round(float(unassigned_agg['rev'] or 0) * USD_TO_INR))
    unassigned_cnt = int(unassigned_agg['cnt'] or 0)

    return {
        'warehouses': items,
        'active_count': sum(1 for it in items if it['is_active']),
        'total_count': len(items),
        'total_earnings_inr': format_indian_number(total_wh_earnings),
        'total_earnings_inr_num': total_wh_earnings,
        'unassigned_orders_count': unassigned_cnt,
        'unassigned_earnings_inr': format_indian_number(unassigned_inr),
    }


def get_atelier_live_telemetry(summary_only=False):
    """Queries live database metrics, recent orders, and recent admin activity."""
    from accounts.models import CustomUser
    from catalog.models import Product
    from orders.models import Coupon, Order

    valid_paid_q = Q(payment_status='PAID') & ~Q(status='CANCELLED')
    order_stats = Order.objects.aggregate(
        rev=Sum('total_amount', filter=valid_paid_q),
        paid_orders=Count('id', filter=valid_paid_q),
        total_orders=Count('id'),
        pending=Count('id', filter=Q(status='PENDING')),
        processing=Count('id', filter=Q(status='PROCESSING')),
        shipped=Count('id', filter=Q(status='SHIPPED')),
        delivered=Count('id', filter=Q(status='DELIVERED')),
    )
    total_products = Product.objects.count()
    total_orders = order_stats['total_orders'] or 0

    if summary_only:
        return {
            'total_products': total_products,
            'total_orders': total_orders,
        }

    total_customers = CustomUser.objects.count()
    active_coupons = Coupon.objects.filter(active=True).count()

    rev = float(order_stats['rev'] or 0)
    paid_orders = order_stats['paid_orders'] or 0
    pending = order_stats['pending'] or 0
    processing = order_stats['processing'] or 0
    shipped = order_stats['shipped'] or 0
    delivered = order_stats['delivered'] or 0

    avg_aov = (rev / paid_orders) if paid_orders > 0 else 0.0
    rev_inr = int(round(rev * USD_TO_INR))
    avg_aov_inr = int(round(avg_aov * USD_TO_INR))

    recent_order_objs = Order.objects.select_related('user').prefetch_related('items__product').order_by('-created_at')[:6]
    recent_orders = [serialize_order_summary(o) for o in recent_order_objs]

    action_verbs = {
        ADDITION: 'added',
        CHANGE: 'modified',
        DELETION: 'removed',
    }
    log_entries = LogEntry.objects.select_related('user', 'content_type').order_by('-action_time')[:5]
    recent_activity = []
    for entry in log_entries:
        actor = (entry.user.first_name or entry.user.username) if entry.user else 'System'
        verb = action_verbs.get(entry.action_flag, 'updated')
        model_label = entry.content_type.name if entry.content_type else 'item'
        recent_activity.append({
            'actor': actor,
            'verb': verb,
            'action_flag': entry.action_flag,
            'model_label': model_label,
            'object_repr': entry.object_repr,
            'time_ago': f"{timesince(entry.action_time)} ago" if entry.action_time else 'Just now',
        })

    return {
        'total_revenue': f"{rev:,.2f}",
        'total_revenue_inr': format_indian_number(rev_inr),
        'total_orders': total_orders,
        'pending_count': pending,
        'processing_count': processing,
        'unfulfilled_count': pending + processing,
        'shipped_count': shipped,
        'delivered_count': delivered,
        'avg_aov': f"{avg_aov:,.2f}",
        'avg_aov_inr': format_indian_number(avg_aov_inr),
        'total_products': total_products,
        'total_customers': total_customers,
        'active_coupons': active_coupons,
        'recent_orders': recent_orders,
        'recent_activity': recent_activity,
        'sales_series': get_sales_series(),
        'warehouse_performance': get_warehouse_performance(),
    }
