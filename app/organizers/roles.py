from functools import wraps

from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied

from .models import Organizer


def get_organizer(user):
    """Profil penyelenggara yang disetujui, atau None."""
    if not user.is_authenticated:
        return None
    return Organizer.objects.filter(user=user, status=Organizer.Status.APPROVED).first()


def organizer_required(view):
    """Hanya penyelenggara disetujui. Profilnya tersedia di request.organizer."""

    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect_to_login(request.get_full_path())
        request.organizer = get_organizer(request.user)
        if request.organizer is None:
            raise PermissionDenied
        return view(request, *args, **kwargs)

    return wrapper
