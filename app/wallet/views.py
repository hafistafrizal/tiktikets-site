import base64

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render

from bookings.qr import make_qr_svg

from . import services
from .models import Payment


@login_required
def wallet_page(request):
    if request.method == "POST":
        if not settings.PAYMENT_SIMULATION:
            raise Http404
        try:
            amount = int(request.POST.get("amount", ""))
            payment = services.create_topup(
                request.user, amount, request.POST.get("method", "")
            )
        except ValueError:
            messages.error(request, "Nominal tidak valid.")
        except services.WalletError as e:
            messages.error(request, str(e))
        else:
            return redirect("wallet:simulate", reference=payment.reference)
        return redirect("wallet:home")

    wallet = services.get_wallet(request.user)
    page_obj = Paginator(wallet.transactions.all(), 10).get_page(request.GET.get("page"))
    return render(request, "wallet/wallet.html", {
        "wallet": wallet,
        "page_obj": page_obj,
        "methods": [(m.value, m.label) for m in Payment.EXTERNAL_METHODS],
        "simulation": settings.PAYMENT_SIMULATION,
    })


@login_required
def simulate(request, reference):
    if not settings.PAYMENT_SIMULATION:
        raise Http404
    payment = get_object_or_404(Payment, reference=reference, user=request.user)

    if request.method == "POST":
        result = request.POST.get("result")
        if result not in ("success", "failed"):
            raise Http404
        try:
            payment = services.confirm_payment(reference, result == "success")
        except services.WalletError as e:
            messages.error(request, str(e))
        else:
            key = f"payment-{payment.reference}"
            wallet = services.get_wallet(payment.user)
            to_wallet = wallet.transactions.filter(idempotency_key=key).exists()
            if payment.status != Payment.Status.SUCCESS:
                messages.error(request, f"Pembayaran {payment.get_status_display().lower()}.")
            elif payment.purpose == Payment.Purpose.TOPUP:
                messages.success(request, "Pembayaran berhasil, saldo bertambah.")
            elif to_wallet:
                messages.info(request, "Pesanan sudah tidak perlu dibayar. Dana masuk ke saldo.")
            else:
                messages.success(request, "Pembayaran berhasil. Tiket Anda sudah berlaku.")
            if payment.purpose == Payment.Purpose.BOOKING and not to_wallet:
                return redirect("bookings:my_tickets")
        return redirect("wallet:home")

    qr = ""
    if payment.method == Payment.Method.QRIS:
        svg = make_qr_svg(f"SIMULASI:{payment.reference}:{payment.amount}")
        qr = "data:image/svg+xml;base64," + base64.b64encode(svg).decode()
    va_number = "8808" + str(int(payment.reference[4:], 16))[:12]
    return render(request, "wallet/simulate.html", {
        "payment": payment, "qr": qr, "va_number": va_number,
    })