import secrets
from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q
from django.utils import timezone

from .constants import (
    CURRENCY_CHOICES,
    DEFAULT_ENVELOPE_COLOR,
    DEFAULT_ENVELOPE_EMOJI,
    DEFAULT_ENVELOPE_NAME,
    INVITE_ALPHABET,
    INVITE_CODE_LENGTH,
)

MONEY_MIN = Decimal("0.01")


def today():
    """Локальная дата семьи (часовой пояс проекта)."""
    return timezone.localdate()


def generate_invite_code() -> str:
    """Уникальный код приглашения из 8 непростых для чтения символов."""
    for _ in range(100):
        code = "".join(secrets.choice(INVITE_ALPHABET) for _ in range(INVITE_CODE_LENGTH))
        if not Family.objects.filter(invite_code=code).exists():
            return code
    raise RuntimeError("Не удалось сгенерировать уникальный код приглашения.")


class Family(models.Model):
    name = models.CharField("Название семьи", max_length=80)
    invite_code = models.CharField("Код приглашения", max_length=12, unique=True, blank=True)
    currency = models.CharField(
        "Валюта", max_length=8, choices=CURRENCY_CHOICES, default="₽"
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="Создатель",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_families",
    )
    created_at = models.DateTimeField("Создана", auto_now_add=True)

    class Meta:
        verbose_name = "семья"
        verbose_name_plural = "семьи"
        ordering = ["name", "id"]

    def __str__(self) -> str:
        return self.name

    def save(self, *args, **kwargs):
        if not self.invite_code:
            self.invite_code = generate_invite_code()
        super().save(*args, **kwargs)

    @property
    def currency_symbol(self) -> str:
        return self.currency


class Membership(models.Model):
    class Role(models.TextChoices):
        ADMIN = "admin", "Организатор"
        MEMBER = "member", "Участник"

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        verbose_name="Пользователь",
        on_delete=models.CASCADE,
        related_name="membership",
    )
    family = models.ForeignKey(
        Family, verbose_name="Семья", on_delete=models.CASCADE, related_name="memberships"
    )
    role = models.CharField("Роль", max_length=10, choices=Role.choices, default=Role.MEMBER)
    joined_at = models.DateTimeField("Присоединился", auto_now_add=True)

    class Meta:
        verbose_name = "участник семьи"
        verbose_name_plural = "участники семьи"
        ordering = ["joined_at", "id"]

    def __str__(self) -> str:
        return f"{self.user} — {self.family}"

    @property
    def is_admin(self) -> bool:
        return self.role == self.Role.ADMIN


class Category(models.Model):
    family = models.ForeignKey(
        Family, verbose_name="Семья", on_delete=models.CASCADE, related_name="categories"
    )
    name = models.CharField("Название", max_length=40)
    emoji = models.CharField("Значок", max_length=16, default="📦")
    color = models.CharField("Цвет", max_length=7, default="#64748B")
    is_archived = models.BooleanField("В архиве", default=False)
    created_at = models.DateTimeField("Создана", auto_now_add=True)

    class Meta:
        verbose_name = "категория"
        verbose_name_plural = "категории"
        ordering = ["id"]

    def __str__(self) -> str:
        return f"{self.emoji} {self.name}"


class Envelope(models.Model):
    family = models.ForeignKey(
        Family, verbose_name="Семья", on_delete=models.CASCADE, related_name="envelopes"
    )
    name = models.CharField("Название", max_length=50)
    emoji = models.CharField("Значок", max_length=16, default=DEFAULT_ENVELOPE_EMOJI)
    color = models.CharField("Цвет", max_length=7, default=DEFAULT_ENVELOPE_COLOR)
    goal_amount = models.DecimalField(
        "Цель накоплений",
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(MONEY_MIN)],
    )
    note = models.CharField("Заметка", max_length=120, blank=True)
    is_default = models.BooleanField("Основной", default=False)
    created_at = models.DateTimeField("Создан", auto_now_add=True)

    class Meta:
        verbose_name = "конверт"
        verbose_name_plural = "конверты"
        ordering = ["-is_default", "id"]

    def __str__(self) -> str:
        return self.name


class Expense(models.Model):
    family = models.ForeignKey(
        Family, verbose_name="Семья", on_delete=models.CASCADE, related_name="expenses"
    )
    category = models.ForeignKey(
        Category,
        verbose_name="Категория",
        on_delete=models.RESTRICT,
        related_name="expenses",
    )
    envelope = models.ForeignKey(
        Envelope,
        verbose_name="Конверт",
        on_delete=models.RESTRICT,
        related_name="expenses",
    )
    member = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="Кто потратил",
        on_delete=models.RESTRICT,
        related_name="expenses",
    )
    amount = models.DecimalField(
        "Сумма",
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(MONEY_MIN)],
    )
    spent_at = models.DateField("Дата траты", default=today)
    comment = models.CharField("Комментарий", max_length=200, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="Кто записал",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_expenses",
    )
    created_at = models.DateTimeField("Создана", auto_now_add=True)
    updated_at = models.DateTimeField("Обновлена", auto_now=True)

    class Meta:
        verbose_name = "трата"
        verbose_name_plural = "траты"
        ordering = ["-spent_at", "-created_at", "-id"]
        indexes = [
            models.Index(fields=["family", "-spent_at"], name="expense_family_date_idx"),
            models.Index(fields=["family", "category"], name="expense_family_cat_idx"),
            models.Index(fields=["family", "member"], name="expense_family_member_idx"),
        ]
        constraints = [
            models.CheckConstraint(condition=Q(amount__gt=0), name="expense_amount_positive"),
        ]

    def __str__(self) -> str:
        return f"{self.category} — {self.amount}"


class Contribution(models.Model):
    family = models.ForeignKey(
        Family, verbose_name="Семья", on_delete=models.CASCADE, related_name="contributions"
    )
    envelope = models.ForeignKey(
        Envelope,
        verbose_name="Конверт",
        on_delete=models.RESTRICT,
        related_name="contributions",
    )
    member = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="Кто пополнил",
        on_delete=models.RESTRICT,
        related_name="contributions",
    )
    amount = models.DecimalField(
        "Сумма",
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(MONEY_MIN)],
    )
    contributed_at = models.DateField("Дата пополнения", default=today)
    comment = models.CharField("Комментарий", max_length=200, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="Кто записал",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_contributions",
    )
    created_at = models.DateTimeField("Создано", auto_now_add=True)
    updated_at = models.DateTimeField("Обновлено", auto_now=True)

    class Meta:
        verbose_name = "пополнение"
        verbose_name_plural = "пополнения"
        ordering = ["-contributed_at", "-created_at", "-id"]
        indexes = [
            models.Index(fields=["family", "-contributed_at"], name="contrib_family_date_idx"),
            models.Index(fields=["family", "member"], name="contrib_family_member_idx"),
        ]
        constraints = [
            models.CheckConstraint(condition=Q(amount__gt=0), name="contribution_amount_positive"),
        ]

    def __str__(self) -> str:
        return f"{self.envelope} +{self.amount}"


class CategoryPlan(models.Model):
    """Лимит расходов по категории на конкретный месяц."""

    family = models.ForeignKey(
        Family, verbose_name="Семья", on_delete=models.CASCADE, related_name="category_plans"
    )
    category = models.ForeignKey(
        Category,
        verbose_name="Категория",
        on_delete=models.RESTRICT,
        related_name="plans",
    )
    month = models.DateField("Месяц")
    amount = models.DecimalField(
        "План, сумма",
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(MONEY_MIN)],
    )
    updated_at = models.DateTimeField("Обновлён", auto_now=True)

    class Meta:
        verbose_name = "план по категории"
        verbose_name_plural = "план по категориям"
        ordering = ["category_id"]
        constraints = [
            models.UniqueConstraint(
                fields=["family", "category", "month"], name="uniq_category_plan_per_month"
            ),
            models.CheckConstraint(condition=Q(amount__gt=0), name="category_plan_amount_positive"),
        ]
        indexes = [models.Index(fields=["family", "month"], name="plan_family_month_idx")]

    def __str__(self) -> str:
        return f"{self.category} — {self.amount} ({self.month:%m.%Y})"


class PushSubscription(models.Model):
    """Подписка устройства на push-уведомления семьи (Web Push)."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="Пользователь",
        on_delete=models.CASCADE,
        related_name="push_subscriptions",
    )
    family = models.ForeignKey(
        Family,
        verbose_name="Семья",
        on_delete=models.CASCADE,
        related_name="push_subscriptions",
    )
    endpoint = models.TextField("Endpoint", unique=True)
    p256dh = models.CharField("Ключ p256dh", max_length=200)
    auth = models.CharField("Ключ auth", max_length=100)
    user_agent = models.CharField("Устройство", max_length=255, blank=True)
    created_at = models.DateTimeField("Создана", auto_now_add=True)
    updated_at = models.DateTimeField("Обновлена", auto_now=True)

    class Meta:
        verbose_name = "push-подписка"
        verbose_name_plural = "push-подписки"
        ordering = ["-updated_at", "-id"]

    def __str__(self) -> str:
        return f"{self.user} — {self.family} ({self.endpoint[:40]}…)"
