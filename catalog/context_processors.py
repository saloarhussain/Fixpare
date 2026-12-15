from .models import Category, Material, Collection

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

    if hasattr(request, 'session') and request.session is not None:
        wishlist = request.session.get('wishlist', [])
        currency_code = request.session.get('currency')

    if not currency_code and hasattr(request, 'COOKIES') and request.COOKIES is not None:
        currency_code = request.COOKIES.get('admin_currency')

    if not currency_code or currency_code not in SUPPORTED_CURRENCIES:
        currency_code = 'INR'

    active_currency = SUPPORTED_CURRENCIES[currency_code]

    site_settings = None
    homepage_content = None
    try:
        from core.models import StorefrontThemeSettings
        theme_solo = StorefrontThemeSettings.get_solo()
        site_settings = theme_solo.get_site_settings()
        if not (hasattr(request, 'path') and request.path.startswith('/admin/')):
            homepage_content = theme_solo.get_homepage_content()
    except Exception:
        site_settings = None
        homepage_content = None

    general_cfg = (site_settings or {}).get('general') or {}
    site_name = general_cfg.get('site_title') or 'Fixpare'
    site_tagline = general_cfg.get('site_tagline') or 'B2B Phone Parts & Repair Shop Wholesale Supply'

    # For admin requests, skip storefront categories/materials/collections; provide live sidebar counts for HTML pages
    if hasattr(request, 'path') and request.path.startswith('/admin/'):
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
        }

    active_warehouses = []
    active_warehouses_data = []
    try:
        from core.models import Warehouse
        active_warehouses = list(Warehouse.objects.filter(is_active=True))
        active_warehouses_data = [
            {
                'name': w.name,
                'code': w.code,
                'city': w.city,
                'pincode': w.pincode,
                'supports_60_min': w.supports_60_min_dispatch,
                'tokens': w.get_serviceable_tokens(),
            }
            for w in active_warehouses
        ]
    except Exception:
        active_warehouses = []
        active_warehouses_data = []

    return {
        'nav_categories': Category.objects.all(),
        'nav_materials': Material.objects.all()[:6],
        'nav_collections': Collection.objects.filter(is_active=True)[:4],
        'wishlist_count': len(wishlist),
        'site_name': site_name,
        'site_tagline': site_tagline,
        'site_settings': site_settings,
        'active_metal': 'silver',
        'currency_code': currency_code,
        'currency_symbol': active_currency['symbol'],
        'active_currency': active_currency,
        'supported_currencies': SUPPORTED_CURRENCIES,
        'homepage_content': homepage_content,
        'active_warehouses': active_warehouses,
        'active_warehouses_data': active_warehouses_data,
    }
