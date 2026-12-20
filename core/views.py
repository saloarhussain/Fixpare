import io
import json
import os
import time
from pathlib import Path
from django.conf import settings
from django.shortcuts import render, redirect, get_object_or_404
from django.http import HttpResponse, JsonResponse
from django.template.loader import render_to_string
from django.contrib import messages
from django.middleware.csrf import get_token
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_http_methods
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.db import OperationalError, ProgrammingError
from django.db.models import Q
from core.cache_utils import (
    get_cached_active_collections,
    get_cached_categories,
    get_cached_home_products,
    get_cached_theme_settings,
    mark_public_edge_cache,
)
from catalog.models import Product, Category, Collection, Material
from .models import (
    NewsletterSubscriber,
    ContactInquiry,
    StorefrontThemeSettings,
    HeroVideoAsset,
    HeroVideoChunk,
    SiteImageAsset,
    ensure_core_migrated,
)

@xframe_options_sameorigin
def home(request):
    featured_products = get_cached_home_products()
    categories = [c for c in get_cached_categories() if c.is_featured][:6]
    collections = get_cached_active_collections()[:6]
    theme_settings = get_cached_theme_settings()

    context = {
        'featured_products': featured_products,
        'categories': categories,
        'collections': collections,
        'theme_settings': theme_settings,
        'is_builder_preview': request.GET.get('builder_preview') == '1',
        'meta_title': 'Fixpare | Wholesale Phone Parts & Components for Repair Shops',
        'meta_description': 'B2B supplier of bench-tested OLED screens, zero-cycle batteries, charging flex cables, and micro-soldering tools for mobile repair shops.',
    }
    resp = render(request, 'core/home.html', context)
    return mark_public_edge_cache(request, resp, s_maxage=60, swr=300)

def about(request):
    resp = render(request, 'core/about.html', {
        'meta_title': 'About Fixpare | B2B Phone Parts Hub & Quality Lab',
        'meta_description': 'Learn how Fixpare tests, stocks, and dispatches OEM and aftermarket phone parts to repair shops nationwide.',
    })
    return mark_public_edge_cache(request, resp, s_maxage=300, swr=600)

def faq(request):
    resp = render(request, 'core/faq.html', {
        'meta_title': 'Wholesale FAQ, Warranty & RMA Policy | Fixpare',
        'meta_description': 'Answers on OLED quality grades, 6-month DOA warranty, GST invoicing, bulk tier discounts, and same-day dispatch.',
    })
    return mark_public_edge_cache(request, resp, s_maxage=300, swr=600)

def contact(request):
    if request.method == 'POST':
        name = request.POST.get('name', '').strip()
        email = request.POST.get('email', '').strip()
        subject = request.POST.get('subject', '').strip()
        message = request.POST.get('message', '').strip()
        is_ajax = request.headers.get('X-Requested-With') == 'XMLHttpRequest'
        next_url = request.POST.get('next', '').strip()

        if name and email and message:
            inquiry = ContactInquiry.objects.create(
                name=name,
                email=email,
                subject=subject or 'Bulk Quote / Parts Inquiry',
                message=message,
            )
            ok_msg = "Thank you for contacting the Fixpare B2B Parts Desk. A supply specialist will respond within 2 business hours."
            if is_ajax:
                return JsonResponse({'status': 'ok', 'message': ok_msg, 'inquiry_id': inquiry.pk})
            messages.success(request, ok_msg)
            if next_url.startswith('/') and not next_url.startswith('//'):
                return redirect(next_url)
            return redirect('core:contact')
        else:
            err_msg = "Please fill in all required fields."
            if is_ajax:
                return JsonResponse({'status': 'error', 'message': err_msg}, status=400)
            messages.error(request, err_msg)
            if next_url.startswith('/') and not next_url.startswith('//'):
                return redirect(next_url)

    return render(request, 'core/contact.html', {
        'meta_title': 'Contact Fixpare B2B Parts Desk | Bulk Quotes & RMA',
        'meta_description': 'Reach our mobile parts sourcing desk for bulk tray pricing, GST proforma invoices, and technician support.',
    })

def subscribe_newsletter(request):
    if request.method == 'POST':
        email = request.POST.get('email', '').strip().lower()
        if email:
            sub, created = NewsletterSubscriber.objects.get_or_create(email=email)
            if created:
                messages.success(request, "Subscribed to Fixpare Restock Alerts! Use code SHOP10 for 10% off your next wholesale order.")
            else:
                messages.info(request, "You are already subscribed to Fixpare stock and price alerts.")
        return redirect(request.META.get('HTTP_REFERER', 'core:home'))
    return redirect('core:home')

def toggle_wishlist(request, product_id):
    product = get_object_or_404(Product, id=product_id)
    wishlist = request.session.get('wishlist', [])

    if product_id in wishlist:
        wishlist.remove(product_id)
        action = 'removed'
        msg = f"{product.title} removed from your wishlist."
    else:
        wishlist.append(product_id)
        action = 'added'
        msg = f"{product.title} saved to your wishlist."

    request.session['wishlist'] = wishlist
    request.session.modified = True

    if request.headers.get('x-requested-with') == 'XMLHttpRequest':
        return JsonResponse({'status': 'ok', 'action': action, 'count': len(wishlist), 'message': msg})

    messages.success(request, msg)
    return redirect(request.META.get('HTTP_REFERER', 'catalog:product_list'))

def wishlist_view(request):
    wishlist_ids = request.session.get('wishlist', [])
    products = Product.objects.filter(id__in=wishlist_ids, is_available=True)
    return render(request, 'catalog/wishlist.html', {
        'products': products,
        'meta_title': 'Saved Parts List | Fixpare B2B Supply',
        'meta_description': 'Quick-reorder list of saved phone displays, batteries, and spare components for your repair bench.',
    })

def robots_txt(request):
    try:
        site_settings = get_cached_theme_settings().get_site_settings()
        if (site_settings.get('reading') or {}).get('discourage_search_engines'):
            resp = HttpResponse("User-agent: *\nDisallow: /\n", content_type="text/plain")
            resp['Cache-Control'] = 'public, max-age=0, s-maxage=3600, stale-while-revalidate=86400'
            return resp
        site_url = ((site_settings.get('general') or {}).get('site_address') or 'https://www.fixpare.com').rstrip('/')
    except Exception:
        site_url = 'https://www.fixpare.com'
    content = f"User-agent: *\nAllow: /\nDisallow: /admin/\nDisallow: /oms/\nDisallow: /checkout/\nDisallow: /accounts/\n\nSitemap: {site_url}/sitemap.xml\n"
    resp = HttpResponse(content, content_type="text/plain")
    resp['Cache-Control'] = 'public, max-age=0, s-maxage=3600, stale-while-revalidate=86400'
    return resp

def sitemap_xml(request):
    products = Product.objects.filter(is_available=True).only('slug', 'updated_at')
    categories = Category.objects.all().only('slug')
    collections = Collection.objects.filter(is_active=True).only('slug')

    xml_content = render_to_string('core/sitemap.xml', {
        'products': products,
        'categories': categories,
        'collections': collections,
    })
    resp = HttpResponse(xml_content, content_type="application/xml")
    resp['Cache-Control'] = 'public, max-age=0, s-maxage=3600, stale-while-revalidate=86400'
    return resp


@never_cache
@ensure_csrf_cookie
@require_http_methods(["GET"])
def session_state_api(request):
    """Return uncached user/cart/wishlist state and fresh CSRF token for edge-cached pages."""
    from orders.context_processors import cart_context

    cart_data = cart_context(request)
    wishlist = request.session.get('wishlist', []) if getattr(request, 'session', None) else []
    user = getattr(request, 'user', None)
    is_auth = bool(user is not None and user.is_authenticated)
    shop_name = ''
    if is_auth:
        shop_name = (
            getattr(user, 'shop_name', '')
            or getattr(user, 'first_name', '')
            or 'Shop'
        )

    serialized_items = [
        {
            'title': item['product'].title,
            'image': item['product'].card_primary_image,
            'material': item['material'],
            'quantity': item['quantity'],
            'line_total_inr_display': item['line_total_inr_display'],
        }
        for item in cart_data['cart_items']
    ]

    return JsonResponse({
        'authenticated': is_auth,
        'shop_name': shop_name,
        'profile_url': reverse('accounts:profile') if is_auth else reverse('accounts:login'),
        'cart_count': cart_data['cart_count'],
        'cart_subtotal_inr': cart_data['cart_subtotal_inr'],
        'cart_items': serialized_items,
        'wishlist_count': len(wishlist),
        'csrf_token': get_token(request),
    })


def set_currency(request):
    """
    Set active store and admin currency in session and persistent cookie.
    Accepts GET /set-currency/?currency=USD or POST /set-currency/ with currency=USD
    """
    currency = request.POST.get('currency') or request.GET.get('currency') or 'INR'
    currency = currency.upper().strip()
    valid_currencies = ['INR', 'USD', 'EUR', 'GBP', 'AED']
    if currency not in valid_currencies:
        currency = 'INR'

    if hasattr(request, 'session') and request.session is not None:
        request.session['currency'] = currency
        request.session.modified = True

    redirect_url = request.META.get('HTTP_REFERER') or '/admin/'

    is_ajax = request.headers.get('x-requested-with') == 'XMLHttpRequest' or 'application/json' in request.headers.get('Accept', '')
    if is_ajax:
        from django.http import JsonResponse
        response = JsonResponse({'status': 'ok', 'currency': currency})
    else:
        from django.http import HttpResponseRedirect
        response = HttpResponseRedirect(redirect_url)

    response.set_cookie('admin_currency', currency, max_age=365*24*60*60, samesite='Lax')
    return response


def _to_bool(val, default=True):
    if isinstance(val, bool):
        return val
    if val is None:
        return default
    return str(val).strip().lower() in ('1', 'true', 'yes', 'on')


def _clamp_int(val, low, high, default):
    try:
        return max(low, min(high, int(val)))
    except (TypeError, ValueError):
        return default


def _clamp_float(val, low, high, default):
    try:
        return max(low, min(high, round(float(val), 2)))
    except (TypeError, ValueError):
        return default


def _apply_theme_payload(theme, payload, preserve_video_urls=False):
    if 'hero_video_enabled' in payload:
        theme.hero_video_enabled = _to_bool(payload.get('hero_video_enabled'), theme.hero_video_enabled)
    if 'hero_video_mode' in payload and payload.get('hero_video_mode') in ('scrub', 'autoplay'):
        theme.hero_video_mode = payload['hero_video_mode']
    if not preserve_video_urls:
        if 'hero_video_url' in payload:
            theme.hero_video_url = str(payload.get('hero_video_url', '')).strip()[:500]
        if 'hero_video_webm_url' in payload:
            theme.hero_video_webm_url = str(payload.get('hero_video_webm_url', '')).strip()[:500]
    if 'hero_poster_url' in payload:
        theme.hero_poster_url = str(payload.get('hero_poster_url', '')).strip()[:500]

    if 'hero_scroll_height_vh' in payload:
        theme.hero_scroll_height_vh = _clamp_int(payload.get('hero_scroll_height_vh'), 150, 500, theme.hero_scroll_height_vh)
    if 'hero_scrub_smoothing' in payload:
        theme.hero_scrub_smoothing = _clamp_float(payload.get('hero_scrub_smoothing'), 0.04, 0.50, theme.hero_scrub_smoothing)
    if 'hero_video_opacity' in payload:
        theme.hero_video_opacity = _clamp_int(payload.get('hero_video_opacity'), 20, 100, theme.hero_video_opacity)
    if 'hero_vignette_strength' in payload:
        theme.hero_vignette_strength = _clamp_int(payload.get('hero_vignette_strength'), 0, 90, theme.hero_vignette_strength)
    if 'hero_fade_overlay_on_scroll' in payload:
        theme.hero_fade_overlay_on_scroll = _to_bool(payload.get('hero_fade_overlay_on_scroll'), theme.hero_fade_overlay_on_scroll)
    if 'hero_overlay_fade_start' in payload:
        theme.hero_overlay_fade_start = _clamp_int(payload.get('hero_overlay_fade_start'), 20, 95, theme.hero_overlay_fade_start)
    if 'hero_show_scroll_cue' in payload:
        theme.hero_show_scroll_cue = _to_bool(payload.get('hero_show_scroll_cue'), theme.hero_show_scroll_cue)
    if 'hero_show_progress_bar' in payload:
        theme.hero_show_progress_bar = _to_bool(payload.get('hero_show_progress_bar'), theme.hero_show_progress_bar)

    if 'hero_badge_text' in payload:
        theme.hero_badge_text = str(payload.get('hero_badge_text', '')).strip()[:120]
    if 'hero_title_line1' in payload:
        theme.hero_title_line1 = str(payload.get('hero_title_line1', '')).strip()[:120]
    if 'hero_title_line2' in payload:
        theme.hero_title_line2 = str(payload.get('hero_title_line2', '')).strip()[:120]
    if 'hero_subtitle' in payload:
        theme.hero_subtitle = str(payload.get('hero_subtitle', '')).strip()
    if 'hero_primary_cta_text' in payload:
        theme.hero_primary_cta_text = str(payload.get('hero_primary_cta_text', '')).strip()[:80]
    if 'hero_secondary_cta_text' in payload:
        theme.hero_secondary_cta_text = str(payload.get('hero_secondary_cta_text', '')).strip()[:80]

    existing_tokens = dict(theme.design_tokens_json or {})
    if 'design_tokens' in payload and isinstance(payload['design_tokens'], dict):
        preserved_keys = ('spotlight_bento', 'hero_pin_on_scroll', 'price_cards', 'personalised_section', 'homepage_content', 'site_settings')
        preserved = {k: existing_tokens[k] for k in preserved_keys if k in existing_tokens}
        existing_tokens = {**dict(payload['design_tokens']), **preserved}

    if 'spotlight_bento' in payload and isinstance(payload['spotlight_bento'], dict):
        existing_tokens['spotlight_bento'] = payload['spotlight_bento']
    if 'hero_pin_on_scroll' in payload:
        existing_tokens['hero_pin_on_scroll'] = _to_bool(payload.get('hero_pin_on_scroll'), False)
    if 'price_cards' in payload and isinstance(payload['price_cards'], dict):
        existing_tokens['price_cards'] = payload['price_cards']
    if 'personalised_section' in payload and isinstance(payload['personalised_section'], dict):
        existing_tokens['personalised_section'] = payload['personalised_section']
    if 'homepage_content' in payload and isinstance(payload['homepage_content'], dict):
        existing_tokens['homepage_content'] = StorefrontThemeSettings.merge_homepage_content(
            payload['homepage_content']
        )

    theme.design_tokens_json = existing_tokens


@require_http_methods(["GET", "POST"])
def admin_theme_customize_api(request):
    """Read, update, upload hero render video, or reset StorefrontThemeSettings."""
    theme = StorefrontThemeSettings.get_solo()

    if request.method == 'GET':
        return JsonResponse({'status': 'ok', 'settings': theme.to_dict()})

    if request.content_type and 'application/json' in request.content_type:
        try:
            payload = json.loads(request.body.decode('utf-8') or '{}')
        except json.JSONDecodeError:
            return JsonResponse({'status': 'error', 'message': 'Invalid JSON payload.'}, status=400)
    else:
        payload = request.POST.dict()
        if 'payload' in payload:
            try:
                payload = {**payload, **json.loads(payload['payload'])}
            except json.JSONDecodeError:
                pass

    if payload.get('action') == 'reset_homepage':
        tokens = dict(theme.design_tokens_json or {})
        tokens.pop('homepage_content', None)
        theme.design_tokens_json = tokens
        theme.save()
        return JsonResponse({'status': 'ok', 'message': 'Homepage content reset to defaults.', 'settings': theme.to_dict()})

    if payload.get('action') == 'reset':
        defaults = StorefrontThemeSettings()
        for field in StorefrontThemeSettings._meta.concrete_fields:
            if not field.primary_key and field.name != 'updated_at':
                setattr(theme, field.name, getattr(defaults, field.name))
        theme.save()
        return JsonResponse({'status': 'ok', 'message': 'Theme settings reset to Luckjary defaults.', 'settings': theme.to_dict()})

    # Legacy single-request upload fallback for small files (< 4 MB)
    uploaded_video = request.FILES.get('hero_video_file')
    if uploaded_video:
        ext = os.path.splitext(uploaded_video.name)[1].lower()
        if ext not in ('.mp4', '.webm', '.mov'):
            return JsonResponse(
                {'status': 'error', 'message': 'Unsupported video format. Please upload .mp4, .webm, or .mov.'},
                status=400,
            )
        raw_bytes = uploaded_video.read()
        mime = uploaded_video.content_type or ('video/webm' if ext == '.webm' else 'video/mp4')
        try:
            asset = HeroVideoAsset.objects.create(
                filename=uploaded_video.name[:255],
                content_type=mime,
                total_size=len(raw_bytes),
                total_chunks=1,
                is_complete=True,
            )
        except (ProgrammingError, OperationalError):
            ensure_core_migrated()
            asset = HeroVideoAsset.objects.create(
                filename=uploaded_video.name[:255],
                content_type=mime,
                total_size=len(raw_bytes),
                total_chunks=1,
                is_complete=True,
            )
        HeroVideoChunk.objects.create(asset=asset, index=0, data=raw_bytes)
        HeroVideoAsset.objects.exclude(pk=asset.pk).delete()
        served_url = f"/hero-video/{asset.id}/"
        if ext == '.webm':
            theme.hero_video_webm_url = served_url
        else:
            theme.hero_video_url = served_url
            if theme.hero_video_webm_url == '/static/videos/hero-render.webm':
                theme.hero_video_webm_url = ''

    _apply_theme_payload(theme, payload, preserve_video_urls=bool(uploaded_video))
    theme.save()
    return JsonResponse({
        'status': 'ok',
        'message': 'Theme Customize settings saved & published to homepage.',
        'settings': theme.to_dict(),
    })


@require_http_methods(["POST"])
def admin_hero_video_upload_init(request):
    """Initialize a chunked hero video upload (supports large files on Vercel)."""
    try:
        payload = json.loads(request.body.decode('utf-8') or '{}')
    except json.JSONDecodeError:
        return JsonResponse({'status': 'error', 'message': 'Invalid JSON payload.'}, status=400)

    filename = str(payload.get('filename', 'hero-render.mp4')).strip()[:255]
    ext = os.path.splitext(filename)[1].lower()
    if ext not in ('.mp4', '.webm', '.mov'):
        return JsonResponse(
            {'status': 'error', 'message': 'Unsupported video format. Use .mp4, .webm, or .mov.'},
            status=400,
        )

    total_size = _clamp_int(payload.get('total_size'), 1, 80 * 1024 * 1024, 0)
    total_chunks = _clamp_int(payload.get('total_chunks'), 1, 200, 0)
    if total_size <= 0 or total_chunks <= 0:
        return JsonResponse(
            {'status': 'error', 'message': 'Video must be between 1 byte and 80 MB.'},
            status=400,
        )

    default_mime = 'video/webm' if ext == '.webm' else ('video/quicktime' if ext == '.mov' else 'video/mp4')
    content_type = str(payload.get('content_type') or default_mime).strip()[:100]

    try:
        asset = HeroVideoAsset.objects.create(
            filename=filename,
            content_type=content_type,
            total_size=total_size,
            total_chunks=total_chunks,
            is_complete=False,
        )
    except (ProgrammingError, OperationalError):
        ensure_core_migrated()
        asset = HeroVideoAsset.objects.create(
            filename=filename,
            content_type=content_type,
            total_size=total_size,
            total_chunks=total_chunks,
            is_complete=False,
        )

    return JsonResponse({'status': 'ok', 'asset_id': asset.id})


@require_http_methods(["POST"])
def admin_hero_video_upload_chunk(request):
    """Store one binary chunk (<= 1.5 MiB) of a HeroVideoAsset."""
    asset_id = request.POST.get('asset_id')
    index = request.POST.get('index')
    chunk_file = request.FILES.get('chunk')
    if not asset_id or index is None or not chunk_file:
        return JsonResponse({'status': 'error', 'message': 'Missing chunk parameters.'}, status=400)

    asset = get_object_or_404(HeroVideoAsset, pk=asset_id)
    idx = _clamp_int(index, 0, asset.total_chunks - 1, -1)
    if idx < 0:
        return JsonResponse({'status': 'error', 'message': 'Invalid chunk index.'}, status=400)

    HeroVideoChunk.objects.update_or_create(
        asset=asset,
        index=idx,
        defaults={'data': chunk_file.read()},
    )
    return JsonResponse({'status': 'ok', 'index': idx})


@require_http_methods(["POST"])
def admin_hero_video_upload_complete(request):
    """Finalize chunked upload, prune older video assets, and publish to StorefrontThemeSettings."""
    try:
        payload = json.loads(request.body.decode('utf-8') or '{}')
    except json.JSONDecodeError:
        return JsonResponse({'status': 'error', 'message': 'Invalid JSON payload.'}, status=400)

    asset_id = payload.get('asset_id')
    asset = get_object_or_404(HeroVideoAsset, pk=asset_id)
    received = asset.chunks.count()
    if received < asset.total_chunks:
        return JsonResponse(
            {'status': 'error', 'message': f'Upload incomplete ({received}/{asset.total_chunks} chunks).'},
            status=400,
        )

    asset.is_complete = True
    asset.save(update_fields=['is_complete'])
    HeroVideoAsset.objects.exclude(pk=asset.pk).delete()

    theme = StorefrontThemeSettings.get_solo()
    served_url = f"/hero-video/{asset.id}/"
    ext = os.path.splitext(asset.filename)[1].lower()
    if ext == '.webm':
        theme.hero_video_webm_url = served_url
    else:
        theme.hero_video_url = served_url
        if theme.hero_video_webm_url == '/static/videos/hero-render.webm':
            theme.hero_video_webm_url = ''
    theme.hero_video_enabled = True

    if isinstance(payload.get('theme_payload'), dict):
        _apply_theme_payload(theme, payload['theme_payload'], preserve_video_urls=True)
    theme.save()

    return JsonResponse({
        'status': 'ok',
        'message': 'Render video uploaded & published to homepage!',
        'settings': theme.to_dict(),
    })


@require_http_methods(["GET", "HEAD"])
def serve_hero_video(request, asset_id):
    """Stream DB-stored HeroVideoAsset with HTTP 206 Partial Content byte-ranges (<= 2 MiB per response)."""
    try:
        asset = get_object_or_404(HeroVideoAsset, pk=asset_id, is_complete=True)
    except (ProgrammingError, OperationalError):
        ensure_core_migrated()
        asset = get_object_or_404(HeroVideoAsset, pk=asset_id, is_complete=True)

    total = int(asset.total_size)
    if total <= 0:
        return HttpResponse(status=404)

    if request.method == 'HEAD':
        resp = HttpResponse(status=200, content_type=asset.content_type)
        resp['Content-Length'] = str(total)
        resp['Accept-Ranges'] = 'bytes'
        resp['Cache-Control'] = 'public, max-age=86400'
        return resp

    max_slice = 2 * 1024 * 1024  # 2 MiB cap keeps every response well under Vercel's 4.5 MB limit
    range_header = request.headers.get('Range', '').strip()

    start = 0
    end = min(total - 1, max_slice - 1)
    status_code = 206 if (range_header or total > max_slice) else 200

    if range_header.startswith('bytes='):
        spec = range_header[6:].split(',')[0].strip()
        start_str, _, end_str = spec.partition('-')
        try:
            if start_str == '':
                suffix_len = int(end_str)
                start = max(0, total - suffix_len)
                end = total - 1
            else:
                start = int(start_str)
                end = int(end_str) if end_str else total - 1
        except ValueError:
            return HttpResponse(status=416)

        if start >= total or start < 0 or end < start:
            resp = HttpResponse(status=416)
            resp['Content-Range'] = f'bytes */{total}'
            return resp

        end = min(end, total - 1, start + max_slice - 1)
        status_code = 206

    chunk_size = HeroVideoAsset.CHUNK_SIZE
    first_idx = start // chunk_size
    last_idx = end // chunk_size
    chunks = HeroVideoChunk.objects.filter(
        asset=asset,
        index__gte=first_idx,
        index__lte=last_idx,
    ).order_by('index')

    parts = []
    for c in chunks:
        c_start = c.index * chunk_size
        raw = bytes(c.data)
        slice_start = max(0, start - c_start)
        slice_end = min(len(raw), end - c_start + 1)
        if slice_start < slice_end:
            parts.append(raw[slice_start:slice_end])

    body = b''.join(parts)
    resp = HttpResponse(body, status=status_code, content_type=asset.content_type)
    resp['Accept-Ranges'] = 'bytes'
    resp['Content-Length'] = str(len(body))
    resp['Cache-Control'] = 'public, max-age=86400'
    if status_code == 206:
        resp['Content-Range'] = f'bytes {start}-{start + len(body) - 1}/{total}'
    return resp


def _trim_logo_padding(img, trim_white=False):
    """Trim empty transparent (and optionally near-white) margins around a raster logo."""
    from PIL import ImageChops

    w, h = img.size
    if w < 8 or h < 8:
        return img

    bbox = None
    if img.mode == 'RGBA':
        alpha = img.getchannel('A')
        mask = alpha.point(lambda p: 255 if p > 8 else 0)
        bbox = mask.getbbox()
    if (bbox is None or bbox == (0, 0, w, h)) and trim_white:
        rgb = img.convert('RGB')
        corners = [rgb.getpixel((0, 0)), rgb.getpixel((w - 1, 0)), rgb.getpixel((0, h - 1)), rgb.getpixel((w - 1, h - 1))]
        if all(min(c) >= 245 for c in corners):
            from PIL import Image as _PILImage
            white = _PILImage.new('RGB', (w, h), (255, 255, 255))
            diff = ImageChops.difference(rgb, white).convert('L')
            mask = diff.point(lambda p: 255 if p > 12 else 0)
            bbox = mask.getbbox()

    if not bbox:
        return img
    left, top, right, bottom = bbox
    pad = 2
    left = max(0, left - pad)
    top = max(0, top - pad)
    right = min(w, right + pad)
    bottom = min(h, bottom + pad)
    if (left == 0 and top == 0 and right == w and bottom == h) or (right - left) < 8 or (bottom - top) < 8:
        return img
    if (w - (right - left)) < 4 and (h - (bottom - top)) < 4:
        return img
    return img.crop((left, top, right, bottom))


@require_http_methods(["POST"])
def admin_upload_site_image(request):
    """Optimize and store a storefront or brand image (logo, favicon, Bento, hero poster) in DB."""
    import re
    from django.utils.text import slugify
    from PIL import Image, ImageOps

    key = slugify(request.POST.get('image_key', ''))[:80]
    uploaded_file = request.FILES.get('image')
    if not key or not uploaded_file:
        return JsonResponse({'status': 'error', 'message': 'Missing image_key or image file.'}, status=400)
    if uploaded_file.size > 4 * 1024 * 1024:
        return JsonResponse({'status': 'error', 'message': 'Image must be under 4 MB.'}, status=400)

    ext = os.path.splitext(uploaded_file.name or '')[1].lower()
    allowed_exts = {'.png', '.jpg', '.jpeg', '.webp', '.gif', '.ico', '.svg'}
    raw_content_type = (uploaded_file.content_type or '').split(';')[0].strip().lower()
    if ext and ext not in allowed_exts:
        return JsonResponse(
            {'status': 'error', 'message': 'Unsupported image format. Use PNG, JPG, WebP, GIF, ICO, or SVG.'},
            status=400,
        )

    raw_bytes = uploaded_file.read()
    is_svg = ext == '.svg' or raw_content_type == 'image/svg+xml'
    is_ico = ext == '.ico' or raw_content_type in ('image/x-icon', 'image/vnd.microsoft.icon')
    is_favicon = key in ('site-favicon', 'favicon')
    is_logo = key in ('site-logo', 'site-logo-dark', 'logo')

    if is_svg:
        svg_text = raw_bytes.decode('utf-8', errors='ignore')
        if '<svg' not in svg_text.lower():
            return JsonResponse({'status': 'error', 'message': 'Uploaded SVG file is invalid.'}, status=400)
        unsafe_patterns = (
            r'<\s*script\b',
            r'<\s*foreignobject\b',
            r'<\s*iframe\b',
            r'<\s*object\b',
            r'<\s*embed\b',
            r'\bon[a-z]+\s*=',
            r'javascript\s*:',
        )
        if any(re.search(pat, svg_text, re.IGNORECASE) for pat in unsafe_patterns):
            return JsonResponse(
                {'status': 'error', 'message': 'SVG contains disallowed active content (scripts or event handlers).'},
                status=400,
            )
        final_bytes = raw_bytes
        content_type = 'image/svg+xml'
    elif is_ico:
        final_bytes = raw_bytes
        content_type = 'image/x-icon'
    else:
        content_type = raw_content_type or 'image/webp'
        try:
            img = Image.open(io.BytesIO(raw_bytes))
            img = ImageOps.exif_transpose(img)
            if img.mode not in ('RGB', 'RGBA'):
                img = img.convert('RGBA' if 'A' in img.mode or img.mode == 'P' else 'RGB')
            out = io.BytesIO()
            if is_favicon:
                img.thumbnail((256, 256), Image.Resampling.LANCZOS)
                img.save(out, format='PNG', optimize=True)
                content_type = 'image/png'
            elif is_logo:
                img = _trim_logo_padding(img, trim_white=(key == 'site-logo'))
                img.thumbnail((1200, 480), Image.Resampling.LANCZOS)
                if ext == '.png' or img.mode == 'RGBA':
                    img.save(out, format='PNG', optimize=True)
                    content_type = 'image/png'
                else:
                    try:
                        img.save(out, format='WEBP', quality=90, method=4)
                        content_type = 'image/webp'
                    except Exception:
                        img.save(out, format='PNG', optimize=True)
                        content_type = 'image/png'
            else:
                img.thumbnail((1600, 1600), Image.Resampling.LANCZOS)
                try:
                    img.save(out, format='WEBP', quality=86, method=4)
                    content_type = 'image/webp'
                except Exception:
                    if img.mode == 'RGBA':
                        img = img.convert('RGB')
                    img.save(out, format='JPEG', quality=86, optimize=True)
                    content_type = 'image/jpeg'
            final_bytes = out.getvalue()
        except Exception:
            if is_favicon or is_logo:
                return JsonResponse(
                    {'status': 'error', 'message': 'Could not read image file. Please upload a valid PNG, JPG, WebP, ICO, or SVG.'},
                    status=400,
                )
            final_bytes = raw_bytes

    try:
        SiteImageAsset.objects.update_or_create(
            key=key,
            defaults={'content_type': content_type, 'data': final_bytes},
        )
    except (ProgrammingError, OperationalError):
        ensure_core_migrated()
        SiteImageAsset.objects.update_or_create(
            key=key,
            defaults={'content_type': content_type, 'data': final_bytes},
        )

    from django.core.cache import cache
    cache.delete(f'fxp:img_ctype:{key}')
    cache.delete(f'fxp:img_trimmed:{key}')

    image_url = f"/site-image/{key}/?v={int(time.time())}"
    return JsonResponse({
        'status': 'ok',
        'image_key': key,
        'image_url': image_url,
        'content_type': content_type,
    })


@require_http_methods(["GET"])
def admin_homepage_editor_view(request):
    """Dedicated full-screen Elementor-style Homepage Editor Studio."""
    theme = StorefrontThemeSettings.get_solo()
    return render(request, 'admin/core/homepage_editor.html', {
        'storefront_theme': theme.to_dict(),
        'active_nav': 'homepage_editor',
    })


@require_http_methods(["GET"])
def serve_site_image(request, image_key):
    """Serve DB-stored storefront image asset cleanly."""
    try:
        asset = get_object_or_404(SiteImageAsset, key=image_key)
    except (ProgrammingError, OperationalError):
        ensure_core_migrated()
        asset = get_object_or_404(SiteImageAsset, key=image_key)

    ctype = asset.content_type or 'image/webp'
    data_bytes = bytes(asset.data)
    orig_len = len(data_bytes)
    if image_key in ('site-logo', 'site-logo-dark', 'logo') and ctype in ('image/png', 'image/webp', 'image/jpeg'):
        from django.core.cache import cache
        cache_key = f'fxp:img_trimmed:{image_key}'
        cached = cache.get(cache_key)
        if cached and cached[0] == orig_len:
            data_bytes, ctype = cached[1], cached[2]
        else:
            try:
                from PIL import Image, ImageOps
                img = Image.open(io.BytesIO(data_bytes))
                img = ImageOps.exif_transpose(img)
                if img.mode not in ('RGB', 'RGBA'):
                    img = img.convert('RGBA' if 'A' in img.mode or img.mode == 'P' else 'RGB')
                trimmed = _trim_logo_padding(img, trim_white=(image_key == 'site-logo'))
                if trimmed.size != img.size:
                    out = io.BytesIO()
                    if ctype == 'image/png' or trimmed.mode == 'RGBA':
                        trimmed.save(out, format='PNG', optimize=True)
                        ctype = 'image/png'
                    elif ctype == 'image/webp':
                        trimmed.save(out, format='WEBP', quality=90, method=4)
                    else:
                        trimmed.convert('RGB').save(out, format='JPEG', quality=90, optimize=True)
                    data_bytes = out.getvalue()
                cache.set(cache_key, (orig_len, data_bytes, ctype), 3600)
            except Exception:
                pass
    resp = HttpResponse(data_bytes, content_type=ctype)
    resp['Cache-Control'] = 'public, max-age=86400, s-maxage=86400'
    resp['X-Content-Type-Options'] = 'nosniff'
    if ctype == 'image/svg+xml':
        resp['Content-Security-Policy'] = "default-src 'none'; style-src 'unsafe-inline'"
    return resp


@require_http_methods(["GET", "HEAD"])
def favicon_ico(request):
    """Serve configured admin favicon at /favicon.ico without 404 console errors."""
    import re
    try:
        site_settings = get_cached_theme_settings().get_site_settings()
        fav_url = ((site_settings.get('general') or {}).get('site_favicon_url') or '').strip()
    except Exception:
        fav_url = ''

    if not fav_url:
        return HttpResponse(status=204)

    match = re.match(r'^/site-image/([a-zA-Z0-9_-]+)/', fav_url)
    if match:
        image_key = match.group(1)
        asset = SiteImageAsset.objects.filter(key=image_key).first()
        if asset:
            ctype = asset.content_type or 'image/x-icon'
            resp = HttpResponse(b'' if request.method == 'HEAD' else bytes(asset.data), content_type=ctype)
            resp['Cache-Control'] = 'public, max-age=3600, s-maxage=3600'
            resp['X-Content-Type-Options'] = 'nosniff'
            if ctype == 'image/svg+xml':
                resp['Content-Security-Policy'] = "default-src 'none'; style-src 'unsafe-inline'"
            return resp
        return HttpResponse(status=204)

    return redirect(fav_url)


@require_http_methods(["GET", "POST"])
def admin_site_settings_api(request):
    """Read, update, or reset dashboard Site Settings (General, Writing, Reading, Discussion, Media, Permalinks)."""
    theme = StorefrontThemeSettings.get_solo()

    if request.method == 'GET':
        return JsonResponse({'status': 'ok', 'site_settings': theme.get_site_settings()})

    try:
        payload = json.loads(request.body.decode('utf-8') or '{}')
    except json.JSONDecodeError:
        return JsonResponse({'status': 'error', 'message': 'Invalid JSON payload.'}, status=400)

    tokens = dict(theme.design_tokens_json or {})
    current = theme.get_site_settings()
    action = payload.get('action')

    if action == 'reset':
        section = payload.get('section')
        if section and section in StorefrontThemeSettings.DEFAULT_SITE_SETTINGS:
            current[section] = dict(StorefrontThemeSettings.DEFAULT_SITE_SETTINGS[section])
            msg = f"{section.title()} settings reset to defaults."
        else:
            current = StorefrontThemeSettings.merge_site_settings({})
            msg = "All site settings reset to defaults."
        tokens['site_settings'] = current
        theme.design_tokens_json = tokens
        theme.save()
        return JsonResponse({'status': 'ok', 'message': msg, 'site_settings': theme.get_site_settings()})

    incoming = payload.get('site_settings')
    section = payload.get('section')
    section_data = payload.get('data')

    if isinstance(incoming, dict):
        for sec_key, sec_vals in incoming.items():
            if sec_key in current and isinstance(sec_vals, dict):
                current[sec_key] = {**current[sec_key], **sec_vals}
    elif section in current and isinstance(section_data, dict):
        current[section] = {**current[section], **section_data}
    else:
        return JsonResponse({'status': 'error', 'message': 'Missing site_settings or section payload.'}, status=400)

    merged = StorefrontThemeSettings.merge_site_settings(current)
    tokens['site_settings'] = merged
    theme.design_tokens_json = tokens
    theme.save()
    return JsonResponse({
        'status': 'ok',
        'message': 'Dashboard settings saved successfully.',
        'site_settings': theme.get_site_settings(),
    })


