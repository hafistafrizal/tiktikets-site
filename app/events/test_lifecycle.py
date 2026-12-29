from datetime import timedelta

from django.core.exceptions import ValidationError
from django.test import TestCase
from django.utils import timezone

from events.forms import DATETIME_LOCAL, EventForm
from events.models import Category, Event
from events.tests import make_event


class SalesStateTests(TestCase):
    def test_open_by_default(self):
        self.assertEqual(make_event().sales_state(), "open")

    def test_not_started_until_sale_start(self):
        event = make_event(sale_start=timezone.now() + timedelta(days=1))
        self.assertEqual(event.sales_state(), "not_started")
        self.assertEqual(event.sales_state(now=timezone.now() + timedelta(days=2)), "open")

    def test_closed_after_sale_end(self):
        event = make_event(days=7, sale_end=timezone.now() - timedelta(minutes=1))
        self.assertEqual(event.sales_state(), "closed")

    def test_started_event_is_not_sellable(self):
        self.assertEqual(make_event(days=-1).sales_state(), "started")

    def test_sold_out(self):
        event = make_event(capacity=2)
        Event.objects.filter(pk=event.pk).update(quota=0)
        event.refresh_from_db()
        self.assertEqual(event.sales_state(), "sold_out")

    def test_cancelled_wins_over_everything(self):
        event = make_event(days=-1, status=Event.Status.CANCELLED)
        self.assertEqual(event.sales_state(), "cancelled")

    def test_inactive_is_hidden(self):
        self.assertEqual(make_event(is_active=False).sales_state(), "hidden")

    def test_every_blocking_state_has_a_message(self):
        for state in ("cancelled", "hidden", "started", "not_started", "closed", "sold_out"):
            self.assertTrue(Event.SALES_MESSAGES[state], state)

    def test_lifecycle_label(self):
        self.assertEqual(make_event().lifecycle_label, "Terbit")
        self.assertEqual(make_event(title="B", is_active=False).lifecycle_label, "Draf")
        self.assertEqual(
            make_event(title="C", status=Event.Status.CANCELLED).lifecycle_label, "Dibatalkan"
        )


class SaleWindowValidationTests(TestCase):
    def errors_for(self, **fields):
        event = make_event(days=10)
        for name, value in fields.items():
            setattr(event, name, value)
        with self.assertRaises(ValidationError) as ctx:
            event.full_clean()
        return ctx.exception.message_dict

    def test_end_must_be_after_start(self):
        now = timezone.now()
        errors = self.errors_for(sale_start=now + timedelta(days=3), sale_end=now + timedelta(days=2))
        self.assertIn("sale_end", errors)

    def test_end_cannot_be_after_event_starts(self):
        errors = self.errors_for(sale_end=timezone.now() + timedelta(days=11))
        self.assertIn("sale_end", errors)

    def test_start_must_be_before_event(self):
        errors = self.errors_for(sale_start=timezone.now() + timedelta(days=11))
        self.assertIn("sale_start", errors)

    def test_valid_window_passes(self):
        event = make_event(days=10)
        event.sale_start = timezone.now() + timedelta(days=1)
        event.sale_end = timezone.now() + timedelta(days=5)
        event.full_clean()  # tidak boleh error

    def test_window_is_optional(self):
        make_event(days=10).full_clean()


class EventFormSaleWindowTests(TestCase):
    def data(self, **extra):
        category, _ = Category.objects.get_or_create(name="Konser")
        base = {
            "category": category.pk,
            "title": "Konser Form",
            "description": "",
            "location": "Surabaya",
            "event_date": (timezone.localtime() + timedelta(days=10)).strftime(DATETIME_LOCAL),
            "price": "100000",
            "capacity": "50",
            "poster_url": "",
            "is_active": "on",
        }
        base.update(extra)
        return base

    def local(self, days):
        return (timezone.localtime() + timedelta(days=days)).strftime(DATETIME_LOCAL)

    def test_sale_window_is_optional(self):
        form = EventForm(self.data())
        self.assertTrue(form.is_valid(), form.errors)
        event = form.save()
        self.assertIsNone(event.sale_start)
        self.assertIsNone(event.sale_end)

    def test_sale_window_is_saved(self):
        start, end = self.local(1), self.local(5)
        form = EventForm(self.data(sale_start=start, sale_end=end))
        self.assertTrue(form.is_valid(), form.errors)
        event = form.save()
        self.assertEqual(timezone.localtime(event.sale_start).strftime(DATETIME_LOCAL), start)
        self.assertEqual(timezone.localtime(event.sale_end).strftime(DATETIME_LOCAL), end)

    def test_invalid_window_is_rejected(self):
        form = EventForm(self.data(sale_start=self.local(5), sale_end=self.local(2)))
        self.assertFalse(form.is_valid())
        self.assertIn("sale_end", form.errors)

    def test_window_after_event_is_rejected(self):
        form = EventForm(self.data(sale_end=self.local(12)))
        self.assertFalse(form.is_valid())
        self.assertIn("sale_end", form.errors)

    def test_status_cannot_be_changed_through_the_form(self):
        form = EventForm(self.data(status="cancelled", cancel_reason="curang"))
        self.assertTrue(form.is_valid(), form.errors)
        event = form.save()
        self.assertEqual(event.status, Event.Status.PUBLISHED)
        self.assertEqual(event.cancel_reason, "")
