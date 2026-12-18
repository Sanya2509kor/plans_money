from django.contrib.auth.models import AbstractUser, BaseUserManager
from django.db import models


AVATAR_COLORS = [
    "#0B7A61",
    "#C2410C",
    "#6D28D9",
    "#0369A1",
    "#BE185D",
    "#4D7C0F",
    "#4338CA",
    "#9A3412",
]


class UserManager(BaseUserManager):
    """Менеджер пользователей, где вход выполняется по email."""

    use_in_migrations = True

    def _create_user(self, email, name, password, **extra_fields):
        if not email:
            raise ValueError("Необходимо указать email.")
        email = self.normalize_email(email).strip().lower()
        user = self.model(email=email, name=(name or "").strip(), **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_user(self, email, name, password=None, **extra_fields):
        extra_fields.setdefault("is_staff", False)
        extra_fields.setdefault("is_superuser", False)
        return self._create_user(email, name, password, **extra_fields)

    def create_superuser(self, email, name, password=None, **extra_fields):
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        extra_fields.setdefault("is_active", True)
        if extra_fields.get("is_staff") is not True:
            raise ValueError("Суперпользователь должен иметь is_staff=True.")
        if extra_fields.get("is_superuser") is not True:
            raise ValueError("Суперпользователь должен иметь is_superuser=True.")
        return self._create_user(email, name, password, **extra_fields)


class User(AbstractUser):
    """Пользователь «Конвертика». Входит по email, отображается по имени."""

    username = None
    email = models.EmailField("Email", unique=True)
    name = models.CharField("Имя", max_length=60)

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = ["name"]

    objects = UserManager()

    class Meta:
        verbose_name = "пользователь"
        verbose_name_plural = "пользователи"
        ordering = ["name", "id"]

    def __str__(self) -> str:
        return self.name or self.email

    def save(self, *args, **kwargs):
        if self.email:
            self.email = self.email.strip().lower()
        if self.name:
            self.name = self.name.strip()
        super().save(*args, **kwargs)

    @property
    def short_name(self) -> str:
        """Первое слово имени — для приветствий и подписей."""
        parts = (self.name or "").split()
        return parts[0] if parts else "друг"

    @property
    def initials(self) -> str:
        """Одна или две первые буквы имени для аватара."""
        parts = [p for p in (self.name or "").split() if p]
        if not parts:
            return (self.email or "?")[0].upper()
        if len(parts) == 1:
            return parts[0][0].upper()
        return (parts[0][0] + parts[1][0]).upper()

    @property
    def avatar_color(self) -> str:
        return AVATAR_COLORS[self.pk % len(AVATAR_COLORS)] if self.pk else AVATAR_COLORS[0]
