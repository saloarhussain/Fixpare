from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth import login, logout, authenticate, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import PasswordChangeForm
from django.contrib import messages
from django.core.cache import cache
from django.urls import reverse
from django.core.mail import send_mail
from django.conf import settings
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST
import logging

from .models import CustomUser, Address
from orders.models import Order

logger = logging.getLogger(__name__)


def _send_verification_email(request, user):
    """Generate a fresh 48h verification token and dispatch an activation email."""
    token = user.generate_verification_token()
    verification_link = request.build_absolute_uri(
        reverse('accounts:verify_email', kwargs={'token': token})
    )
    recipient_name = user.first_name or user.email
    subject = "Verify Your Fixpare Partner Account"
    plain_message = (
        f"Dear {recipient_name},\n\n"
        f"Welcome to Fixpare B2B Phone Parts Supply. Please verify your email address within 48 hours to activate your repair shop account:\n"
        f"{verification_link}\n\n"
        f"If you did not create this account, you may safely ignore this email.\n\n"
        f"Regards,\nFixpare Partner Desk"
    )
    try:
        send_mail(
            subject=subject,
            message=plain_message,
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[user.email],
            fail_silently=False,
        )
        return True
    except Exception as exc:
        logger.warning("Verification email delivery failed for %s: %s", user.email, exc)
        return False


def register_view(request):
    if request.user.is_authenticated:
        return redirect('accounts:profile')

    registration_open = True
    try:
        from core.models import StorefrontThemeSettings
        site_settings = StorefrontThemeSettings.get_solo().get_site_settings()
        registration_open = bool((site_settings.get('general') or {}).get('anyone_can_register', True))
    except Exception:
        registration_open = True

    if not registration_open:
        if request.method == 'POST':
            messages.error(request, "Public user registration is currently closed by the site administrator.")
        return render(request, 'accounts/register.html', {
            'registration_disabled': True,
            'meta_title': 'Registration Closed | Luckjary',
            'meta_description': 'New member registration is currently closed.',
        })

    if request.method == 'POST':
        first_name = request.POST.get('first_name', '').strip()
        last_name = request.POST.get('last_name', '').strip()
        shop_name = request.POST.get('shop_name', '').strip()
        gst_number = request.POST.get('gst_number', '').strip()
        email = request.POST.get('email', '').strip().lower()
        phone_number = request.POST.get('phone_number', '').strip()
        password = request.POST.get('password', '')
        password_confirm = request.POST.get('password_confirm', '')
        newsletter = request.POST.get('newsletter') == 'on'

        form_data = {
            'first_name': first_name,
            'last_name': last_name,
            'shop_name': shop_name,
            'gst_number': gst_number,
            'email': email,
            'phone_number': phone_number,
            'newsletter': newsletter,
        }

        if not email or not password:
            messages.error(request, "Email and password are required.")
            return render(request, 'accounts/register.html', {'form_data': form_data})

        if password != password_confirm:
            messages.error(request, "Passwords do not match.")
            return render(request, 'accounts/register.html', {'form_data': form_data})

        if len(password) < 8:
            messages.error(request, "Password must be at least 8 characters.")
            return render(request, 'accounts/register.html', {'form_data': form_data})

        if CustomUser.objects.filter(email=email).exists():
            messages.error(request, "An account with this email already exists. Please sign in.")
            return redirect('accounts:login')

        username = email.split('@')[0]
        base_username = username
        counter = 1
        while CustomUser.objects.filter(username=username).exists():
            username = f"{base_username}{counter}"
            counter += 1

        user = CustomUser.objects.create_user(
            username=username,
            email=email,
            password=password,
            first_name=first_name,
            last_name=last_name,
            shop_name=shop_name,
            gst_number=gst_number,
            phone_number=phone_number or None,
            newsletter_subscribed=newsletter,
            is_email_verified=False,
        )

        # Link any prior guest orders placed with this email once verified? Keep pending until verified,
        # and send real activation email.
        sent = _send_verification_email(request, user)
        request.session['verification_pending_email'] = email
        if not sent:
            messages.warning(
                request,
                "Your account was created, but we could not dispatch the verification email right now. Please use Resend Verification Email or contact support."
            )

        return redirect('accounts:verify_email_sent')

    return render(request, 'accounts/register.html', {
        'meta_title': 'Join Luckjary Privé | Create an Account',
        'meta_description': 'Create your Luckjary account to track fine jewelry orders, enjoy bespoke concierge service, and save your wishlists.',
    })


def verify_email_sent(request):
    email = request.session.get('verification_pending_email', '')
    smtp_configured = bool(getattr(settings, 'EMAIL_HOST', '').strip())
    return render(request, 'accounts/verify_email_sent.html', {
        'email': email,
        'smtp_configured': smtp_configured,
        'meta_title': 'Verification Email Sent | Luckjary',
    })


@require_POST
def resend_verification_view(request):
    email = (
        request.POST.get('email')
        or (request.user.email if request.user.is_authenticated else '')
        or request.session.get('verification_pending_email', '')
    ).strip().lower()

    if not email:
        messages.error(request, "Please provide the email address associated with your account.")
        return redirect('accounts:login')

    throttle_key = f"luckjary_verify_resend_{email}"
    if cache.get(throttle_key):
        messages.info(request, "A verification email was just sent. Please wait 60 seconds before requesting another.")
        return redirect('accounts:profile' if request.user.is_authenticated else 'accounts:verify_email_sent')

    user = CustomUser.objects.filter(email=email).first()
    if user and not user.is_email_verified:
        sent = _send_verification_email(request, user)
        cache.set(throttle_key, True, 60)
        request.session['verification_pending_email'] = email
        if sent:
            messages.success(request, f"Verification email sent to {email}.")
        else:
            messages.warning(request, "Unable to send email right now. Check SMTP configuration in your environment.")
    elif user and user.is_email_verified:
        messages.info(request, "This email address is already verified.")
    else:
        # Generic confirmation to avoid leaking account existence
        messages.success(request, "If an unverified account exists for that email, a fresh verification link has been sent.")

    if request.user.is_authenticated:
        return redirect('accounts:profile')
    return redirect('accounts:verify_email_sent')


def verify_email(request, token):
    try:
        user = CustomUser.objects.get(email_verification_token=token)
    except CustomUser.DoesNotExist:
        messages.error(request, "Invalid or expired email verification link.")
        return render(request, 'accounts/verify_email_status.html', {
            'success': False,
            'meta_title': 'Verification Failed | Luckjary',
        })

    if not user.is_verification_token_valid(max_age_hours=48):
        request.session['verification_pending_email'] = user.email
        messages.error(request, "This verification link has expired. Request a fresh link below.")
        return render(request, 'accounts/verify_email_status.html', {
            'success': False,
            'expired_email': user.email,
            'meta_title': 'Verification Expired | Luckjary',
        })

    user.verify_email()
    # Link any prior guest orders with the same verified email
    Order.objects.filter(email=user.email, user__isnull=True).update(user=user)
    login(request, user)
    messages.success(request, f"Welcome to Luckjary Privé, {user.first_name or user.email}! Your email has been verified.")
    return render(request, 'accounts/verify_email_status.html', {
        'success': True,
        'user': user,
        'meta_title': 'Account Verified | Luckjary',
    })


def login_view(request):
    if request.user.is_authenticated:
        return redirect('accounts:profile')

    raw_next = request.POST.get('next') or request.GET.get('next', '')
    next_url = ''
    if raw_next and url_has_allowed_host_and_scheme(
        raw_next,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        next_url = raw_next

    submitted_email = ''
    if request.method == 'POST':
        email = request.POST.get('email', '').strip().lower()
        password = request.POST.get('password', '')
        submitted_email = email

        user = authenticate(request, email=email, password=password)
        if user is None and email:
            try:
                u_obj = CustomUser.objects.get(email=email)
                user = authenticate(request, username=u_obj.username, password=password)
            except CustomUser.DoesNotExist:
                user = None

        if user is not None:
            if not user.is_active:
                messages.error(request, "This account has been deactivated. Please contact support.")
            else:
                login(request, user)
                messages.success(request, f"Welcome back, {user.first_name or user.email}.")
                return redirect(next_url or 'accounts:profile')
        else:
            messages.error(request, "Invalid email address or password.")

    return render(request, 'accounts/login.html', {
        'next': next_url,
        'submitted_email': submitted_email,
        'meta_title': 'Client Sign In | Luckjary Fine Jewelry',
        'meta_description': 'Sign in to access your Luckjary order history, bespoke jewelry requests, and saved addresses.',
    })


def logout_view(request):
    logout(request)
    messages.info(request, "You have been securely signed out.")
    return redirect('core:home')


@login_required
def profile_view(request):
    if request.method == 'POST' and request.POST.get('action') == 'update_profile':
        first_name = request.POST.get('first_name', '').strip()
        last_name = request.POST.get('last_name', '').strip()
        phone_number = request.POST.get('phone_number', '').strip()
        newsletter_subscribed = request.POST.get('newsletter_subscribed') == 'on'

        if not first_name:
            messages.error(request, "First name cannot be empty.")
        else:
            request.user.first_name = first_name
            request.user.last_name = last_name
            request.user.phone_number = phone_number or None
            request.user.newsletter_subscribed = newsletter_subscribed
            request.user.save(update_fields=['first_name', 'last_name', 'phone_number', 'newsletter_subscribed'])
            messages.success(request, "Your profile details have been updated.")
        return redirect('accounts:profile')

    orders = Order.objects.filter(user=request.user).order_by('-created_at')
    addresses = Address.objects.filter(user=request.user)
    password_form = PasswordChangeForm(user=request.user)

    return render(request, 'accounts/profile.html', {
        'user': request.user,
        'orders': orders,
        'addresses': addresses,
        'password_form': password_form,
        'meta_title': 'My Account & Vault | Luckjary',
    })


@login_required
def password_change_view(request):
    if request.method == 'POST':
        form = PasswordChangeForm(user=request.user, data=request.POST)
        if form.is_valid():
            user = form.save()
            update_session_auth_hash(request, user)
            messages.success(request, "Your password has been updated securely.")
            return redirect('accounts:profile')
        for field_errs in form.errors.values():
            for err in field_errs:
                messages.error(request, err)
        return redirect('accounts:profile')
    return redirect('accounts:profile')


@login_required
def addresses_view(request):
    if request.method == 'POST':
        action = request.POST.get('action')
        if action == 'add':
            full_name = (request.POST.get('full_name') or '').strip()
            phone = (request.POST.get('phone_number') or '').strip()
            street = (request.POST.get('street_address') or '').strip()
            apt = (request.POST.get('apartment_suite') or '').strip()
            city = (request.POST.get('city') or '').strip()
            state = (request.POST.get('state_province') or '').strip()
            zip_code = (request.POST.get('postal_code') or '').strip()
            country = (request.POST.get('country') or 'India').strip()
            addr_type = request.POST.get('address_type', 'shipping')
            if addr_type not in ('shipping', 'billing'):
                addr_type = 'shipping'
            is_default = request.POST.get('is_default') == 'on'

            if not full_name or not phone or not street or not city or not state or not zip_code:
                messages.error(request, "Please fill in all required address fields.")
                return redirect('accounts:addresses')

            Address.objects.create(
                user=request.user,
                address_type=addr_type,
                full_name=full_name,
                phone_number=phone,
                street_address=street,
                apartment_suite=apt,
                city=city,
                state_province=state,
                postal_code=zip_code,
                country=country,
                is_default=is_default,
            )
            messages.success(request, "Address saved to your address book.")
            return redirect('accounts:addresses')

        elif action == 'edit':
            addr_id = request.POST.get('address_id')
            addr = get_object_or_404(Address, id=addr_id, user=request.user)
            full_name = (request.POST.get('full_name') or '').strip()
            phone = (request.POST.get('phone_number') or '').strip()
            street = (request.POST.get('street_address') or '').strip()
            apt = (request.POST.get('apartment_suite') or '').strip()
            city = (request.POST.get('city') or '').strip()
            state = (request.POST.get('state_province') or '').strip()
            zip_code = (request.POST.get('postal_code') or '').strip()
            country = (request.POST.get('country') or addr.country).strip()
            is_default = request.POST.get('is_default') == 'on'

            if not full_name or not phone or not street or not city or not state or not zip_code:
                messages.error(request, "Please fill in all required address fields.")
                return redirect('accounts:addresses')

            addr.full_name = full_name
            addr.phone_number = phone
            addr.street_address = street
            addr.apartment_suite = apt
            addr.city = city
            addr.state_province = state
            addr.postal_code = zip_code
            addr.country = country
            addr.is_default = is_default
            addr.save()
            messages.success(request, "Address updated.")
            return redirect('accounts:addresses')

        elif action == 'set_default':
            addr_id = request.POST.get('address_id')
            addr = get_object_or_404(Address, id=addr_id, user=request.user)
            addr.is_default = True
            addr.save()
            messages.success(request, f"{addr.full_name}'s address set as your default {addr.get_address_type_display().lower()}.")
            return redirect('accounts:addresses')

        elif action == 'delete':
            addr_id = request.POST.get('address_id')
            addr = get_object_or_404(Address, id=addr_id, user=request.user)
            addr.delete()
            messages.success(request, "Address removed.")
            return redirect('accounts:addresses')

    addresses = Address.objects.filter(user=request.user)
    return render(request, 'accounts/addresses.html', {
        'addresses': addresses,
        'meta_title': 'Saved Addresses | Luckjary Client Vault',
    })


def guest_create_account(request, order_number):
    """
    Post-purchase account creation for Guest Checkout users.
    """
    order = get_object_or_404(Order, order_number=order_number)

    if request.method == 'POST':
        password = request.POST.get('password', '')
        password_confirm = request.POST.get('password_confirm', '')

        if not password or len(password) < 6:
            messages.error(request, "Password must be at least 6 characters.")
            return redirect('orders:order_success', order_number=order.order_number)

        if password != password_confirm:
            messages.error(request, "Passwords do not match.")
            return redirect('orders:order_success', order_number=order.order_number)

        email = order.email
        if CustomUser.objects.filter(email=email).exists():
            existing_user = CustomUser.objects.get(email=email)
            if existing_user.is_email_verified:
                order.user = existing_user
                order.save(update_fields=['user', 'updated_at'])
            messages.info(request, "An account with your email already exists. Please sign in to manage your order.")
            return redirect('accounts:login')

        names = order.full_name.split(' ', 1)
        first_name = names[0]
        last_name = names[1] if len(names) > 1 else ''
        username = email.split('@')[0]

        counter = 1
        base_username = username
        while CustomUser.objects.filter(username=username).exists():
            username = f"{base_username}{counter}"
            counter += 1

        new_user = CustomUser.objects.create_user(
            username=username,
            email=email,
            password=password,
            first_name=first_name,
            last_name=last_name,
            phone_number=order.phone,
            is_email_verified=True,  # Verified via completed order session
        )

        Order.objects.filter(email=email, user__isnull=True).update(user=new_user)

        Address.objects.create(
            user=new_user,
            address_type='shipping',
            full_name=order.full_name,
            phone_number=order.phone or '',
            street_address=order.shipping_street,
            apartment_suite=order.shipping_apartment or '',
            city=order.shipping_city,
            state_province=order.shipping_state,
            postal_code=order.shipping_zip,
            country=order.shipping_country,
            is_default=True,
        )

        login(request, new_user)
        messages.success(request, f"Welcome {first_name}! Your Luckjary account is active.")
        return redirect('accounts:profile')

    return redirect('orders:order_success', order_number=order.order_number)
