import json
from django.test import TestCase
from django.urls import reverse
from accounts.models import CustomUser
from orders.models import Order, OrderItem
from core.models import StorefrontThemeSettings, ContactInquiry
from core.telemetry import get_atelier_live_telemetry


class TelemetryMetricsTests(TestCase):
    def test_order_change_form_handles_deleted_product(self):
        superuser = CustomUser.objects.create_superuser(
            username='admin_check',
            email='admin_check@luckjary.com',
            password='AdminPassword123!',
        )
        order = Order.objects.create(
            order_number='LCK-DELPROD-1',
            email='patron@example.com',
            full_name='Julian Stewart',
            shipping_street='1 St',
            shipping_city='NY',
            shipping_state='NY',
            shipping_zip='10001',
            status='CANCELLED',
            payment_status='PAID',
            subtotal=3450.00,
            total_amount=3450.00,
        )
        OrderItem.objects.create(
            order=order,
            product=None,
            product_name='Archived Bracelet',
            product_sku='LCK-ARCH-1',
            product_image='https://example.com/img.jpg',
            unit_price=3450.00,
            quantity=1,
        )
        self.client.force_login(superuser)
        resp = self.client.get(reverse('admin:orders_order_change', args=[order.id]))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'Archived Bracelet')
        self.assertContains(resp, 'LCK-ARCH-1')

    def test_telemetry_excludes_cancelled_and_unpaid_orders(self):
        Order.objects.create(
            order_number='LCK-T1',
            email='a@example.com',
            full_name='A Patron',
            shipping_street='1 St',
            shipping_city='NY',
            shipping_state='NY',
            shipping_zip='10001',
            status='DELIVERED',
            payment_status='PAID',
            subtotal=1000.00,
            total_amount=1000.00,
        )
        Order.objects.create(
            order_number='LCK-T2',
            email='b@example.com',
            full_name='B Patron',
            shipping_street='2 St',
            shipping_city='NY',
            shipping_state='NY',
            shipping_zip='10001',
            status='PROCESSING',
            payment_status='PAID',
            subtotal=2000.00,
            total_amount=2000.00,
        )
        # Paid but cancelled -> must NOT count toward revenue or AOV
        Order.objects.create(
            order_number='LCK-T3',
            email='c@example.com',
            full_name='C Patron',
            shipping_street='3 St',
            shipping_city='NY',
            shipping_state='NY',
            shipping_zip='10001',
            status='CANCELLED',
            payment_status='PAID',
            subtotal=3450.00,
            total_amount=3450.00,
        )
        # Unpaid pending -> must NOT count toward revenue or AOV, MUST count in unfulfilled_count
        Order.objects.create(
            order_number='LCK-T4',
            email='d@example.com',
            full_name='D Patron',
            shipping_street='4 St',
            shipping_city='NY',
            shipping_state='NY',
            shipping_zip='10001',
            status='PENDING',
            payment_status='PENDING',
            subtotal=500.00,
            total_amount=500.00,
        )

        data = get_atelier_live_telemetry(summary_only=False)
        self.assertEqual(data['total_orders'], 4)
        self.assertEqual(data['total_revenue'], '3,000.00')
        self.assertEqual(data['avg_aov'], '1,500.00')
        self.assertEqual(data['pending_count'], 1)
        self.assertEqual(data['processing_count'], 1)
        self.assertEqual(data['unfulfilled_count'], 2)


class HeroSliderTests(TestCase):
    def setUp(self):
        self.superuser = CustomUser.objects.create_superuser(
            username='atelier_admin',
            email='atelier@luckjary.com',
            password='AdminPassword123!',
        )

    def test_default_hero_slider_has_multiple_slides_and_controls(self):
        theme = StorefrontThemeSettings.get_solo()
        hc = theme.get_homepage_content()
        hero = hc['hero']
        self.assertTrue(hero['enabled'])
        self.assertTrue(hero['autoplay'])
        self.assertEqual(hero['autoplay_interval'], 5)
        self.assertEqual(hero['transition_style'], 'fade')
        self.assertTrue(hero['show_arrows'])
        self.assertTrue(hero['show_dots'])
        self.assertTrue(hero['pause_on_hover'])
        self.assertEqual(len(hero['slides']), 3)
        self.assertEqual(hero['slides'][0]['title'], 'Golden Atelier Days')

    def test_legacy_hero_without_slides_preserves_custom_copy_on_slide_one(self):
        theme = StorefrontThemeSettings.get_solo()
        theme.design_tokens_json = {
            'homepage_content': {
                'hero': {
                    'title': 'Royal Diwali Showcase',
                    'offer_highlight': '40% Off',
                }
            }
        }
        theme.save()
        hero = theme.get_homepage_content()['hero']
        self.assertEqual(len(hero['slides']), 3)
        self.assertEqual(hero['slides'][0]['title'], 'Royal Diwali Showcase')
        self.assertEqual(hero['slides'][0]['offer_highlight'], '40% Off')

    def test_admin_api_saves_variable_hero_slides_and_clamps_controls(self):
        self.client.force_login(self.superuser)
        payload = {
            'homepage_content': {
                'hero': {
                    'enabled': True,
                    'autoplay': False,
                    'autoplay_interval': 99,
                    'transition_style': 'slide',
                    'show_arrows': True,
                    'show_dots': False,
                    'pause_on_hover': False,
                    'slides': [
                        {'enabled': True, 'title': 'Slide One', 'offer_highlight': '15% Off', 'cta_text': 'Shop 1', 'cta_url': '/shop/'},
                        {'enabled': False, 'title': 'Hidden Slide Two', 'offer_highlight': '20% Off', 'cta_text': 'Shop 2', 'cta_url': '/shop/'},
                        {'enabled': True, 'title': 'Slide Three', 'offer_highlight': '30% Off', 'cta_text': 'Shop 3', 'cta_url': '/shop/'},
                        {'enabled': True, 'title': 'Slide Four', 'offer_highlight': '40% Off', 'cta_text': 'Shop 4', 'cta_url': '/shop/'},
                    ],
                }
            }
        }
        resp = self.client.post(
            reverse('admin_theme_customize'),
            data=json.dumps(payload),
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body['status'], 'ok')
        saved_hero = body['settings']['homepage_content']['hero']
        self.assertFalse(saved_hero['autoplay'])
        self.assertEqual(saved_hero['autoplay_interval'], 20)
        self.assertEqual(saved_hero['transition_style'], 'slide')
        self.assertFalse(saved_hero['show_dots'])
        self.assertEqual(len(saved_hero['slides']), 4)

        # Storefront renders only enabled slides (1, 3, 4) and slider controls
        home_resp = self.client.get(reverse('core:home'))
        self.assertEqual(home_resp.status_code, 200)
        self.assertContains(home_resp, 'id="hero-slider-root"')
        self.assertContains(home_resp, 'Slide One')
        self.assertContains(home_resp, 'Slide Three')
        self.assertContains(home_resp, 'Slide Four')
        self.assertNotContains(home_resp, 'Hidden Slide Two')

    def test_admin_dashboard_renders_hero_slider_controls(self):
        self.client.force_login(self.superuser)
        resp = self.client.get(reverse('admin:orders_order_changelist'))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'Hero Slider Controls & Playback')
        self.assertContains(resp, 'addHeroSlide()')
        self.assertContains(resp, 'previewHeroSlide(')
        self.assertContains(resp, 'hero.autoplay_interval')
        self.assertContains(resp, 'toggleHpVisualEditMode()')
        self.assertContains(resp, 'luckjary_preview_field_update')
        self.assertContains(resp, reverse('admin_homepage_editor'))

    def test_dedicated_homepage_editor_page_renders_fullscreen_studio(self):
        anon_resp = self.client.get(reverse('admin_homepage_editor'))
        self.assertEqual(anon_resp.status_code, 302)

        self.client.force_login(self.superuser)
        resp = self.client.get(reverse('admin_homepage_editor'))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'data-hp-studio-mode="dedicated"')
        self.assertContains(resp, 'id="homepagePreviewFrame"')
        self.assertContains(resp, 'toggleHpInspectorDrawer()')
        self.assertContains(resp, 'filterHpSections(')
        self.assertContains(resp, 'toggleHpVisualEditMode()')
        self.assertContains(resp, 'luckjary_preview_field_update')
        self.assertContains(resp, 'saveHomepageContent()')

    def test_builder_preview_renders_direct_inline_editor_and_raw_slide_indices(self):
        theme = StorefrontThemeSettings.get_solo()
        hc = theme.get_homepage_content()
        hc['hero']['slides'][1]['enabled'] = False
        theme.design_tokens_json = {'homepage_content': hc}
        theme.save()

        preview_resp = self.client.get(reverse('core:home') + '?builder_preview=1')
        self.assertEqual(preview_resp.status_code, 200)
        self.assertContains(preview_resp, 'initPreviewCanvasEditor')
        self.assertContains(preview_resp, 'data-hp-field="hero.slides.0.title"')
        self.assertContains(preview_resp, 'data-hp-field="hero.slides.2.title"')
        self.assertContains(preview_resp, 'data-hp-src="hero.slides.2.image_url"')
        self.assertContains(preview_resp, 'data-hp-href="hero.slides.2.cta_url"')
        self.assertContains(preview_resp, 'data-hp-icon="true"')
        self.assertContains(preview_resp, 'id="carousel-custom-cards"')

        live_resp = self.client.get(reverse('core:home'))
        self.assertEqual(live_resp.status_code, 200)
        self.assertNotContains(live_resp, 'initPreviewCanvasEditor')


class ClientInquiryAdminTests(TestCase):
    def setUp(self):
        self.superuser = CustomUser.objects.create_superuser(
            username='concierge_admin',
            email='concierge@luckjary.com',
            password='AdminPassword123!',
        )
        self.open_inq = ContactInquiry.objects.create(
            name='Aria Sterling',
            email='aria@example.com',
            subject='Bespoke Bridal Ring Consultation',
            message='Looking for a custom 925 silver & solitaire bridal band.',
            is_resolved=False,
        )
        self.resolved_inq = ContactInquiry.objects.create(
            name='Julian Mercer',
            email='julian@example.com',
            subject='Shipping Timeline',
            message='Confirming insured courier delivery window.',
            is_resolved=True,
        )

    def test_sidebar_links_to_client_inquiries_page(self):
        self.client.force_login(self.superuser)
        resp = self.client.get(reverse('admin:orders_order_changelist'))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, reverse('admin:core_contactinquiry_changelist'))

    def test_client_inquiries_changelist_and_filters_render(self):
        self.client.force_login(self.superuser)
        url = reverse('admin:core_contactinquiry_changelist')
        resp = self.client.get(url)
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'Client Inquiries')
        self.assertContains(resp, 'Aria Sterling')
        self.assertContains(resp, 'Julian Mercer')
        self.assertContains(resp, f'#INQ-{self.open_inq.pk:03d}')

        open_resp = self.client.get(url + '?is_resolved__exact=0')
        self.assertEqual(open_resp.status_code, 200)
        self.assertContains(open_resp, 'Aria Sterling')
        self.assertNotContains(open_resp, 'Julian Mercer')

    def test_client_inquiry_change_form_add_and_edit(self):
        self.client.force_login(self.superuser)
        add_resp = self.client.get(reverse('admin:core_contactinquiry_add'))
        self.assertEqual(add_resp.status_code, 200)
        self.assertContains(add_resp, 'Log Client Inquiry')

        edit_url = reverse('admin:core_contactinquiry_change', args=[self.open_inq.pk])
        edit_resp = self.client.get(edit_url)
        self.assertEqual(edit_resp.status_code, 200)
        self.assertContains(edit_resp, 'Patron &amp; Consultation Details')
        self.assertContains(edit_resp, 'Aria Sterling')

        post_resp = self.client.post(edit_url, {
            'name': 'Aria Sterling',
            'email': 'aria@example.com',
            'subject': 'Bespoke Bridal Ring Consultation',
            'message': 'Updated consultation notes.',
            'is_resolved': 'on',
        })
        self.assertEqual(post_resp.status_code, 302)
        self.open_inq.refresh_from_db()
        self.assertTrue(self.open_inq.is_resolved)

    def test_toggle_resolved_endpoint_updates_status(self):
        self.client.force_login(self.superuser)
        toggle_url = reverse('admin:core_contactinquiry_toggle_resolved', args=[self.open_inq.pk])
        resp = self.client.post(toggle_url)
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data['status'], 'ok')
        self.assertTrue(data['is_resolved'])
        self.assertEqual(data['open_count'], 0)
        self.assertEqual(data['resolved_count'], 2)

    def test_homepage_concierge_section_and_ajax_submission(self):
        home_resp = self.client.get(reverse('core:home'))
        self.assertEqual(home_resp.status_code, 200)
        self.assertContains(home_resp, 'id="concierge-inquiry"')
        self.assertContains(home_resp, 'id="homeConciergeForm"')
        self.assertContains(home_resp, '#concierge-inquiry')

        ajax_resp = self.client.post(
            reverse('core:contact'),
            data={
                'name': 'Clara Vance',
                'email': 'clara@example.com',
                'subject': 'LUCKJARY Vault Plan (9=10 Scheme)',
                'message': 'Interested in starting a 9=10 monthly vault plan.',
            },
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        self.assertEqual(ajax_resp.status_code, 200)
        self.assertEqual(ajax_resp.json()['status'], 'ok')
        self.assertTrue(ContactInquiry.objects.filter(email='clara@example.com').exists())

        redirect_resp = self.client.post(
            reverse('core:contact'),
            data={
                'name': 'Marcus Vale',
                'email': 'marcus@example.com',
                'subject': 'Fine Jewelry Inquiry',
                'message': 'Looking for custom 925 cuff sizing.',
                'next': '/#concierge-inquiry',
            },
        )
        self.assertRedirects(redirect_resp, '/#concierge-inquiry', fetch_redirect_response=False)
        self.assertTrue(ContactInquiry.objects.filter(email='marcus@example.com').exists())


class HomepageLayoutResizeTests(TestCase):
    def setUp(self):
        self.superuser = CustomUser.objects.create_superuser(
            username='layout_admin',
            email='layout@luckjary.com',
            password='AdminPassword123!',
        )

    def test_layout_order_dimensions_and_element_styles_persist_and_render(self):
        self.client.force_login(self.superuser)
        payload = {
            'homepage_content': {
                'layout': {
                    'section_order': ['concierge', 'hero', 'bento', 'concierge'],
                    'section_gap': 48,
                    'sections': {
                        'hero': {'width_mode': 'boxed', 'max_width': 1200, 'min_height': 540, 'pad_y': 20, 'radius': 16},
                        'carousel': {'columns': 4, 'flip_columns': True},
                        'concierge': {'split': '6-6', 'flip_columns': True},
                    },
                    'element_styles': {
                        'hero.slides.0.title': {'font_size': 64, 'text_align': 'center'},
                        'hero.slides.0.cta_text': {'pad_x': 32, 'pad_y': 14, 'radius': 24},
                    },
                }
            }
        }
        resp = self.client.post(
            reverse('admin_theme_customize'),
            data=json.dumps(payload),
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 200)
        layout = resp.json()['settings']['homepage_content']['layout']
        self.assertEqual(layout['section_order'][:3], ['concierge', 'hero', 'bento'])
        self.assertEqual(len(layout['section_order']), 8)
        self.assertEqual(layout['section_gap'], 48)
        self.assertEqual(layout['sections']['hero']['min_height'], 540)
        self.assertEqual(layout['sections']['hero']['width_mode'], 'boxed')
        self.assertEqual(layout['sections']['carousel']['columns'], 4)
        self.assertTrue(layout['sections']['carousel']['flip_columns'])
        self.assertEqual(layout['sections']['concierge']['split'], '6-6')
        self.assertEqual(layout['element_styles']['hero.slides.0.title']['font_size'], 64)

        home_resp = self.client.get(reverse('core:home'))
        self.assertEqual(home_resp.status_code, 200)
        self.assertContains(home_resp, 'id="homepageLayoutData"')
        self.assertContains(home_resp, 'applyHomepageLayout')
        self.assertContains(home_resp, 'data-hp-card="bento.left"')
        self.assertContains(home_resp, 'data-hp-split-grid="bento"')

        preview_resp = self.client.get(reverse('core:home') + '?builder_preview=1')
        self.assertEqual(preview_resp.status_code, 200)
        self.assertContains(preview_resp, 'hp-section-bar')
        self.assertContains(preview_resp, 'hp-resize-handle')
        self.assertContains(preview_resp, 'hp-card-bar')
        self.assertContains(preview_resp, 'hp-card-resize-w')
        self.assertContains(preview_resp, 'hp-card-resize-h')
        self.assertContains(preview_resp, 'luckjary_preview_undo')
        self.assertContains(preview_resp, 'luckjary_preview_redo')

    def test_card_styles_resize_persistence_and_clamping(self):
        self.client.force_login(self.superuser)
        payload = {
            'homepage_content': {
                'layout': {
                    'card_styles': {
                        'bento.left': {'split_pct': 88, 'height': 1200, 'pad': 90, 'radius': 80},
                        'bento.top_right': {'width_pct': 10, 'height': 260, 'pad': 16, 'radius': 8},
                        'price_and_personalised.personalised': {'col_span': 1, 'height': 320},
                        'bad key!': {'width_pct': 50},
                    }
                }
            }
        }
        resp = self.client.post(
            reverse('admin_theme_customize'),
            data=json.dumps(payload),
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 200)
        cs = resp.json()['settings']['homepage_content']['layout']['card_styles']
        self.assertNotIn('bad key!', cs)
        self.assertEqual(cs['bento.left']['split_pct'], 75)
        self.assertEqual(cs['bento.left']['height'], 900)
        self.assertEqual(cs['bento.left']['pad'], 64)
        self.assertEqual(cs['bento.left']['radius'], 48)
        self.assertEqual(cs['bento.top_right']['width_pct'], 25)
        self.assertEqual(cs['bento.top_right']['height'], 260)
        self.assertEqual(cs['price_and_personalised.personalised']['col_span'], 2)

        home_resp = self.client.get(reverse('core:home'))
        self.assertEqual(home_resp.status_code, 200)
        self.assertContains(home_resp, 'bento.top_right')

        editor_resp = self.client.get(reverse('admin_homepage_editor'))
        self.assertEqual(editor_resp.status_code, 200)
        self.assertContains(editor_resp, 'id="hpDrawerResizer"')
        self.assertContains(editor_resp, 'id="hpUndoBtn"')
        self.assertContains(editor_resp, 'id="hpRedoBtn"')
        self.assertContains(editor_resp, 'undoHomepageChange()')
        self.assertContains(editor_resp, 'redoHomepageChange()')
        self.assertContains(editor_resp, 'moveHpSectionOrder')
        self.assertContains(editor_resp, 'resetHomepageLayout')
        self.assertContains(editor_resp, 'pushHpDeviceToFrame')
        self.assertContains(editor_resp, 'resetHpResponsiveField')

    def test_responsive_per_device_layout_overrides_persist_and_render(self):
        self.client.force_login(self.superuser)
        payload = {
            'homepage_content': {
                'layout': {
                    'section_gap': 32,
                    'section_gap_tablet': 24,
                    'section_gap_mobile': 16,
                    'sections': {
                        'bento': {
                            'min_height': 480,
                            'height_unit': 'vh',
                            'min_height_vh': 52,
                            'pad_y': 0,
                            'responsive': {
                                'tablet': {'min_height': 360, 'pad_y': 12},
                                'mobile': {'min_height': 240, 'pad_y': 8, 'radius': 8},
                            },
                        },
                        'wrapped': {
                            'columns': 6,
                            'responsive': {
                                'tablet': {'columns': 3},
                                'mobile': {'columns': 2},
                            },
                        },
                    },
                    'card_styles': {
                        'bento.left': {
                            'height': 480,
                            'height_unit': 'vh',
                            'height_vh': 50,
                            'responsive': {
                                'tablet': {'height': 340},
                                'mobile': {'height': 220, 'pad': 12},
                            },
                        }
                    },
                    'element_styles': {
                        'hero.slides.0.title': {
                            'font_size': 48,
                            'responsive': {
                                'tablet': {'font_size': 36},
                                'mobile': {'font_size': 26, 'text_align': 'center'},
                            },
                        }
                    },
                }
            }
        }
        resp = self.client.post(
            reverse('admin_theme_customize'),
            data=json.dumps(payload),
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 200)
        layout = resp.json()['settings']['homepage_content']['layout']
        self.assertEqual(layout['section_gap_tablet'], 24)
        self.assertEqual(layout['section_gap_mobile'], 16)
        self.assertEqual(layout['sections']['bento']['min_height'], 480)
        self.assertEqual(layout['sections']['bento']['height_unit'], 'vh')
        self.assertEqual(layout['sections']['bento']['min_height_vh'], 52)
        self.assertEqual(layout['sections']['bento']['responsive']['tablet']['min_height'], 360)
        self.assertEqual(layout['sections']['bento']['responsive']['mobile']['min_height'], 240)
        self.assertEqual(layout['sections']['wrapped']['responsive']['mobile']['columns'], 2)
        self.assertEqual(layout['card_styles']['bento.left']['height_unit'], 'vh')
        self.assertEqual(layout['card_styles']['bento.left']['height_vh'], 50)
        self.assertEqual(layout['card_styles']['bento.left']['responsive']['mobile']['height'], 220)
        self.assertEqual(layout['element_styles']['hero.slides.0.title']['responsive']['mobile']['font_size'], 26)

        home_resp = self.client.get(reverse('core:home'))
        self.assertEqual(home_resp.status_code, 200)
        self.assertContains(home_resp, '@media (min-width: 640px) and (max-width: 1023.98px)')
        self.assertContains(home_resp, '@media (max-width: 639.98px)')
        self.assertContains(home_resp, 'buildSectionCssRules')
        self.assertContains(home_resp, 'buildCardCssRules')
        self.assertContains(home_resp, 'buildElementCssRules')


class DashboardSiteSettingsTests(TestCase):
    def setUp(self):
        self.superuser = CustomUser.objects.create_superuser(
            username='settings_admin',
            email='settings_admin@luckjary.com',
            password='AdminPassword123!',
        )

    def test_site_settings_defaults_and_sanitization(self):
        theme = StorefrontThemeSettings.get_solo()
        ss = theme.get_site_settings()
        self.assertEqual(ss['general']['site_title'], 'Luckjary')
        self.assertTrue(ss['general']['anyone_can_register'])
        self.assertEqual(ss['writing']['default_post_format'], 'standard')
        self.assertEqual(ss['reading']['posts_per_page'], 10)
        self.assertFalse(ss['reading']['discourage_search_engines'])
        self.assertEqual(ss['discussion']['moderation_max_links'], 2)
        self.assertEqual(ss['media']['thumbnail_width'], 150)
        self.assertEqual(ss['media']['large_max_width'], 1024)
        self.assertEqual(ss['permalinks']['permalink_structure'], 'post_name')

        merged = StorefrontThemeSettings.merge_site_settings({
            'general': {'new_user_default_role': 'invalid_role', 'week_starts_on': 'Funday'},
            'writing': {'default_post_format': 'hologram', 'mail_port': 99999},
            'reading': {'posts_per_page': 500, 'feed_include': 'invalid'},
            'discussion': {'threaded_depth': 99, 'avatar_max_rating': 'ZZ', 'default_avatar': 'alien'},
            'media': {'thumbnail_width': -10, 'large_max_height': 99999},
            'permalinks': {'permalink_structure': 'unknown'},
        })
        self.assertEqual(merged['general']['new_user_default_role'], 'subscriber')
        self.assertEqual(merged['general']['week_starts_on'], 'Monday')
        self.assertEqual(merged['writing']['default_post_format'], 'standard')
        self.assertEqual(merged['writing']['mail_port'], 65535)
        self.assertEqual(merged['reading']['posts_per_page'], 100)
        self.assertEqual(merged['reading']['feed_include'], 'full_text')
        self.assertEqual(merged['discussion']['threaded_depth'], 10)
        self.assertEqual(merged['discussion']['avatar_max_rating'], 'G')
        self.assertEqual(merged['discussion']['default_avatar'], 'mystery')
        self.assertEqual(merged['media']['thumbnail_width'], 0)
        self.assertEqual(merged['media']['large_max_height'], 8000)
        self.assertEqual(merged['permalinks']['permalink_structure'], 'post_name')

    def test_site_settings_api_requires_admin_and_persists_all_sections(self):
        anon_resp = self.client.get(reverse('admin_site_settings'))
        self.assertEqual(anon_resp.status_code, 302)

        self.client.force_login(self.superuser)

        # Save General section
        resp_g = self.client.post(
            reverse('admin_site_settings'),
            data=json.dumps({
                'section': 'general',
                'data': {
                    'site_title': 'Luckjary Atelier',
                    'site_tagline': 'Bespoke Fine Silver',
                    'anyone_can_register': False,
                    'new_user_default_role': 'editor',
                    'site_language': 'en-IN',
                    'timezone': 'Asia/Kolkata',
                },
            }),
            content_type='application/json',
        )
        self.assertEqual(resp_g.status_code, 200)
        self.assertEqual(resp_g.json()['site_settings']['general']['site_title'], 'Luckjary Atelier')
        self.assertFalse(resp_g.json()['site_settings']['general']['anyone_can_register'])

        # Save Reading, Media, Permalinks together
        resp_multi = self.client.post(
            reverse('admin_site_settings'),
            data=json.dumps({
                'site_settings': {
                    'reading': {'discourage_search_engines': True, 'posts_per_page': 12},
                    'media': {'thumbnail_width': 180, 'thumbnail_height': 180, 'organize_uploads_by_month_year': False},
                    'permalinks': {'permalink_structure': 'custom', 'custom_structure': '/%category%/%postname%/'},
                }
            }),
            content_type='application/json',
        )
        self.assertEqual(resp_multi.status_code, 200)
        saved = resp_multi.json()['site_settings']
        self.assertTrue(saved['reading']['discourage_search_engines'])
        self.assertEqual(saved['media']['thumbnail_width'], 180)
        self.assertFalse(saved['media']['organize_uploads_by_month_year'])
        self.assertEqual(saved['permalinks']['custom_structure'], '/%category%/%postname%/')

        # Ensure saving design_tokens via theme_customize preserves site_settings
        theme_resp = self.client.post(
            reverse('admin_theme_customize'),
            data=json.dumps({'design_tokens': {'accent': '#cca55a'}}),
            content_type='application/json',
        )
        self.assertEqual(theme_resp.status_code, 200)
        self.assertEqual(theme_resp.json()['settings']['site_settings']['general']['site_title'], 'Luckjary Atelier')

        # Reset single section
        reset_resp = self.client.post(
            reverse('admin_site_settings'),
            data=json.dumps({'action': 'reset', 'section': 'media'}),
            content_type='application/json',
        )
        self.assertEqual(reset_resp.status_code, 200)
        self.assertEqual(reset_resp.json()['site_settings']['media']['thumbnail_width'], 150)
        self.assertEqual(reset_resp.json()['site_settings']['general']['site_title'], 'Luckjary Atelier')

    def test_site_settings_live_effects_and_dashboard_render(self):
        self.client.force_login(self.superuser)

        # Dashboard renders all 6 tabs and controls
        dash_resp = self.client.get(reverse('admin:orders_order_changelist'))
        self.assertEqual(dash_resp.status_code, 200)
        for tab_id in ('tab-btn-general', 'tab-btn-writing', 'tab-btn-reading', 'tab-btn-discussion', 'tab-btn-media', 'tab-btn-permalinks'):
            self.assertContains(dash_resp, tab_id)
        self.assertContains(dash_resp, 'ss-general-site_title')
        self.assertContains(dash_resp, 'ss-writing-update_services')
        self.assertContains(dash_resp, 'ss-reading-discourage_search_engines')
        self.assertContains(dash_resp, 'ss-discussion-disallowed_keys')
        self.assertContains(dash_resp, 'ss-media-organize_uploads_by_month_year')
        self.assertContains(dash_resp, 'ss-permalinks-custom_structure')

        # Enable noindex & disable registration
        self.client.post(
            reverse('admin_site_settings'),
            data=json.dumps({
                'site_settings': {
                    'general': {'site_language': 'en-IN', 'anyone_can_register': False},
                    'reading': {'discourage_search_engines': True},
                }
            }),
            content_type='application/json',
        )

        home_resp = self.client.get(reverse('core:home'))
        self.assertEqual(home_resp.status_code, 200)
        self.assertContains(home_resp, '<html lang="en-IN"')
        self.assertContains(home_resp, '<meta name="robots" content="noindex, nofollow">')

        robots_resp = self.client.get(reverse('core:robots_txt'))
        self.assertEqual(robots_resp.status_code, 200)
        self.assertContains(robots_resp, 'Disallow: /')

        self.client.logout()
        reg_resp = self.client.get(reverse('accounts:register'))
        self.assertEqual(reg_resp.status_code, 200)
        self.assertContains(reg_resp, 'Open Registration Disabled')
        post_reg = self.client.post(reverse('accounts:register'), {
            'first_name': 'Test',
            'last_name': 'User',
            'email': 'blocked@example.com',
            'password': 'password123',
            'password_confirm': 'password123',
        })
        self.assertEqual(post_reg.status_code, 200)
        self.assertFalse(CustomUser.objects.filter(email='blocked@example.com').exists())


class WarehouseManagementTests(TestCase):
    def setUp(self):
        self.superuser = CustomUser.objects.create_superuser(
            username='wh_admin',
            email='wh_admin@fixpare.com',
            password='AdminPassword123!',
        )

    def test_admin_can_create_unlimited_warehouses_and_auto_generate_codes(self):
        from core.models import Warehouse

        self.client.force_login(self.superuser)
        initial_count = Warehouse.objects.count()

        cities = [
            ('Hyderabad Hub', 'Hyderabad', 'Telangana', '500016'),
            ('Pune Deccan Hub', 'Pune', 'Maharashtra', '411004'),
            ('Chennai Ritchie Hub', 'Chennai', 'Tamil Nadu', '600002'),
            ('Kolkata Chandni Hub', 'Kolkata', 'West Bengal', '700072'),
            ('Ahmedabad Satellite Hub', 'Ahmedabad', 'Gujarat', '380015'),
        ]
        for name, city, state, pin in cities:
            resp = self.client.post(
                reverse('admin:core_warehouse_quick_create'),
                data=json.dumps({
                    'name': name,
                    'city': city,
                    'state': state,
                    'pincode': pin,
                    'supports_60_min_dispatch': True,
                }),
                content_type='application/json',
            )
            self.assertEqual(resp.status_code, 200)
            body = resp.json()
            self.assertEqual(body['status'], 'ok')
            self.assertTrue(body['warehouse']['code'].startswith('WH-'))

        self.assertEqual(Warehouse.objects.count(), initial_count + len(cities))

        # Admin changelist and add form render cleanly and storefront lists new hubs
        cl_resp = self.client.get(reverse('admin:core_warehouse_changelist'))
        self.assertEqual(cl_resp.status_code, 200)
        self.assertContains(cl_resp, 'Hyderabad Hub')
        self.assertContains(cl_resp, 'Ahmedabad Satellite Hub')

        add_resp = self.client.get(reverse('admin:core_warehouse_add'))
        self.assertEqual(add_resp.status_code, 200)

        home_resp = self.client.get(reverse('core:home'))
        self.assertEqual(home_resp.status_code, 200)
        self.assertContains(home_resp, 'Hyderabad (500016)')
        self.assertContains(home_resp, 'fixpare-warehouses-json')

    def test_warehouse_pincode_matching_and_toggle_primary(self):
        from core.models import Warehouse

        self.client.force_login(self.superuser)
        wh = Warehouse.objects.create(
            name='Surat Ring Road Hub',
            city='Surat',
            state='Gujarat',
            pincode='395002',
            serviceable_pincodes='395002, 395003, 395',
            supports_60_min_dispatch=True,
            is_active=True,
        )
        matched = Warehouse.match_for_pincode('395007')
        self.assertIsNotNone(matched)
        self.assertEqual(matched.pk, wh.pk)

        toggle_resp = self.client.post(reverse('admin:core_warehouse_toggle_active', args=[wh.pk]))
        self.assertEqual(toggle_resp.status_code, 200)
        wh.refresh_from_db()
        self.assertFalse(wh.is_active)
        self.assertIsNone(Warehouse.match_for_pincode('395007'))

        primary_resp = self.client.post(reverse('admin:core_warehouse_set_primary', args=[wh.pk]))
        self.assertEqual(primary_resp.status_code, 200)
        wh.refresh_from_db()
        self.assertTrue(wh.is_primary)
        self.assertTrue(wh.is_active)
        self.assertEqual(Warehouse.objects.filter(is_primary=True).count(), 1)

    def test_specificity_ranked_routing_and_checkout_resolve_endpoint(self):
        from core.models import Warehouse

        mumbai = Warehouse.objects.filter(pincode='400001').first()
        self.assertIsNotNone(mumbai)

        thane = Warehouse.objects.create(
            name='Thane Ghodbunder Hub',
            city='Thane',
            state='Maharashtra',
            pincode='400601',
            serviceable_pincodes='400601, 4006',
            supports_60_min_dispatch=True,
            is_active=True,
            is_primary=False,
        )
        pune = Warehouse.objects.create(
            name='Pune Pimpri Hub',
            city='Pune',
            state='Maharashtra',
            pincode='411018',
            serviceable_pincodes='411018',
            supports_60_min_dispatch=True,
            is_active=True,
            is_primary=False,
        )

        # Exact pincode 400601 and 4-digit prefix 4006 must beat Mumbai's 3-digit prefix 400
        wh_exact, reason_exact, rapid_exact = Warehouse.resolve_for_order('400601', city='Thane', state='Maharashtra')
        self.assertEqual(wh_exact.pk, thane.pk)
        self.assertEqual(reason_exact, 'pincode')
        self.assertTrue(rapid_exact)

        wh_prefix4, reason_p4, rapid_p4 = Warehouse.resolve_for_order('400607', city='Thane', state='Maharashtra')
        self.assertEqual(wh_prefix4.pk, thane.pk)
        self.assertEqual(reason_p4, 'pincode')
        self.assertTrue(rapid_p4)

        # City fallback matches Pune even if pincode isn't listed
        wh_city, reason_city, rapid_city = Warehouse.resolve_for_order('411001', city='Pune', state='Maharashtra')
        self.assertEqual(wh_city.pk, pune.pk)
        self.assertEqual(reason_city, 'city')
        self.assertTrue(rapid_city)

        # State fallback matches Maharashtra before non-Maharashtra, and is not 60-min rapid
        wh_state, reason_state, rapid_state = Warehouse.resolve_for_order('431001', city='Aurangabad', state='Maharashtra')
        self.assertEqual(wh_state.state, 'Maharashtra')
        self.assertEqual(reason_state, 'state')
        self.assertFalse(rapid_state)

        # Checkout JSON endpoint returns matched hub & rapid flag
        resp = self.client.get(reverse('orders:resolve_checkout_warehouse'), {
            'pincode': '400601',
            'city': 'Thane',
            'state': 'Maharashtra',
        })
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data['status'], 'ok')
        self.assertTrue(data['is_rapid_60_min'])
        self.assertEqual(data['warehouse']['id'], thane.pk)

    def test_dashboard_sales_series_daily_weekly_monthly(self):
        self.client.force_login(self.superuser)
        Order.objects.create(
            order_number='FXP-GRAPH-1',
            email='buyer@shop.in',
            full_name='Buyer One',
            shipping_street='1 Market',
            shipping_city='Mumbai',
            shipping_state='Maharashtra',
            shipping_zip='400001',
            status='DELIVERED',
            payment_status='PAID',
            subtotal=100.00,
            total_amount=100.00,
        )
        # Cancelled order must not be counted in sales_series
        Order.objects.create(
            order_number='FXP-GRAPH-2',
            email='buyer@shop.in',
            full_name='Buyer Two',
            shipping_street='2 Market',
            shipping_city='Mumbai',
            shipping_state='Maharashtra',
            shipping_zip='400001',
            status='CANCELLED',
            payment_status='PAID',
            subtotal=500.00,
            total_amount=500.00,
        )

        telemetry = get_atelier_live_telemetry(summary_only=False)
        ss = telemetry['sales_series']
        self.assertEqual(len(ss['daily']['points']), 14)
        self.assertEqual(len(ss['weekly']['points']), 12)
        self.assertEqual(len(ss['monthly']['points']), 12)
        self.assertEqual(ss['daily']['total_orders'], 1)
        self.assertEqual(ss['weekly']['total_orders'], 1)
        self.assertEqual(ss['monthly']['total_orders'], 1)
        self.assertEqual(ss['daily']['total_inr_num'], 8315)

        dash_resp = self.client.get(reverse('admin:index'))
        self.assertEqual(dash_resp.status_code, 200)
        self.assertContains(dash_resp, 'Sales Analytics')
        self.assertContains(dash_resp, 'dash-sales-series-json')
        self.assertContains(dash_resp, 'salesGraphSvg')

        api_resp = self.client.get(reverse('admin_live_telemetry'))
        self.assertEqual(api_resp.status_code, 200)
        api_data = api_resp.json()
        self.assertEqual(api_data['sales_series']['daily']['total_orders'], 1)

    def test_dashboard_warehouse_earnings_and_performance(self):
        from core.models import Warehouse

        self.client.force_login(self.superuser)
        mumbai = Warehouse.objects.filter(pincode='400001').first()
        delhi = Warehouse.objects.filter(pincode='110005').first()

        Order.objects.create(
            order_number='FXP-WH-1',
            email='a@shop.in',
            full_name='Shop A',
            shipping_street='1 St',
            shipping_city='Mumbai',
            shipping_state='Maharashtra',
            shipping_zip='400001',
            warehouse=mumbai,
            status='DELIVERED',
            payment_status='PAID',
            subtotal=300.00,
            total_amount=300.00,
        )
        Order.objects.create(
            order_number='FXP-WH-2',
            email='b@shop.in',
            full_name='Shop B',
            shipping_street='2 St',
            shipping_city='New Delhi',
            shipping_state='Delhi',
            shipping_zip='110005',
            warehouse=delhi,
            status='PENDING',
            payment_status='PAID',
            subtotal=100.00,
            total_amount=100.00,
        )

        telemetry = get_atelier_live_telemetry(summary_only=False)
        wp = telemetry['warehouse_performance']
        by_id = {row['id']: row for row in wp['warehouses']}
        self.assertEqual(by_id[mumbai.pk]['orders_count'], 1)
        self.assertEqual(by_id[mumbai.pk]['fulfillment_rate'], 100)
        self.assertEqual(by_id[mumbai.pk]['share_pct'], 75)
        self.assertEqual(by_id[delhi.pk]['orders_count'], 1)
        self.assertEqual(by_id[delhi.pk]['fulfillment_rate'], 0)
        self.assertEqual(by_id[delhi.pk]['share_pct'], 25)

        dash_resp = self.client.get(reverse('admin:index'))
        self.assertEqual(dash_resp.status_code, 200)
        self.assertContains(dash_resp, 'Warehouse Earnings &amp; Performance')
        self.assertContains(dash_resp, 'Mumbai Central Hub')
        self.assertContains(dash_resp, '75% share')

        api_resp = self.client.get(reverse('admin_live_telemetry'))
        self.assertEqual(api_resp.status_code, 200)
        self.assertIn('warehouse_performance', api_resp.json())

    def test_warehouse_stock_allocation_and_changelist_telemetry(self):
        from core.models import Warehouse
        from catalog.models import Category, Product, WarehouseStock

        self.client.force_login(self.superuser)
        cat = Category.objects.create(name='Test Screens', slug='test-screens')
        prod = Product.objects.create(
            title='iPhone 15 OLED',
            sku='FXP-TEST-OLED',
            category=cat,
            price=100.00,
            inventory=20,
            description='Test OLED assembly',
        )

        mumbai = Warehouse.objects.filter(pincode='400001').first()
        delhi = Warehouse.objects.filter(pincode='110005').first()

        # Mumbai has 0 stock (low-stock alert), Delhi has 12 stock
        WarehouseStock.objects.create(
            warehouse=mumbai,
            product=prod,
            quantity=0,
            low_stock_threshold=5,
            bin_location='RACK-M1-02',
        )
        WarehouseStock.objects.create(
            warehouse=delhi,
            product=prod,
            quantity=12,
            low_stock_threshold=5,
            bin_location='RACK-D2-08',
        )

        # Even for Mumbai pincode, stock-aware routing picks Delhi since Mumbai has 0 pcs of this tracked SKU
        chosen, _, _ = Warehouse.resolve_for_order(
            '400001',
            city='Mumbai',
            state='Maharashtra',
            required_items=[(prod.pk, 2)],
        )
        self.assertEqual(chosen.pk, delhi.pk)

        cl_resp = self.client.get(reverse('admin:core_warehouse_changelist'))
        self.assertEqual(cl_resp.status_code, 200)
        self.assertContains(cl_resp, 'Pending Dispatch Queue')
        self.assertContains(cl_resp, 'Low Stock Alerts')
        self.assertContains(cl_resp, '1 low stock')
        self.assertContains(cl_resp, 'SR Ready')

        edit_resp = self.client.get(reverse('admin:core_warehouse_change', args=[mumbai.pk]))
        self.assertEqual(edit_resp.status_code, 200)
        self.assertContains(edit_resp, 'Warehouse Stock &amp; Bin Allocation')
        self.assertContains(edit_resp, 'RACK-M1-02')


class StorefrontPerformanceAndCachingTests(TestCase):
    def setUp(self):
        from django.core.cache import cache
        from catalog.models import Category, Collection, Material, Product, ProductImage

        cache.clear()
        self.category = Category.objects.create(
            name='OLED Displays',
            slug='oled-displays',
            is_featured=True,
        )
        self.collection = Collection.objects.create(name='Apple iPhone', slug='apple-iphone', is_active=True)
        self.material = Material.objects.create(name='Soft OLED', slug='soft-oled')
        for idx in range(12):
            prod = Product.objects.create(
                title=f'iPhone {idx + 10} OLED Display',
                slug=f'iphone-{idx + 10}-oled-display',
                sku=f'FXP-TEST-{idx:03d}',
                category=self.category,
                collection=self.collection,
                price=80 + idx,
                inventory=25,
                is_available=True,
                is_featured=True,
                description='Bench-tested OLED assembly.',
            )
            prod.materials.add(self.material)
            ProductImage.objects.create(
                product=prod,
                image_url=f'https://cdn.shopify.com/s/files/1/0001/part_{idx}.png?v=1234',
                is_primary=True,
            )
            ProductImage.objects.create(
                product=prod,
                image_url=f'https://cdn.shopify.com/s/files/1/0001/part_{idx}_alt.png?v=1234',
                is_primary=False,
            )

    def test_home_and_shop_avoid_n_plus_one_queries(self):
        from django.core.cache import cache
        from core.models import StorefrontThemeSettings

        StorefrontThemeSettings.get_solo()
        cache.clear()
        # Cold cache: home should issue bounded queries regardless of 8 product cards
        with self.assertNumQueries(6):
            resp = self.client.get(reverse('core:home'))
        self.assertEqual(resp.status_code, 200)

        # Warm cache: home should execute 0 DB queries
        with self.assertNumQueries(0):
            warm_resp = self.client.get(reverse('core:home'))
        self.assertEqual(warm_resp.status_code, 200)

        # Shop catalog with 12 products: 4 queries on first load (materials, COUNT, products+joins, prefetched images)
        with self.assertNumQueries(4):
            shop_resp = self.client.get(reverse('catalog:product_list'))
        self.assertEqual(shop_resp.status_code, 200)
        self.assertContains(shop_resp, 'width=600')

        # Subsequent /shop/ load with warm facet cache executes only 3 queries
        with self.assertNumQueries(3):
            warm_shop_resp = self.client.get(reverse('catalog:product_list'))
        self.assertEqual(warm_shop_resp.status_code, 200)

    def test_edge_cache_headers_for_anonymous_vs_authenticated_requests(self):
        anon_resp = self.client.get(reverse('core:home'))
        self.assertEqual(anon_resp.status_code, 200)
        self.assertIn('s-maxage=60', anon_resp.get('Cache-Control', ''))
        self.assertNotIn('Cookie', anon_resp.get('Vary', ''))
        self.assertNotIn('csrftoken', anon_resp.cookies)
        self.assertContains(anon_resp, 'name="fxp-edge-cached"')
        self.assertContains(anon_resp, 'Material+Symbols+Outlined:opsz,wght,FILL,GRAD@24,400,0,0&display=swap')

        user = CustomUser.objects.create_user(
            username='shop_buyer',
            email='buyer@fixpare.com',
            password='BuyerPassword123!',
            shop_name='Apex Mobile Fix',
        )
        self.client.force_login(user)
        auth_resp = self.client.get(reverse('core:home'))
        self.assertEqual(auth_resp.status_code, 200)
        self.assertEqual(auth_resp.get('Cache-Control'), 'private, no-store')
        self.assertEqual(auth_resp.cookies.get('fxp_session_ui').value, '1')
        self.assertNotContains(auth_resp, 'name="fxp-edge-cached"')

        state_resp = self.client.get(reverse('core:session_state_api'))
        self.assertEqual(state_resp.status_code, 200)
        self.assertIn('no-store', state_resp.get('Cache-Control', ''))
        payload = json.loads(state_resp.content.decode('utf-8'))
        self.assertTrue(payload['authenticated'])
        self.assertEqual(payload['shop_name'], 'Apex Mobile Fix')
        self.assertTrue(payload['csrf_token'])

    def test_shopify_image_resize_and_cache_invalidation(self):
        from catalog.models import Product

        prod = Product.objects.prefetch_related('images').first()
        self.assertEqual(prod.primary_image, 'https://cdn.shopify.com/s/files/1/0001/part_11.png?v=1234')
        self.assertEqual(prod.card_primary_image, 'https://cdn.shopify.com/s/files/1/0001/part_11.png?v=1234&width=600')

        # Warm cache, then mutate product and confirm signal invalidation refreshes homepage
        self.client.get(reverse('core:home'))
        prod.title = 'Updated Flagship OLED Assembly'
        prod.save()
        refreshed = self.client.get(reverse('core:home'))
        self.assertContains(refreshed, 'Updated Flagship OLED Assembly')

    def test_sitemap_and_robots_edge_cache_headers(self):
        robots_resp = self.client.get(reverse('core:robots_txt'))
        self.assertEqual(robots_resp.status_code, 200)
        self.assertIn('s-maxage=3600', robots_resp.get('Cache-Control', ''))

        sitemap_resp = self.client.get(reverse('core:sitemap_xml'))
        self.assertEqual(sitemap_resp.status_code, 200)
        self.assertIn('s-maxage=3600', sitemap_resp.get('Cache-Control', ''))
        self.assertNotIn('Cookie', sitemap_resp.get('Vary', ''))


class BrandLogoFaviconSettingsTests(TestCase):
    def setUp(self):
        from django.contrib.auth import get_user_model
        from django.core.cache import cache

        cache.clear()
        User = get_user_model()
        self.admin_user = User.objects.create_superuser(
            username='brand_admin',
            email='brand_admin@fixpare.com',
            password='brand-test-password',
        )
        self.client.force_login(self.admin_user)

    def _make_png_bytes(self, size=(64, 64), color=(0, 55, 176, 255)):
        import io
        from PIL import Image

        buf = io.BytesIO()
        img = Image.new('RGBA', size, color)
        img.save(buf, format='PNG')
        return buf.getvalue()

    def test_brand_defaults_and_sanitization(self):
        from core.models import StorefrontThemeSettings

        defaults = StorefrontThemeSettings.merge_site_settings({})['general']
        self.assertEqual(defaults['site_logo_url'], '')
        self.assertEqual(defaults['site_logo_dark_url'], '')
        self.assertEqual(defaults['site_favicon_url'], '')
        self.assertEqual(defaults['site_logo_height_px'], 36)

        sanitized = StorefrontThemeSettings.merge_site_settings({
            'general': {
                'site_logo_url': 'javascript:alert(1)',
                'site_logo_dark_url': '//evil.example/logo.png',
                'site_favicon_url': 'https://cdn.fixpare.com/favicon.png',
                'site_logo_height_px': 500,
            }
        })['general']
        self.assertEqual(sanitized['site_logo_url'], '')
        self.assertEqual(sanitized['site_logo_dark_url'], '')
        self.assertEqual(sanitized['site_favicon_url'], 'https://cdn.fixpare.com/favicon.png')
        self.assertEqual(sanitized['site_logo_height_px'], 96)

        clamped_low = StorefrontThemeSettings.merge_site_settings({
            'general': {'site_logo_height_px': 4}
        })['general']
        self.assertEqual(clamped_low['site_logo_height_px'], 16)

    def test_upload_logo_dark_logo_favicon_and_reject_unsafe_svg(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        # Upload primary PNG logo
        png_file = SimpleUploadedFile('logo.png', self._make_png_bytes((240, 80)), content_type='image/png')
        resp_logo = self.client.post(
            reverse('admin_upload_site_image'),
            {'image_key': 'site-logo', 'image': png_file},
        )
        self.assertEqual(resp_logo.status_code, 200)
        logo_url = resp_logo.json()['image_url']
        self.assertTrue(logo_url.startswith('/site-image/site-logo/'))
        self.assertEqual(resp_logo.json()['content_type'], 'image/png')

        # Upload safe SVG dark logo and confirm CSP header on serve
        safe_svg = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 120 32"><rect width="120" height="32" fill="#10b981"/></svg>'
        svg_file = SimpleUploadedFile('logo-dark.svg', safe_svg, content_type='image/svg+xml')
        resp_dark = self.client.post(
            reverse('admin_upload_site_image'),
            {'image_key': 'site-logo-dark', 'image': svg_file},
        )
        self.assertEqual(resp_dark.status_code, 200)
        dark_url = resp_dark.json()['image_url']
        self.assertEqual(resp_dark.json()['content_type'], 'image/svg+xml')

        served_svg = self.client.get(dark_url)
        self.assertEqual(served_svg.status_code, 200)
        self.assertEqual(served_svg['Content-Type'], 'image/svg+xml')
        self.assertIn("default-src 'none'", served_svg.get('Content-Security-Policy', ''))
        self.assertEqual(served_svg.get('X-Content-Type-Options'), 'nosniff')

        # Reject SVG with script payload
        bad_svg = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'
        bad_file = SimpleUploadedFile('evil.svg', bad_svg, content_type='image/svg+xml')
        resp_bad = self.client.post(
            reverse('admin_upload_site_image'),
            {'image_key': 'site-logo', 'image': bad_file},
        )
        self.assertEqual(resp_bad.status_code, 400)

        # Upload PNG favicon
        fav_file = SimpleUploadedFile('favicon.png', self._make_png_bytes((64, 64)), content_type='image/png')
        resp_fav = self.client.post(
            reverse('admin_upload_site_image'),
            {'image_key': 'site-favicon', 'image': fav_file},
        )
        self.assertEqual(resp_fav.status_code, 200)
        fav_url = resp_fav.json()['image_url']

        # Persist in site_settings via API
        save_resp = self.client.post(
            reverse('admin_site_settings'),
            data=json.dumps({
                'section': 'general',
                'data': {
                    'site_logo_url': logo_url,
                    'site_logo_dark_url': dark_url,
                    'site_favicon_url': fav_url,
                    'site_logo_height_px': 44,
                },
            }),
            content_type='application/json',
        )
        self.assertEqual(save_resp.status_code, 200)

        # /favicon.ico serves the uploaded DB favicon
        ico_resp = self.client.get(reverse('core:favicon_ico'))
        self.assertEqual(ico_resp.status_code, 200)
        self.assertEqual(ico_resp['Content-Type'], 'image/png')

        # Storefront renders dynamic logo + favicon tags
        home_resp = self.client.get(reverse('core:home'))
        self.assertEqual(home_resp.status_code, 200)
        self.assertContains(home_resp, logo_url)
        self.assertContains(home_resp, fav_url)
        self.assertContains(home_resp, 'rel="icon"')
        self.assertContains(home_resp, 'height: 44px;')

        # Admin sidebar renders dark logo + favicon + settings UI controls
        admin_resp = self.client.get('/admin/orders/order/')
        self.assertEqual(admin_resp.status_code, 200)
        self.assertContains(admin_resp, dark_url)
        self.assertContains(admin_resp, fav_url)
        self.assertContains(admin_resp, 'Site Logo &amp; Favicon')
        self.assertContains(admin_resp, 'ss-general-site_logo_url')
        self.assertContains(admin_resp, 'ss-general-site_favicon_url')

    def test_favicon_ico_empty_and_external_redirect(self):
        # Empty favicon returns 204
        empty_resp = self.client.get(reverse('core:favicon_ico'))
        self.assertEqual(empty_resp.status_code, 204)

        # External favicon URL redirects cleanly
        self.client.post(
            reverse('admin_site_settings'),
            data=json.dumps({
                'section': 'general',
                'data': {'site_favicon_url': 'https://cdn.fixpare.com/brand-icon.png'},
            }),
            content_type='application/json',
        )
        ext_resp = self.client.get(reverse('core:favicon_ico'))
        self.assertEqual(ext_resp.status_code, 302)
        self.assertEqual(ext_resp['Location'], 'https://cdn.fixpare.com/brand-icon.png')


