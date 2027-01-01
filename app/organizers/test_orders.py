from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from bookings import services as booking_services
from events.tests import make_event

from .test_events import make_organizer

User = get_user_model()


class OrganizerDataIsolationTests(TestCase):
    def setUp(self):
        self.mine = make_organizer("budi")
        self.other = make_organizer("sari")
        buyer = User.objects.create_user("pembeli", email="p@example.com", password="x")
        self.event = make_event(title="Punya Budi", price=50_000, organizer=self.mine)
        foreign = make_event(title="Punya Sari", price=70_000, organizer=self.other)
        self.booking = booking_services.create_booking(buyer, self.event.pk, 2)
        booking_services.change_status(self.booking.pk, "paid")
        self.foreign = booking_services.create_booking(buyer, foreign.pk, 1)
        booking_services.change_status(self.foreign.pk, "paid")
        self.client.force_login(self.mine.user)

    def page(self, name, **params):
        return self.client.get(reverse(f"organizers:{name}"), params)

    def test_orders_report_and_csv_show_only_own_data(self):
        for name in ("orders", "report", "report_csv"):
            with self.subTest(page=name):
                resp = self.page(name)
                self.assertContains(resp, "Punya Budi")
                self.assertNotContains(resp, "Punya Sari")
        self.assertEqual(self.page("report").context["totals"]["paid_revenue"], 100_000)

    def test_verify_own_and_foreign_codes(self):
        self.assertContains(self.page("verify", code=self.booking.booking_code.lower()), "TIKET VALID")
        resp = self.page("verify", code=self.foreign.booking_code)
        self.assertContains(resp, "tidak ditemukan")
        self.assertNotContains(resp, "Punya Sari")

    def test_api_shows_only_own_data(self):
        events = self.client.get("/api/organizer/events").json()
        self.assertEqual([e["title"] for e in events["items"]], ["Punya Budi"])
        orders = self.client.get("/api/organizer/bookings").json()
        self.assertEqual([b["booking_code"] for b in orders["items"]], [self.booking.booking_code])
        report = self.client.get("/api/organizer/report").json()
        self.assertEqual((report["paid_tickets"], report["paid_revenue"]), (2, 100_000))

    def test_non_organizer_is_refused(self):
        self.client.force_login(User.objects.create_user("biasa", password="x"))
        for name in ("orders", "report", "report_csv", "verify"):
            self.assertEqual(self.page(name).status_code, 403)
        for path in ("events", "bookings", "report"):
            self.assertEqual(self.client.get(f"/api/organizer/{path}").status_code, 403)
        self.client.logout()
        self.assertEqual(self.client.get("/api/organizer/report").status_code, 401)