"""Middleware for safe Vercel CDN edge caching and client session UI signaling."""

from django.conf import settings
from django.utils.deprecation import MiddlewareMixin


def _strip_cookie_from_vary(response):
    vary = response.get('Vary')
    if not vary:
        return
    parts = [part.strip() for part in vary.split(',') if part.strip() and part.strip().lower() != 'cookie']
    if parts:
        response['Vary'] = ', '.join(parts)
    else:
        del response['Vary']


class EdgeCacheAndSessionUIMiddleware(MiddlewareMixin):
    """
    Applies public edge Cache-Control headers on tagged anonymous responses (stripping
    Vary: Cookie and newly issued csrftoken cookies so Vercel Edge CDN can cache them),
    and maintains a lightweight `fxp_session_ui` indicator cookie for logged-in/cart users.
    """

    def process_response(self, request, response):
        edge_spec = getattr(response, '_fxp_public_edge_cache', None)
        if edge_spec and response.status_code == 200 and request.method in ('GET', 'HEAD'):
            s_maxage, swr = edge_spec
            # Avoid caching Set-Cookie: csrftoken on anonymous public GETs; main.js refreshes
            # CSRF lazily via /api/session-state/ before any POST form submits.
            if settings.CSRF_COOKIE_NAME in response.cookies:
                del response.cookies[settings.CSRF_COOKIE_NAME]
            _strip_cookie_from_vary(response)
            response['Cache-Control'] = f'public, max-age=0, s-maxage={s_maxage}, stale-while-revalidate={swr}'
            return response

        # Keep non-HttpOnly UI hint cookie synced so cached pages know when to hydrate user/cart UI.
        cookies = getattr(request, 'COOKIES', None) or {}
        has_ui_cookie = cookies.get('fxp_session_ui') == '1'
        user = getattr(request, 'user', None)
        is_auth = bool(user is not None and user.is_authenticated)
        has_cart_or_wishlist = False
        session = getattr(request, 'session', None)
        if session is not None and (cookies.get(settings.SESSION_COOKIE_NAME) or getattr(session, '_session_cache', None)):
            has_cart_or_wishlist = bool(session.get('cart') or session.get('wishlist'))

        if is_auth or has_cart_or_wishlist:
            if not has_ui_cookie:
                response.set_cookie(
                    'fxp_session_ui',
                    '1',
                    max_age=getattr(settings, 'SESSION_COOKIE_AGE', 86400 * 30),
                    samesite='Lax',
                    secure=not settings.DEBUG,
                    httponly=False,
                )
            if not response.get('Cache-Control') and 'text/html' in (response.get('Content-Type') or ''):
                response['Cache-Control'] = 'private, no-store'
        elif has_ui_cookie and (
            request.path.startswith('/accounts/logout')
            or (cookies.get(settings.SESSION_COOKIE_NAME) and not is_auth and not has_cart_or_wishlist)
        ):
            response.delete_cookie('fxp_session_ui', samesite='Lax')

        return response
