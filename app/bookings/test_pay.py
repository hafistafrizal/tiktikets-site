import threading
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core import mail
from django.db import connection
from django.test import TestCase, TransactionTestCase
from django.urls import reverse
from django.utils import timezone

from bookings import services
from bookings.models import Booking
from events.tests import make_event
from wallet import services as wallet_services
from wallet.models import Payment, WalletTransaction

User = get_user_model()
S = Booking.Status


def make_user(name, saldo=0):
    user = User.objects.create_user(name, email=f"{name}@example.com", password="x")
    if saldo:
        wallet_services.topup(user, saldo, f"awal-{name}")
    return user


def balance(user):
    return wallet_services.get_wallet(user).balance


class PayWithWalletTests(TestCase):
    def setUp(self):
        self.user = make_user("budi", 200_000)
        self.event = make_event(price=50_000, capacity=10)
        self.client.force_login(self.user)

    def checkout(self, **data):
        base = {"buyer_name": "Budi S", "buyer_email": "tiket@example.com", "quantity": "2", "method": "wallet"}
        base.update(data)
        return self.client.post(reverse("bookings:checkout", args=[self.event.pk]), base)

    def test_checkout_with_balance_is_paid_at_once(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.checkout()
        booking = Booking.objects.get()
        self.assertEqual((booking.status, booking.buyer_name), (S.PAID, "Budi S"))
        self.assertEqual(balance(self.user), 100_000)
        payment = Payment.objects.get()
        self.assertEqual((payment.method, payment.status, payment.amount), ("wallet", "success", 100_000))
        self.assertEqual({m.to[0] for m in mail.outbox}, {"tiket@example.com"})

    def test_insufficient_balance_keeps_pending_booking(self):
        self.event.price = 150_000
        self.event.save()
        resp = self.checkout()
        self.assertRedirects(resp, reverse("wallet:home"), fetch_redirect_response=False)
        self.assertEqual(Booking.objects.get().status, S.PENDING)
        self.assertEqual((balance(self.user), Payment.objects.count()), (200_000, 0))

    def test_paying_twice_charges_once(self):
        booking = services.create_booking(self.user, self.event.pk, 1)
        services.pay_with_wallet(booking.pk, self.user)
        services.pay_with_wallet(booking.pk, self.user)
        self.assertEqual((balance(self.user), Payment.objects.count()), (150_000, 1))

    def test_cannot_pay_cancelled_expired_or_foreign_booking(self):
        cancelled = services.create_booking(self.user, self.event.pk, 1)
        services.change_status(cancelled.pk, S.CANCELLED)
        expired = services.create_booking(self.user, self.event.pk, 1)
        Booking.objects.filter(pk=expired.pk).update(expires_at=timezone.now() - timedelta(minutes=1))
        other = services.create_booking(make_user("sari"), self.event.pk, 1)
        for pk in (cancelled.pk, expired.pk, other.pk):
            with self.assertRaises(services.BookingError):
                services.pay_with_wallet(pk, self.user)
        self.assertEqual(balance(self.user), 200_000)

    def test_free_event_needs_no_balance(self):
        free = make_event(price=0, title="Gratis")
        user = make_user("tanpa")
        booking = services.create_booking(user, free.pk, 1)
        self.assertEqual(services.pay_with_wallet(booking.pk, user).status, S.PAID)
        self.assertEqual(WalletTransaction.objects.filter(wallet__user=user).count(), 0)

    def test_bad_form_creates_nothing(self):
        for bad in ({"buyer_name": ""}, {"buyer_email": "salah"}, {"method": "gratis"}, {"quantity": "a"}):
            self.checkout(**bad)
        self.assertEqual(Booking.objects.count(), 0)

    def test_checkout_page_shows_balance(self):
        resp = self.client.get(reverse("bookings:checkout", args=[self.event.pk]))
        self.assertContains(resp, "Rp200.000")

    def test_pay_button_requires_post(self):
        booking = services.create_booking(self.user, self.event.pk, 1)
        url = reverse("bookings:pay", args=[booking.pk])
        self.assertEqual(self.client.get(url).status_code, 405)
        self.client.post(url)
        booking.refresh_from_db()
        self.assertEqual(booking.status, S.PAID)

    def test_wallet_cannot_be_used_to_top_up_itself(self):
        with self.assertRaises(wallet_services.WalletError):
            wallet_services.create_topup(self.user, 50_000, "wallet")


class PayConcurrencyTests(TransactionTestCase):
    def test_simultaneous_payments(self):
        user = make_user("budi", 100_000)
        event = make_event(price=100_000, capacity=10)
        first = services.create_booking(user, event.pk, 1)
        second = services.create_booking(user, event.pk, 1)
        jobs = [first.pk] * 3 + [second.pk] * 3
        barrier = threading.Barrier(len(jobs))
        errors = []

        def work(pk):
            try:
                barrier.wait(timeout=10)
                services.pay_with_wallet(pk, user)
            except services.BookingError:
                pass
            except Exception as exc:
                errors.append(repr(exc))
            finally:
                connection.close()

        threads = [threading.Thread(target=work, args=(pk,)) for pk in jobs]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=30)

        self.assertEqual(errors, [])
        self.assertEqual(balance(user), 0)
        self.assertEqual(Booking.objects.filter(status=S.PAID).count(), 1)
        self.assertEqual(Payment.objects.count(), 1)