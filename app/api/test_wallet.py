import json

from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings

from events.tests import make_event

User = get_user_model()


@override_settings(PAYMENT_SIMULATION=True)
class WalletApiTests(TestCase):
    def setUp(self):
        self.client = Client(enforce_csrf_checks=True)
        self.user = User.objects.create_user("budi", email="budi@example.com", password="x")
        self.client.force_login(self.user)
        self.event = make_event(price=40_000, days=10)

    def post(self, path, data, token=True):
        headers = {}
        if token:
            headers["HTTP_X_CSRFTOKEN"] = self.client.get("/api/auth/csrf").json()["csrf_token"]
        return self.client.post(path, json.dumps(data), content_type="application/json", **headers)

    def get(self, path):
        return self.client.get(path).json()

    def topup(self, amount=100_000):
        ref = self.post("/api/wallet/topup", {"amount": amount, "method": "qris"}).json()["reference"]
        return self.post(f"/api/payments/{ref}/simulate", {"success": True}).json()

    def order(self):
        return self.post("/api/bookings", {"event_id": self.event.pk, "quantity": 1}).json()["id"]

    def test_topup_updates_balance_and_history(self):
        self.assertTrue(self.topup()["credited_to_wallet"])
        self.assertEqual(self.get("/api/wallet"), {"balance": 100_000})
        self.assertEqual(self.get("/api/wallet/transactions")["count"], 1)

    def test_pay_with_balance_then_cancel_refunds(self):
        self.topup()
        booking = self.order()
        data = self.post(f"/api/bookings/{booking}/pay", {"method": "wallet"}).json()
        self.assertEqual((data["booking"]["status"], data["payment_reference"]), ("paid", None))
        self.assertEqual(self.get("/api/wallet")["balance"], 60_000)
        self.post(f"/api/bookings/{booking}/cancel", {})
        self.assertEqual(self.get("/api/wallet")["balance"], 100_000)

    def test_pay_with_qris(self):
        booking = self.order()
        ref = self.post(f"/api/bookings/{booking}/pay", {"method": "qris"}).json()["payment_reference"]
        self.assertEqual(self.get(f"/api/payments/{ref}")["status"], "pending")
        result = self.post(f"/api/payments/{ref}/simulate", {"success": True}).json()
        self.assertEqual((result["status"], result["credited_to_wallet"]), ("success", False))
        self.assertEqual(self.get(f"/api/bookings/{booking}")["status"], "paid")

    def test_errors(self):
        booking = self.order()
        resp = self.post(f"/api/bookings/{booking}/pay", {"method": "wallet"})
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(self.post("/api/wallet/topup", {"amount": 5, "method": "va"}).status_code, 400)
        self.assertEqual(self.post("/api/wallet/topup", {"amount": 20_000, "method": "wallet"}).status_code, 422)
        bad = self.post("/api/bookings", {"event_id": self.event.pk, "quantity": 1, "buyer_email": "x"})
        self.assertEqual(bad.status_code, 400)

    def test_buyer_data_is_saved(self):
        data = self.post("/api/bookings", {"event_id": self.event.pk, "quantity": 1,
                         "buyer_name": "Budi S", "buyer_email": "t@example.com"}).json()
        self.assertEqual((data["buyer_name"], data["buyer_email"]), ("Budi S", "t@example.com"))

    def test_other_users_are_blocked(self):
        booking = self.order()
        ref = self.post(f"/api/bookings/{booking}/pay", {"method": "va"}).json()["payment_reference"]
        self.client.force_login(User.objects.create_user("sari", password="x"))
        self.assertEqual(self.client.get(f"/api/payments/{ref}").status_code, 404)
        self.assertEqual(self.post(f"/api/payments/{ref}/simulate", {"success": True}).status_code, 404)
        self.assertEqual(self.post(f"/api/bookings/{booking}/pay", {"method": "wallet"}).status_code, 404)

    def test_login_and_csrf_required(self):
        data = {"amount": 20_000, "method": "qris"}
        self.assertEqual(self.post("/api/wallet/topup", data, token=False).status_code, 403)
        self.client.logout()
        self.assertEqual(self.client.get("/api/wallet").status_code, 401)

    @override_settings(PAYMENT_SIMULATION=False)
    def test_simulation_off(self):
        resp = self.post("/api/wallet/topup", {"amount": 20_000, "method": "qris"})
        self.assertEqual(resp.status_code, 404)
        booking = self.order()
        self.assertEqual(self.post(f"/api/bookings/{booking}/pay", {"method": "qris"}).status_code, 400)
