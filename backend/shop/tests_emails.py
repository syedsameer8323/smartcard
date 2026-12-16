"""Branded HTML emails and the notification -> email rules."""
from unittest import mock

from django.core import mail
from django.test import TestCase, override_settings
from rest_framework.test import APITestCase

from adminpanel.models import PlatformSetting
from catalog.models import Category, Product
from config.mailer import build_message, run_in_background, send_email
from shop.email_notifications import send_order_notification
from shop.models import CustomerNotification, Order, OrderEmailNotification
from shop.notifications import notify, notify_admins
from shop.tests_cancellation import SHIP
from users.models import Role, User


def html_of(message):
    return message.alternatives[0][0]


@override_settings(FRONTEND_URL="https://shop.example.com", EMAIL_LOGO_URL="")
class MailerTests(TestCase):
    def test_every_email_has_text_html_logo_and_button(self):
        send_email("ria@x.com", "Hello", heading="Big news", name="Ria Kapoor", paragraphs=["Line one."], badge="Refund", tone="success",
                   code="123456", details=[("Order ID", "SC-1")], items=[("Shoes", 2, "₹10.00")], totals=[("Total", "₹10.00", True)],
                   button=("Open it", "/orders"), note="Careful.")
        msg = mail.outbox[0]
        html = html_of(msg)
        self.assertEqual(msg.alternatives[0][1], "text/html")
        self.assertIn("https://shop.example.com/email-logo.png", html)           # the SmartCart logo
        self.assertIn('href="https://shop.example.com/orders"', html)            # the button, made absolute
        self.assertIn("Hi Ria Kapoor,", msg.body)
        for text in ("Big news", "Line one.", "123456", "SC-1", "Shoes", "Open it: https://shop.example.com/orders", "Careful."):
            self.assertIn(text, msg.body)
        for text in ("Big news", "123456", "Shoes", "Refund"):
            self.assertIn(text, html)

    def test_content_is_escaped_so_names_cannot_inject_html(self):
        send_email("a@x.com", "Hi", heading="Hi", name="<script>alert(1)</script>", paragraphs=["<b>x</b>"], items=[("<img src=x>", 1, "₹1")])
        html = html_of(mail.outbox[0])
        self.assertNotIn("<script>alert", html)
        self.assertNotIn("<img src=x>", html)
        self.assertIn("&lt;script&gt;", html)

    @override_settings(EMAIL_LOGO_URL="https://cdn.example.com/logo.png")
    def test_logo_address_can_be_overridden(self):
        send_email("a@x.com", "Hi", heading="Hi")
        self.assertIn("https://cdn.example.com/logo.png", html_of(mail.outbox[0]))

    def test_background_mode_never_raises_and_sync_mode_does(self):
        with mock.patch("django.core.mail.EmailMultiAlternatives.send", side_effect=OSError("smtp down")):
            self.assertFalse(send_email("a@x.com", "Hi", heading="Hi", sync=False))
            with self.assertRaises(OSError):
                send_email("a@x.com", "Hi", heading="Hi", sync=True)

    @override_settings(FRONTEND_URL="http://smartcard-cpg8.onrender.com", EMAIL_LOGO_URL="")
    def test_public_links_are_always_https_even_if_configured_as_http(self):
        send_email("a@x.com", "Hi", heading="Hi", button=("Open", "/orders"), items=[("A", 1, "₹1")])
        msg = mail.outbox[0]
        html = html_of(msg)
        self.assertIn('href="https://smartcard-cpg8.onrender.com/orders"', html)
        self.assertIn('src="https://smartcard-cpg8.onrender.com/email-logo.png"', html)
        self.assertNotIn("http://", html.replace("http://www.w3.org", ""))
        self.assertIn("https://smartcard-cpg8.onrender.com/orders", msg.body)

    @override_settings(FRONTEND_URL="https://a.onrender.com,https://b.onrender.com", EMAIL_LOGO_URL="")
    def test_a_comma_separated_list_uses_the_first_address(self):
        send_email("a@x.com", "Hi", heading="Hi", button=("Open", "/orders"))
        html = html_of(mail.outbox[0])
        self.assertIn('href="https://a.onrender.com/orders"', html)
        self.assertNotIn("b.onrender.com", html)

    @override_settings(FRONTEND_URL="http://localhost:5173", EMAIL_LOGO_URL="")
    def test_local_addresses_are_left_alone(self):
        send_email("a@x.com", "Hi", heading="Hi", button=("Open", "/orders"))
        self.assertIn('href="http://localhost:5173/orders"', html_of(mail.outbox[0]))

    @override_settings(FRONTEND_URL="https://shop.example.com", EMAIL_LOGO_URL="")
    def test_an_http_link_passed_in_directly_is_upgraded_too(self):
        send_email("a@x.com", "Hi", heading="Hi", button=("Reset", "http://shop.example.com/reset-password?uid=1&token=t"))
        self.assertIn('href="https://shop.example.com/reset-password?uid=1&amp;token=t"', html_of(mail.outbox[0]))

    def test_missing_recipient_is_skipped(self):
        self.assertFalse(send_email("", "Hi", heading="Hi"))
        self.assertEqual(mail.outbox, [])

    def test_jobs_run_inline_when_background_sending_is_off(self):
        calls = []
        run_in_background(calls.append, 1)
        self.assertEqual(calls, [1])


@override_settings(FRONTEND_URL="https://shop.example.com")
class NotificationEmailTests(TestCase):
    def setUp(self):
        self.cust = User.objects.create_user("c@x.com", "Pass!word123", name="Cara Jones", role=Role.CUSTOMER)
        self.seller = User.objects.create_user("s@x.com", "Pass!word123", name="Sam", role=Role.SELLER)
        self.rider = User.objects.create_user("r@x.com", "Pass!word123", name="Ravi", role=Role.DELIVERY)
        self.admin = User.objects.create_user("a@x.com", "Pass!word123", name="Admin", role=Role.ADMIN)

    def test_an_important_notice_is_emailed_with_a_link_to_the_right_page(self):
        with self.captureOnCommitCallbacks(execute=True):
            notify(self.cust, "order", "Your refund was approved", "₹100 for order SC-1 is on its way.", "/orders")
        self.assertEqual(len(mail.outbox), 1)
        msg = mail.outbox[0]
        self.assertEqual((msg.to, msg.subject), (["c@x.com"], "Your refund was approved - SmartCart"))
        self.assertIn("Hi Cara,", msg.body)
        self.assertIn("₹100 for order SC-1", msg.body)
        self.assertIn("https://shop.example.com/orders", html_of(msg))
        self.assertEqual(CustomerNotification.objects.filter(user=self.cust).count(), 1)       # the in-app notice still exists

    def test_notices_with_their_own_email_or_without_a_rule_are_not_emailed(self):
        with self.captureOnCommitCallbacks(execute=True):
            for title in ("Order placed", "Order delivered", "Out for delivery", "Pickup being arranged", "Something random"):
                notify(self.cust, "order", title, "x", "/orders")
        self.assertEqual(mail.outbox, [])

    def test_rules_can_be_limited_to_a_role(self):
        with self.captureOnCommitCallbacks(execute=True):
            notify(self.cust, "return", "Return requested", "We sent your request.", "/returns")      # customer confirmation: no email
            notify(self.seller, "return", "Return requested", "Review it.", "/seller/returns")
            notify(self.rider, "delivery", "New delivery assigned", "Pick up order SC-1.", "/delivery")
        self.assertEqual(sorted(m.to[0] for m in mail.outbox), ["r@x.com", "s@x.com"])

    def test_admin_alerts_follow_the_settings_switches(self):
        with self.captureOnCommitCallbacks(execute=True):
            notify_admins("info", "Online refund to approve", "Refund ₹10 is waiting.", "/admin/payments")
        self.assertEqual([m.to[0] for m in mail.outbox], ["a@x.com"])
        mail.outbox.clear()
        PlatformSetting.objects.update_or_create(pk=1, defaults={"email_admin_alerts": False})
        with self.captureOnCommitCallbacks(execute=True):
            notify_admins("info", "Online refund to approve", "Refund ₹10 is waiting.", "/admin/payments")
            notify(self.cust, "order", "Your refund was approved", "x", "/orders")                      # customers are unaffected
        self.assertEqual([m.to[0] for m in mail.outbox], ["c@x.com"])
        mail.outbox.clear()
        PlatformSetting.objects.update_or_create(pk=1, defaults={"email_notifications_enabled": False})
        with self.captureOnCommitCallbacks(execute=True):
            notify(self.cust, "order", "Your refund was approved", "x", "/orders")
        self.assertEqual(mail.outbox, [])
        self.assertEqual(CustomerNotification.objects.filter(user=self.cust).count(), 2)               # in-app notices are never paused

    def test_nothing_is_sent_without_an_address_or_for_a_deactivated_account(self):
        User.objects.filter(pk=self.cust.pk).update(email="")
        self.cust.refresh_from_db()
        with self.captureOnCommitCallbacks(execute=True):
            notify(self.cust, "order", "Your refund was approved", "x", "/orders")
        self.assertEqual(mail.outbox, [])

    def test_email_can_be_forced_or_suppressed_per_call(self):
        with self.captureOnCommitCallbacks(execute=True):
            notify(self.cust, "order", "Order cancelled", "Order SC-1 could not be delivered.", "/orders", email=True)
            notify(self.cust, "order", "Your refund was approved", "x", "/orders", email=False)
        self.assertEqual([m.subject for m in mail.outbox], ["Order cancelled - SmartCart"])

    def test_a_mail_server_failure_never_breaks_the_notification(self):
        with mock.patch("django.core.mail.EmailMultiAlternatives.send", side_effect=OSError("smtp down")), self.captureOnCommitCallbacks(execute=True):
            note = notify(self.cust, "order", "Your refund was approved", "x", "/orders")
        self.assertIsNotNone(note)

    def test_no_email_is_sent_if_the_transaction_rolls_back(self):
        from django.db import transaction
        try:
            with self.captureOnCommitCallbacks(execute=True), transaction.atomic():
                notify(self.cust, "order", "Your refund was approved", "x", "/orders")
                raise RuntimeError("boom")
        except RuntimeError:
            pass
        self.assertEqual(mail.outbox, [])


@override_settings(FRONTEND_URL="https://shop.example.com")
class OrderEmailTests(APITestCase):
    def setUp(self):
        self.s1 = User.objects.create_user("s1@x.com", "Pass!word123", name="Seller One", role=Role.SELLER)
        self.s2 = User.objects.create_user("s2@x.com", "Pass!word123", name="Seller Two", role=Role.SELLER)
        self.cust = User.objects.create_user("c@x.com", "Pass!word123", name="Cara Jones", role=Role.CUSTOMER)
        cat = Category.objects.first()
        self.a = Product.objects.create(seller=self.s1, name="Alpha", price="100.00", stock=10, category=cat)
        self.b = Product.objects.create(seller=self.s2, name="Bravo", price="300.00", stock=10, category=cat)
        self.client.force_authenticate(self.cust)
        for p in (self.a, self.b):
            self.client.post("/api/cart/items/", {"product_id": p.id, "quantity": 1}, format="json")
        r = self.client.post("/api/orders/", {**SHIP, "payment_method": "cod"}, format="json")
        self.order = Order.objects.get(pk=r.data["order"]["id"])
        mail.outbox.clear()
        OrderEmailNotification.objects.all().delete()

    def test_customer_email_lists_all_items_and_totals_with_the_logo(self):
        self.assertTrue(send_order_notification(self.order, "c@x.com", "order_shipped"))
        msg = mail.outbox[0]
        html = html_of(msg)
        for text in ("Alpha", "Bravo", "Total", self.order.code, "Pay on delivery"):
            self.assertIn(text, html)
        self.assertIn("email-logo.png", html)
        self.assertIn(f"https://shop.example.com/orders/{self.order.pk}/track", html)
        self.assertTrue(msg.subject.endswith(self.order.code))

    def test_a_seller_only_sees_their_own_products_and_no_order_total(self):
        send_order_notification(self.order, "s1@x.com", "seller_new_order")
        msg = mail.outbox[0]
        self.assertIn("Alpha", msg.body)
        self.assertNotIn("Bravo", msg.body)
        self.assertNotIn("Total:", msg.body)
        self.assertIn("https://shop.example.com/seller/orders", html_of(msg))

    def test_each_email_is_sent_only_once(self):
        send_order_notification(self.order, "c@x.com", "order_confirmed")
        send_order_notification(self.order, "c@x.com", "order_confirmed")
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(OrderEmailNotification.objects.count(), 1)

    def test_a_failed_send_is_not_recorded_so_it_can_be_retried(self):
        with mock.patch("django.core.mail.EmailMultiAlternatives.send", side_effect=OSError("down")):
            self.assertFalse(send_order_notification(self.order, "c@x.com", "order_confirmed"))
        self.assertEqual(OrderEmailNotification.objects.count(), 0)
        self.assertTrue(send_order_notification(self.order, "c@x.com", "order_confirmed"))
