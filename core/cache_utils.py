"""Server-side cache helpers and edge-cache utilities for Fixpare storefront."""

from django.conf import settings
from django.core.cache import cache

STOREFRONT_CACHE_TTL = 60

THEME_SOLO_KEY = 'fxp:theme_solo:v1'
CATEGORIES_KEY = 'fxp:categories:v1'
ACTIVE_COLLECTIONS_KEY = 'fxp:active_collections:v1'
MATERIALS_KEY = 'fxp:materials:v1'
ACTIVE_WAREHOUSES_KEY = 'fxp:active_warehouses:v1'
HOME_PRODUCTS_KEY = 'fxp:home_products:v1'

ALL_STOREFRONT_KEYS = (
    THEME_SOLO_KEY,
    CATEGORIES_KEY,
    ACTIVE_COLLECTIONS_KEY,
    MATERIALS_KEY,
    ACTIVE_WAREHOUSES_KEY,
    HOME_PRODUCTS_KEY,
)


def invalidate_storefront_cache(*args, **kwargs):
    """Clear short-TTL storefront cache entries after admin or catalog updates."""
    cache.delete_many(ALL_STOREFRONT_KEYS)


def get_cached_theme_settings():
    """Return the singleton StorefrontThemeSettings from short-TTL process cache."""
    cached = cache.get(THEME_SOLO_KEY)
    if cached is not None:
        return cached
    from core.models import StorefrontThemeSettings

    obj = StorefrontThemeSettings.get_solo()
    if getattr(obj, 'pk', None):
        cache.set(THEME_SOLO_KEY, obj, STOREFRONT_CACHE_TTL)
    return obj


def get_cached_categories():
    """Return all Category rows ordered by Category.Meta from short-TTL cache."""
    cached = cache.get(CATEGORIES_KEY)
    if cached is not None:
        return cached
    from catalog.models import Category

    items = list(Category.objects.all())
    cache.set(CATEGORIES_KEY, items, STOREFRONT_CACHE_TTL)
    return items


def get_cached_active_collections():
    """Return active Collection rows from short-TTL cache."""
    cached = cache.get(ACTIVE_COLLECTIONS_KEY)
    if cached is not None:
        return cached
    from catalog.models import Collection

    items = list(Collection.objects.filter(is_active=True))
    cache.set(ACTIVE_COLLECTIONS_KEY, items, STOREFRONT_CACHE_TTL)
    return items


def get_cached_materials():
    """Return Material quality grades from short-TTL cache."""
    cached = cache.get(MATERIALS_KEY)
    if cached is not None:
        return cached
    from catalog.models import Material

    items = list(Material.objects.all())
    cache.set(MATERIALS_KEY, items, STOREFRONT_CACHE_TTL)
    return items


def get_cached_active_warehouses():
    """Return (warehouse_objects, serialized_warehouse_dicts) from short-TTL cache."""
    cached = cache.get(ACTIVE_WAREHOUSES_KEY)
    if cached is not None:
        return cached
    try:
        from core.models import Warehouse

        warehouses = list(Warehouse.objects.filter(is_active=True))
        warehouses_data = [
            {
                'name': w.name,
                'code': w.code,
                'city': w.city,
                'pincode': w.pincode,
                'supports_60_min': w.supports_60_min_dispatch,
                'tokens': w.get_serviceable_tokens(),
            }
            for w in warehouses
        ]
    except Exception:
        warehouses = []
        warehouses_data = []
    result = (warehouses, warehouses_data)
    cache.set(ACTIVE_WAREHOUSES_KEY, result, STOREFRONT_CACHE_TTL)
    return result


def get_cached_home_products():
    """Return up to 8 homepage featured/available products with prefetched relations."""
    cached = cache.get(HOME_PRODUCTS_KEY)
    if cached is not None:
        return cached
    from catalog.models import Product

    qs = (
        Product.objects.filter(is_available=True, is_featured=True)
        .select_related('collection', 'category')
        .prefetch_related('images')
    )
    items = list(qs[:8])
    if not items:
        items = list(
            Product.objects.filter(is_available=True)
            .select_related('collection', 'category')
            .prefetch_related('images')[:8]
        )
    for prod in items:
        prod._ordered_images()
    cache.set(HOME_PRODUCTS_KEY, items, STOREFRONT_CACHE_TTL)
    return items


def has_active_session_cookie(request):
    """Return True if the request carries a session cookie or pre-populated session."""
    cookies = getattr(request, 'COOKIES', None) or {}
    if cookies.get(settings.SESSION_COOKIE_NAME):
        return True
    session = getattr(request, 'session', None)
    if session is not None and getattr(session, '_session_cache', None):
        return True
    return False


def is_public_cacheable_request(request):
    """Return True for anonymous, cookieless GET/HEAD storefront requests safe to edge-cache."""
    if getattr(request, 'method', 'GET') not in ('GET', 'HEAD'):
        return False
    if getattr(request, 'GET', None) and request.GET.get('builder_preview') == '1':
        return False
    user = getattr(request, 'user', None)
    if user is not None and user.is_authenticated:
        return False
    cookies = getattr(request, 'COOKIES', None) or {}
    if cookies.get(settings.SESSION_COOKIE_NAME):
        return False
    if cookies.get('messages'):
        return False
    if cookies.get('admin_currency') and cookies.get('admin_currency') != 'INR':
        return False
    if cookies.get('fxp_session_ui') == '1':
        return False
    return True


def mark_public_edge_cache(request, response, s_maxage=60, swr=300):
    """Mark a 200 GET/HEAD response for CDN edge caching when request is anonymous."""
    if response.status_code == 200 and is_public_cacheable_request(request):
        response._fxp_public_edge_cache = (int(s_maxage), int(swr))
    return response
