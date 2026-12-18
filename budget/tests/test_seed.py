from io import StringIO

from django.core.management import call_command
from django.db.models import Sum
from django.test import TestCase
from django.utils import timezone

from accounts.models import User
from budget.management.commands.seed_demo import (
    DEMO_EMAILS,
    DEMO_FAMILY_NAME,
    DEMO_INVITE_CODE,
    DEMO_PASSWORD,
    DEMO_USERS,
    PLANS,
)
from budget.models import Category, CategoryPlan, Contribution, Envelope, Expense, Family, Membership
from budget.services import create_family, envelopes_overview, total_balance


def run_seed(*args):
    out = StringIO()
    call_command("seed_demo", *args, stdout=out)
    return out.getvalue()


class SeedDemoCommandTests(TestCase):
    def test_creates_family_users_and_defaults(self):
        output = run_seed()
        self.assertIn("Демо-данные созданы!", output)
        self.assertIn(DEMO_INVITE_CODE, output)
        for email, _name, _role in DEMO_USERS:
            self.assertIn(email, output)

        family = Family.objects.get(invite_code=DEMO_INVITE_CODE)
        self.assertEqual(family.name, DEMO_FAMILY_NAME)
        self.assertEqual(family.currency, "₽")

        self.assertEqual(set(User.objects.values_list("email", flat=True)), set(DEMO_EMAILS))
        for email, name, _role in DEMO_USERS:
            user = User.objects.get(email=email)
            self.assertEqual(user.name, name)
            self.assertTrue(user.check_password(DEMO_PASSWORD))

        memberships = {
            m.user.email: m.role for m in Membership.objects.filter(family=family).select_related("user")
        }
        self.assertEqual(
            memberships,
            {
                "alexey@konvertik.ru": Membership.Role.ADMIN,
                "maria@konvertik.ru": Membership.Role.MEMBER,
                "darya@konvertik.ru": Membership.Role.MEMBER,
            },
        )

        self.assertEqual(Category.objects.filter(family=family).count(), 12)
        envelopes = list(Envelope.objects.filter(family=family))
        self.assertEqual(len(envelopes), 3)
        self.assertEqual(
            sorted(e.name for e in envelopes),
            ["Отпуск на море", "Ремонт кухни", "Семейный конверт"],
        )
        self.assertEqual(len([e for e in envelopes if e.is_default]), 1)
        goals = {e.name: e.goal_amount for e in envelopes if not e.is_default}
        self.assertEqual(goals["Отпуск на море"], 120000)
        self.assertEqual(goals["Ремонт кухни"], 80000)

    def test_creates_plans_for_three_months(self):
        run_seed()
        family = Family.objects.get(invite_code=DEMO_INVITE_CODE)
        self.assertEqual(CategoryPlan.objects.filter(family=family).count(), len(PLANS) * 3)
        months = set(CategoryPlan.objects.filter(family=family).values_list("month", flat=True))
        self.assertEqual(len(months), 3)
        current_month = timezone.localdate().replace(day=1)
        self.assertIn(current_month, months)

    def test_creates_expenses_and_contributions_without_future_dates(self):
        output = run_seed()
        today = timezone.localdate()
        family = Family.objects.get(invite_code=DEMO_INVITE_CODE)

        expenses = Expense.objects.filter(family=family)
        contributions = Contribution.objects.filter(family=family)
        self.assertGreater(expenses.count(), 30)
        self.assertGreater(contributions.count(), 10)
        self.assertFalse(expenses.filter(spent_at__gt=today).exists())
        self.assertFalse(contributions.filter(contributed_at__gt=today).exists())

        current_month = today.replace(day=1)
        self.assertTrue(expenses.filter(spent_at__gte=current_month).exists())
        self.assertTrue(contributions.filter(contributed_at__gte=current_month).exists())
        self.assertTrue(expenses.filter(spent_at__lt=current_month).exists())
        # В тратах участвуют все трое
        self.assertEqual(set(expenses.values_list("member__email", flat=True)), set(DEMO_EMAILS))

        # Сводка в выводе команды содержит количество записей
        self.assertIn(f"Трат: {expenses.count()}", output)
        self.assertIn(f"пополнений: {contributions.count()}", output)
        self.assertIn(f"планов: {len(PLANS) * 3}", output)

    def test_envelopes_have_non_negative_balance(self):
        run_seed()
        family = Family.objects.get(invite_code=DEMO_INVITE_CODE)
        overview = envelopes_overview(family)
        for item in overview["envelopes"]:
            with self.subTest(envelope=item["name"]):
                self.assertGreaterEqual(item["balance"], 0)
        self.assertEqual(overview["total_balance"], total_balance(family)["balance"])
        self.assertGreater(overview["total_balance"], 0)

    def test_expense_categories_cover_all_planned_categories(self):
        run_seed()
        family = Family.objects.get(invite_code=DEMO_INVITE_CODE)
        used = set(Expense.objects.filter(family=family).values_list("category__name", flat=True))
        self.assertTrue(used <= set(PLANS))
        self.assertGreaterEqual(len(used), 8)

    def test_second_run_without_reset_is_noop(self):
        run_seed()
        counts = (
            User.objects.count(),
            Family.objects.count(),
            Expense.objects.count(),
            Contribution.objects.count(),
            CategoryPlan.objects.count(),
            Category.objects.count(),
            Envelope.objects.count(),
        )
        output = run_seed()
        self.assertIn("Демо-данные уже существуют", output)
        self.assertIn("--reset", output)
        self.assertEqual(
            counts,
            (
                User.objects.count(),
                Family.objects.count(),
                Expense.objects.count(),
                Contribution.objects.count(),
                CategoryPlan.objects.count(),
                Category.objects.count(),
                Envelope.objects.count(),
            ),
        )

    def test_reset_recreates_same_demo_data(self):
        run_seed()
        first = (
            Expense.objects.count(),
            Contribution.objects.count(),
            CategoryPlan.objects.count(),
            Expense.objects.aggregate(total=Sum("amount"))["total"],
            Contribution.objects.aggregate(total=Sum("amount"))["total"],
        )
        output = run_seed("--reset")
        self.assertIn("Прежние демо-данные удалены.", output)
        self.assertIn("Демо-данные созданы!", output)
        second = (
            Expense.objects.count(),
            Contribution.objects.count(),
            CategoryPlan.objects.count(),
            Expense.objects.aggregate(total=Sum("amount"))["total"],
            Contribution.objects.aggregate(total=Sum("amount"))["total"],
        )
        self.assertEqual(first, second)
        self.assertEqual(User.objects.count(), 3)
        self.assertEqual(Family.objects.count(), 1)

    def test_reset_keeps_other_families_intact(self):
        owner = User.objects.create_user(email="real@example.com", name="Реальный", password="StrongPass!42")
        real_family = create_family(name="Настоящая семья", currency="₽", user=owner)
        real_category = Category.objects.get(family=real_family, name="Продукты")
        real_envelope = Envelope.objects.get(family=real_family, is_default=True)
        keep = Expense.objects.create(
            family=real_family,
            category=real_category,
            envelope=real_envelope,
            member=owner,
            amount=1234,
            spent_at=timezone.localdate(),
            comment="Не трогать",
        )

        run_seed()
        run_seed("--reset")

        self.assertTrue(Family.objects.filter(pk=real_family.pk).exists())
        self.assertTrue(Expense.objects.filter(pk=keep.pk).exists())
        self.assertTrue(User.objects.filter(email="real@example.com").exists())
        self.assertEqual(Family.objects.filter(invite_code=DEMO_INVITE_CODE).count(), 1)

    def test_existing_demo_user_blocks_run_without_reset(self):
        User.objects.create_user(email=DEMO_EMAILS[0], name="Занято", password="StrongPass!42")
        output = run_seed()
        self.assertIn("Демо-данные уже существуют", output)
        self.assertFalse(Family.objects.filter(invite_code=DEMO_INVITE_CODE).exists())
        self.assertFalse(User.objects.filter(email=DEMO_EMAILS[1]).exists())

        output = run_seed("--reset")
        self.assertIn("Демо-данные созданы!", output)
        self.assertTrue(Family.objects.filter(invite_code=DEMO_INVITE_CODE).exists())
        self.assertEqual(User.objects.filter(email=DEMO_EMAILS[0]).count(), 1)
        self.assertIn("Алексей Соколов", output)
