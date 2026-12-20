import json
from unittest.mock import patch
from django.test import TestCase, SimpleTestCase, Client, RequestFactory
from django.urls import reverse
from .models import Category, Material, Collection, Product, ProductImage

class CatalogAndSEOTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.category = Category.objects.create(name='Rings', slug='rings')
        self.material = Material.objects.create(name='18K Solid Yellow Gold', slug='18k-solid-yellow-gold')
        self.product = Product.objects.create(
            title='The Celestia Solitaire Diamond Ring',
            slug='the-celestia-solitaire-diamond-ring',
            sku='LCK-RNG-001',
            category=self.category,
            price=2450.00,
            compare_at_price=2850.00,
            inventory=15,
            karat_metal='18K Solid Yellow Gold',
            gemstone='1.80 ctw Oval Cut Lab Diamond',
            description='Handcrafted in New York.'
        )
        self.product.materials.add(self.material)
        ProductImage.objects.create(
            product=self.product,
            image_url='https://images.unsplash.com/photo-1605100804763-247f67b3557e',
            is_primary=True
        )

    def test_catalog_filtering_by_category_and_material(self):
        resp = self.client.get(reverse('catalog:product_list') + '?category=rings')
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'The Celestia Solitaire Diamond Ring')

        resp_mat = self.client.get(reverse('catalog:product_list') + '?material=18k-solid-yellow-gold')
        self.assertEqual(resp_mat.status_code, 200)
        self.assertContains(resp_mat, 'The Celestia Solitaire Diamond Ring')

    def test_product_detail_page_and_json_ld_schema(self):
        url = reverse('catalog:product_detail', kwargs={'slug': self.product.slug})
        resp = self.client.get(url)
        self.assertEqual(resp.status_code, 200)
        
        # Test SEO semantic elements
        self.assertContains(resp, '<meta property="og:title"')
        self.assertContains(resp, 'application/ld+json')
        self.assertContains(resp, '"@type": "Product"')
        self.assertContains(resp, '"name": "The Celestia Solitaire Diamond Ring"')
        self.assertContains(resp, '"price": "2450.00"')

    def test_sitemap_and_robots_txt(self):
        sitemap_resp = self.client.get(reverse('core:sitemap_xml'))
        self.assertEqual(sitemap_resp.status_code, 200)
        self.assertEqual(sitemap_resp['Content-Type'], 'application/xml')
        self.assertContains(sitemap_resp, '<urlset')
        self.assertContains(sitemap_resp, self.product.get_absolute_url())

        robots_resp = self.client.get(reverse('core:robots_txt'))
        self.assertEqual(robots_resp.status_code, 200)
        self.assertContains(robots_resp, 'User-agent: *')
        self.assertContains(robots_resp, 'Disallow: /admin/')

    def test_admin_product_form_uses_mobile_parts_and_colors(self):
        from accounts.models import CustomUser

        superuser = CustomUser.objects.create_superuser(
            username='fixpare_admin',
            email='admin@fixpare.com',
            password='AdminPassword123!'
        )
        self.product.available_sizes = 'Display / Black, OG Display / N/A, Back Panel W/C / Purple'
        self.product.save()

        self.client.force_login(superuser)
        add_resp = self.client.get(reverse('admin:catalog_product_add'))
        self.assertEqual(add_resp.status_code, 200)
        add_html = add_resp.content.decode('utf-8')
        self.assertIn('Mobile Parts &amp; Colors', add_html)
        self.assertIn('Quick Options Matrix', add_html)
        self.assertIn('OG Display', add_html)
        self.assertIn('Back Panel W/C', add_html)
        self.assertIn('Purple', add_html)
        self.assertNotIn('Size Variations', add_html)
        self.assertNotIn('US Ring Size', add_html)

        change_resp = self.client.get(reverse('admin:catalog_product_change', args=[self.product.id]))
        self.assertEqual(change_resp.status_code, 200)
        change_html = change_resp.content.decode('utf-8')
        self.assertIn('Display / Black, OG Display / N/A, Back Panel W/C / Purple', change_html)
        self.assertIn('selectedMatrixParts.add(matchedPart)', change_html)
        self.assertIn('View Product', change_html)
        self.assertIn('View Product on Storefront', change_html)
        self.assertIn(self.product.get_absolute_url(), change_html)

        detail_resp = self.client.get(reverse('catalog:product_detail', kwargs={'slug': self.product.slug}))
        self.assertEqual(detail_resp.status_code, 200)
        detail_html = detail_resp.content.decode('utf-8')
        self.assertIn('Part &amp; Color Variant', detail_html)
        self.assertIn('Back Panel W/C / Purple', detail_html)
        self.assertIn('id="storefrontVariantSelector"', detail_html)
        self.assertIn('id="storefrontPartChips"', detail_html)
        self.assertIn('id="storefrontColorChips"', detail_html)
        self.assertIn('id="storefrontVariantSelect" class="hidden"', detail_html)

        list_resp = self.client.get(reverse('catalog:product_list'))
        self.assertEqual(list_resp.status_code, 200)
        self.assertContains(list_resp, 'name="size" value="Display / Black"')

    def test_changelist_batch_actions_and_csv_export(self):
        from decimal import Decimal
        from accounts.models import CustomUser

        superuser = CustomUser.objects.create_superuser(
            username='fixpare_ops',
            email='ops@fixpare.com',
            password='OpsPassword123!'
        )
        self.client.force_login(superuser)

        changelist_resp = self.client.get(reverse('admin:catalog_product_changelist'))
        self.assertEqual(changelist_resp.status_code, 200)
        changelist_html = changelist_resp.content.decode('utf-8')
        self.assertIn('exportCatalogCsv()', changelist_html)
        self.assertIn('id="barcodeScanBtn"', changelist_html)
        self.assertIn('id="searchSubmitBtn"', changelist_html)
        self.assertIn('/admin/core/newslettersubscriber/', changelist_html)

        batch_url = reverse('admin:catalog_product_batch_action')

        # 1. Restock +10
        restock_resp = self.client.post(
            batch_url,
            data=json.dumps({'ids': [self.product.id], 'action': 'restock'}),
            content_type='application/json',
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        self.assertEqual(restock_resp.status_code, 200)
        self.product.refresh_from_db()
        self.assertEqual(self.product.inventory, 25)

        # 2. Discount 20%
        disc_resp = self.client.post(
            batch_url,
            data=json.dumps({'ids': [self.product.id], 'action': 'discount', 'discount_pct': 20}),
            content_type='application/json',
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        self.assertEqual(disc_resp.status_code, 200)
        self.product.refresh_from_db()
        self.assertEqual(self.product.compare_at_price, Decimal('2850.00'))
        self.assertEqual(self.product.price, Decimal('2280.00'))

        # 3. Mark Hidden & Available
        hide_resp = self.client.post(
            batch_url,
            data=json.dumps({'ids': [self.product.id], 'action': 'hidden'}),
            content_type='application/json',
        )
        self.assertEqual(hide_resp.status_code, 200)
        self.product.refresh_from_db()
        self.assertFalse(self.product.is_available)

        avail_resp = self.client.post(
            batch_url,
            data=json.dumps({'ids': [self.product.id], 'action': 'available'}),
            content_type='application/json',
        )
        self.assertEqual(avail_resp.status_code, 200)
        self.product.refresh_from_db()
        self.assertTrue(self.product.is_available)

        # 4. Feature
        feat_resp = self.client.post(
            batch_url,
            data=json.dumps({'ids': [self.product.id], 'action': 'feature'}),
            content_type='application/json',
        )
        self.assertEqual(feat_resp.status_code, 200)
        self.product.refresh_from_db()
        self.assertTrue(self.product.is_featured)

        # 5. Export CSV (INR only, no USD column)
        csv_resp = self.client.get(reverse('admin:catalog_product_export_csv') + f'?ids={self.product.id}')
        self.assertEqual(csv_resp.status_code, 200)
        self.assertEqual(csv_resp['Content-Type'], 'text/csv; charset=utf-8')
        csv_body = csv_resp.content.decode('utf-8-sig')
        self.assertIn('SKU,Title,Category', csv_body)
        self.assertIn('Unit Price (INR),Compare At (INR)', csv_body)
        self.assertNotIn('USD', csv_body)
        self.assertIn(self.product.sku, csv_body)
        self.assertIn('189588', csv_body)

    def test_no_dollar_prices_rendered_in_admin_oms_or_storefront(self):
        from accounts.models import CustomUser
        from orders.models import Order, OrderItem

        superuser = CustomUser.objects.create_superuser(
            username='fixpare_inr_ops',
            email='inr_ops@fixpare.com',
            password='OpsPassword123!'
        )
        order = Order.objects.create(
            order_number='FXP-202612-INRTEST',
            email='shop@fixpare.com',
            full_name='Rajesh Verma',
            shipping_street='10 Lamington Rd',
            shipping_city='Mumbai',
            shipping_state='Maharashtra',
            shipping_zip='400007',
            subtotal=100.00,
            total_amount=100.00,
        )
        OrderItem.objects.create(
            order=order,
            product=self.product,
            product_name=self.product.title,
            product_sku=self.product.sku,
            unit_price=100.00,
            quantity=1,
        )

        self.client.force_login(superuser)

        prod_change = self.client.get(reverse('admin:catalog_product_change', args=[self.product.id])).content.decode('utf-8')
        self.assertNotIn('USD', prod_change)
        self.assertIn('inrStorefrontPreview', prod_change)

        prod_list = self.client.get(reverse('admin:catalog_product_changelist')).content.decode('utf-8')
        self.assertNotIn('Unit Price ($ USD)', prod_list)
        self.assertIn('Unit Price (INR ₹)', prod_list)

        admin_home = self.client.get(reverse('admin:index')).content.decode('utf-8')
        self.assertNotIn('dashTotalSalesUsd', admin_home)
        self.assertNotIn('dashAovUsd', admin_home)

        order_list = self.client.get(reverse('admin:orders_order_changelist')).content.decode('utf-8')
        self.assertNotIn('$ USD', order_list)

        order_change = self.client.get(reverse('admin:orders_order_change', args=[order.id])).content.decode('utf-8')
        self.assertIn('₹8,315', order_change)
        self.assertNotIn('$100.00', order_change)

        oms_dash = self.client.get(reverse('orders:oms_dashboard')).content.decode('utf-8')
        self.assertIn('₹8,315', oms_dash)
        self.assertNotIn('$100.00', oms_dash)

        detail_html = self.client.get(reverse('catalog:product_detail', kwargs={'slug': self.product.slug})).content.decode('utf-8')
        self.assertIn('₹2,03,724', detail_html)
        self.assertNotIn('$2450.00', detail_html)

    def test_admin_product_save_succeeds_with_legacy_size_category_and_all_parts(self):
        from accounts.models import CustomUser

        superuser = CustomUser.objects.create_superuser(
            username='fixpare_save_ops',
            email='save_ops@fixpare.com',
            password='OpsPassword123!'
        )
        legacy_product = Product.objects.create(
            title='Legacy BGA Kit',
            slug='legacy-bga-kit',
            sku='FXP-TLS-BGA1',
            category=self.category,
            price=42.00,
            compare_at_price=55.00,
            inventory=7,
            size_category='bracelet',
            style='classic',
            karat_metal='Original Service Pack',
            description='Test legacy choices'
        )
        self.client.force_login(superuser)

        all_parts_csv = ', '.join([
            'Display / N/A', 'OG Display / N/A', 'Back Panel W/C / N/A', 'Body / N/A',
            'Finger Sensor / N/A', 'On-Off Flex / N/A', 'LCD Flex / N/A', 'CC Board / N/A',
            'Ringer Set / N/A', 'Battery / N/A', 'Back Panel / N/A', 'Sim Tray / N/A',
            'Middle Frame / N/A', 'Camera Glass / N/A',
        ])
        post_data = {
            'title': 'Legacy BGA Kit',
            'slug': 'legacy-bga-kit',
            'description': 'Test legacy choices',
            'size_category': 'bracelet',
            'style': 'classic',
            'available_sizes': all_parts_csv,
            'karat_metal': 'Original Service Pack',
            'available_metals': 'Original Service Pack',
            'metal_presets': ['Original Service Pack'],
            'price': '42.00',
            'compare_at_price': '55.00',
            'sku': 'FXP-TLS-BGA1',
            'inventory': '7',
            'category': str(self.category.id),
            'is_available': 'on',
            'images-TOTAL_FORMS': '0',
            'images-INITIAL_FORMS': '0',
            'images-MIN_NUM_FORMS': '0',
            'images-MAX_NUM_FORMS': '1000',
            'reviews-TOTAL_FORMS': '0',
            'reviews-INITIAL_FORMS': '0',
            'reviews-MIN_NUM_FORMS': '0',
            'reviews-MAX_NUM_FORMS': '1000',
            '_save': 'Save',
        }
        resp = self.client.post(reverse('admin:catalog_product_change', args=[legacy_product.id]), post_data)
        self.assertEqual(resp.status_code, 302)

        legacy_product.refresh_from_db()
        self.assertEqual(legacy_product.size_category, 'custom')
        self.assertEqual(legacy_product.style, 'display')
        self.assertEqual(len(legacy_product.size_options), 14)
        self.assertIn('Camera Glass / N/A', legacy_product.size_options)

    def test_rendered_admin_change_form_post_persists_140_variants(self):
        from html.parser import HTMLParser
        from django.http import QueryDict
        from accounts.models import CustomUser

        class FormExtractor(HTMLParser):
            def __init__(self):
                super().__init__()
                self.in_form = False
                self.fields = []
                self._select = None
                self._textarea = None
                self._in_option = False
                self._opt_val = None
                self._opt_selected = False
                self._opt_text = []

            def handle_starttag(self, tag, attrs):
                attr_dict = dict(attrs)
                if tag == 'form' and attr_dict.get('id') == 'product_form':
                    self.in_form = True
                    return
                if not self.in_form:
                    return
                if tag == 'input':
                    name = attr_dict.get('name')
                    if not name:
                        return
                    itype = (attr_dict.get('type') or 'text').lower()
                    if itype in ('checkbox', 'radio'):
                        if 'checked' in attr_dict:
                            self.fields.append((name, attr_dict.get('value', 'on')))
                    elif itype not in ('submit', 'button', 'file', 'reset'):
                        self.fields.append((name, attr_dict.get('value', '')))
                elif tag == 'select':
                    self._select = (attr_dict.get('name'), [])
                elif tag == 'option' and self._select is not None:
                    self._in_option = True
                    self._opt_val = attr_dict.get('value')
                    self._opt_selected = 'selected' in attr_dict
                    self._opt_text = []
                elif tag == 'textarea':
                    self._textarea = [attr_dict.get('name'), []]

            def handle_data(self, data):
                if self._in_option:
                    self._opt_text.append(data)
                elif self._textarea is not None:
                    self._textarea[1].append(data)

            def handle_endtag(self, tag):
                if not self.in_form:
                    return
                if tag == 'form':
                    self.in_form = False
                elif tag == 'option' and self._in_option:
                    val = self._opt_val if self._opt_val is not None else ''.join(self._opt_text).strip()
                    self._select[1].append((val, self._opt_selected))
                    self._in_option = False
                elif tag == 'select' and self._select is not None:
                    name, opts = self._select
                    if name:
                        sel = [v for v, s in opts if s]
                        if sel:
                            self.fields.append((name, sel[0]))
                        elif opts:
                            self.fields.append((name, opts[0][0]))
                    self._select = None
                elif tag == 'textarea' and self._textarea is not None:
                    name, chunks = self._textarea
                    if name:
                        self.fields.append((name, ''.join(chunks)))
                    self._textarea = None

        superuser = CustomUser.objects.create_superuser(
            username='fixpare_html_ops',
            email='html_ops@fixpare.com',
            password='OpsPassword123!'
        )
        kit = Product.objects.create(
            title='Fixpare Pro BGA Reballing Kit',
            slug='fixpare-pro-bga-reballing-kit',
            sku='FXP-TLS-BGA9',
            category=self.category,
            collection=None,
            style='tools',
            size_category='pack',
            price=42.00,
            compare_at_price=55.00,
            inventory=7,
            available_sizes='',
        )
        ProductImage.objects.create(
            product=kit,
            image_url='https://images.unsplash.com/photo-1581092160607-ee22621dd758',
            is_primary=True,
            order=0,
        )
        self.client.force_login(superuser)

        get_resp = self.client.get(reverse('admin:catalog_product_change', args=[kit.id]))
        self.assertEqual(get_resp.status_code, 200)

        parser = FormExtractor()
        parser.feed(get_resp.content.decode('utf-8'))

        qd = QueryDict('', mutable=True)
        for name, val in parser.fields:
            qd.appendlist(name, val)

        parts = [
            'Display', 'OG Display', 'Back Panel W/C', 'Body', 'Finger Sensor',
            'On-Off Flex', 'LCD Flex', 'CC Board', 'Ringer Set', 'Battery',
            'Back Panel', 'Sim Tray', 'Middle Frame', 'Camera Glass',
        ]
        colors = ['N/A', 'Black', 'White', 'Green', 'Purple', 'Blue', 'Gold', 'Silver', 'Grey', 'Red']
        variants_140 = [f'{p} / {c}' for p in parts for c in colors]
        self.assertEqual(len(variants_140), 140)
        qd['available_sizes'] = ', '.join(variants_140)
        qd['_save'] = 'Save Phone Part'

        post_resp = self.client.post(reverse('admin:catalog_product_change', args=[kit.id]), qd)
        self.assertEqual(post_resp.status_code, 302, post_resp.content.decode('utf-8')[:2000])

        kit.refresh_from_db()
        self.assertEqual(len(kit.size_options), 140)
        self.assertIn('Camera Glass / Red', kit.size_options)

        detail_resp = self.client.get(reverse('catalog:product_detail', kwargs={'slug': kit.slug}))
        self.assertEqual(detail_resp.status_code, 200)
        detail_html = detail_resp.content.decode('utf-8')
        self.assertIn('Camera Glass / Red', detail_html)
        self.assertIn('id="storefrontPartChips"', detail_html)
        self.assertIn('id="storefrontColorChips"', detail_html)


def _make_shopify_products(start_id, count):
    return [
        {
            'id': start_id + i,
            'handle': f'piece-{start_id + i}',
            'title': f'Atelier Piece {start_id + i}',
            'vendor': 'Luckjary',
            'variants': [{'title': 'Default', 'sku': f'SKU-{start_id + i}', 'price': '100.00', 'available': True}],
            'images': [],
            'options': [],
        }
        for i in range(count)
    ]


class ScraperPaginationTests(SimpleTestCase):
    def test_paginated_collection_fetches_all_pages_via_page_param(self):
        from .scraper import scrape_ecommerce_product

        def fake_http_get(url, timeout=12):
            if 'page=1' in url:
                return json.dumps({'products': _make_shopify_products(1, 250)}), 200
            if 'page=2' in url:
                return json.dumps({'products': _make_shopify_products(251, 250)}), 200
            if 'page=3' in url:
                return json.dumps({'products': _make_shopify_products(501, 40)}), 200
            return json.dumps({'products': []}), 200

        with patch('catalog.scraper.http_get', side_effect=fake_http_get):
            p1 = scrape_ecommerce_product(url='https://example-store.com/collections/rings', page=1)
            self.assertTrue(p1['success'])
            self.assertTrue(p1['is_collection'])
            self.assertEqual(len(p1['collection_products']), 250)
            self.assertTrue(p1['has_more'])
            self.assertEqual(p1['next_page'], 2)

            p2 = scrape_ecommerce_product(url='https://example-store.com/collections/rings', page=2)
            self.assertTrue(p2['has_more'])
            self.assertEqual(p2['next_page'], 3)
            self.assertEqual(len(p2['collection_products']), 250)

            p3 = scrape_ecommerce_product(url='https://example-store.com/collections/rings', page=3)
            self.assertFalse(p3['has_more'])
            self.assertIsNone(p3['next_page'])
            self.assertEqual(len(p3['collection_products']), 40)

    def test_exact_250_multiple_stops_cleanly_on_empty_next_page(self):
        from .scraper import scrape_ecommerce_product

        def fake_http_get(url, timeout=12):
            if 'page=1' in url:
                return json.dumps({'products': _make_shopify_products(1, 250)}), 200
            if 'page=2' in url:
                return json.dumps({'products': []}), 200
            return '<html><title>Fallback</title></html>', 200

        with patch('catalog.scraper.http_get', side_effect=fake_http_get):
            p1 = scrape_ecommerce_product(url='https://example-store.com/products.json?limit=250', page=1)
            self.assertTrue(p1['has_more'])
            self.assertEqual(len(p1['collection_products']), 250)

            p2 = scrape_ecommerce_product(url='https://example-store.com/products.json?limit=250', page=2)
            self.assertTrue(p2['success'])
            self.assertTrue(p2['is_collection'])
            self.assertEqual(len(p2['collection_products']), 0)
            self.assertFalse(p2['has_more'])

    def test_unpaged_call_fetches_beyond_1000_products(self):
        from .scraper import scrape_ecommerce_product

        def fake_http_get(url, timeout=12):
            for pg in range(1, 7):
                if f'page={pg}' in url:
                    cnt = 250 if pg < 6 else 50
                    return json.dumps({'products': _make_shopify_products((pg - 1) * 250 + 1, cnt)}), 200
            return json.dumps({'products': []}), 200

        with patch('catalog.scraper.http_get', side_effect=fake_http_get):
            res = scrape_ecommerce_product(url='https://example-store.com/')
            self.assertTrue(res['success'])
            self.assertTrue(res['is_collection'])
            self.assertEqual(len(res['collection_products']), 1300)
            self.assertFalse(res['has_more'])

    def test_api_scrape_view_passes_page_param(self):
        from django.contrib.admin import site
        from catalog.models import Product
        from catalog.admin import ProductAdmin

        prod_admin = ProductAdmin(Product, site)
        rf = RequestFactory()
        req = rf.post(
            '/admin/catalog/product/api/scrape/',
            data=json.dumps({'url': 'https://example-store.com/products', 'page': 2}),
            content_type='application/json',
        )

        def fake_http_get(url, timeout=12):
            if 'products.json' in url and 'page=2' in url:
                return json.dumps({'products': _make_shopify_products(251, 15)}), 200
            return '', 404

        with patch('catalog.scraper.http_get', side_effect=fake_http_get), \
             patch('catalog.admin.Category.objects') as mock_cat_mgr:
            mock_cat_mgr.filter.return_value.first.return_value = None
            mock_cat_mgr.exists.return_value = False
            resp = prod_admin.api_scrape_view(req)
            self.assertEqual(resp.status_code, 200, resp.content.decode('utf-8'))
            payload = json.loads(resp.content.decode('utf-8'))
            self.assertEqual(payload['status'], 'ok')
            self.assertTrue(payload['product']['is_collection'])
            self.assertEqual(len(payload['product']['collection_products']), 15)
            self.assertFalse(payload['product']['has_more'])
            self.assertEqual(payload['product']['page'], 2)

    def test_admin_context_and_zero_counts_render_zero_not_hardcoded_defaults(self):
        from django.template import Context, Template
        from catalog.context_processors import catalog_context

        rf = RequestFactory()
        req = rf.get('/admin/catalog/product/')
        with patch('catalog.models.Product.objects.count', return_value=0), \
             patch('orders.models.Order.objects.count', return_value=0):
            ctx = catalog_context(req)

        self.assertEqual(ctx['total_products'], 0)
        self.assertEqual(ctx['total_orders'], 0)

        rendered = Template('{{ total_products|default_if_none:0 }}|{{ total_orders|default_if_none:0 }}').render(Context(ctx))
        self.assertEqual(rendered, '0|0')

    def test_live_telemetry_handles_empty_database_with_zero_metrics(self):
        from core.telemetry import format_indian_number, get_atelier_live_telemetry, get_order_counts
        from luckjary_project.urls import admin_live_telemetry_api
        from django.db.models.query import QuerySet

        self.assertEqual(format_indian_number(0), '0')
        self.assertEqual(format_indian_number(928399), '9,28,399')
        self.assertEqual(format_indian_number(232100), '2,32,100')

        rf = RequestFactory()
        req = rf.get('/admin/api/live-telemetry/')

        with patch('orders.models.Order.objects.aggregate', return_value={
            'rev': None, 'total_orders': 0, 'pending': 0, 'processing': 0, 'shipped': 0, 'delivered': 0
        }), \
             patch('catalog.models.Product.objects.count', return_value=0), \
             patch('accounts.models.CustomUser.objects.count', return_value=0), \
             patch('orders.models.Coupon.objects.filter') as mock_coupon_filter, \
             patch('orders.models.Order.objects.select_related') as mock_ord_sel, \
             patch('django.contrib.admin.models.LogEntry.objects.select_related') as mock_log_sel:
            mock_coupon_filter.return_value.count.return_value = 0
            mock_ord_sel.return_value.prefetch_related.return_value.order_by.return_value.__getitem__.return_value = []
            mock_log_sel.return_value.order_by.return_value.__getitem__.return_value = []

            resp = admin_live_telemetry_api(req)
            self.assertEqual(resp.status_code, 200)
            payload = json.loads(resp.content.decode('utf-8'))
            self.assertEqual(payload['status'], 'ok')
            self.assertEqual(payload['total_revenue_inr'], '0')
            self.assertEqual(payload['total_revenue'], '0.00')
            self.assertEqual(payload['total_orders'], 0)
            self.assertEqual(payload['pending_count'], 0)
            self.assertEqual(payload['avg_aov_inr'], '0')
            self.assertEqual(payload['total_products'], 0)
            self.assertEqual(payload['total_customers'], 0)
            self.assertEqual(payload['recent_orders'], [])
            self.assertEqual(payload['recent_activity'], [])

        with patch('orders.models.Order.objects.aggregate', return_value={
            'all_count': 0, 'unfulfilled': 0, 'qc': 0, 'transit': 0, 'delivered': 0, 'cancelled': 0
        }):
            counts = get_order_counts()
            self.assertEqual(counts['all'], 0)
            self.assertEqual(counts['unfulfilled'], 0)


class ScraperFallbackTests(SimpleTestCase):
    def test_collection_product_url_scrapes_single_product_not_collection(self):
        from .scraper import scrape_ecommerce_product

        def fake_http_get(url, timeout=12):
            if url.endswith('/products/solitaire-ring.json'):
                return json.dumps({
                    'product': {
                        'id': 101,
                        'handle': 'solitaire-ring',
                        'title': 'Solitaire Ring',
                        'vendor': 'Atelier',
                        'variants': [{'title': 'Size 6', 'sku': 'SOL-6', 'price': '199.00', 'available': True}],
                        'images': [],
                        'options': [],
                    }
                }), 200
            return '', 404

        with patch('catalog.scraper.http_get', side_effect=fake_http_get):
            res = scrape_ecommerce_product(url='https://example-store.com/collections/rings/products/solitaire-ring')
            self.assertTrue(res['success'])
            self.assertFalse(res.get('is_collection', False))
            self.assertEqual(res['title'], 'Solitaire Ring')

    def test_html_collection_fallback_extracts_shopify_meta_and_pixels(self):
        from .scraper import scrape_ecommerce_product

        events_str = json.dumps([
            ['page_viewed', {}],
            ['collection_viewed', {
                'collection': {
                    'id': '123',
                    'title': 'All Products',
                    'productVariants': [
                        {
                            'price': {'amount': 610.0, 'currencyCode': 'INR'},
                            'product': {'title': 'Vivo Y20', 'url': '/products/vivo-y20-mobile-all-parts'},
                            'image': {'src': '//www.sparelelo.shop/cdn/shop/files/vivo-y20.jpg?v=1'},
                        }
                    ]
                }
            }]
        ])
        meta_obj = {
            'products': [
                {
                    'id': 9687354147091,
                    'vendor': 'Spare Lelo',
                    'type': 'Mobile parts',
                    'handle': 'vivo-y20-mobile-all-parts',
                    'variants': [
                        {'id': 1, 'price': 61000, 'name': 'Vivo Y20 - Display / N/A', 'public_title': 'Display / N/A', 'sku': 'Y20/Y21'},
                        {'id': 2, 'price': 22000, 'name': 'Vivo Y20 - Body / Blue', 'public_title': 'Body / Blue', 'sku': 'Y20/BODY'},
                    ],
                }
            ]
        }
        html_doc = f"""<!doctype html><html><head>
        <meta property="og:title" content="Buy Mobile Repair Products">
        <link rel="next" href="/collections/all-products?page=2">
        </head><body>
        <script>var eventsPayload = {{"events":{json.dumps(events_str)}}};</script>
        <script>Shopify.currency = {{"active":"INR"}}; var meta = {json.dumps(meta_obj)};</script>
        </body></html>"""

        def fake_http_get(url, timeout=12):
            if url.endswith('.json') or '.json?' in url:
                return '', 403
            return html_doc, 200

        with patch('catalog.scraper.http_get', side_effect=fake_http_get):
            res = scrape_ecommerce_product(url='https://www.sparelelo.shop/collections/all-products', page=1)
            self.assertTrue(res['success'])
            self.assertTrue(res['is_collection'])
            self.assertEqual(res['collection_total'], 1)
            self.assertTrue(res['has_more'])
            self.assertEqual(res['next_page'], 2)
            p0 = res['collection_products'][0]
            self.assertEqual(p0['title'], 'Vivo Y20')
            self.assertEqual(p0['price'], 610.0)
            self.assertEqual(p0['currency'], 'INR')
            self.assertEqual(len(p0['variants']), 2)
            self.assertEqual(p0['variants'][0]['sku'], 'Y20/Y21')
            self.assertEqual(p0['images'][0]['src'], 'https://www.sparelelo.shop/cdn/shop/files/vivo-y20.jpg?v=1')

    def test_myshopify_fallback_from_html_when_custom_domain_json_blocked(self):
        from .scraper import scrape_ecommerce_product

        def fake_http_get(url, timeout=12):
            if 'www.sparelelo.shop/collections/all-products/products.json' in url or 'www.sparelelo.shop/products.json' in url or 'sparelelo.shop/collections/all-products/products.json' in url:
                return '', 403
            if 'c945ab.myshopify.com/collections/all-products/products.json' in url:
                return json.dumps({'products': _make_shopify_products(1, 5)}), 200
            if url == 'https://www.sparelelo.shop/collections/all-products':
                return '<html><script>Shopify.shop = "c945ab.myshopify.com";</script></html>', 200
            return '', 404

        with patch('catalog.scraper.http_get', side_effect=fake_http_get):
            res = scrape_ecommerce_product(url='https://www.sparelelo.shop/collections/all-products', page=1)
            self.assertTrue(res['success'])
            self.assertTrue(res['is_collection'])
            self.assertEqual(res['collection_total'], 5)
            self.assertEqual(res['source_url'], 'https://www.sparelelo.shop/collections/all-products')
            self.assertEqual(res['collection_products'][0]['currency'], 'INR')
            self.assertIn('www.sparelelo.shop/products/', res['collection_products'][0]['source_url'])
            self.assertTrue(res.get('resolved_json_url'))

    def test_raw_json_with_url_preserves_collection_handle_and_currency(self):
        from .scraper import scrape_ecommerce_product

        raw = json.dumps({'products': _make_shopify_products(1, 3)})
        res = scrape_ecommerce_product(
            url='https://www.sparelelo.shop/collections/all-products',
            raw_json=raw,
            page=1,
            limit=3,
        )
        self.assertTrue(res['success'])
        self.assertTrue(res['is_collection'])
        self.assertEqual(res['collection_handle'], 'all-products')
        self.assertEqual(res['collection_products'][0]['currency'], 'INR')
        self.assertTrue(res['has_more'])
        self.assertEqual(res['next_page'], 2)

    def test_json_ld_item_list_extracts_collection(self):
        from .scraper import scrape_ecommerce_product

        ld_json = json.dumps({
            '@context': 'https://schema.org',
            '@type': 'ItemList',
            'itemListElement': [
                {
                    '@type': 'ListItem',
                    'position': 1,
                    'item': {
                        '@type': 'Product',
                        'name': 'iPhone 15 OLED Screen',
                        'sku': 'FXP-15-OLED',
                        'offers': {'price': '4500', 'priceCurrency': 'INR', 'availability': 'https://schema.org/InStock'}
                    }
                },
                {
                    '@type': 'ListItem',
                    'position': 2,
                    'item': {
                        '@type': 'Product',
                        'name': 'iPhone 14 Battery',
                        'sku': 'FXP-14-BAT',
                        'offers': {'price': '1200', 'priceCurrency': 'INR', 'availability': 'https://schema.org/InStock'}
                    }
                }
            ]
        })
        html_doc = f'<html><head><script type="application/ld+json">{ld_json}</script></head></html>'
        res = scrape_ecommerce_product(url='https://example.in/shop', raw_html=html_doc)
        self.assertTrue(res['success'])
        self.assertTrue(res['is_collection'])
        self.assertEqual(res['collection_total'], 2)
        self.assertEqual(res['collection_products'][0]['title'], 'iPhone 15 OLED Screen')
        self.assertEqual(res['collection_products'][1]['sku'], 'FXP-14-BAT')


class ScraperImportCurrencyTests(TestCase):
    def test_bulk_import_converts_inr_price_to_usd_base(self):
        from django.contrib import admin as django_admin
        from django.test import RequestFactory
        from accounts.models import CustomUser
        from .models import Product, Category

        superuser = CustomUser.objects.create_superuser(
            username='imp_admin',
            email='imp_admin@fixpare.com',
            password='AdminPassword123!',
        )
        cat = Category.objects.create(name='Phone Screens', slug='phone-screens-imp')
        factory = RequestFactory()
        req = factory.post(
            '/admin/catalog/product/api/bulk-import-scraped/',
            data=json.dumps({
                'category_id': str(cat.pk),
                'items': [{
                    'title': 'Vivo Y31 5G',
                    'sku': 'T3X/Y58-5G',
                    'price': 750.0,
                    'currency': 'INR',
                    'is_jewelry': False,
                    'variants': [{'title': 'Display / N/A', 'price': 750.0}],
                    'images': [],
                }],
            }),
            content_type='application/json',
        )
        req.user = superuser
        prod_admin = django_admin.site._registry[Product]
        resp = prod_admin.api_bulk_import_scraped_view(req)
        self.assertEqual(resp.status_code, 200)
        prod = Product.objects.get(sku='T3X/Y58-5G')
        self.assertEqual(prod.price_inr_display, '750')

    def test_resolved_json_url_rate_limit_does_not_fallback_to_html(self):
        from .scraper import scrape_ecommerce_product

        def fake_http_get(url, timeout=15):
            if '.json' in url:
                return '', 429
            return '<html><body>Should not fetch HTML on pinned page</body></html>', 200

        with patch('catalog.scraper.http_get', side_effect=fake_http_get), \
             patch('time.sleep'):
            res = scrape_ecommerce_product(
                url='https://www.sparelelo.shop/collections/all-products',
                page=9,
                limit=50,
                resolved_json_url='https://www.sparelelo.shop/collections/all-products/products.json',
            )
            self.assertFalse(res['success'])
            self.assertTrue(res['retryable'])
            self.assertEqual(res['http_status'], 429)

    def test_inspect_ecommerce_link_returns_totals_and_sample(self):
        from .scraper import inspect_ecommerce_link

        def fake_http_get(url, timeout=15):
            if url.endswith('/collections/all-products.json'):
                return json.dumps({
                    'collection': {
                        'title': 'All Products',
                        'handle': 'all-products',
                        'products_count': 2189,
                    }
                }), 200
            if '/collections/all-products/products.json' in url:
                return json.dumps({'products': _make_shopify_products(1, 2)}), 200
            return '', 404

        with patch('catalog.scraper.http_get', side_effect=fake_http_get):
            info = inspect_ecommerce_link('https://www.sparelelo.shop/collections/all-products')
            self.assertTrue(info['success'])
            self.assertEqual(info['collection_title'], 'All Products')
            self.assertEqual(info['total_products'], 2189)
            self.assertEqual(info['default_per_page'], 250)
            self.assertEqual(info['total_pages'], 9)
            self.assertEqual(info['currency'], 'INR')
            self.assertIn('products.json', info['resolved_json_url'])
            self.assertEqual(info['sample_product']['title'], 'Atelier Piece 1')

            meta_info = inspect_ecommerce_link(
                'https://www.sparelelo.shop/collections/all-products',
                metadata_only=True,
                per_page=100,
            )
            self.assertTrue(meta_info['success'])
            self.assertEqual(meta_info['total_products'], 2189)
            self.assertEqual(meta_info['total_pages'], 22)

    def test_api_scrape_inspect_view_returns_inspection_json(self):
        from django.contrib import admin as django_admin
        from django.test import RequestFactory
        from accounts.models import CustomUser
        from .models import Product

        superuser = CustomUser.objects.create_superuser(
            username='inspect_admin',
            email='inspect_admin@fixpare.com',
            password='AdminPassword123!',
        )
        factory = RequestFactory()
        req = factory.post(
            '/admin/catalog/product/api/scrape-inspect/',
            data=json.dumps({'url': 'https://www.sparelelo.shop/collections/all-products'}),
            content_type='application/json',
        )
        req.user = superuser
        prod_admin = django_admin.site._registry[Product]
        fake_info = {
            'success': True,
            'total_products': 500,
            'total_pages': 2,
            'default_per_page': 250,
            'currency': 'INR',
        }
        with patch('catalog.scraper.inspect_ecommerce_link', return_value=fake_info):
            resp = prod_admin.api_scrape_inspect_view(req)
        self.assertEqual(resp.status_code, 200)
        body = json.loads(resp.content)
        self.assertEqual(body['status'], 'ok')
        self.assertEqual(body['inspection']['total_products'], 500)

    def test_bulk_import_skips_duplicates_and_applies_import_fields(self):
        from django.contrib import admin as django_admin
        from django.test import RequestFactory
        from accounts.models import CustomUser
        from .models import Product, Category, ProductImage

        superuser = CustomUser.objects.create_superuser(
            username='dup_admin',
            email='dup_admin@fixpare.com',
            password='AdminPassword123!',
        )
        cat = Category.objects.create(name='Batteries', slug='batteries-dup')
        Product.objects.create(
            title='Existing Battery Pack',
            category=cat,
            price=10.0,
            sku='EX-BAT-1',
            description='Already here',
            karat_metal='OEM',
            available_metals='OEM',
        )
        factory = RequestFactory()
        req = factory.post(
            '/admin/catalog/product/api/bulk-import-scraped/',
            data=json.dumps({
                'category_id': str(cat.pk),
                'skip_existing': True,
                'import_fields': {
                    'price': True,
                    'compare_at_price': True,
                    'variants': False,
                    'sku': True,
                    'images': True,
                    'primary_image_only': True,
                    'description': False,
                    'brand_category': True,
                },
                'items': [
                    {
                        'title': 'Existing Battery Pack',
                        'sku': 'EX-BAT-1',
                        'price': 500.0,
                        'currency': 'INR',
                        'is_jewelry': False,
                        'variants': [{'title': 'Standard', 'price': 500.0}],
                        'images': [],
                    },
                    {
                        'title': 'Samsung A54 Original Frame',
                        'sku': 'SAM-A54-FRM',
                        'price': 900.0,
                        'currency': 'INR',
                        'is_jewelry': False,
                        'description': 'Full scraped HTML description that should be excluded',
                        'variants': [{'title': 'Black', 'price': 900.0}, {'title': 'Violet', 'price': 920.0}],
                        'images': [
                            'https://cdn.example.com/1.jpg',
                            'https://cdn.example.com/2.jpg',
                            'https://cdn.example.com/3.jpg',
                        ],
                    },
                ],
            }),
            content_type='application/json',
        )
        req.user = superuser
        prod_admin = django_admin.site._registry[Product]
        resp = prod_admin.api_bulk_import_scraped_view(req)
        self.assertEqual(resp.status_code, 200)
        body = json.loads(resp.content)
        self.assertEqual(body['imported_count'], 1)
        self.assertEqual(body['skipped_count'], 1)

        imported = Product.objects.get(sku='SAM-A54-FRM')
        self.assertEqual(imported.description, 'Samsung A54 Original Frame')
        self.assertEqual(imported.available_sizes, '')
        self.assertEqual(ProductImage.objects.filter(product=imported).count(), 1)

    def test_server_scrape_cache_save_load_mark_and_clear(self):
        from django.contrib import admin as django_admin
        from django.test import RequestFactory
        from accounts.models import CustomUser
        from .models import Product, ScrapeCacheBatch

        superuser = CustomUser.objects.create_superuser(
            username='cache_admin',
            email='cache_admin@fixpare.com',
            password='AdminPassword123!',
        )
        factory = RequestFactory()
        prod_admin = django_admin.site._registry[Product]

        req0 = factory.post(
            '/admin/catalog/product/api/scrape-cache/save/',
            data=json.dumps({
                'chunk_index': 0,
                'normalized_url': 'https://www.sparelelo.shop/collections/all-products',
                'source_url': 'https://www.sparelelo.shop/collections/all-products',
                'collection_title': 'All Products',
                'per_page': 250,
                'scraped_pages': [1],
                'pages_label': '1',
                'total_link_pages': 9,
                'total_link_products': 2189,
                'items_count': 2,
                'variants_count': 5,
                'items': [{'id': 1, 'title': 'Part A', 'price': 500, 'currency': 'INR'}],
            }),
            content_type='application/json',
        )
        req0.user = superuser
        res0 = json.loads(prod_admin.api_scrape_cache_save_view(req0).content)
        self.assertEqual(res0['status'], 'ok')
        batch_id = res0['batch_id']

        req1 = factory.post(
            '/admin/catalog/product/api/scrape-cache/save/',
            data=json.dumps({
                'batch_id': batch_id,
                'chunk_index': 1,
                'items': [{'id': 2, 'title': 'Part B', 'price': 700, 'currency': 'INR'}],
            }),
            content_type='application/json',
        )
        req1.user = superuser
        res1 = json.loads(prod_admin.api_scrape_cache_save_view(req1).content)
        self.assertEqual(res1['batch_id'], batch_id)

        list_req = factory.get('/admin/catalog/product/api/scrape-cache/')
        list_req.user = superuser
        list_body = json.loads(prod_admin.api_scrape_cache_list_view(list_req).content)
        self.assertEqual(len(list_body['batches']), 1)
        self.assertEqual(list_body['batches'][0]['total_chunks'], 2)
        self.assertEqual(len(list_body['link_summaries']), 1)

        det_req = factory.get(f'/admin/catalog/product/api/scrape-cache/{batch_id}/?chunk=1')
        det_req.user = superuser
        det_body = json.loads(prod_admin.api_scrape_cache_detail_view(det_req, batch_id).content)
        self.assertEqual(det_body['items'][0]['title'], 'Part B')

        mark_req = factory.post(
            '/admin/catalog/product/api/scrape-cache/mark-imported/',
            data=json.dumps({'batch_ids': [batch_id], 'imported_count': 2}),
            content_type='application/json',
        )
        mark_req.user = superuser
        mark_res = json.loads(prod_admin.api_scrape_cache_mark_imported_view(mark_req).content)
        self.assertEqual(mark_res['status'], 'ok')
        self.assertTrue(ScrapeCacheBatch.objects.get(id=batch_id).is_imported)

        clear_req = factory.post('/admin/catalog/product/api/scrape-cache/clear/', data='{}', content_type='application/json')
        clear_req.user = superuser
        prod_admin.api_scrape_cache_clear_view(clear_req)
        self.assertEqual(ScrapeCacheBatch.objects.count(), 0)

    def test_scrape_shopify_collection_attaches_collection_and_category_to_each_product(self):
        from .scraper import parse_shopify_collection

        prods = [
            {
                'id': 101,
                'handle': 'vivo-y20-display',
                'title': 'Vivo Y20 Display',
                'vendor': 'Sparelelo',
                'product_type': 'Mobile Displays',
                'tags': ['Vivo', 'LCD'],
                'variants': [{'title': 'Display / Black', 'sku': 'VY20-DSP', 'price': '610.00', 'available': True}],
                'images': [],
            }
        ]
        res = parse_shopify_collection(prods, 'vivo-parts', 'https://www.sparelelo.shop/collections/vivo-parts', 'www.sparelelo.shop', currency_override='INR')
        p0 = res['collection_products'][0]
        self.assertEqual(p0['product_type'], 'Mobile Displays')
        self.assertEqual(p0['category_name'], 'Mobile Displays')
        self.assertEqual(p0['collection_name'], 'Vivo Parts')
        self.assertIn('Vivo Parts', p0['collections'])
        self.assertIn('vivo-parts', p0['collection_handles'])

        # Generic meta-collection ('all-products') should NOT pollute collection_name
        res_all = parse_shopify_collection(prods, 'all-products', 'https://www.sparelelo.shop/collections/all-products', 'www.sparelelo.shop', currency_override='INR')
        p_all = res_all['collection_products'][0]
        self.assertEqual(p_all['collection_name'], '')
        self.assertEqual(p_all['collections'], [])

    def test_json_ld_breadcrumbs_and_shopify_csv_collections(self):
        from .scraper import scrape_ecommerce_product, parse_shopify_csv

        ld_blocks = [
            json.dumps({
                '@context': 'https://schema.org',
                '@type': 'BreadcrumbList',
                'itemListElement': [
                    {'@type': 'ListItem', 'position': 1, 'name': 'Home'},
                    {'@type': 'ListItem', 'position': 2, 'name': 'Samsung Galaxy'},
                    {'@type': 'ListItem', 'position': 3, 'name': 'Back Glass'},
                    {'@type': 'ListItem', 'position': 4, 'name': 'Samsung S23 Back Glass'},
                ],
            }),
            json.dumps({
                '@context': 'https://schema.org',
                '@type': 'Product',
                'name': 'Samsung S23 Back Glass',
                'sku': 'SM-S23-BG',
                'offers': {'price': '850', 'priceCurrency': 'INR', 'availability': 'https://schema.org/InStock'},
            }),
        ]
        html = ''.join(f'<script type="application/ld+json">{b}</script>' for b in ld_blocks)
        res = scrape_ecommerce_product(url='https://example.in/products/samsung-s23-back-glass', raw_html=html)
        self.assertTrue(res['success'])
        self.assertEqual(res['collection_name'], 'Samsung Galaxy')
        self.assertIn('Back Glass', res['collections'])
        self.assertIn('Back Glass', res['categories'])

        csv_text = (
            "Handle,Title,Vendor,Product Category,Type,Collection,Tags,Option1 Name,Option1 Value,Variant SKU,Variant Price,Image Src\n"
            "iphone-15-battery,iPhone 15 Battery,Fixpare,Electronics > Batteries,,Apple iPhone,\"battery,oem\",Pack,1 pc,IP15-BAT,1200,https://cdn.example.com/bat.jpg\n"
        )
        csv_res = parse_shopify_csv(csv_text)
        self.assertTrue(csv_res['success'])
        p0 = csv_res['collection_products'][0]
        self.assertEqual(p0['product_type'], 'Batteries')
        self.assertEqual(p0['collection_name'], 'Apple iPhone')
        self.assertIn('Apple iPhone', p0['collections'])

    def test_fetch_shopify_store_collections_and_member_ids_and_admin_apis(self):
        from django.contrib import admin as django_admin
        from accounts.models import CustomUser
        from .scraper import fetch_shopify_store_collections, fetch_shopify_collection_member_ids
        from .models import Product

        def fake_http_get(url, timeout=12):
            if '/collections.json' in url:
                return json.dumps({
                    'collections': [
                        {'id': 1, 'title': 'All Products', 'handle': 'all-products', 'products_count': 200},
                        {'id': 2, 'title': 'Vivo', 'handle': 'vivo', 'products_count': 45},
                        {'id': 3, 'title': 'Samsung', 'handle': 'samsung', 'products_count': 120},
                        {'id': 4, 'title': 'Empty Col', 'handle': 'empty-col', 'products_count': 0},
                    ]
                }), 200
            if '/collections/vivo/products.json' in url:
                return json.dumps({
                    'products': [
                        {'id': 101, 'handle': 'vivo-y20'},
                        {'id': 102, 'handle': 'vivo-y21'},
                    ]
                }), 200
            return '', 404

        with patch('catalog.scraper.http_get', side_effect=fake_http_get):
            cols = fetch_shopify_store_collections('https://www.sparelelo.shop/collections/all-products')
            self.assertTrue(cols['success'])
            handles = [c['handle'] for c in cols['collections']]
            self.assertEqual(handles, ['vivo', 'samsung'])

            members = fetch_shopify_collection_member_ids(cols['origin'], 'vivo', page=1, limit=250)
            self.assertTrue(members['success'])
            self.assertEqual(members['product_ids'], [101, 102])
            self.assertEqual(members['product_handles'], ['vivo-y20', 'vivo-y21'])
            self.assertFalse(members['has_more'])

            superuser = CustomUser.objects.create_superuser(
                username='colmap_admin',
                email='colmap_admin@fixpare.com',
                password='AdminPassword123!',
            )
            factory = RequestFactory()
            prod_admin = django_admin.site._registry[Product]

            req_cols = factory.post(
                '/admin/catalog/product/api/scrape-collections/',
                data=json.dumps({'url': 'https://www.sparelelo.shop/collections/all-products'}),
                content_type='application/json',
            )
            req_cols.user = superuser
            cols_resp = prod_admin.api_scrape_collections_view(req_cols)
            self.assertEqual(cols_resp.status_code, 200)
            self.assertEqual(json.loads(cols_resp.content)['total_collections'], 2)

            req_mem = factory.post(
                '/admin/catalog/product/api/scrape-collection-members/',
                data=json.dumps({'origin': 'https://www.sparelelo.shop', 'handle': 'vivo', 'page': 1}),
                content_type='application/json',
            )
            req_mem.user = superuser
            mem_resp = prod_admin.api_scrape_collection_members_view(req_mem)
            self.assertEqual(mem_resp.status_code, 200)
            self.assertEqual(json.loads(mem_resp.content)['product_ids'], [101, 102])

    def test_bulk_import_auto_assigns_per_product_category_and_collection(self):
        from django.contrib import admin as django_admin
        from accounts.models import CustomUser
        from .models import Product, Category, Collection

        superuser = CustomUser.objects.create_superuser(
            username='auto_tax_admin',
            email='auto_tax_admin@fixpare.com',
            password='AdminPassword123!',
        )
        factory = RequestFactory()
        req = factory.post(
            '/admin/catalog/product/api/bulk-import-scraped/',
            data=json.dumps({
                'category_id': 'auto',
                'collection_id': 'auto',
                'items': [
                    {
                        'title': 'Vivo Y20 Screen',
                        'sku': 'AUTO-VY20',
                        'price': 610.0,
                        'currency': 'INR',
                        'is_jewelry': False,
                        'product_type': 'LCD Displays',
                        'category_name': 'LCD Displays',
                        'collection_name': 'Vivo',
                        'collections': ['Vivo', 'Displays'],
                        'variants': [{'title': 'Standard', 'price': 610.0}],
                        'images': [],
                    },
                    {
                        'title': 'Samsung A52 Battery',
                        'sku': 'AUTO-A52-BAT',
                        'price': 450.0,
                        'currency': 'INR',
                        'is_jewelry': False,
                        'product_type': 'Batteries',
                        'category_name': 'Batteries',
                        'collection_name': 'Samsung',
                        'collections': ['Samsung'],
                        'variants': [{'title': 'Standard', 'price': 450.0}],
                        'images': [],
                    },
                ],
            }),
            content_type='application/json',
        )
        req.user = superuser
        prod_admin = django_admin.site._registry[Product]
        resp = prod_admin.api_bulk_import_scraped_view(req)
        self.assertEqual(resp.status_code, 200)
        body = json.loads(resp.content)
        self.assertEqual(body['imported_count'], 2)
        self.assertEqual(body['categories_count'], 2)
        self.assertEqual(body['collections_count'], 2)

        p1 = Product.objects.get(sku='AUTO-VY20')
        p2 = Product.objects.get(sku='AUTO-A52-BAT')
        self.assertEqual(p1.category.name, 'LCD Displays')
        self.assertEqual(p1.collection.name, 'Vivo')
        self.assertEqual(p2.category.name, 'Batteries')
        self.assertEqual(p2.collection.name, 'Samsung')
        self.assertTrue(Category.objects.filter(name='LCD Displays').exists())
        self.assertTrue(Collection.objects.filter(name='Samsung').exists())

    def test_sparelelo_brand_is_stripped_on_scrape_and_import(self):
        from django.contrib import admin as django_admin
        from accounts.models import CustomUser
        from .scraper import parse_shopify_collection
        from .models import Product, Collection

        prods = [{
            'id': 501,
            'handle': 'vivo-v7-plus-mobile-all-parts',
            'title': 'Vivo V7 Plus',
            'vendor': 'Spare Lelo',
            'product_type': 'Mobile parts',
            'body_html': '<p>Vivo V7 Plus spare parts sourced from Spare Lelo (https://www.sparelelo.shop).</p>',
            'tags': ['Vivo', 'Spare Lelo'],
            'variants': [{'title': 'Display / Black', 'sku': 'VV7P-DSP', 'price': '650.00', 'available': True}],
            'images': [],
        }]
        res = parse_shopify_collection(
            prods,
            'all-products',
            'https://www.sparelelo.shop/collections/all-products',
            'www.sparelelo.shop',
            currency_override='INR',
        )
        p0 = res['collection_products'][0]
        self.assertEqual(p0['brand'], '')
        self.assertNotIn('spare lelo', p0['subtitle'].lower())
        self.assertNotIn('sparelelo', p0['subtitle'].lower())
        self.assertNotIn('spare lelo', p0['description'].lower())
        self.assertNotIn('sparelelo', p0['description'].lower())
        self.assertNotIn('()', p0['description'])
        self.assertNotIn('Spare Lelo', p0['tags'])

        # Simulate importing an already-cached item that still contains Spare Lelo strings
        superuser = CustomUser.objects.create_superuser(
            username='strip_admin',
            email='strip_admin@fixpare.com',
            password='AdminPassword123!',
        )
        factory = RequestFactory()
        req = factory.post(
            '/admin/catalog/product/api/bulk-import-scraped/',
            data=json.dumps({
                'category_id': 'auto',
                'collection_id': 'auto',
                'items': [{
                    'title': 'Vivo V7 Plus',
                    'sku': 'VV7P-CACHED',
                    'price': 650.0,
                    'currency': 'INR',
                    'brand': 'Spare Lelo',
                    'subtitle': 'Curated from Spare Lelo',
                    'description': 'Vivo V7 Plus sourced from Spare Lelo.',
                    'product_type': 'Mobile parts',
                    'category_name': 'Mobile parts',
                    'collection_name': 'Spare Lelo',
                    'karat_metal': 'Spare Lelo (Mobile Parts)',
                    'available_metals': 'Spare Lelo (Mobile Parts)',
                    'variants': [{'title': 'Display / Black', 'price': 650.0}],
                    'images': [],
                }],
            }),
            content_type='application/json',
        )
        req.user = superuser
        prod_admin = django_admin.site._registry[Product]
        resp = prod_admin.api_bulk_import_scraped_view(req)
        self.assertEqual(resp.status_code, 200)
        imported = Product.objects.get(sku='VV7P-CACHED')
        self.assertNotIn('spare', imported.subtitle.lower())
        self.assertNotIn('spare', imported.description.lower())
        self.assertNotIn('spare', imported.karat_metal.lower())
        self.assertNotIn('spare', imported.available_metals.lower())
        self.assertIsNone(imported.collection)
        self.assertFalse(Collection.objects.filter(name__icontains='spare').exists())
