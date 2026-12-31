from django.urls import path

from . import views

app_name = "wallet"

urlpatterns = [
    path("", views.wallet_page, name="home"),
    path("pay/<str:reference>/", views.simulate, name="simulate"),
]