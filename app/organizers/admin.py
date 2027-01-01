from django.contrib import admin

from .models import Organizer


@admin.register(Organizer)
class OrganizerAdmin(admin.ModelAdmin):
    list_display = ("name", "user", "status", "created_at")
    list_filter = ("status",)
    search_fields = ("name", "user__username")
    # status diubah lewat admin panel supaya aturan dan email berjalan
    readonly_fields = ("status", "review_note", "reviewed_by", "reviewed_at")
