from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from . import services
from .models import Payment, WalletTransaction

User = get_user_model()


@override_settings(PAYMENT_SIMULATION=True)
class TopupTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("budi", password="x")
        self.client.force_login(self.user)

    def balance(self):
        return services.get_wallet(self.user).balance

    def new(self, amount=50_000, method="qris"):
        return services.create_topup(self.user, amount, method)

    def test_balance_changes_only_after_success(self):
        payment = self.new()
        self.assertEqual(self.balance(), 0)
        services.confirm_payment(payment.reference, True)
        self.assertEqual(self.balance(), 50_000)

    def test_confirming_twice_credits_once(self):
        payment = self.new()
        services.confirm_payment(payment.reference, True)
        services.confirm_payment(payment.reference, True)
        self.assertEqual((self.balance(), WalletTransaction.objects.count()), (50_000, 1))

    def test_failed_cannot_become_success(self):
        payment = self.new()
        services.confirm_payment(payment.reference, False)
        result = services.confirm_payment(payment.reference, True)
        self.assertEqual((result.status, self.balance()), ("failed", 0))

    def test_expired_is_not_credited(self):
        payment = self.new()
        Payment.objects.filter(pk=payment.pk).update(expires_at=timezone.now() - timedelta(minutes=1))
        result = services.confirm_payment(payment.reference, True)
        self.assertEqual((result.status, self.balance()), ("expired", 0))

    def test_bad_input_is_rejected(self):
        for amount, method in ((5_000, "qris"), (3_000_000, "qris"), (50_000, "tunai")):
            with self.assertRaises(services.WalletError):
                self.new(amount, method)
        self.client.post(reverse("wallet:home"), {"amount": "abc", "method": "qris"})
        self.assertEqual(Payment.objects.count(), 0)

    def test_full_flow_in_browser_for_each_method(self):
        for method, text in (("qris", "data:image/svg+xml"), ("va", "8808"), ("ewallet", "E-Wallet")):
            resp = self.client.post(reverse("wallet:home"), {"amount": "20000", "method": method})
            self.assertContains(self.client.get(resp["Location"]), text)
            self.client.post(resp["Location"], {"result": "success"})
        self.assertEqual(self.balance(), 60_000)
        self.assertContains(self.client.get(reverse("wallet:home")), "Rp60.000")

    def test_other_users_payment_is_hidden(self):
        payment = self.new()
        self.client.force_login(User.objects.create_user("sari", password="x"))
        url = reverse("wallet:simulate", args=[payment.reference])
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.post(url, {"result": "success"}).status_code, 404)
        self.assertEqual(self.balance(), 0)

    def test_login_required(self):
        self.client.logout()
        self.assertEqual(self.client.get(reverse("wallet:home")).status_code, 302)

    @override_settings(PAYMENT_SIMULATION=False)
    def test_simulation_off_blocks_free_money(self):
        payment = self.new()
        url = reverse("wallet:simulate", args=[payment.reference])
        self.assertEqual(self.client.post(url, {"result": "success"}).status_code, 404)
        resp = self.client.post(reverse("wallet:home"), {"amount": "20000", "method": "qris"})
        self.assertEqual((resp.status_code, self.balance()), (404, 0))