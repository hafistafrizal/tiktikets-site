import json
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.utils import timezone

from bookings import services
from events.models import Event
from events.tests import make_event

User = get_user_model()


class EventLifecycleApiTests(TestCase):
    def get(self, path, **params):
        return self.client.get(path, params)

    def test_list_excludes_cancelled_events(self):
        make_event(title="Tampil")
        cancelled = make_event(title="Batal")
        services.cancel_event(cancelled.pk, "x")
        titles = [e["title"] for e in self.get("/api/events").json()["items"]]
        self.assertEqual(titles, ["Tampil"])

    def test_cancelled_event_detail_explains_why(self):
        event = make_event(title="Batal")
        services.cancel_event(event.pk, "Cuaca buruk")
        data = self.get(f"/api/events/{event.pk}").json()
        self.assertEqual(data["status"], "cancelled")
        self.assertEqual(data["sales_state"], "cancelled")
        self.assertEqual(data["cancel_reason"], "Cuaca buruk")
        self.assertIsNotNone(data["cancelled_at"])

    def test_sales_state_values(self):
        now = timezone.now()
        cases = {
            "open": make_event(title="A"),
            "not_started": make_event(title="B", sale_start=now + timedelta(days=1)),
            "closed": make_event(title="C", sale_end=now - timedelta(minutes=1)),
            "started": make_event(title="D", days=-1),
        }
        sold_out = make_event(title="E", capacity=2)
        Event.objects.filter(pk=sold_out.pk).update(quota=0)
        cases["sold_out"] = sold_out
        for expected, event in cases.items():
            with self.subTest(state=expected):
                data = self.get(f"/api/events/{event.pk}").json()
                self.assertEqual(data["sales_state"], expected)
                self.assertEqual(data["status"], "published")

    def test_sale_window_is_exposed(self):
        now = timezone.now()
        event = make_event(sale_start=now + timedelta(days=1), sale_end=now + timedelta(days=3))
        data = self.get(f"/api/events/{event.pk}").json()
        self.assertIsNotNone(data["sale_start"])
        self.assertIsNotNone(data["sale_end"])
        self.assertIsNone(self.get(f"/api/events/{make_event(title='Z').pk}").json()["sale_start"])


class BookingBlockedByLifecycleTests(TestCase):
    def setUp(self):
        self.client = Client(enforce_csrf_checks=True)
        self.user = User.objects.create_user("budi", email="b@example.com", password="x")
        self.client.force_login(self.user)

    def order(self, event):
        token = self.client.get("/api/auth/csrf").json()["csrf_token"]
        return self.client.post(
            "/api/bookings",
            data=json.dumps({"event_id": event.pk, "quantity": 1}),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=token,
        )

    def test_cancelled_event(self):
        event = make_event()
        services.cancel_event(event.pk, "x")
        resp = self.order(event)
        self.assertEqual(resp.status_code, 400)
        self.assertIn("dibatalkan", resp.json()["detail"])

    def test_sale_not_started(self):
        event = make_event(sale_start=timezone.now() + timedelta(days=1))
        resp = self.order(event)
        self.assertEqual(resp.status_code, 400)
        self.assertIn("belum dibuka", resp.json()["detail"])

    def test_inside_window(self):
        event = make_event(sale_start=timezone.now() - timedelta(days=1))
        self.assertEqual(self.order(event).status_code, 201)
