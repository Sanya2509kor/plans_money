from datetime import date, timedelta
from decimal import Decimal

from accounts.models import User
from budget import services
from budget.formatting import relative_short
from budget.models import Category, CategoryPlan, Envelope, Membership

from .base import BudgetTestCase


class CreateFamilyTests(BudgetTestCase):
    def test_defaults_are_created(self):
        family = self.family
        self.assertEqual(Category.objects.filter(family=family).count(), 12)
        self.assertEqual(Envelope.objects.filter(family=family).count(), 1)
        envelope = Envelope.objects.get(family=family)
        self.assertTrue(envelope.is_default)
        membership = Membership.objects.get(user=self.user, family=family)
        self.assertEqual(membership.role, Membership.Role.ADMIN)
        self.assertEqual(family.created_by, self.user)

    def test_invite_code_is_generated(self):
        self.assertEqual(len(self.family.invite_code), 8)
        self.assertTrue(self.family.invite_code.isalnum())

    def test_regenerate_invite_code_changes_code(self):
        old = self.family.invite_code
        new = services.regenerate_invite_code(self.family)
        self.family.refresh_from_db()
        self.assertEqual(self.family.invite_code, new)
        self.assertNotEqual(old, new)

    def test_family_members_ordered_by_join(self):
        self.assertEqual(services.family_members(self.family), [self.user, self.member])


class BalanceTests(BudgetTestCase):
    def test_total_balance_sums_all_operations(self):
        vacation = self.make_envelope(name="Отпуск")
        self.make_contribution(amount="10000")
        self.make_contribution(amount="5000", envelope=vacation, member=self.member)
        self.make_expense(amount="1200.50")
        self.make_expense(amount="300", envelope=vacation, category=self.cafe)

        result = services.total_balance(self.family)
        self.assertEqual(result["contributed"], Decimal("15000.00"))
        self.assertEqual(result["spent"], Decimal("1500.50"))
        self.assertEqual(result["balance"], Decimal("13499.50"))

    def test_total_balance_empty_family(self):
        result = services.total_balance(self.family)
        self.assertEqual(result["balance"], Decimal("0.00"))

    def test_other_family_operations_ignored(self):
        self.make_expense(amount="500", category=self.other_category, envelope=self.other_envelope, family=self.other_family, member=self.outsider)
        self.assertEqual(services.total_balance(self.family)["spent"], Decimal("0.00"))
        self.assertEqual(services.total_balance(self.other_family)["spent"], Decimal("500.00"))


class PlanDataTests(BudgetTestCase):
    def test_empty_plan(self):
        data = services.plan_data(self.family, self.month, today=self.today)
        self.assertFalse(data["has_plan"])
        self.assertEqual(data["planned"], Decimal("0.00"))
        self.assertEqual(data["spent"], Decimal("0.00"))
        self.assertFalse(data["is_over"])
        self.assertEqual(data["pct_label"], "0%")
        self.assertIsNone(data["allowance"])
        self.assertEqual(len(data["idle_categories"]), 12)
        self.assertFalse(data["can_copy_previous"])

    def test_plan_rows_and_totals(self):
        self.make_plan(category=self.groceries, amount="30000")
        self.make_plan(category=self.cafe, amount="10000")
        self.make_plan(category=self.transport, amount="5000")
        self.make_expense(amount="25000", category=self.groceries)
        self.make_expense(amount="12000", category=self.cafe)
        self.make_expense(amount="3000", category=self.transport)
        # Трата в категорию без плана
        self.make_expense(amount="2000", category=self.health)

        data = services.plan_data(self.family, self.month, today=self.today)
        self.assertTrue(data["has_plan"])
        self.assertEqual(data["planned"], Decimal("45000.00"))
        self.assertEqual(data["spent"], Decimal("42000.00"))
        self.assertEqual(data["remaining"], Decimal("3000.00"))
        self.assertEqual(data["unbudgeted"], Decimal("2000.00"))
        self.assertFalse(data["is_over"])
        self.assertEqual(data["over_total"], Decimal("0.00"))
        self.assertEqual(data["pct"], 93.3)
        self.assertEqual(data["pct_int"], 93)
        self.assertEqual(data["pct_label"], "93%")
        self.assertEqual(data["ring_pct"], "93.3")
        self.assertTrue(data["is_warning"])

        rows = {row["category"].pk: row for row in data["rows"]}
        groceries = rows[self.groceries.pk]
        self.assertTrue(groceries["has_plan"])
        self.assertFalse(groceries["is_over"])
        self.assertEqual(groceries["remaining"], Decimal("5000.00"))
        self.assertEqual(groceries["pct"], 83.3)
        self.assertEqual(groceries["pct_label"], "83%")
        self.assertEqual(groceries["bar_width"], "83.3")
        self.assertFalse(groceries["is_warning"])

        cafe = rows[self.cafe.pk]
        self.assertTrue(cafe["is_over"])
        self.assertTrue(cafe["is_warning"] is False)
        self.assertEqual(cafe["remaining"], Decimal("0.00"))
        self.assertEqual(cafe["over_amount"], Decimal("2000.00"))
        self.assertEqual(cafe["pct"], 120.0)
        self.assertEqual(cafe["bar_width"], "100.0")

        health = rows[self.health.pk]
        self.assertFalse(health["has_plan"])
        self.assertFalse(health["is_over"])
        self.assertEqual(health["spent"], Decimal("2000.00"))
        self.assertEqual(health["plan"], Decimal("0.00"))
        self.assertEqual(health["pct_label"], "0%")

        # Категория с тратой, но без плана, попадает в строки; остальные — в idle
        row_ids = set(rows)
        idle_ids = {c.pk for c in data["idle_categories"]}
        self.assertIn(self.health.pk, row_ids)
        self.assertNotIn(self.health.pk, idle_ids)
        self.assertIn(self.transport.pk, row_ids)
        self.assertNotIn(self.transport.pk, idle_ids)
        self.assertEqual(row_ids | idle_ids, {c.pk for c in self.categories.values()})
        self.assertEqual(len(data["rows"]) + len(data["idle_categories"]), 12)

    def test_over_total(self):
        self.make_plan(category=self.groceries, amount="10000")
        self.make_expense(amount="15000", category=self.groceries)
        data = services.plan_data(self.family, self.month, today=self.today)
        self.assertTrue(data["is_over"])
        self.assertEqual(data["remaining"], Decimal("0.00"))
        self.assertEqual(data["over_total"], Decimal("5000.00"))
        self.assertEqual(data["pct"], 150.0)
        self.assertEqual(data["ring_pct"], "100.0")
        self.assertEqual(data["bar_width"], "100.0")
        self.assertFalse(data["is_warning"])
        self.assertIsNone(data["allowance"])

    def test_row_is_warning_at_ninety_percent(self):
        self.make_plan(category=self.groceries, amount="1000")
        self.make_expense(amount="900", category=self.groceries)
        data = services.plan_data(self.family, self.month, today=self.today)
        row = data["rows"][0]
        self.assertTrue(row["is_warning"])
        self.assertFalse(row["is_over"])
        self.assertEqual(row["remaining"], Decimal("100.00"))

    def test_total_is_not_warning_below_eighty_percent(self):
        self.make_plan(category=self.groceries, amount="1000")
        self.make_expense(amount="799", category=self.groceries)
        data = services.plan_data(self.family, self.month, today=self.today)
        self.assertFalse(data["is_warning"])
        self.assertTrue(data["has_plan"])

    def test_allowance_mid_month(self):
        self.make_plan(category=self.groceries, amount="31000")
        data = services.plan_data(self.family, date(2026, 12, 1), today=date(2026, 12, 17))
        self.assertEqual(data["allowance_days"], 15)  # 17..31 декабря
        self.assertEqual(data["allowance"], Decimal("2067"))

    def test_allowance_last_day_of_month(self):
        self.make_plan(category=self.groceries, amount="1000")
        data = services.plan_data(self.family, date(2026, 12, 1), today=date(2026, 12, 31))
        self.assertEqual(data["allowance_days"], 1)
        self.assertEqual(data["allowance"], Decimal("1000"))

    def test_allowance_future_month_uses_all_days(self):
        self.make_plan(category=self.groceries, month=date(2027, 1, 1), amount="3100")
        data = services.plan_data(self.family, date(2027, 1, 1), today=date(2026, 12, 17))
        self.assertEqual(data["allowance_days"], 31)
        self.assertEqual(data["allowance"], Decimal("100"))

    def test_allowance_past_month_is_none(self):
        self.make_plan(category=self.groceries, month=date(2026, 11, 1), amount="30000")
        data = services.plan_data(self.family, date(2026, 11, 1), today=date(2026, 12, 17))
        self.assertIsNone(data["allowance"])
        self.assertIsNone(data["allowance_days"])

    def test_allowance_none_without_plan(self):
        data = services.plan_data(self.family, date(2026, 12, 1), today=date(2026, 12, 17))
        self.assertIsNone(data["allowance"])
        self.assertIsNone(data["allowance_days"])

    def test_allowance_rounds_to_whole_currency(self):
        self.make_plan(category=self.groceries, month=date(2026, 12, 1), amount="1000")
        data = services.plan_data(self.family, date(2026, 12, 1), today=date(2026, 12, 17))
        # 1000 / 15 = 66.67 -> 67
        self.assertEqual(data["allowance"], Decimal("67"))

    def test_only_current_month_expenses_count(self):
        other_month = services.add_months(self.month, -1)
        self.make_plan(category=self.groceries, amount="10000")
        self.make_expense(amount="9999", category=self.groceries, spent_at=other_month)
        data = services.plan_data(self.family, self.month, today=self.today)
        self.assertEqual(data["spent"], Decimal("0.00"))
        self.assertEqual(data["remaining"], Decimal("10000.00"))

    def test_archived_categories_are_sorted_after_active(self):
        self.cafe.is_archived = True
        self.cafe.save(update_fields=["is_archived"])
        self.make_plan(category=self.cafe, amount="1000")
        self.make_expense(amount="200", category=self.cafe)
        self.make_plan(category=self.groceries, amount="2000")
        self.make_expense(amount="500", category=self.groceries)
        data = services.plan_data(self.family, self.month, today=self.today)
        self.assertEqual([row["category"] for row in data["rows"]], [self.groceries, self.cafe])
        idle_ids = {c.pk for c in data["idle_categories"]}
        self.assertNotIn(self.cafe.pk, idle_ids)
        self.assertEqual(data["active_categories_count"], 11)

    def test_can_copy_previous(self):
        prev_month = services.add_months(self.month, -1)
        self.make_plan(category=self.groceries, month=prev_month, amount="10000")
        data = services.plan_data(self.family, self.month, today=self.today)
        self.assertEqual(data["prev_plans_count"], 1)
        self.assertTrue(data["can_copy_previous"])

        self.make_plan(category=self.groceries, amount="5000")
        data = services.plan_data(self.family, self.month, today=self.today)
        self.assertFalse(data["can_copy_previous"])

    def test_other_family_plans_ignored(self):
        self.make_plan(
            category=self.other_category, month=self.month, amount="99999", family=self.other_family
        )
        data = services.plan_data(self.family, self.month, today=self.today)
        self.assertFalse(data["has_plan"])
        self.assertEqual(data["planned"], Decimal("0.00"))


class CopyPlanTests(BudgetTestCase):
    def test_copies_only_active_categories(self):
        prev_month = services.add_months(self.month, -1)
        self.make_plan(category=self.groceries, month=prev_month, amount="30000")
        self.make_plan(category=self.cafe, month=prev_month, amount="8000")
        self.cafe.is_archived = True
        self.cafe.save(update_fields=["is_archived"])

        result = services.copy_plan(self.family, prev_month, self.month)
        # Функция возвращает размер исходного плана (включая архивную категорию)
        self.assertEqual(result, 2)
        copied = CategoryPlan.objects.filter(family=self.family, month=self.month)
        self.assertEqual(copied.count(), 1)
        plan = copied.get()
        self.assertEqual(plan.category, self.groceries)
        self.assertEqual(plan.amount, Decimal("30000.00"))
        # Исходный план не тронут
        self.assertEqual(CategoryPlan.objects.filter(month=prev_month).count(), 2)

    def test_overwrites_existing_target_plans(self):
        prev_month = services.add_months(self.month, -1)
        self.make_plan(category=self.groceries, month=prev_month, amount="30000")
        self.make_plan(category=self.groceries, month=self.month, amount="5000")
        services.copy_plan(self.family, prev_month, self.month)
        self.assertEqual(
            CategoryPlan.objects.get(family=self.family, month=self.month, category=self.groceries).amount,
            Decimal("30000.00"),
        )

    def test_returns_zero_when_no_source(self):
        prev_month = services.add_months(self.month, -1)
        self.assertEqual(services.copy_plan(self.family, prev_month, self.month), 0)
        self.assertFalse(CategoryPlan.objects.filter(month=self.month).exists())


class ArchiveCategoryPlansTests(BudgetTestCase):
    def test_deletes_plans_from_month_onwards(self):
        before = services.add_months(self.month, -1)
        after = services.add_months(self.month, 1)
        self.make_plan(category=self.cafe, month=before, amount="1000")
        self.make_plan(category=self.cafe, month=self.month, amount="2000")
        self.make_plan(category=self.cafe, month=after, amount="3000")
        self.make_plan(category=self.groceries, month=self.month, amount="5000")

        services.archive_category_plans(self.cafe, date(self.today.year, self.today.month, 20))

        months = set(CategoryPlan.objects.filter(category=self.cafe).values_list("month", flat=True))
        self.assertEqual(months, {before})
        self.assertTrue(CategoryPlan.objects.filter(category=self.groceries, month=self.month).exists())


class CategoryInUseTests(BudgetTestCase):
    def test_unused_category(self):
        self.assertFalse(services.category_in_use(self.cafe))

    def test_category_with_expense(self):
        self.make_expense(category=self.cafe, amount="100")
        self.assertTrue(services.category_in_use(self.cafe))

    def test_category_with_plan(self):
        self.make_plan(category=self.cafe, amount="100")
        self.assertTrue(services.category_in_use(self.cafe))

    def test_other_family_usage_does_not_count(self):
        self.make_expense(
            category=self.other_category, envelope=self.other_envelope, family=self.other_family, member=self.outsider
        )
        self.assertTrue(services.category_in_use(self.other_category))
        self.assertFalse(services.category_in_use(self.cafe))


class EnvelopeTests(BudgetTestCase):
    def test_default_envelope_cannot_be_deleted(self):
        self.assertFalse(services.envelope_can_delete(self.default_envelope))

    def test_empty_custom_envelope_can_be_deleted(self):
        vacation = self.make_envelope(name="Отпуск")
        self.assertTrue(services.envelope_can_delete(vacation))

    def test_envelope_with_contribution_cannot_be_deleted(self):
        vacation = self.make_envelope(name="Отпуск")
        self.make_contribution(envelope=vacation, amount="100")
        self.assertFalse(services.envelope_can_delete(vacation))

    def test_envelope_with_expense_cannot_be_deleted(self):
        vacation = self.make_envelope(name="Отпуск")
        self.make_expense(envelope=vacation, amount="100")
        self.assertFalse(services.envelope_can_delete(vacation))

    def test_envelopes_overview(self):
        vacation = self.make_envelope(name="Отпуск", goal_amount=Decimal("100000"), note="На море")
        self.make_contribution(amount="5000")
        self.make_expense(amount="1200")
        self.make_contribution(amount="30000", envelope=vacation, member=self.member)
        self.make_expense(amount="2000", envelope=vacation, category=self.cafe)

        overview = services.envelopes_overview(self.family)
        self.assertEqual(overview["total_contributed"], Decimal("35000.00"))
        self.assertEqual(overview["total_spent"], Decimal("3200.00"))
        self.assertEqual(overview["total_balance"], Decimal("31800.00"))

        names = [item["name"] for item in overview["envelopes"]]
        self.assertEqual(names, ["Семейный конверт", "Отпуск"])

        default_item, vacation_item = overview["envelopes"]
        self.assertTrue(default_item["is_default"])
        self.assertEqual(default_item["balance"], Decimal("3800.00"))
        self.assertIsNone(default_item["goal_amount"])
        self.assertFalse(default_item["goal_reached"])

        self.assertFalse(vacation_item["is_default"])
        self.assertEqual(vacation_item["contributed"], Decimal("30000.00"))
        self.assertEqual(vacation_item["spent"], Decimal("2000.00"))
        self.assertEqual(vacation_item["balance"], Decimal("28000.00"))
        self.assertEqual(vacation_item["goal_amount"], Decimal("100000.00"))
        self.assertEqual(vacation_item["goal_pct_str"], "28.0")
        self.assertEqual(vacation_item["goal_pct_int"], 28)
        self.assertEqual(vacation_item["goal_left"], Decimal("72000.00"))
        self.assertFalse(vacation_item["goal_reached"])

    def test_goal_reached_and_clipped_percent(self):
        saving = self.make_envelope(name="Подушка", goal_amount=Decimal("10000"))
        self.make_contribution(amount="12000", envelope=saving)
        overview = services.envelopes_overview(self.family)
        item = next(i for i in overview["envelopes"] if i["id"] == saving.pk)
        self.assertTrue(item["goal_reached"])
        self.assertEqual(item["goal_pct_str"], "100.0")
        self.assertEqual(item["goal_pct_int"], 100)
        self.assertEqual(item["goal_left"], Decimal("0.00"))

    def test_negative_balance_gives_zero_goal_percent(self):
        saving = self.make_envelope(name="Подушка", goal_amount=Decimal("10000"))
        self.make_expense(amount="500", envelope=saving)
        overview = services.envelopes_overview(self.family)
        item = next(i for i in overview["envelopes"] if i["id"] == saving.pk)
        self.assertEqual(item["balance"], Decimal("-500.00"))
        self.assertEqual(item["goal_pct_str"], "0.0")
        self.assertEqual(item["goal_pct_int"], 0)
        self.assertEqual(item["goal_left"], Decimal("10500.00"))
        self.assertFalse(item["goal_reached"])

    def test_envelope_detail_data(self):
        vacation = self.make_envelope(name="Отпуск", goal_amount=Decimal("50000"))
        self.make_contribution(amount="1000", envelope=vacation, contributed_at=self.today - timedelta(days=2), comment="Первый")
        self.make_contribution(amount="2000", envelope=vacation, contributed_at=self.today, comment="Второй")
        self.make_contribution(amount="7000", envelope=self.default_envelope, comment="Мимо")
        for index in range(15):
            self.make_expense(
                amount="10",
                envelope=vacation,
                spent_at=self.today - timedelta(days=index),
                comment=f"Трата {index}",
            )

        detail = services.envelope_detail_data(self.family, vacation)
        self.assertEqual(detail["contributed"], Decimal("3000.00"))
        self.assertEqual(detail["spent"], Decimal("150.00"))
        self.assertEqual(detail["balance"], Decimal("2850.00"))
        self.assertEqual(detail["contributions_count"], 2)
        self.assertEqual([c.comment for c in detail["contributions"]], ["Второй", "Первый"])
        self.assertEqual(detail["expenses_count"], 15)
        self.assertEqual(len(detail["recent_expenses"]), 12)
        self.assertEqual(detail["recent_expenses"][0].comment, "Трата 0")
        self.assertFalse(detail["can_delete"])  # в конверте есть операции
        self.assertEqual(detail["goal_amount"], Decimal("50000.00"))

    def test_envelope_detail_can_delete_flag(self):
        vacation = self.make_envelope(name="Отпуск")
        self.assertTrue(services.envelope_detail_data(self.family, vacation)["can_delete"])
        self.make_contribution(amount="100", envelope=vacation)
        self.assertFalse(services.envelope_detail_data(self.family, vacation)["can_delete"])
        self.assertFalse(services.envelope_detail_data(self.family, self.default_envelope)["can_delete"])


class MemberStatsTests(BudgetTestCase):
    def test_current_members_including_zero_and_former_with_ops(self):
        former = User.objects.create_user(email="former@test.ru", name="Бывший", password="x")
        Membership.objects.create(user=former, family=self.family)
        self.make_expense(amount="600", category=self.groceries, member=self.user)
        self.make_expense(amount="300", category=self.groceries, member=self.user)
        self.make_expense(amount="200", category=self.cafe, member=self.user)
        self.make_expense(amount="300", category=self.cafe, member=self.member)
        self.make_contribution(amount="5000", member=self.member)
        self.make_expense(amount="400", category=self.transport, member=former)
        Membership.objects.filter(user=former).delete()

        stats = services.member_stats(self.family, self.month, services.add_months(self.month, 1))
        self.assertEqual([s["user"] for s in stats], [self.user, self.member, former])

        admin, member, former_stat = stats
        self.assertTrue(admin["is_current"])
        self.assertTrue(admin["is_admin"])
        self.assertEqual(admin["spent"], Decimal("1100.00"))
        self.assertEqual(admin["expense_count"], 3)
        self.assertEqual(admin["contributed"], Decimal("0.00"))
        self.assertEqual(admin["net"], Decimal("-1100.00"))
        self.assertEqual(admin["share"], 61.1)
        self.assertEqual(admin["share_label"], "61%")
        self.assertEqual([c["name"] for c in admin["categories"]], ["Продукты", "Кафе и рестораны"])
        self.assertEqual(admin["categories"][0]["total"], Decimal("900.00"))
        self.assertEqual(admin["categories"][0]["count"], 2)
        self.assertEqual(admin["top_categories"], admin["categories"][:2])
        self.assertEqual(admin["extra_categories_count"], 0)

        self.assertFalse(member["is_admin"])
        self.assertEqual(member["spent"], Decimal("300.00"))
        self.assertEqual(member["contributed"], Decimal("5000.00"))
        self.assertEqual(member["net"], Decimal("4700.00"))
        self.assertEqual(member["share"], 16.7)

        self.assertFalse(former_stat["is_current"])
        self.assertIsNone(former_stat["joined_at"])
        self.assertEqual(former_stat["spent"], Decimal("400.00"))
        self.assertEqual(former_stat["share"], 22.2)
        self.assertEqual(former_stat["share_label"], "22%")

    def test_top_categories_and_extra_count(self):
        self.make_expense(amount="100", category=self.cafe, member=self.user)
        self.make_expense(amount="200", category=self.transport, member=self.user)
        self.make_expense(amount="400", category=self.groceries, member=self.user)
        self.make_expense(amount="300", category=self.health, member=self.user)
        stats = services.member_stats(self.family, self.month, services.add_months(self.month, 1))
        admin = stats[0]
        names = [c["name"] for c in admin["categories"]]
        self.assertEqual(names, ["Продукты", "Здоровье", "Транспорт", "Кафе и рестораны"])
        self.assertEqual([c["name"] for c in admin["top_categories"]], ["Продукты", "Здоровье"])
        self.assertEqual(admin["extra_categories_count"], 2)
        self.assertEqual(admin["categories"][0]["share"], 40.0)
        self.assertEqual(admin["categories"][0]["share_label"], "40%")

    def test_former_member_without_operations_is_hidden(self):
        former = User.objects.create_user(email="former@test.ru", name="Бывший", password="x")
        membership = Membership.objects.create(user=former, family=self.family)
        membership.delete()
        stats = services.member_stats(self.family, self.month, services.add_months(self.month, 1))
        self.assertEqual([s["user"] for s in stats], [self.user, self.member])

    def test_period_filter_excludes_other_days(self):
        prev_month = services.add_months(self.month, -1)
        self.make_expense(amount="100", spent_at=prev_month, member=self.user)
        self.make_expense(amount="200", spent_at=date(prev_month.year, prev_month.month, 15), member=self.member)
        stats = services.member_stats(self.family, self.month, services.add_months(self.month, 1))
        self.assertEqual(stats[0]["spent"], Decimal("0.00"))
        self.assertEqual(stats[1]["spent"], Decimal("0.00"))
        self.assertEqual(stats[0]["share_label"], "0%")

    def test_former_member_contribution_only(self):
        former = User.objects.create_user(email="former@test.ru", name="Бывший", password="x")
        Membership.objects.create(user=former, family=self.family)
        self.make_contribution(amount="1000", member=former)
        Membership.objects.filter(user=former).delete()
        stats = services.member_stats(self.family, self.month, services.add_months(self.month, 1))
        former_stat = stats[-1]
        self.assertFalse(former_stat["is_current"])
        self.assertEqual(former_stat["contributed"], Decimal("1000.00"))
        self.assertEqual(former_stat["spent"], Decimal("0.00"))


class RecentOperationsTests(BudgetTestCase):
    def test_mixes_expenses_and_contributions_sorted_by_date(self):
        today = self.today
        self.make_expense(amount="500", comment="Пятёрочка", spent_at=today - timedelta(days=2))
        self.make_contribution(amount="10000", comment="Зарплата", contributed_at=today - timedelta(days=1))
        self.make_expense(amount="300", comment="", category=self.cafe, spent_at=today)

        ops = services.recent_operations(self.family, limit=6, today=today)
        self.assertEqual([op.kind for op in ops], ["expense", "contribution", "expense"])
        first, second, third = ops

        self.assertEqual(first.title, "Кафе и рестораны")
        self.assertEqual(first.subtitle, "")
        self.assertEqual(first.emoji, self.cafe.emoji)
        self.assertEqual(first.member_name, self.user.name)
        self.assertEqual(first.date_short, "Сегодня")
        self.assertFalse(first.is_income)
        self.assertEqual(first.edit_url, f"/expenses/{first.pk}/edit/")

        self.assertEqual(second.title, "Зарплата")
        self.assertEqual(second.subtitle, "«Семейный конверт»")
        self.assertTrue(second.is_income)
        self.assertEqual(second.date_short, "Вчера")
        self.assertEqual(second.edit_url, f"/contributions/{second.pk}/edit/")

        self.assertEqual(third.title, "Пятёрочка")
        self.assertEqual(third.subtitle, "Продукты")
        self.assertEqual(third.date_short, relative_short(today - timedelta(days=2), today))
        self.assertEqual(third.amount, Decimal("500.00"))

    def test_fallback_title_for_contribution_without_comment(self):
        self.make_contribution(amount="100", comment="")
        ops = services.recent_operations(self.family, today=self.today)
        self.assertEqual(ops[0].title, "Пополнение конверта")

    def test_limit_is_respected(self):
        for index in range(5):
            self.make_expense(amount="10", comment=f"Трата {index}")
        for index in range(4):
            self.make_contribution(amount="20", comment=f"Взнос {index}")
        ops = services.recent_operations(self.family, limit=6, today=self.today)
        self.assertEqual(len(ops), 6)

    def test_other_family_is_not_included(self):
        self.make_expense(
            amount="1",
            category=self.other_category,
            envelope=self.other_envelope,
            family=self.other_family,
            member=self.outsider,
        )
        self.assertEqual(services.recent_operations(self.family, today=self.today), [])


class DashboardDataTests(BudgetTestCase):
    def test_empty_month(self):
        data = services.dashboard_data(self.family, self.month, today=self.today)
        self.assertEqual(data["month_spent"], Decimal("0.00"))
        self.assertEqual(data["month_contributed"], Decimal("0.00"))
        self.assertEqual(data["month_net"], Decimal("0.00"))
        self.assertEqual(data["expenses_count"], 0)
        self.assertEqual(len(data["daily"]), data["plan"]["days_in_month"])
        self.assertFalse(data["daily_has_data"])
        self.assertIsNone(data["peak"])
        self.assertEqual(data["by_category"], [])
        self.assertEqual(data["recent_ops"], [])
        self.assertEqual(len(data["by_member"]), 2)

    def test_monthly_totals_daily_bars_and_flags(self):
        today = date(2026, 12, 17)
        month = date(2026, 12, 1)
        self.make_expense(amount="1000", spent_at=date(2026, 12, 5), category=self.groceries)
        self.make_expense(amount="500", spent_at=date(2026, 12, 5), category=self.cafe)
        self.make_expense(amount="2000", spent_at=date(2026, 12, 17), category=self.groceries)
        self.make_contribution(amount="10000", contributed_at=date(2026, 12, 10))
        self.make_expense(amount="999", spent_at=date(2026, 11, 30), category=self.groceries)

        data = services.dashboard_data(self.family, month, today=today)
        self.assertEqual(data["month_spent"], Decimal("3500.00"))
        self.assertEqual(data["month_contributed"], Decimal("10000.00"))
        self.assertEqual(data["month_net"], Decimal("6500.00"))
        self.assertEqual(data["total_balance"], Decimal("5501.00"))
        self.assertEqual(data["all_time_contributed"], Decimal("10000.00"))
        self.assertEqual(data["all_time_spent"], Decimal("4499.00"))
        self.assertEqual(data["expenses_count"], 3)
        self.assertTrue(data["daily_has_data"])

        daily = data["daily"]
        self.assertEqual(len(daily), 31)
        day5 = daily[4]
        self.assertEqual(day5["date"], date(2026, 12, 5))
        self.assertEqual(day5["iso"], "2026-12-05")
        self.assertEqual(day5["amount"], Decimal("1500.00"))
        self.assertEqual(day5["height"], "75.0")
        self.assertFalse(day5["is_today"])
        self.assertFalse(day5["is_future"])
        self.assertFalse(day5["is_peak"])
        self.assertTrue(day5["show_label"])

        day17 = daily[16]
        self.assertTrue(day17["is_today"])
        self.assertTrue(day17["is_peak"])
        self.assertEqual(day17["height"], "100.0")
        self.assertEqual(day17["amount"], Decimal("2000.00"))

        day18 = daily[17]
        self.assertTrue(day18["is_future"])
        self.assertFalse(day18["is_today"])
        self.assertEqual(day18["height"], "0")
        self.assertEqual(data["peak"]["day"], 17)

        day1 = daily[0]
        self.assertTrue(day1["show_label"])
        self.assertFalse(daily[1]["show_label"])
        self.assertTrue(daily[30]["show_label"])

    def test_small_day_has_minimum_bar_height(self):
        self.make_expense(amount="1000", spent_at=date(2026, 12, 5))
        self.make_expense(amount="1", spent_at=date(2026, 12, 6))
        data = services.dashboard_data(self.family, date(2026, 12, 1), today=date(2026, 12, 17))
        self.assertEqual(data["daily"][5]["height"], "3.0")

    def test_by_category_breakdown(self):
        today = date(2026, 12, 17)
        month = date(2026, 12, 1)
        self.make_expense(amount="6000", spent_at=date(2026, 12, 1), category=self.groceries)
        self.make_expense(amount="3000", spent_at=date(2026, 12, 2), category=self.cafe)
        self.make_expense(amount="1000", spent_at=date(2026, 12, 3), category=self.cafe, member=self.member)
        for category, amount in (
            (self.transport, 500),
            (self.health, 400),
            (self.categories["Жильё и ЖКХ"], 300),
            (self.categories["Одежда"], 200),
            (self.categories["Дети"], 100),
            (self.categories["Развлечения"], 50),
        ):
            self.make_expense(amount=amount, spent_at=date(2026, 12, 4), category=category)

        data = services.dashboard_data(self.family, month, today=today)
        names = [c["name"] for c in data["by_category"]]
        self.assertEqual(names[0], "Продукты")
        self.assertEqual(names[1], "Кафе и рестораны")
        self.assertEqual(len(data["by_category"]), 8)
        self.assertEqual(len(data["by_category_top"]), 5)
        self.assertEqual(len(data["by_category_more"]), 3)

        groceries = data["by_category"][0]
        self.assertEqual(groceries["total"], Decimal("6000.00"))
        self.assertEqual(groceries["count"], 1)
        self.assertEqual(groceries["share"], 51.9)
        self.assertEqual(groceries["share_label"], "52%")
        self.assertEqual(groceries["bar_width"], "51.9")

        cafe = data["by_category"][1]
        self.assertEqual(cafe["total"], Decimal("4000.00"))
        self.assertEqual(cafe["count"], 2)
        self.assertEqual(cafe["share"], 34.6)

        smallest = data["by_category"][-1]
        self.assertEqual(smallest["bar_width"], "2.0")  # минимальная ширина полосы

    def test_by_member_sorted_by_spent(self):
        month = self.month
        self.make_expense(amount="1000", member=self.user)
        self.make_expense(amount="3000", member=self.member, category=self.cafe)
        data = services.dashboard_data(self.family, month, today=self.today)
        self.assertEqual([m["user"] for m in data["by_member"]], [self.member, self.user])
        self.assertEqual(data["by_member"][0]["spent"], Decimal("3000.00"))

    def test_other_family_data_is_isolated(self):
        self.make_expense(
            amount="777",
            category=self.other_category,
            envelope=self.other_envelope,
            family=self.other_family,
            member=self.outsider,
        )
        data = services.dashboard_data(self.family, self.month, today=self.today)
        self.assertEqual(data["month_spent"], Decimal("0.00"))
        self.assertEqual(data["expenses_count"], 0)


class CalendarDataTests(BudgetTestCase):
    def test_december_2026_layout_starts_on_tuesday(self):
        data = services.calendar_data(self.family, date(2026, 12, 1), today=date(2026, 12, 17))
        weeks = data["weeks"]
        self.assertEqual(len(weeks), 5)
        self.assertTrue(all(len(week) == 7 for week in weeks))
        # 1 декабря 2026 — вторник (индекс 1, понедельник — 0)
        self.assertIsNone(weeks[0][0])
        self.assertEqual(weeks[0][1]["day"], 1)
        self.assertEqual(weeks[0][6]["day"], 6)
        self.assertEqual(weeks[1][0]["day"], 7)
        self.assertEqual(weeks[4][3]["day"], 31)
        self.assertIsNone(weeks[4][4])
        self.assertEqual(len(data["calendar_cells"]), 31)
        self.assertFalse(data["calendar_has_data"])
        self.assertEqual(data["calendar_month_total"], Decimal("0.00"))
        self.assertEqual(data["calendar_month_count"], 0)

    def test_levels_and_compact_amounts(self):
        # Максимум дня — 1000, пороги 0.25 / 0.5 / 0.75
        self.make_expense(amount="1000", spent_at=date(2026, 12, 1))
        self.make_expense(amount="250", spent_at=date(2026, 12, 2))
        self.make_expense(amount="500", spent_at=date(2026, 12, 3))
        self.make_expense(amount="750", spent_at=date(2026, 12, 4))
        self.make_expense(amount="400", spent_at=date(2026, 12, 5))
        self.make_expense(amount="600", spent_at=date(2026, 12, 5))
        self.make_expense(amount="100", spent_at=date(2026, 12, 6), category=self.cafe)

        data = services.calendar_data(self.family, date(2026, 12, 1), today=date(2026, 12, 17))
        cells = {cell["day"]: cell for cell in data["calendar_cells"]}
        self.assertEqual(cells[1]["level"], 4)
        self.assertEqual(cells[2]["level"], 1)
        self.assertEqual(cells[3]["level"], 2)
        self.assertEqual(cells[4]["level"], 3)
        self.assertEqual(cells[5]["level"], 4)
        self.assertEqual(cells[6]["level"], 1)
        self.assertEqual(cells[7]["level"], 0)
        self.assertEqual(cells[1]["amount_compact"], "1к")
        self.assertEqual(cells[2]["amount_compact"], "250")
        self.assertEqual(cells[7]["amount_compact"], "")
        self.assertEqual(cells[5]["count"], 2)
        self.assertEqual(cells[5]["amount"], Decimal("1000.00"))
        self.assertFalse(cells[1]["is_future"])
        self.assertTrue(cells[18]["is_future"])
        self.assertTrue(cells[17]["is_today"])
        self.assertTrue(data["calendar_has_data"])
        self.assertEqual(data["calendar_month_total"], Decimal("3600.00"))
        self.assertEqual(data["calendar_month_count"], 7)

    def test_current_month_selects_today_by_default(self):
        self.make_expense(amount="100", spent_at=date(2026, 12, 5))
        data = services.calendar_data(self.family, date(2026, 12, 1), today=date(2026, 12, 17))
        selected = data["calendar_selected"]
        self.assertEqual(selected["date"], date(2026, 12, 17))
        self.assertEqual(selected["iso"], "2026-12-17")
        self.assertTrue(selected["is_today"])
        self.assertEqual(selected["label"], "17 декабря")
        self.assertEqual(selected["weekday"], "четверг")
        self.assertEqual(selected["expenses"], [])
        self.assertEqual(selected["count"], 0)
        self.assertEqual(selected["prev_day_iso"], "2026-12-16")
        self.assertEqual(selected["next_day_iso"], "2026-12-18")
        self.assertFalse(selected["is_future"])
        cells = {cell["day"]: cell for cell in data["calendar_cells"]}
        self.assertTrue(cells[17]["is_selected"])
        self.assertFalse(cells[5]["is_selected"])

    def test_explicit_day_selection(self):
        self.make_expense(amount="100", spent_at=date(2026, 12, 5), comment="Пятёрочка")
        self.make_expense(amount="250", spent_at=date(2026, 12, 5), category=self.cafe, comment="Кофе")
        data = services.calendar_data(
            self.family, date(2026, 12, 1), day_raw="2026-12-05", today=date(2026, 12, 17)
        )
        selected = data["calendar_selected"]
        self.assertEqual(selected["date"], date(2026, 12, 5))
        self.assertEqual(selected["total"], Decimal("350.00"))
        self.assertEqual(selected["count"], 2)
        self.assertEqual({e.comment for e in selected["expenses"]}, {"Пятёрочка", "Кофе"})
        self.assertEqual(selected["prev_day_iso"], "2026-12-04")
        self.assertEqual(selected["next_day_iso"], "2026-12-06")

    def test_day_outside_month_falls_back(self):
        data = services.calendar_data(
            self.family, date(2026, 12, 1), day_raw="2026-11-30", today=date(2026, 12, 17)
        )
        self.assertEqual(data["calendar_selected"]["date"], date(2026, 12, 17))

    def test_first_day_has_no_previous(self):
        data = services.calendar_data(
            self.family, date(2026, 12, 1), day_raw="2026-12-01", today=date(2026, 12, 17)
        )
        selected = data["calendar_selected"]
        self.assertEqual(selected["prev_day_iso"], "")
        self.assertEqual(selected["prev_day_label"], "")
        self.assertEqual(selected["next_day_iso"], "2026-12-02")

    def test_last_day_has_no_next(self):
        data = services.calendar_data(
            self.family, date(2026, 12, 1), day_raw="2026-12-31", today=date(2026, 12, 17)
        )
        selected = data["calendar_selected"]
        self.assertEqual(selected["next_day_iso"], "")
        self.assertEqual(selected["prev_day_iso"], "2026-12-30")
        self.assertTrue(selected["is_future"])

    def test_past_month_selects_day_with_max_total(self):
        self.make_expense(amount="100", spent_at=date(2026, 11, 3))
        self.make_expense(amount="500", spent_at=date(2026, 11, 12))
        self.make_expense(amount="200", spent_at=date(2026, 11, 14), category=self.cafe)
        self.make_expense(amount="700", spent_at=date(2026, 11, 20))
        data = services.calendar_data(self.family, date(2026, 11, 1), today=date(2026, 12, 17))
        selected = data["calendar_selected"]
        self.assertEqual(selected["date"], date(2026, 11, 20))
        self.assertEqual(selected["total"], Decimal("700.00"))
        self.assertEqual(selected["count"], 1)

    def test_past_month_tie_picks_earliest_day(self):
        self.make_expense(amount="500", spent_at=date(2026, 11, 12))
        self.make_expense(amount="500", spent_at=date(2026, 11, 3))
        data = services.calendar_data(self.family, date(2026, 11, 1), today=date(2026, 12, 17))
        self.assertEqual(data["calendar_selected"]["date"], date(2026, 11, 3))

    def test_empty_past_month_selects_nothing(self):
        data = services.calendar_data(self.family, date(2026, 11, 1), today=date(2026, 12, 17))
        self.assertIsNone(data["calendar_selected"])
        self.assertTrue(all(not cell["is_selected"] for cell in data["calendar_cells"]))

    def test_future_month_selects_nothing(self):
        data = services.calendar_data(self.family, date(2027, 2, 1), today=date(2026, 12, 17))
        self.assertIsNone(data["calendar_selected"])
        self.assertEqual(len(data["weeks"]), 4)  # февраль 2027 начинается в понедельник, 28 дней


class GroupExpensesByDayTests(BudgetTestCase):
    def test_groups_by_day_with_headings_and_totals(self):
        today = date(2026, 12, 17)
        e1 = self.make_expense(amount="100", spent_at=date(2026, 12, 17), comment="Сегодня 1")
        e2 = self.make_expense(amount="200", spent_at=date(2026, 12, 17), comment="Сегодня 2", category=self.cafe)
        e3 = self.make_expense(amount="300", spent_at=date(2026, 12, 16), comment="Вчера")
        e4 = self.make_expense(amount="400", spent_at=date(2026, 12, 10), comment="Давно")

        groups = services.group_expenses_by_day([e1, e2, e3, e4], today=today)
        self.assertEqual(len(groups), 3)
        first, second, third = groups
        self.assertEqual(first["date"], date(2026, 12, 17))
        self.assertEqual(first["title"], "17 декабря")
        self.assertEqual(first["relative"], "Сегодня")
        self.assertEqual(first["weekday"], "четверг")
        self.assertEqual(first["items"], [e1, e2])
        self.assertEqual(first["total"], Decimal("300.00"))
        self.assertEqual(second["relative"], "Вчера")
        self.assertEqual(second["total"], Decimal("300.00"))
        self.assertEqual(third["relative"], "")
        self.assertEqual(third["title"], "10 декабря")
        self.assertEqual(third["weekday"], "четверг")

    def test_empty_list(self):
        self.assertEqual(services.group_expenses_by_day([], today=date(2026, 12, 17)), [])
