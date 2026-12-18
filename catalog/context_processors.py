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
            'site_name': site_name,
            'site_tagline': site_tagline,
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
        'site_name': site_name,
        'site_tagline': site_tagline,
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
