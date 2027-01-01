from ninja import NinjaAPI

from .auth import router as auth_router
from .bookings import router as bookings_router
from .events import categories_router, events_router
from .wallet import payments_router, wallet_router
from .organizer import router as organizer_router

api = NinjaAPI(
    title="TiketKu API",
    version="1.0.0",
    description="API untuk katalog event dan pemesanan tiket.",
)
api.add_router("/auth", auth_router)
api.add_router("/bookings", bookings_router)
api.add_router("/categories", categories_router)
api.add_router("/events", events_router)
api.add_router("/wallet", wallet_router)
api.add_router("/payments", payments_router)
api.add_router("/organizer", organizer_router)