from django.contrib.auth import get_user_model
from django.core import mail
from django.core.exceptions import PermissionDenied
from django.http import HttpResponse
from django.test import RequestFactory, TestCase
from django.urls import reverse

from . import services
from .models import Organizer
from .roles import get_organizer, organizer_required

User = get_user_model()
DATA = {"name": "EO Kediri", "phone": "081234567890", "description": "Penyelenggara konser."}


class OrganizerTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("budi", email="b@example.com", password="x")
        self.admin = User.objects.create_user("admin1", password="x", is_staff=True)

    def apply(self, **extra):
        self.client.force_login(self.user)
        return self.client.post(reverse("organizers:apply"), {**DATA, **extra})

    def review(self, status, note="", by=None):
        return services.review(Organizer.objects.get().pk, status, by or self.admin, note)

    def test_apply_creates_pending_and_cannot_self_approve(self):
        self.apply(status="approved")
        self.assertEqual(Organizer.objects.get().status, "pending")
        self.assertIsNone(get_organizer(self.user))

    def test_invalid_phone_is_rejected(self):
        self.apply(phone="abc")
        self.assertEqual(Organizer.objects.count(), 0)

    def test_approve_grants_role_and_sends_email(self):
        self.apply()
        with self.captureOnCommitCallbacks(execute=True):
            self.review("approved")
        self.assertEqual(get_organizer(self.user).name, "EO Kediri")
        self.assertEqual(mail.outbox[0].to, ["b@example.com"])

    def test_suspend_removes_role(self):
        self.apply()
        self.review("approved")
        self.review("suspended", "melanggar aturan")
        self.assertIsNone(get_organizer(self.user))

    def test_rules(self):
        self.apply()
        with self.assertRaises(services.OrganizerError):
            self.review("rejected")  # tanpa alasan
        with self.assertRaises(services.OrganizerError):
            self.review("approved", by=self.user)  # bukan admin
        with self.assertRaises(services.OrganizerError):
            self.review("suspended", "x")  # pending tidak bisa dibekukan

    def test_rejected_can_apply_again_but_pending_cannot_edit(self):
        self.apply()
        self.apply(name="Ganti Nama")
        self.assertEqual(Organizer.objects.get().name, "EO Kediri")
        self.review("rejected", "data kurang")
        self.apply(name="EO Baru")
        item = Organizer.objects.get()
        self.assertEqual((item.name, item.status, item.review_note), ("EO Baru", "pending", ""))

    def test_admin_pages_are_staff_only(self):
        self.apply()
        pk = Organizer.objects.get().pk
        url = reverse("panel:organizer_review", args=[pk])
        self.assertEqual(self.client.get(reverse("panel:organizer_list")).status_code, 403)
        self.assertEqual(self.client.post(url, {"status": "approved"}).status_code, 403)
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(reverse("panel:organizer_list")), "EO Kediri")
        self.client.post(url, {"status": "approved"})
        self.assertEqual(Organizer.objects.get().status, "approved")

    def test_organizer_required(self):
        view = organizer_required(lambda request: HttpResponse(request.organizer.name))
        request = RequestFactory().get("/")
        request.user = self.user
        with self.assertRaises(PermissionDenied):
            view(request)
        self.apply()
        self.review("approved")
        self.assertEqual(view(request).content, b"EO Kediri")
