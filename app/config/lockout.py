from django.conf import settings
from django.http import JsonResponse
from django.shortcuts import render

MESSAGE = "Terlalu banyak percobaan masuk yang gagal. Coba lagi beberapa menit lagi."


def lockout_response(request, response=None, credentials=None):
    """Respons saat akun dikunci oleh django-axes: JSON untuk API, halaman HTML untuk situs."""
    retry_after = str(int(settings.AXES_COOLOFF_TIME.total_seconds()))
    if request.path.startswith("/api/"):
        result = JsonResponse({"detail": MESSAGE}, status=429)
    else:
        result = render(request, "accounts/lockout.html", {"message": MESSAGE}, status=429)
    result["Retry-After"] = retry_after
    return result
