from django.urls import path
from . import views

app_name = 'core'

urlpatterns = [
    path('', views.home, name='home'),
    path('about/', views.about, name='about'),
    path('faq/', views.faq, name='faq'),
    path('contact/', views.contact, name='contact'),
    path('newsletter/subscribe/', views.subscribe_newsletter, name='subscribe_newsletter'),
    path('wishlist/', views.wishlist_view, name='wishlist'),
    path('wishlist/toggle/<int:product_id>/', views.toggle_wishlist, name='toggle_wishlist'),
    path('robots.txt', views.robots_txt, name='robots_txt'),
    path('sitemap.xml', views.sitemap_xml, name='sitemap_xml'),
    path('favicon.ico', views.favicon_ico, name='favicon_ico'),
    path('set-currency/', views.set_currency, name='set_currency'),
    path('hero-video/<int:asset_id>/', views.serve_hero_video, name='serve_hero_video'),
    path('site-image/<slug:image_key>/', views.serve_site_image, name='serve_site_image'),
    path('api/session-state/', views.session_state_api, name='session_state_api'),
]
