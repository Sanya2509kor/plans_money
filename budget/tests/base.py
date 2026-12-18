from datetime import date
from decimal import Decimal

from django.test import TestCase
from django.utils import timezone

from accounts.models import User
from budget.models import (
    Category,
    CategoryPlan,
    Contribution,
    Envelope,
    Expense,
    Membership,
)
from budget.services import create_family

PASSWORD = "StrongPass!42"


class BudgetTestCase(TestCase):
    """Общая обстановка: две семьи, организатор и участник в первой."""

    def setUp(self):
        self.today = timezone.localdate()
        self.month = self.today.replace(day=1)

        self.user = User.objects.create_user(
            email="admin@test.ru", name="Алексей Тестов", password=PASSWORD
        )
        self.family = create_family(name="Тестовая семья", currency="₽", user=self.user)

        self.member = User.objects.create_user(
            email="member@test.ru", name="Мария Тестова", password=PASSWORD
        )
        Membership.objects.create(
            user=self.member, family=self.family, role=Membership.Role.MEMBER
        )

        # Вторая семья — для проверки изоляции данных
        self.outsider = User.objects.create_user(
            email="outsider@test.ru", name="Чужой Человек", password=PASSWORD
        )
        self.other_family = create_family(
            name="Другая семья", currency="₽", user=self.outsider
        )

        self.default_envelope = Envelope.objects.get(family=self.family, is_default=True)
        self.categories = {c.name: c for c in Category.objects.filter(family=self.family)}
        self.groceries = self.categories["Продукты"]
        self.cafe = self.categories["Кафе и рестораны"]
        self.transport = self.categories["Транспорт"]
        self.health = self.categories["Здоровье"]

        self.other_category = Category.objects.get(family=self.other_family, name="Продукты")
        self.other_envelope = Envelope.objects.get(family=self.other_family, is_default=True)

    # --- вход в систему ------------------------------------------------

    def login_admin(self):
        self.client.force_login(self.user)

    def login_member(self):
        self.client.force_login(self.member)

    def login_outsider(self):
        self.client.force_login(self.outsider)

    # --- фабрики объектов ------------------------------------------------

    def make_category(self, name="Спорт", emoji="⚽", color="#10B981", family=None, **kwargs):
        return Category.objects.create(
            family=family or self.family, name=name, emoji=emoji, color=color, **kwargs
        )

    def make_envelope(self, name="Отпуск", emoji="🏖️", color="#06B6D4", family=None, **kwargs):
        return Envelope.objects.create(
            family=family or self.family, name=name, emoji=emoji, color=color, **kwargs
        )

    def make_expense(
        self,
        amount="1000",
        category=None,
        member=None,
        spent_at=None,
        envelope=None,
        comment="",
        family=None,
        created_by=None,
    ):
        family = family or self.family
        return Expense.objects.create(
            family=family,
            category=category or self.groceries,
            envelope=envelope or self.default_envelope,
            member=member or self.user,
            amount=Decimal(str(amount)),
            spent_at=spent_at or self.today,
            comment=comment,
            created_by=created_by or member or self.user,
        )

    def make_contribution(
        self,
        amount="5000",
        envelope=None,
        member=None,
        contributed_at=None,
        comment="",
        family=None,
        created_by=None,
    ):
        family = family or self.family
        return Contribution.objects.create(
            family=family,
            envelope=envelope or self.default_envelope,
            member=member or self.user,
            amount=Decimal(str(amount)),
            contributed_at=contributed_at or self.today,
            comment=comment,
            created_by=created_by or member or self.user,
        )

    def make_plan(self, category=None, month=None, amount="10000", family=None):
        return CategoryPlan.objects.create(
            family=family or self.family,
            category=category or self.groceries,
            month=month or self.month,
            amount=Decimal(str(amount)),
        )

    # --- данные форм ------------------------------------------------------

    def expense_post_data(self, **overrides):
        data = {
            "amount": "1500",
            "category": self.groceries.pk,
            "spent_at": self.today.isoformat(),
            "member": self.member.pk,
            "envelope": self.default_envelope.pk,
            "comment": "Пятёрочка",
        }
        data.update(overrides)
        return data

    def contribution_post_data(self, **overrides):
        data = {
            "amount": "5000",
            "envelope": self.default_envelope.pk,
            "member": self.member.pk,
            "contributed_at": self.today.isoformat(),
            "comment": "Зарплата",
        }
        data.update(overrides)
        return data


def fixed_month(year=2026, month=12, day=1) -> date:
    return date(year, month, day)
