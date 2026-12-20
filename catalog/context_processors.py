from core.cache_utils import (
    get_cached_active_warehouses,
    get_cached_categories,
    get_cached_theme_settings,
    has_active_session_cookie,
    is_public_cacheable_request,
)

SUPPORTED_CURRENCIES = {
    'INR': {
        'code': 'INR',
        'symbol': '₹',
        'name': 'Indian Rupee (INR)',
        'flag': '🇮🇳',
    },
    'USD': {
        'code': 'USD',
        'symbol': '$',
        'name': 'US Dollar (USD)',
        'flag': '🇺🇸',
    },
    'EUR': {
        'code': 'EUR',
        'symbol': '€',
        'name': 'Euro (EUR)',
        'flag': '🇪🇺',
    },
    'GBP': {
        'code': 'GBP',
        'symbol': '£',
        'name': 'British Pound (GBP)',
        'flag': '🇬🇧',
    },
    'AED': {
        'code': 'AED',
        'symbol': 'AED ',
        'name': 'UAE Dirham (AED)',
        'flag': '🇦🇪',
    },
}


def catalog_context(request):
    wishlist = []
    currency_code = None

    if has_active_session_cookie(request):
        wishlist = request.session.get('wishlist', [])
        currency_code = request.session.get('currency')

    if not currency_code and hasattr(request, 'COOKIES') and request.COOKIES is not None:
        currency_code = request.COOKIES.get('admin_currency')

    if not currency_code or currency_code not in SUPPORTED_CURRENCIES:
        currency_code = 'INR'

    active_currency = SUPPORTED_CURRENCIES[currency_code]
    is_admin_path = hasattr(request, 'path') and request.path.startswith('/admin/')

    site_settings = None
    homepage_content = None
    try:
        theme_solo = get_cached_theme_settings()
        site_settings = theme_solo.get_site_settings()
        if is_admin_path:
            homepage_content = theme_solo.get_homepage_content()
    except Exception:
        site_settings = None
        homepage_content = None

    general_cfg = (site_settings or {}).get('general') or {}
    site_name = general_cfg.get('site_title') or 'Fixpare'
    site_tagline = general_cfg.get('site_tagline') or 'B2B Phone Parts & Repair Shop Wholesale Supply'
    site_logo_url = (general_cfg.get('site_logo_url') or '').strip()
    site_logo_dark_url = (general_cfg.get('site_logo_dark_url') or '').strip() or site_logo_url
    site_favicon_url = (general_cfg.get('site_favicon_url') or '').strip()
    try:
        site_logo_height_px = max(16, min(96, int(general_cfg.get('site_logo_height_px') or 36)))
    except (TypeError, ValueError):
        site_logo_height_px = 36

    site_favicon_type = ''
    if site_favicon_url:
        fav_path = site_favicon_url.split('?', 1)[0].lower()
        if fav_path.endswith('.svg'):
            site_favicon_type = 'image/svg+xml'
        elif fav_path.endswith('.ico'):
            site_favicon_type = 'image/x-icon'
        elif fav_path.endswith('.webp'):
            site_favicon_type = 'image/webp'
        elif fav_path.endswith(('.jpg', '.jpeg')):
            site_favicon_type = 'image/jpeg'
        elif fav_path.endswith('.png'):
            site_favicon_type = 'image/png'
        elif '/site-image/' in fav_path:
            try:
                import re
                from django.core.cache import cache
                from core.models import SiteImageAsset
                m = re.match(r'^/site-image/([a-zA-Z0-9_-]+)/', fav_path)
                if m:
                    cache_key = f'fxp:img_ctype:{m.group(1)}'
                    cached_ctype = cache.get(cache_key)
                    if cached_ctype is None:
                        cached_ctype = (
                            SiteImageAsset.objects.filter(key=m.group(1))
                            .values_list('content_type', flat=True)
                            .first()
                            or ''
                        )
                        cache.set(cache_key, cached_ctype, 300)
                    site_favicon_type = cached_ctype
            except Exception:
                site_favicon_type = ''

    branding_ctx = {
        'site_name': site_name,
        'site_tagline': site_tagline,
        'site_logo_url': site_logo_url,
        'site_logo_dark_url': site_logo_dark_url,
        'site_favicon_url': site_favicon_url,
        'site_favicon_type': site_favicon_type,
        'site_logo_height_px': site_logo_height_px,
    }

    # For admin requests, skip storefront categories/warehouses; provide live sidebar counts for HTML pages
    if is_admin_path:
        is_api = '/api/' in request.path or request.headers.get('x-requested-with') == 'XMLHttpRequest'
        total_products = 0
        total_orders = 0
        open_inquiries_count = 0
        total_warehouses = 0
        if not is_api:
            try:
                from .models import Product
                total_products = Product.objects.count()
            except Exception:
                total_products = 0
            try:
                from orders.models import Order
                total_orders = Order.objects.count()
            except Exception:
                total_orders = 0
            try:
                from core.models import ContactInquiry
                open_inquiries_count = ContactInquiry.objects.filter(is_resolved=False).count()
            except Exception:
                open_inquiries_count = 0
            try:
                from core.models import Warehouse
                total_warehouses = Warehouse.objects.count()
            except Exception:
                total_warehouses = 0

        return {
            'wishlist_count': 0,
            **branding_ctx,
            'site_settings': site_settings,
            'active_metal': 'silver',
            'currency_code': currency_code,
            'currency_symbol': active_currency['symbol'],
            'active_currency': active_currency,
            'supported_currencies': SUPPORTED_CURRENCIES,
            'total_products': total_products,
            'total_orders': total_orders,
            'open_inquiries_count': open_inquiries_count,
            'total_warehouses': total_warehouses,
            'homepage_content': homepage_content,
            'is_edge_cacheable': False,
        }

    active_warehouses, active_warehouses_data = get_cached_active_warehouses()

    return {
        'nav_categories': get_cached_categories(),
        'wishlist_count': len(wishlist),
        **branding_ctx,
        'site_settings': site_settings,
        'active_metal': 'silver',
        'currency_code': currency_code,
        'currency_symbol': active_currency['symbol'],
        'active_currency': active_currency,
        'supported_currencies': SUPPORTED_CURRENCIES,
        'active_warehouses': active_warehouses,
        'active_warehouses_data': active_warehouses_data,
        'is_edge_cacheable': is_public_cacheable_request(request),
    }
