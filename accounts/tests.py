from django.test import TestCase, Client
from django.core import mail
from django.core.cache import cache
from django.urls import reverse
from django.utils import timezone
import datetime
import re
from .models import CustomUser, Address
from orders.models import Order

class UserAuthenticationTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.user = CustomUser.objects.create_user(
            username='lady_eleanor',
            email='eleanor@luckjary.com',
            password='Password123!',
            first_name='Eleanor',
            last_name='Vance',
            is_email_verified=True
        )

    def test_registration_generates_verification_token(self):
        response = self.client.post(reverse('accounts:register'), {
            'first_name': 'Sophia',
            'last_name': 'Loren',
            'email': 'sophia.loren@luxury.com',
            'password': 'LuxurySecret2026!',
            'password_confirm': 'LuxurySecret2026!',
            'newsletter': 'on'
        })
        self.assertEqual(response.status_code, 302)
        
        new_user = CustomUser.objects.get(email='sophia.loren@luxury.com')
        self.assertFalse(new_user.is_email_verified)
        self.assertIsNotNone(new_user.email_verification_token)

        # Test verification link
        verify_url = reverse('accounts:verify_email', kwargs={'token': new_user.email_verification_token})
        verify_resp = self.client.get(verify_url)
        self.assertEqual(verify_resp.status_code, 200)

        new_user.refresh_from_db()
        self.assertTrue(new_user.is_email_verified)
        self.assertIsNone(new_user.email_verification_token)

    def test_user_login_and_profile_access(self):
        login_resp = self.client.post(reverse('accounts:login'), {
            'email': 'eleanor@luckjary.com',
            'password': 'Password123!'
        })
        self.assertEqual(login_resp.status_code, 302)

        profile_resp = self.client.get(reverse('accounts:profile'))
        self.assertEqual(profile_resp.status_code, 200)
        self.assertContains(profile_resp, 'Eleanor Vance')

    def test_saved_address_management(self):
        self.client.force_login(self.user)
        # Add Address
        resp = self.client.post(reverse('accounts:addresses'), {
            'action': 'add',
            'full_name': 'Eleanor Vance',
            'phone_number': '+1 212 555 0199',
            'street_address': '740 Park Ave',
            'apartment_suite': '18B',
            'city': 'New York',
            'state_province': 'NY',
            'postal_code': '10021',
            'country': 'United States',
            'is_default': 'on'
        })
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(Address.objects.filter(user=self.user).count(), 1)
        addr = Address.objects.filter(user=self.user).first()
        self.assertTrue(addr.is_default)

    def test_guest_post_purchase_account_creation(self):
        # Create a guest order
        order = Order.objects.create(
            order_number='LCK-202611-GUEST01',
            email='guest.shopper@example.com',
            full_name='Charlotte Dupré',
            phone='+1 415 882 9901',
            shipping_street='1000 California St',
            shipping_city='San Francisco',
            shipping_state='CA',
            shipping_zip='94108',
            subtotal=1650.00,
            total_amount=1650.00
        )
        self.assertIsNone(order.user)

        # Convert to full account
        convert_url = reverse('accounts:guest_convert', kwargs={'order_number': order.order_number})
        resp = self.client.post(convert_url, {
            'password': 'GuestPassword2026!',
            'password_confirm': 'GuestPassword2026!'
        })
        self.assertEqual(resp.status_code, 302)

        created_user = CustomUser.objects.get(email='guest.shopper@example.com')
        self.assertTrue(created_user.is_email_verified)
        order.refresh_from_db()
        self.assertEqual(order.user, created_user)

    def test_login_has_no_demo_box_and_prevents_open_redirect(self):
        login_page = self.client.get(reverse('accounts:login'))
        self.assertEqual(login_page.status_code, 200)
        self.assertNotContains(login_page, 'Demo Accounts Available')
        self.assertNotContains(login_page, 'admin12345')
        self.assertContains(login_page, reverse('accounts:password_reset'))

        resp = self.client.post(reverse('accounts:login'), {
            'email': 'eleanor@luckjary.com',
            'password': 'Password123!',
            'next': 'https://evil.example.com/phish',
        })
        self.assertRedirects(resp, reverse('accounts:profile'))

    def test_profile_update_and_password_change(self):
        self.client.force_login(self.user)
        resp = self.client.post(reverse('accounts:profile'), {
            'action': 'update_profile',
            'first_name': 'Eleanor-Updated',
            'last_name': 'Sterling',
            'phone_number': '+91 9876543210',
        })
        self.assertRedirects(resp, reverse('accounts:profile'))
        self.user.refresh_from_db()
        self.assertEqual(self.user.first_name, 'Eleanor-Updated')
        self.assertEqual(self.user.last_name, 'Sterling')
        self.assertEqual(self.user.phone_number, '+91 9876543210')
        self.assertFalse(self.user.newsletter_subscribed)

        pw_resp = self.client.post(reverse('accounts:password_change'), {
            'old_password': 'Password123!',
            'new_password1': 'NewSecurePass2026!',
            'new_password2': 'NewSecurePass2026!',
        })
        self.assertRedirects(pw_resp, reverse('accounts:profile'))
        self.client.logout()

        relogin = self.client.post(reverse('accounts:login'), {
            'email': 'eleanor@luckjary.com',
            'password': 'NewSecurePass2026!',
        })
        self.assertRedirects(relogin, reverse('accounts:profile'))

    def test_password_reset_flow_end_to_end(self):
        mail.outbox.clear()
        reset_resp = self.client.post(reverse('accounts:password_reset'), {
            'email': 'eleanor@luckjary.com',
        })
        self.assertRedirects(reset_resp, reverse('accounts:password_reset_done'))
        self.assertEqual(len(mail.outbox), 1)

        body = mail.outbox[0].body
        match = re.search(r'/accounts/password-reset/[^/\s]+/[^/\s]+/', body)
        self.assertIsNotNone(match)

        confirm_url = match.group(0)
        get_confirm = self.client.get(confirm_url, follow=True)
        self.assertEqual(get_confirm.status_code, 200)

        post_confirm = self.client.post(get_confirm.request['PATH_INFO'], {
            'new_password1': 'ResetPass2026!',
            'new_password2': 'ResetPass2026!',
        })
        self.assertRedirects(post_confirm, reverse('accounts:password_reset_complete'))

        login_resp = self.client.post(reverse('accounts:login'), {
            'email': 'eleanor@luckjary.com',
            'password': 'ResetPass2026!',
        })
        self.assertRedirects(login_resp, reverse('accounts:profile'))

    def test_verification_expiry_and_resend_without_demo_link(self):
        cache.clear()
        mail.outbox.clear()
        reg_resp = self.client.post(reverse('accounts:register'), {
            'first_name': 'Aria',
            'last_name': 'Sen',
            'email': 'aria.sen@example.com',
            'password': 'StrongPassword2026!',
            'password_confirm': 'StrongPassword2026!',
        })
        self.assertRedirects(reg_resp, reverse('accounts:verify_email_sent'))
        self.assertEqual(len(mail.outbox), 1)

        sent_page = self.client.get(reverse('accounts:verify_email_sent'))
        self.assertNotContains(sent_page, 'Immediate Verification Link')
        self.assertNotContains(sent_page, 'Verify Email Now')

        new_user = CustomUser.objects.get(email='aria.sen@example.com')
        old_token = new_user.email_verification_token
        new_user.verification_token_created_at = timezone.now() - datetime.timedelta(hours=72)
        new_user.save(update_fields=['verification_token_created_at'])

        expired_resp = self.client.get(reverse('accounts:verify_email', kwargs={'token': old_token}))
        self.assertEqual(expired_resp.status_code, 200)
        self.assertContains(expired_resp, 'Link Invalid or Expired')
        new_user.refresh_from_db()
        self.assertFalse(new_user.is_email_verified)

        resend_resp = self.client.post(reverse('accounts:resend_verification'), {
            'email': 'aria.sen@example.com',
        })
        self.assertRedirects(resend_resp, reverse('accounts:verify_email_sent'))
        self.assertEqual(len(mail.outbox), 2)

    def test_address_edit_and_set_default(self):
        self.client.force_login(self.user)
        a1 = Address.objects.create(
            user=self.user,
            full_name='Addr One',
            phone_number='9811111111',
            street_address='10 MG Road',
            city='Mumbai',
            state_province='MH',
            postal_code='400001',
            country='India',
            is_default=True,
        )
        a2 = Address.objects.create(
            user=self.user,
            full_name='Addr Two',
            phone_number='9822222222',
            street_address='20 Park Street',
            city='Kolkata',
            state_province='WB',
            postal_code='700016',
            country='India',
            is_default=False,
        )

        self.client.post(reverse('accounts:addresses'), {
            'action': 'set_default',
            'address_id': a2.id,
        })
        a1.refresh_from_db()
        a2.refresh_from_db()
        self.assertFalse(a1.is_default)
        self.assertTrue(a2.is_default)

        self.client.post(reverse('accounts:addresses'), {
            'action': 'edit',
            'address_id': a2.id,
            'full_name': 'Addr Two Edited',
            'phone_number': '9833333333',
            'street_address': '25 Park Street',
            'city': 'Kolkata',
            'state_province': 'WB',
            'postal_code': '700016',
            'country': 'India',
            'is_default': 'on',
        })
        a2.refresh_from_db()
        self.assertEqual(a2.full_name, 'Addr Two Edited')
        self.assertEqual(a2.street_address, '25 Park Street')
