import json

from django.contrib.auth import get_user_model
from django.core import mail
from django.db import connection
from django.test import Client, TestCase
from django.test.utils import CaptureQueriesContext

from bookings import services
from bookings.models import Booking
from events.tests import make_event

User = get_user_model()
S = Booking.Status


class BookingApiTests(TestCase):
    def setUp(self):
        # Klien yang benar-benar memeriksa CSRF, seperti browser.
        self.client = Client(enforce_csrf_checks=True)
        self.user = User.objects.create_user("budi", email="budi@example.com", password="x")
        self.other = User.objects.create_user("sari", email="sari@example.com", password="x")
        self.event = make_event(capacity=10, price=100000, title="Konser API")

    # --- alat bantu ---
    def login(self, user=None):
        self.client.force_login(user or self.user)

    def token(self):
        return self.client.get("/api/auth/csrf").json()["csrf_token"]

    def post(self, path, data=None, token="auto"):
        """token='auto': ambil token dulu. token=None: tanpa header."""
        headers = {}
        if token == "auto":
            token = self.token()
        if token:
            headers["HTTP_X_CSRFTOKEN"] = token
        return self.client.post(
            path, data=json.dumps(data or {}), content_type="application/json", **headers
        )

    def order(self, qty=1, event=None):
        return self.post("/api/bookings", {"event_id": (event or self.event).pk, "quantity": qty})

    def quota(self):
        self.event.refresh_from_db()
        return self.event.quota

    def book(self, qty=2, user=None):
        return services.create_booking(user or self.user, self.event.pk, qty)

    # --- harus login ---
    def test_everything_requires_login(self):
        booking = self.book(1, user=self.other)
        for path in ("/api/bookings", f"/api/bookings/{booking.pk}"):
            with self.subTest(get=path):
                self.assertEqual(self.client.get(path).status_code, 401)
        self.assertEqual(self.order().status_code, 401)
        self.assertEqual(self.post(f"/api/bookings/{booking.pk}/cancel").status_code, 401)
        self.assertEqual(self.quota(), 9)  # tidak berubah oleh permintaan tanpa login

    # --- buat pesanan ---
    def test_create_booking(self):
        self.login()
        resp = self.order(qty=2)
        self.assertEqual(resp.status_code, 201)
        data = resp.json()
        self.assertEqual(data["status"], "pending")
        self.assertEqual(data["status_label"], "Menunggu pembayaran")
        self.assertEqual(data["quantity"], 2)
        self.assertEqual(data["unit_price"], 100000)
        self.assertEqual(data["total_price"], 200000)
        self.assertIsInstance(data["total_price"], int)
        self.assertTrue(data["booking_code"].startswith("TKT-"))
        self.assertIsNotNone(data["expires_at"])
        self.assertFalse(data["is_expired"])
        self.assertEqual(data["event"]["title"], "Konser API")
        self.assertEqual(self.quota(), 8)
        self.assertEqual(Booking.objects.get(pk=data["id"]).user, self.user)

    def test_create_requires_csrf(self):
        self.login()
        resp = self.post(
            "/api/bookings", {"event_id": self.event.pk, "quantity": 2}, token=None
        )
        self.assertEqual(resp.status_code, 403)
        self.assertEqual(Booking.objects.count(), 0)
        self.assertEqual(self.quota(), 10)

    def test_create_rejects_invalid_quantity(self):
        self.login()
        for qty in (0, -1, 6, 999):
            with self.subTest(qty=qty):
                resp = self.order(qty=qty)
                self.assertEqual(resp.status_code, 400)
                self.assertTrue(resp.json()["detail"])
        self.assertEqual(Booking.objects.count(), 0)
        self.assertEqual(self.quota(), 10)

    def test_create_rejects_non_numeric_quantity(self):
        self.login()
        resp = self.post("/api/bookings", {"event_id": self.event.pk, "quantity": "abc"})
        self.assertEqual(resp.status_code, 422)

    def test_create_insufficient_quota(self):
        small = make_event(capacity=2, title="Kecil")
        self.login()
        resp = self.order(qty=3, event=small)
        self.assertEqual(resp.status_code, 400)
        self.assertIn("kuota", resp.json()["detail"].lower())
        small.refresh_from_db()
        self.assertEqual(small.quota, 2)

    def test_create_for_unavailable_events(self):
        inactive = make_event(title="Mati", is_active=False)
        past = make_event(title="Lewat", days=-1)
        self.login()
        self.assertEqual(self.order(event=inactive).status_code, 404)
        self.assertEqual(
            self.post("/api/bookings", {"event_id": 999999, "quantity": 1}).status_code, 404
        )
        self.assertEqual(self.order(event=past).status_code, 400)

    def test_last_ticket_cannot_be_sold_twice(self):
        one = make_event(capacity=1, title="Satu")
        self.login(self.user)
        self.assertEqual(self.order(event=one).status_code, 201)
        self.login(self.other)
        self.assertEqual(self.order(event=one).status_code, 400)
        one.refresh_from_db()
        self.assertEqual(one.quota, 0)

    # --- daftar dan detail ---
    def test_list_shows_only_own_bookings_newest_first(self):
        first = self.book(1)
        second = self.book(2)
        theirs = self.book(1, user=self.other)
        self.login()
        data = self.client.get("/api/bookings").json()
        self.assertEqual(data["count"], 2)
        ids = [b["id"] for b in data["items"]]
        self.assertEqual(ids, [second.pk, first.pk])
        self.assertNotIn(theirs.pk, ids)

    def test_staff_sees_only_own_bookings(self):
        staff = User.objects.create_user("admin1", email="a@example.com", password="x", is_staff=True)
        self.book(1)
        self.login(staff)
        self.assertEqual(self.client.get("/api/bookings").json()["count"], 0)

    def test_list_status_filter_and_pagination(self):
        paid = self.book(1)
        services.change_status(paid.pk, S.PAID)
        self.book(1)
        self.book(1)
        self.login()
        self.assertEqual(self.client.get("/api/bookings", {"status": "paid"}).json()["count"], 1)
        self.assertEqual(self.client.get("/api/bookings", {"status": "pending"}).json()["count"], 2)
        self.assertEqual(self.client.get("/api/bookings", {"status": "salah"}).status_code, 422)
        page = self.client.get("/api/bookings", {"page_size": 2}).json()
        self.assertEqual((page["count"], len(page["items"])), (3, 2))

    def test_list_query_count_does_not_grow(self):
        self.book(1)
        self.login()
        with CaptureQueriesContext(connection) as one:
            self.client.get("/api/bookings")
        for _ in range(4):
            self.book(1)
        with CaptureQueriesContext(connection) as many:
            self.client.get("/api/bookings")
        self.assertEqual(len(one), len(many))

    def test_detail_own_and_others(self):
        mine = self.book(1)
        theirs = self.book(1, user=self.other)
        self.login()
        resp = self.client.get(f"/api/bookings/{mine.pk}")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["booking_code"], mine.booking_code)
        for pk in (theirs.pk, 999999):
            with self.subTest(pk=pk):
                self.assertEqual(self.client.get(f"/api/bookings/{pk}").status_code, 404)

    # --- batalkan ---
    def test_cancel_own_pending_booking(self):
        self.login()
        booking_id = self.order(qty=3).json()["id"]
        self.assertEqual(self.quota(), 7)
        resp = self.post(f"/api/bookings/{booking_id}/cancel")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["status"], "cancelled")
        self.assertIsNotNone(data["cancelled_at"])
        self.assertEqual(self.quota(), 10)

    def test_double_cancel_restores_quota_once(self):
        self.login()
        booking_id = self.order(qty=3).json()["id"]
        self.assertEqual(self.post(f"/api/bookings/{booking_id}/cancel").status_code, 200)
        resp = self.post(f"/api/bookings/{booking_id}/cancel")
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(self.quota(), 10)

    def test_cannot_cancel_paid_booking(self):
        booking = self.book(2)
        services.change_status(booking.pk, S.PAID)
        self.login()
        resp = self.post(f"/api/bookings/{booking.pk}/cancel")
        self.assertEqual(resp.status_code, 400)
        booking.refresh_from_db()
        self.assertEqual(booking.status, S.PAID)
        self.assertEqual(self.quota(), 8)

    def test_cannot_cancel_someone_elses_booking(self):
        theirs = self.book(2, user=self.other)
        self.login()
        self.assertEqual(self.post(f"/api/bookings/{theirs.pk}/cancel").status_code, 404)
        theirs.refresh_from_db()
        self.assertEqual(theirs.status, S.PENDING)
        self.assertEqual(self.quota(), 8)

    def test_cancel_requires_csrf(self):
        booking = self.book(2)
        self.login()
        resp = self.post(f"/api/bookings/{booking.pk}/cancel", token=None)
        self.assertEqual(resp.status_code, 403)
        booking.refresh_from_db()
        self.assertEqual(booking.status, S.PENDING)

    # --- email dan dokumentasi ---
    def test_api_booking_and_cancel_send_emails(self):
        self.login()
        with self.captureOnCommitCallbacks(execute=True):
            resp = self.order(qty=1)
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn(resp.json()["booking_code"], mail.outbox[0].subject)
        mail.outbox.clear()
        with self.captureOnCommitCallbacks(execute=True):
            self.post(f"/api/bookings/{resp.json()['id']}/cancel")
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("dibatalkan", mail.outbox[0].subject)

    def test_booking_endpoints_are_documented(self):
        paths = self.client.get("/api/openapi.json").json()["paths"]
        for path in ("/api/bookings", "/api/bookings/{booking_id}", "/api/bookings/{booking_id}/cancel"):
            self.assertIn(path, paths)