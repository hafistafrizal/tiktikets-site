from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from accounts.decorators import staff_required

from . import services
from .forms import OrganizerForm
from .models import Organizer


@login_required
def apply(request):
    organizer = Organizer.objects.filter(user=request.user).first()
    # Hanya pengajuan baru atau yang ditolak yang boleh dikirim.
    can_submit = organizer is None or organizer.status == Organizer.Status.REJECTED

    note = organizer.review_note if organizer else ""
    status_label = organizer.get_status_display() if organizer else ""
    form = OrganizerForm(request.POST or None, instance=organizer)
    if request.method == "POST":
        if not can_submit:
            messages.error(request, "Pengajuan Anda tidak bisa diubah saat ini.")
            return redirect("organizers:apply")
        if form.is_valid():
            item = form.save(commit=False)
            item.user = request.user
            item.status = Organizer.Status.PENDING
            item.review_note = ""
            item.save()
            messages.success(request, "Pengajuan terkirim. Tunggu persetujuan admin.")
            return redirect("organizers:apply")

    return render(request, "organizers/apply.html", {
        "form": form, "can_submit": can_submit,
        "status_label": status_label, "note": note,
    })


@staff_required
def organizer_list(request):
    return render(request, "organizers/admin_list.html", {
        "organizers": Organizer.objects.select_related("user"),
    })


@staff_required
@require_POST
def organizer_review(request, pk):
    try:
        item = services.review(
            pk, request.POST.get("status", ""), request.user, request.POST.get("note", "")
        )
    except services.OrganizerError as e:
        messages.error(request, str(e))
    else:
        messages.success(request, f"{item.name}: {item.get_status_display()}.")
    return redirect("panel:organizer_list")
