from ninja import NinjaAPI

from .auth import router as auth_router
from .bookings import router as bookings_router
from .events import categories_router, events_router

api = NinjaAPI(
    title="TiketKu API",
    version="1.0.0",
    description="API untuk katalog event dan pemesanan tiket.",
)
api.add_router("/auth", auth_router)
api.add_router("/bookings", bookings_router)
api.add_router("/categories", categories_router)
api.add_router("/events", events_router)