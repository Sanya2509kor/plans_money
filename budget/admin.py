from django.contrib import admin

from .models import (
    Category,
    CategoryPlan,
    Contribution,
    Envelope,
    Expense,
    Family,
    Membership,
    PushSubscription,
)


@admin.register(Family)
class FamilyAdmin(admin.ModelAdmin):
    list_display = ("name", "invite_code", "currency", "created_by", "created_at")
    search_fields = ("name", "invite_code")
    readonly_fields = ("created_at",)


@admin.register(Membership)
class MembershipAdmin(admin.ModelAdmin):
    list_display = ("user", "family", "role", "joined_at")
    list_filter = ("role", "family")
    search_fields = ("user__name", "user__email", "family__name")


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ("name", "emoji", "family", "is_archived", "color")
    list_filter = ("is_archived", "family")
    search_fields = ("name",)


@admin.register(Envelope)
class EnvelopeAdmin(admin.ModelAdmin):
    list_display = ("name", "emoji", "family", "is_default", "goal_amount")
    list_filter = ("is_default", "family")
    search_fields = ("name",)


@admin.register(Expense)
class ExpenseAdmin(admin.ModelAdmin):
    list_display = ("spent_at", "family", "category", "amount", "member", "envelope", "comment")
    list_filter = ("family", "category", "envelope", "member")
    search_fields = ("comment",)
    date_hierarchy = "spent_at"


@admin.register(Contribution)
class ContributionAdmin(admin.ModelAdmin):
    list_display = ("contributed_at", "family", "envelope", "amount", "member", "comment")
    list_filter = ("family", "envelope", "member")
    search_fields = ("comment",)
    date_hierarchy = "contributed_at"


@admin.register(CategoryPlan)
class CategoryPlanAdmin(admin.ModelAdmin):
    list_display = ("month", "family", "category", "amount")
    list_filter = ("family", "month")


@admin.register(PushSubscription)
class PushSubscriptionAdmin(admin.ModelAdmin):
    list_display = ("user", "family", "user_agent", "updated_at")
    list_filter = ("family",)
    search_fields = ("user__name", "user__email", "family__name", "endpoint")
    readonly_fields = ("created_at", "updated_at")
