from django.contrib import admin

from .models import ChannelIdentity, Meal, ProcessedMessage, ReminderLog, User


class ChannelIdentityInline(admin.TabularInline):
    model = ChannelIdentity
    extra = 0


@admin.register(User)
class UserAdmin(admin.ModelAdmin):
    list_display = ("id", "name", "state", "goal", "diet", "reminders_on", "last_message_at")
    list_filter = ("state", "goal", "diet", "reminders_on")
    search_fields = ("name",)
    inlines = [ChannelIdentityInline]


@admin.register(Meal)
class MealAdmin(admin.ModelAdmin):
    list_display = ("id", "user", "meal_type", "dish_name", "score", "est_calories", "est_protein_g", "eaten_at")
    list_filter = ("meal_type",)
    search_fields = ("dish_name", "user__name")
    date_hierarchy = "eaten_at"


@admin.register(ChannelIdentity)
class ChannelIdentityAdmin(admin.ModelAdmin):
    list_display = ("channel", "channel_user_id", "user")
    list_filter = ("channel",)


@admin.register(ProcessedMessage)
class ProcessedMessageAdmin(admin.ModelAdmin):
    list_display = ("channel", "message_id", "processed_at")


@admin.register(ReminderLog)
class ReminderLogAdmin(admin.ModelAdmin):
    list_display = ("user", "kind", "date", "sent_at")
    list_filter = ("kind",)
