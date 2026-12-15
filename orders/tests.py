from django.test import TestCase, Client, override_settings
from django.core.cache import cache
from django.urls import reverse
from unittest.mock import patch, MagicMock
import json
from catalog.models import Category, Product
from accounts.models import CustomUser
from .models import Order, OrderItem, Coupon, OrderStatusUpdate
from .shiprocket import (
    ShiprocketError,
    build_shiprocket_order_payload,
    sync_order_to_shiprocket,
)

class OrderManagementSystemTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.category = Category.objects.create(name='Necklaces', slug='necklaces')
        self.product = Product.objects.create(
            title='Lumière Teardrop Diamond Solitaire Pendant',
            slug='lumiere-teardrop-diamond-solitaire-pendant',
            sku='LCK-NCK-001',
            category=self.category,
            price=1650.00,
            inventory=20
        )
        self.coupon = Coupon.objects.create(code='LUCKJARY10', discount_percent=10, is_percent=True)
        self.staff_user = CustomUser.objects.create_user(
            username='staff_manager',
            email='manager@luckjary.com',
            password='StaffPassword123!',
            is_staff=True
        )

    def test_cart_workflow_and_coupon(self):
        # Add to cart
        add_resp = self.client.post(reverse('orders:add_to_cart', kwargs={'product_id': self.product.id}), {
            'quantity': 1,
            'size': '18" Chain'
        })
        self.assertEqual(add_resp.status_code, 302)

        # Check cart page
        cart_resp = self.client.get(reverse('orders:cart'))
        self.assertEqual(cart_resp.status_code, 200)
        self.assertContains(cart_resp, 'Lumière Teardrop Diamond Solitaire Pendant')
        self.assertContains(cart_resp, '₹1,37,202')
        self.assertNotContains(cart_resp, '$1650.00')

        # Apply coupon
        coupon_resp = self.client.post(reverse('orders:apply_coupon'), {'coupon_code': 'LUCKJARY10'})
        self.assertEqual(coupon_resp.status_code, 302)

        cart_resp_after = self.client.get(reverse('orders:cart'))
        self.assertContains(cart_resp_after, 'LUCKJARY10 applied')
        self.assertContains(cart_resp_after, '-₹13,720')

    def test_real_time_customer_tracking_portal(self):
        order = Order.objects.create(
            order_number='LCK-202611-TESTTRACK',
            email='patron@luxury.com',
            full_name='Marcus Sterling',
            shipping_street='10 Central Park West',
            shipping_city='New York',
            shipping_state='NY',
            shipping_zip='10023',
            status='SHIPPED',
            carrier='FedEx Luxury Priority Overnight',
            tracking_number='FDX-123456789-USA',
            subtotal=1650.00,
            total_amount=1650.00
        )
        OrderStatusUpdate.objects.create(
            order=order,
            status='SHIPPED',
            title='In Armored Transit',
            description='Dispatched via secure overnight flight.',
            location='Newark Logistics Center'
        )

        # Track order lookup
        track_resp = self.client.post(reverse('orders:order_tracking'), {
            'order_number': 'LCK-202611-TESTTRACK',
            'email': 'patron@luxury.com'
        })
        self.assertEqual(track_resp.status_code, 200)
        self.assertContains(track_resp, 'LCK-202611-TESTTRACK')
        self.assertContains(track_resp, 'In Armored Transit')
        self.assertContains(track_resp, 'FDX-123456789-USA')
        self.assertContains(track_resp, 'FedEx Luxury Priority Overnight')

    def test_staff_oms_dashboard_and_status_update(self):
        order = Order.objects.create(
            order_number='LCK-202611-OMSTEST',
            email='client@luxury.com',
            full_name='Elena Rostova',
            shipping_street='5th Ave',
            shipping_city='New York',
            shipping_state='NY',
            shipping_zip='10021',
            status='PENDING',
            subtotal=2450.00,
            total_amount=2450.00
        )

        # Anonymous cannot access OMS
        anon_resp = self.client.get(reverse('orders:oms_dashboard'))
        self.assertEqual(anon_resp.status_code, 302)

        # Staff can access OMS
        self.client.force_login(self.staff_user)
        staff_resp = self.client.get(reverse('orders:oms_dashboard'))
        self.assertEqual(staff_resp.status_code, 200)
        self.assertContains(staff_resp, 'Atelier OMS Console')
        self.assertContains(staff_resp, 'LCK-202611-OMSTEST')

        # Update order status via OMS
        update_resp = self.client.post(reverse('orders:oms_dashboard'), {
            'update_order_status': '1',
            'order_number': 'LCK-202611-OMSTEST',
            'new_status': 'PROCESSING',
            'carrier': 'Ferrari Armored Logistics',
            'tracking_number': 'FAR-998877',
            'estimated_delivery': '2026-11-15',
            'log_note': 'Diamond setting completed in New York atelier.',
            'log_location': 'Luckjary Main Atelier'
        })
        self.assertEqual(update_resp.status_code, 302)

        order.refresh_from_db()
        self.assertEqual(order.status, 'PROCESSING')
        self.assertEqual(order.carrier, 'Ferrari Armored Logistics')
        self.assertEqual(order.tracking_number, 'FAR-998877')
        self.assertEqual(order.status_updates.count(), 1)

    def test_order_admin_customer_details_locked_and_responsive(self):
        # Create a superuser to access Django Admin
        superuser = CustomUser.objects.create_superuser(
            username='atelier_admin',
            email='atelier_admin@luckjary.com',
            password='AdminPassword123!'
        )
        order = Order.objects.create(
            order_number='LCK-202611-ADMINTEST',
            email='immutable.client@luxury.com',
            full_name='Sophia Alverez',
            phone='+1 (555) 019-2834',
            shipping_street='100 Rodeo Dr',
            shipping_city='Beverly Hills',
            shipping_state='CA',
            shipping_zip='90210',
            status='PENDING',
            subtotal=3450.00,
            total_amount=3450.00
        )

        self.client.force_login(superuser)
        admin_url = reverse('admin:orders_order_change', args=[order.id])
        resp = self.client.get(admin_url)
        self.assertEqual(resp.status_code, 200)

        # Verify customer details are presented as locked read-only VIP credentials
        content = resp.content.decode('utf-8')
        self.assertIn('lux-patron-summary-card', content)
        self.assertIn('Sophia Alverez', content)
        self.assertIn('immutable.client@luxury.com', content)
        self.assertIn('+1 (555) 019-2834', content)
        self.assertIn('Protected Patron Record', content)

        # Assert no editable form inputs exist for customer identity
        self.assertNotIn('name="full_name"', content)
        self.assertNotIn('name="email"', content)
        self.assertNotIn('name="phone"', content)
        self.assertNotIn('name="user"', content)

        # Verify order banner telemetry exists
        self.assertIn('lux-order-banner-widget', content)
        self.assertIn('LCK-202611-ADMINTEST', content)


@override_settings(
    SHIPROCKET_EMAIL='api@luckjary.com',
    SHIPROCKET_PASSWORD='secret-api-password',
    SHIPROCKET_PICKUP_LOCATION='Luckjary Atelier',
    SHIPROCKET_CHANNEL_ID='482910',
    SHIPROCKET_WEBHOOK_TOKEN='sr-webhook-secret-123',
    SHIPROCKET_INR_RATE=80.0,
    SHIPROCKET_AUTO_CREATE=True,
    SHIPROCKET_AUTO_ASSIGN_AWB=True,
    SHIPROCKET_AUTO_REQUEST_PICKUP=True,
)
class ShiprocketAutomationTests(TestCase):
    def setUp(self):
        cache.clear()
        self.client = Client()
        self.category = Category.objects.create(name='Rings', slug='rings')
        self.product = Product.objects.create(
            title='Solitaire Emerald Ring',
            slug='solitaire-emerald-ring',
            sku='LCK-RNG-101',
            category=self.category,
            price=100.00,
            inventory=10,
        )
        self.staff_user = CustomUser.objects.create_user(
            username='sr_staff',
            email='sr_staff@luckjary.com',
            password='StaffPassword123!',
            is_staff=True,
        )

    def _create_sample_order(self):
        order = Order.objects.create(
            order_number='LCK-202612-SRTEST',
            email='patron@luckjary.com',
            full_name='Aarav Mehta',
            phone='+91 9876543210',
            shipping_street='42 Marine Drive',
            shipping_apartment='Suite 8',
            shipping_city='Mumbai',
            shipping_state='Maharashtra',
            shipping_zip='400001',
            shipping_country='India',
            payment_status='PAID',
            payment_method='Razorpay Prepaid',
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
        return order

    def test_build_shiprocket_payload_maps_fields_and_inr(self):
        order = self._create_sample_order()
        payload = build_shiprocket_order_payload(order)

        self.assertEqual(payload['order_id'], 'LCK-202612-SRTEST')
        self.assertEqual(payload['pickup_location'], 'Luckjary Atelier')
        self.assertEqual(payload['channel_id'], 482910)
        self.assertEqual(payload['billing_customer_name'], 'Aarav')
        self.assertEqual(payload['billing_last_name'], 'Mehta')
        self.assertEqual(payload['billing_phone'], '9876543210')
        self.assertEqual(payload['billing_pincode'], '400001')
        self.assertEqual(payload['payment_method'], 'Prepaid')
        self.assertEqual(payload['sub_total'], 8000.0)
        self.assertEqual(payload['order_items'][0]['selling_price'], 8000.0)

    @patch('orders.shiprocket.requests.request')
    @patch('orders.shiprocket.requests.post')
    def test_sync_order_to_shiprocket_full_pipeline(self, mock_post, mock_request):
        order = self._create_sample_order()

        auth_resp = MagicMock(status_code=200, content=b'{"token": "sr-jwt-token"}')
        auth_resp.json.return_value = {'token': 'sr-jwt-token'}
        mock_post.return_value = auth_resp

        def fake_request(method, url, **kwargs):
            resp = MagicMock(status_code=200, content=b'{}')
            if url.endswith('/orders/create/adhoc'):
                resp.json.return_value = {
                    'order_id': 771122,
                    'shipment_id': 882233,
                    'status': 'NEW',
                }
            elif url.endswith('/courier/assign/awb'):
                resp.json.return_value = {
                    'awb_assign_status': 1,
                    'response': {
                        'data': {
                            'awb_code': 'SR-AWB-554433',
                            'courier_company_id': 51,
                            'courier_name': 'Delhivery Air',
                        }
                    },
                }
            elif url.endswith('/courier/generate/label'):
                resp.json.return_value = {
                    'label_created': 1,
                    'label_url': 'https://sr-cdn.shiprocket.in/labels/882233.pdf',
                }
            elif url.endswith('/courier/generate/pickup'):
                resp.json.return_value = {
                    'pickup_status': 1,
                    'response': {'pickup_scheduled_date': '2026-12-02 14:00:00'},
                }
            return resp

        mock_request.side_effect = fake_request

        result = sync_order_to_shiprocket(order)
        order.refresh_from_db()

        self.assertTrue(result['order_created'])
        self.assertTrue(result['awb_assigned'])
        self.assertTrue(result['label_generated'])
        self.assertTrue(result['pickup_scheduled'])
        self.assertEqual(order.shiprocket_order_id, '771122')
        self.assertEqual(order.shiprocket_shipment_id, '882233')
        self.assertEqual(order.shiprocket_awb_code, 'SR-AWB-554433')
        self.assertEqual(order.tracking_number, 'SR-AWB-554433')
        self.assertEqual(order.carrier, 'Delhivery Air')
        self.assertEqual(order.tracking_url, 'https://shiprocket.co/tracking/SR-AWB-554433')
        self.assertEqual(order.shiprocket_label_url, 'https://sr-cdn.shiprocket.in/labels/882233.pdf')
        self.assertEqual(order.shiprocket_pickup_scheduled_date, '2026-12-02 14:00:00')
        self.assertEqual(order.status, 'PROCESSING')
        self.assertGreaterEqual(order.status_updates.count(), 1)

    @patch('orders.views.sync_order_to_shiprocket')
    def test_checkout_triggers_auto_dispatch_and_handles_errors_gracefully(self, mock_sync):
        mock_sync.side_effect = ShiprocketError('Insufficient Shiprocket wallet balance')

        self.client.post(reverse('orders:add_to_cart', kwargs={'product_id': self.product.id}), {
            'quantity': 1,
        })
        resp = self.client.post(reverse('orders:checkout'), {
            'email': 'buyer@luckjary.com',
            'full_name': 'Rhea Kapoor',
            'phone': '9811223344',
            'street_address': '12 Linking Road',
            'city': 'Mumbai',
            'state_province': 'Maharashtra',
            'postal_code': '400050',
            'country': 'India',
        })
        self.assertEqual(resp.status_code, 302)
        order = Order.objects.get(email='buyer@luckjary.com')
        self.assertEqual(mock_sync.call_count, 1)
        self.assertIn('Insufficient Shiprocket wallet balance', order.shiprocket_last_error)

    def test_shiprocket_webhook_enforces_token_and_updates_status(self):
        order = self._create_sample_order()
        order.shiprocket_awb_code = 'AWB-WEBHOOK-99'
        order.tracking_number = 'AWB-WEBHOOK-99'
        order.save()

        webhook_url = reverse('orders:logistics_webhook')
        payload = {
            'awb': 'AWB-WEBHOOK-99',
            'order_id': order.order_number,
            'current_status': 'In Transit',
            'courier_name': 'Blue Dart Express',
            'scans': [
                {'activity': 'Arrived at Mumbai Hub', 'location': 'Mumbai, MH'}
            ],
        }

        # Missing/wrong token is rejected
        bad_resp = self.client.post(
            webhook_url,
            data=json.dumps(payload),
            content_type='application/json',
            HTTP_X_API_KEY='wrong-token',
        )
        self.assertEqual(bad_resp.status_code, 403)

        # GET health probe succeeds
        probe_resp = self.client.get(webhook_url)
        self.assertEqual(probe_resp.status_code, 200)
        self.assertEqual(probe_resp.json()['status'], 'ok')

        # Valid token with empty test payload returns 200 ok
        empty_resp = self.client.post(
            webhook_url,
            data='',
            content_type='application/json',
            HTTP_X_API_KEY='sr-webhook-secret-123',
        )
        self.assertEqual(empty_resp.status_code, 200)
        self.assertEqual(empty_resp.json()['status'], 'ok')

        # Valid token updates order status and creates milestone
        ok_resp = self.client.post(
            webhook_url,
            data=json.dumps(payload),
            content_type='application/json',
            HTTP_X_API_KEY='sr-webhook-secret-123',
        )
        self.assertEqual(ok_resp.status_code, 200)
        body = ok_resp.json()
        self.assertTrue(body['matched'])
        self.assertEqual(body['order_status'], 'SHIPPED')

        order.refresh_from_db()
        self.assertEqual(order.status, 'SHIPPED')
        self.assertEqual(order.carrier, 'Blue Dart Express')
        latest = order.status_updates.first()
        self.assertEqual(latest.title, 'In Transit')
        self.assertEqual(latest.location, 'Mumbai, MH')

    @patch('orders.views._execute_shiprocket_action')
    def test_staff_shiprocket_action_endpoint(self, mock_exec):
        order = self._create_sample_order()
        action_url = reverse('orders:shiprocket_order_action', kwargs={'order_number': order.order_number})

        # Anonymous redirected
        anon_resp = self.client.post(action_url, {'action': 'dispatch'})
        self.assertEqual(anon_resp.status_code, 302)

        # Staff AJAX POST succeeds
        mock_exec.return_value = {'awb_assigned': True}
        self.client.force_login(self.staff_user)
        staff_resp = self.client.post(
            action_url,
            {'action': 'dispatch'},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        self.assertEqual(staff_resp.status_code, 200)
        self.assertEqual(staff_resp.json()['status'], 'ok')
        mock_exec.assert_called_once_with(order, 'dispatch')


class SequentialInvoiceSeriesTests(TestCase):
    def test_sequential_order_and_invoice_series_and_view(self):
        from orders.models import Order, get_indian_financial_year_code
        import datetime

        fy = get_indian_financial_year_code(datetime.date.today())
        ym = datetime.datetime.now().strftime('%Y%m')

        o1 = Order.objects.create(
            email='shop1@example.com',
            full_name='Shop One',
            shipping_street='Main Rd',
            shipping_city='Mumbai',
            shipping_state='Maharashtra',
            shipping_zip='400001',
            total_amount='50.00',
        )
        o2 = Order.objects.create(
            email='shop2@example.com',
            full_name='Shop Two',
            shipping_street='Link Rd',
            shipping_city='Delhi',
            shipping_state='Delhi',
            shipping_zip='110005',
            total_amount='75.00',
        )
        self.assertEqual(o1.order_number, f"FXP-{ym}-0001")
        self.assertEqual(o2.order_number, f"FXP-{ym}-0002")
        self.assertEqual(o1.invoice_number, f"FXP/{fy}/0001")
        self.assertEqual(o2.invoice_number, f"FXP/{fy}/0002")

        resp = self.client.get(reverse('orders:order_invoice', kwargs={'order_number': o1.order_number}))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, o1.invoice_number)
        self.assertContains(resp, o1.order_number)
