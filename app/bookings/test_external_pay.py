import threading
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from bookings import services
from bookings.models import Booking
from events.tests import make_event
from wallet import services as wallet_services
from wallet.models import Payment

User = get_user_model()
S = Booking.Status


def make_user(name):
    return User.objects.create_user(name, email=f"{name}@example.com", password="x")


def balance(user):
    return wallet_services.get_wallet(user).balance


@override_settings(PAYMENT_SIMULATION=True)
class ExternalPaymentTests(TestCase):
    def setUp(self):
        self.user = make_user("budi")
        self.event = make_event(price=50_000, capacity=10)
        self.client.force_login(self.user)
        self.booking = services.create_booking(self.user, self.event.pk, 1)

    def start(self, method="qris"):
        return services.start_payment(self.booking.pk, self.user, method)

    def status(self):
        self.booking.refresh_from_db()
        return self.booking.status

    def test_success_marks_booking_paid(self):
        wallet_services.confirm_payment(self.start().reference, True)
        self.assertEqual((self.status(), balance(self.user)), (S.PAID, 0))

    def test_failure_keeps_booking_and_allows_retry(self):
        first = self.start()
        wallet_services.confirm_payment(first.reference, False)
        self.assertEqual(self.status(), S.PENDING)
        self.assertNotEqual(self.start().pk, first.pk)

    def test_clicking_again_reuses_the_bill(self):
        self.assertEqual(self.start().pk, self.start().pk)

    def test_money_after_cancel_goes_to_wallet(self):
        payment = self.start()
        services.change_status(self.booking.pk, S.CANCELLED)
        wallet_services.confirm_payment(payment.reference, True)
        wallet_services.confirm_payment(payment.reference, True)
        self.assertEqual((self.status(), balance(self.user)), (S.CANCELLED, 50_000))

    def test_money_after_expiry_goes_to_wallet(self):
        payment = self.start()
        past = timezone.now() - timedelta(minutes=1)
        Booking.objects.filter(pk=self.booking.pk).update(expires_at=past)
        Payment.objects.filter(pk=payment.pk).update(expires_at=past)
        wallet_services.confirm_payment(payment.reference, True)
        self.assertEqual((self.status(), balance(self.user)), (S.PENDING, 50_000))

    def test_paying_two_bills_keeps_the_extra_money(self):
        qris, va = self.start("qris"), self.start("va")
        wallet_services.confirm_payment(qris.reference, True)
        wallet_services.confirm_payment(va.reference, True)
        self.assertEqual((self.status(), balance(self.user)), (S.PAID, 50_000))

    def test_checkout_to_simulation_to_paid(self):
        resp = self.client.post(reverse("bookings:checkout", args=[self.event.pk]), {
            "buyer_name": "Budi", "buyer_email": "b@example.com", "quantity": "2", "method": "va"})
        payment = Payment.objects.get()
        url = reverse("wallet:simulate", args=[payment.reference])
        self.assertRedirects(resp, url, fetch_redirect_response=False)
        resp = self.client.post(url, {"result": "success"})
        self.assertRedirects(resp, reverse("bookings:my_tickets"), fetch_redirect_response=False)
        self.assertEqual(Booking.objects.get(pk=payment.booking_id).status, S.PAID)

    def test_foreign_booking_and_wallet_method_are_refused(self):
        other = make_user("sari")
        with self.assertRaises(services.BookingError):
            services.start_payment(self.booking.pk, other, "qris")
        with self.assertRaises(services.BookingError):
            self.start("wallet")

    @override_settings(PAYMENT_SIMULATION=False)
    def test_simulation_off_hides_external_methods(self):
        page = self.client.get(reverse("bookings:checkout", args=[self.event.pk]))
        self.assertNotContains(page, 'value="qris"')
        self.client.post(reverse("bookings:pay", args=[self.booking.pk]), {"method": "qris"})
        self.assertEqual(Payment.objects.count(), 0)


class MixedPaymentConcurrencyTests(TransactionTestCase):
    def test_wallet_and_qris_at_the_same_time_lose_no_money(self):
        user = make_user("budi")
        wallet_services.topup(user, 50_000, "awal")
        event = make_event(price=50_000)
        booking = services.create_booking(user, event.pk, 1)
        ref = services.start_payment(booking.pk, user, "qris").reference
        jobs = [lambda: services.pay_with_wallet(booking.pk, user),
                lambda: wallet_services.confirm_payment(ref, True),
                lambda: wallet_services.confirm_payment(ref, True)]
        barrier = threading.Barrier(len(jobs))
        errors = []

        def work(job):
            try:
                barrier.wait(timeout=10)
                job()
            except services.BookingError:
                pass
            except Exception as exc:
                errors.append(repr(exc))
            finally:
                connection.close()

        threads = [threading.Thread(target=work, args=(j,)) for j in jobs]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=30)

        self.assertEqual(errors, [])
        booking.refresh_from_db()
        self.assertEqual(booking.status, S.PAID)
        # Sudah keluar 50.000 (QRIS) untuk satu tiket; saldo awal tidak boleh hilang.
        self.assertEqual(balance(user), 50_000)