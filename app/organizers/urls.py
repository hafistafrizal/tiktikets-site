from django.urls import path

from . import panel, views

app_name = "organizers"

urlpatterns = [
    path("apply/", views.apply, name="apply"),
    path("events/", panel.event_list, name="event_list"),
    path("events/create/", panel.event_create, name="event_create"),
    path("events/<int:pk>/edit/", panel.event_edit, name="event_edit"),
    path("events/<int:pk>/cancel/", panel.event_cancel, name="event_cancel"),
    path("orders/", panel.order_list, name="orders"),
    path("report/", panel.report, name="report"),
    path("report/export.csv", panel.report_csv, name="report_csv"),
    path("verify/", panel.verify, name="verify"),
]
