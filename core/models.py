"""Persistence for MealMate. Business logic lives in core services, not here."""

from django.db import models


class User(models.Model):
    """A bot user (not a Django auth user). May be reachable on several channels."""

    class State(models.TextChoices):
        NEW = "NEW", "New"
        ONBOARDING = "ONBOARDING", "Onboarding"
        ACTIVE = "ACTIVE", "Active"

    name = models.CharField(max_length=100, blank=True)
    goal = models.CharField(max_length=50, blank=True)
    diet = models.CharField(max_length=30, blank=True)
    avoid = models.TextField(blank=True)
    age = models.PositiveSmallIntegerField(null=True, blank=True)
    height_cm = models.PositiveSmallIntegerField(null=True, blank=True)
    weight_kg = models.DecimalField(max_digits=5, decimal_places=1, null=True, blank=True)
    activity = models.CharField(max_length=20, blank=True)
    conditions = models.TextField(blank=True)

    state = models.CharField(max_length=12, choices=State.choices, default=State.NEW)
    onboarding_step = models.CharField(max_length=30, blank=True)
    timezone = models.CharField(max_length=64, default="Asia/Kolkata")
    reminders_on = models.BooleanField(default=True)
    consented_at = models.DateTimeField(null=True, blank=True)
    last_message_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self) -> str:
        return self.name or f"User #{self.pk}"


class ChannelIdentity(models.Model):
    """Links a User to an account on one channel (telegram / whatsapp / sim)."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="identities")
    channel = models.CharField(max_length=20)
    channel_user_id = models.CharField(max_length=64)

    class Meta:
        verbose_name_plural = "channel identities"
        constraints = [
            models.UniqueConstraint(fields=["channel", "channel_user_id"], name="uniq_channel_identity"),
        ]

    def __str__(self) -> str:
        return f"{self.channel}:{self.channel_user_id}"


class Meal(models.Model):
    class MealType(models.TextChoices):
        BREAKFAST = "breakfast", "Breakfast"
        LUNCH = "lunch", "Lunch"
        SNACK = "snack", "Snack"
        DINNER = "dinner", "Dinner"

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="meals")
    meal_type = models.CharField(max_length=10, choices=MealType.choices)
    eaten_at = models.DateTimeField()
    caption = models.TextField(blank=True)
    dish_name = models.CharField(max_length=200, blank=True)
    score = models.PositiveSmallIntegerField(null=True, blank=True)
    est_calories = models.PositiveIntegerField(null=True, blank=True)
    est_protein_g = models.PositiveIntegerField(null=True, blank=True)
    review_json = models.JSONField(default=dict, blank=True)
    image_path = models.CharField(max_length=255, null=True, blank=True)  # photos are not stored

    class Meta:
        ordering = ["-eaten_at"]
        indexes = [models.Index(fields=["user", "eaten_at"])]

    def __str__(self) -> str:
        return f"{self.get_meal_type_display()}: {self.dish_name or '?'}"


class ProcessedMessage(models.Model):
    """Dedup record: platforms retry deliveries, so each message is handled once."""

    channel = models.CharField(max_length=20)
    message_id = models.CharField(max_length=128)
    processed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["channel", "message_id"], name="uniq_processed_message"),
        ]


class ReminderLog(models.Model):
    """One row per reminder sent, so a user is never nudged twice for the same kind on a day."""

    class Kind(models.TextChoices):
        LUNCH = "lunch", "Lunch"
        DINNER = "dinner", "Dinner"
        SUMMARY = "summary", "Summary"

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="reminder_logs")
    kind = models.CharField(max_length=10, choices=Kind.choices)
    date = models.DateField()  # in the user's local timezone
    sent_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "kind", "date"], name="uniq_reminder_per_day"),
        ]
