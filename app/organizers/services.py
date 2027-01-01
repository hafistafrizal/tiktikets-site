import logging

from django.core.mail import send_mail
from django.db import transaction
from django.utils import timezone

from .models import Organizer

logger = logging.getLogger(__name__)
S = Organizer.Status

ALLOWED = {
    S.PENDING: {S.APPROVED, S.REJECTED},
    S.APPROVED: {S.SUSPENDED},
    S.SUSPENDED: {S.APPROVED},
}


class OrganizerError(Exception):
    """Pesannya aman ditampilkan ke pengguna."""


def _notify(email, name, label, note):
    body = f"Halo,\n\nStatus penyelenggara \"{name}\": {label}.\n"
    if note:
        body += f"Catatan: {note}\n"
    try:
        send_mail("[TiketKu] Status penyelenggara", body, None, [email])
    except Exception:
        logger.exception("Gagal mengirim email status penyelenggara")


@transaction.atomic
def review(organizer_id, new_status, reviewer, note=""):
    if not reviewer.is_staff:
        raise OrganizerError("Hanya admin yang boleh menilai pengajuan.")
    organizer = Organizer.objects.select_for_update().filter(pk=organizer_id).first()
    if organizer is None:
        raise OrganizerError("Pengajuan tidak ditemukan.")
    if new_status not in ALLOWED.get(organizer.status, set()):
        raise OrganizerError("Perubahan status tidak diizinkan.")
    note = note.strip()[:200]
    if new_status in (S.REJECTED, S.SUSPENDED) and not note:
        raise OrganizerError("Alasan wajib diisi.")

    organizer.status = new_status
    organizer.review_note = note
    organizer.reviewed_by = reviewer
    organizer.reviewed_at = timezone.now()
    organizer.save()
    if new_status == S.SUSPENDED:
        organizer.events.update(is_active=False)  # event berhenti dijual
    email = organizer.user.email
    if email:
        args = (email, organizer.name, organizer.get_status_display(), note)
        transaction.on_commit(lambda: _notify(*args))
    return organizer
