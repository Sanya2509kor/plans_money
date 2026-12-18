from datetime import date, timedelta
from decimal import Decimal

from django import forms
from django.test import TestCase

from accounts.models import User
from budget.constants import COLOR_PALETTE
from budget.forms import (
    CategoryForm,
    ContributionForm,
    EnvelopeForm,
    ExpenseForm,
    MoneyField,
    PlanForm,
)
from budget.models import CategoryPlan, Membership

from .base import BudgetTestCase


class MoneyFieldTests(TestCase):
    def test_parses_russian_and_plain_formats(self):
        field = MoneyField()
        cases = {
            "1500": "1500.00",
            "1 500,50": "1500.50",
            "1\xa0500,50": "1500.50",
            "1500.5": "1500.50",
            "1,500.50": "1500.50",
            "1.500,50": "1500.50",
            "1.500.000": "1500000.00",
            "1,500,000": "1500000.00",
            "2 000 ₽": "2000.00",
            "1 000 руб.": "1000.00",
            "300 $": "300.00",
            "12,5 €": "12.50",
            "50 Br": "50.00",
        }
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(field.clean(raw), Decimal(expected))

    def _messages(self, raw, **kwargs):
        field = MoneyField(**kwargs)
        with self.assertRaises(forms.ValidationError) as ctx:
            field.clean(raw)
        return ctx.exception.messages

    def test_invalid_text(self):
        self.assertEqual(
            self._messages("abc"), ["Введите сумму цифрами, например 1500 или 1500,50."]
        )
        self.assertEqual(
            self._messages("12-34"), ["Введите сумму цифрами, например 1500 или 1500,50."]
        )

    def test_zero_and_negative_rejected(self):
        self.assertEqual(self._messages("0"), ["Сумма должна быть больше нуля."])
        self.assertEqual(self._messages("-5"), ["Сумма должна быть больше нуля."])
        self.assertEqual(self._messages("−5"), ["Сумма должна быть больше нуля."])

    def test_zero_min_value_has_its_own_message(self):
        field = MoneyField(min_value=Decimal("0"))
        self.assertEqual(field.clean("0"), Decimal("0.00"))
        self.assertEqual(
            self._messages("-1", min_value=Decimal("0")),
            ["Сумма не может быть отрицательной."],
        )

    def test_too_many_decimals(self):
        self.assertEqual(
            self._messages("12.345"), ["Не больше двух знаков после запятой."]
        )

    def test_too_big(self):
        self.assertEqual(self._messages("99999999999"), ["Слишком большая сумма."])

    def test_optional_field_accepts_empty(self):
        field = MoneyField(required=False)
        self.assertIsNone(field.clean(""))


class ExpenseFormTests(BudgetTestCase):
    def test_valid_data(self):
        form = ExpenseForm(self.expense_post_data(), family=self.family)
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data["amount"], Decimal("1500.00"))
        self.assertEqual(form.cleaned_data["category"], self.groceries)
        self.assertEqual(form.cleaned_data["spent_at"], self.today)
        self.assertEqual(form.cleaned_data["member"], self.member)
        self.assertEqual(form.cleaned_data["envelope"], self.default_envelope)

    def test_amount_and_comment_are_normalized(self):
        form = ExpenseForm(
            self.expense_post_data(amount="1 200,50", comment="  Пятёрочка   на   неделю "),
            family=self.family,
        )
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data["amount"], Decimal("1200.50"))
        self.assertEqual(form.cleaned_data["comment"], "Пятёрочка на неделю")

    def test_comment_is_optional(self):
        form = ExpenseForm(self.expense_post_data(comment="   "), family=self.family)
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data["comment"], "")

    def test_amount_zero_rejected(self):
        form = ExpenseForm(self.expense_post_data(amount="0"), family=self.family)
        self.assertFalse(form.is_valid())
        self.assertEqual(form.errors["amount"], ["Сумма должна быть больше нуля."])

    def test_amount_invalid_rejected(self):
        form = ExpenseForm(self.expense_post_data(amount="много"), family=self.family)
        self.assertFalse(form.is_valid())
        self.assertIn("amount", form.errors)

    def test_future_date_rejected(self):
        tomorrow = self.today + timedelta(days=1)
        form = ExpenseForm(
            self.expense_post_data(spent_at=tomorrow.isoformat()), family=self.family
        )
        self.assertFalse(form.is_valid())
        self.assertEqual(
            form.errors["spent_at"], ["Дата траты не может быть в будущем."]
        )

    def test_today_is_allowed(self):
        form = ExpenseForm(
            self.expense_post_data(spent_at=self.today.isoformat()), family=self.family
        )
        self.assertTrue(form.is_valid(), form.errors)

    def test_category_is_required(self):
        data = self.expense_post_data()
        data.pop("category")
        form = ExpenseForm(data, family=self.family)
        self.assertFalse(form.is_valid())
        self.assertEqual(form.errors["category"], ["Выберите категорию."])

    def test_selects_have_russian_empty_labels(self):
        form = ExpenseForm(family=self.family)
        self.assertEqual(form.fields["member"].empty_label, "Выберите участника")
        self.assertEqual(form.fields["envelope"].empty_label, "Выберите конверт")

    def test_other_family_objects_are_rejected(self):
        form = ExpenseForm(
            self.expense_post_data(
                category=self.other_category.pk,
                envelope=self.other_envelope.pk,
                member=self.outsider.pk,
            ),
            family=self.family,
        )
        self.assertFalse(form.is_valid())
        self.assertIn("category", form.errors)
        self.assertIn("envelope", form.errors)
        self.assertIn("member", form.errors)

    def test_category_choices_include_only_active_categories(self):
        self.cafe.is_archived = True
        self.cafe.save(update_fields=["is_archived"])
        form = ExpenseForm(family=self.family)
        choice_ids = {c.pk for c in form.fields["category"].queryset}
        self.assertNotIn(self.cafe.pk, choice_ids)
        self.assertIn(self.groceries.pk, choice_ids)

    def test_archived_category_rejected_for_new_expense(self):
        self.cafe.is_archived = True
        self.cafe.save(update_fields=["is_archived"])
        form = ExpenseForm(
            self.expense_post_data(category=self.cafe.pk), family=self.family
        )
        self.assertFalse(form.is_valid())
        self.assertIn("category", form.errors)

    def test_archived_category_allowed_when_editing_existing_expense(self):
        expense = self.make_expense(category=self.cafe, comment="Кофе")
        self.cafe.is_archived = True
        self.cafe.save(update_fields=["is_archived"])
        form = ExpenseForm(
            self.expense_post_data(category=self.cafe.pk, amount="450"),
            family=self.family,
            instance=expense,
        )
        self.assertTrue(form.is_valid(), form.errors)
        updated = form.save()
        self.assertEqual(updated.category, self.cafe)
        self.assertEqual(updated.amount, Decimal("450.00"))

    def test_former_member_is_not_selectable_for_new_expense(self):
        former = User.objects.create_user(
            email="former@test.ru", name="Бывший Участник", password="StrongPass!42"
        )
        Membership.objects.create(user=former, family=self.family)
        old_expense = self.make_expense(member=former, comment="Старая трата")
        Membership.objects.filter(user=former).delete()

        new_form = ExpenseForm(family=self.family)
        self.assertNotIn(former, new_form.fields["member"].queryset)
        rejected = ExpenseForm(
            self.expense_post_data(member=former.pk), family=self.family
        )
        self.assertFalse(rejected.is_valid())
        self.assertIn("member", rejected.errors)

        edit_form = ExpenseForm(
            self.expense_post_data(member=former.pk, comment="Старая трата"),
            family=self.family,
            instance=old_expense,
        )
        self.assertTrue(edit_form.is_valid(), edit_form.errors)

    def test_member_choices_are_ordered_by_join(self):
        form = ExpenseForm(family=self.family)
        self.assertEqual(
            list(form.fields["member"].queryset), [self.user, self.member]
        )

    def test_envelope_choices_default_first(self):
        vacation = self.make_envelope(name="Отпуск")
        form = ExpenseForm(family=self.family)
        choices = list(form.fields["envelope"].queryset)
        self.assertEqual(choices[0], self.default_envelope)
        self.assertIn(vacation, choices)


class ContributionFormTests(BudgetTestCase):
    def test_valid_data(self):
        form = ContributionForm(self.contribution_post_data(), family=self.family)
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data["amount"], Decimal("5000.00"))
        self.assertEqual(form.cleaned_data["envelope"], self.default_envelope)
        self.assertEqual(form.cleaned_data["comment"], "Зарплата")

    def test_future_date_rejected(self):
        tomorrow = self.today + timedelta(days=1)
        form = ContributionForm(
            self.contribution_post_data(contributed_at=tomorrow.isoformat()),
            family=self.family,
        )
        self.assertFalse(form.is_valid())
        self.assertEqual(
            form.errors["contributed_at"], ["Дата пополнения не может быть в будущем."]
        )

    def test_other_family_objects_are_rejected(self):
        form = ContributionForm(
            self.contribution_post_data(
                envelope=self.other_envelope.pk, member=self.outsider.pk
            ),
            family=self.family,
        )
        self.assertFalse(form.is_valid())
        self.assertIn("envelope", form.errors)
        self.assertIn("member", form.errors)

    def test_envelope_is_required(self):
        data = self.contribution_post_data()
        data.pop("envelope")
        form = ContributionForm(data, family=self.family)
        self.assertFalse(form.is_valid())
        self.assertEqual(form.errors["envelope"], ["Выберите конверт."])

    def test_selects_have_russian_empty_labels(self):
        form = ContributionForm(family=self.family)
        self.assertEqual(form.fields["member"].empty_label, "Выберите участника")
        self.assertEqual(form.fields["envelope"].empty_label, "Выберите конверт")

    def test_negative_amount_rejected(self):
        form = ContributionForm(
            self.contribution_post_data(amount="-100"), family=self.family
        )
        self.assertFalse(form.is_valid())
        self.assertEqual(form.errors["amount"], ["Сумма должна быть больше нуля."])


class CategoryFormTests(BudgetTestCase):
    def test_new_form_has_defaults(self):
        form = CategoryForm(family=self.family)
        self.assertEqual(form.initial["emoji"], "🛒")
        self.assertEqual(form.initial["color"], COLOR_PALETTE[0])

    def test_valid_create(self):
        form = CategoryForm(
            {"name": "  Спорт   и отдых ", "emoji": "⚽", "color": COLOR_PALETTE[1]},
            family=self.family,
        )
        self.assertTrue(form.is_valid(), form.errors)
        category = form.save(commit=False)
        category.family = self.family
        category.save()
        self.assertEqual(category.name, "Спорт и отдых")
        self.assertEqual(category.emoji, "⚽")
        self.assertEqual(category.family, self.family)

    def test_duplicate_name_is_rejected_case_insensitively(self):
        form = CategoryForm(
            {"name": "продукты", "emoji": "🛒", "color": COLOR_PALETTE[0]},
            family=self.family,
        )
        self.assertFalse(form.is_valid())
        self.assertEqual(
            form.errors["name"], ["Категория с таким названием уже есть."]
        )

    def test_same_name_in_other_family_is_allowed(self):
        form = CategoryForm(
            {"name": "Спорт", "emoji": "⚽", "color": COLOR_PALETTE[0]},
            family=self.other_family,
        )
        self.assertTrue(form.is_valid(), form.errors)

    def test_editing_own_name_is_allowed(self):
        form = CategoryForm(
            {"name": "Продукты", "emoji": "🥦", "color": COLOR_PALETTE[0]},
            family=self.family,
            instance=self.groceries,
        )
        self.assertTrue(form.is_valid(), form.errors)

    def test_blank_emoji_is_rejected(self):
        form = CategoryForm(
            {"name": "Спорт", "emoji": "   ", "color": COLOR_PALETTE[0]},
            family=self.family,
        )
        self.assertFalse(form.is_valid())
        self.assertEqual(
            form.errors["emoji"], ["Выберите значок или введите символ."]
        )

    def test_unknown_color_is_rejected(self):
        form = CategoryForm(
            {"name": "Спорт", "emoji": "⚽", "color": "#000000"}, family=self.family
        )
        self.assertFalse(form.is_valid())
        self.assertIn("color", form.errors)


class EnvelopeFormTests(BudgetTestCase):
    def _data(self, **overrides):
        data = {
            "name": "Накопления",
            "emoji": "💰",
            "color": COLOR_PALETTE[0],
            "goal_amount": "50000",
            "note": "  На   будущее ",
        }
        data.update(overrides)
        return data

    def test_new_form_has_defaults(self):
        form = EnvelopeForm(family=self.family)
        self.assertEqual(form.initial["emoji"], "✉️")
        self.assertEqual(form.initial["color"], COLOR_PALETTE[0])

    def test_valid_create_with_goal(self):
        form = EnvelopeForm(self._data(), family=self.family)
        self.assertTrue(form.is_valid(), form.errors)
        envelope = form.save(commit=False)
        envelope.family = self.family
        envelope.save()
        self.assertEqual(envelope.name, "Накопления")
        self.assertEqual(envelope.goal_amount, Decimal("50000.00"))
        self.assertEqual(envelope.note, "На будущее")
        self.assertFalse(envelope.is_default)

    def test_goal_is_optional(self):
        form = EnvelopeForm(self._data(goal_amount=""), family=self.family)
        self.assertTrue(form.is_valid(), form.errors)
        self.assertIsNone(form.cleaned_data["goal_amount"])

    def test_zero_goal_is_rejected(self):
        form = EnvelopeForm(self._data(goal_amount="0"), family=self.family)
        self.assertFalse(form.is_valid())
        self.assertEqual(form.errors["goal_amount"], ["Сумма должна быть больше нуля."])

    def test_negative_goal_is_rejected(self):
        form = EnvelopeForm(self._data(goal_amount="-100"), family=self.family)
        self.assertFalse(form.is_valid())
        self.assertIn("goal_amount", form.errors)

    def test_duplicate_name_is_rejected_case_insensitively(self):
        form = EnvelopeForm(
            self._data(name="семейный конверт"), family=self.family
        )
        self.assertFalse(form.is_valid())
        self.assertEqual(
            form.errors["name"], ["Конверт с таким названием уже есть."]
        )

    def test_editing_own_name_is_allowed(self):
        form = EnvelopeForm(
            self._data(name="Семейный конверт", goal_amount=""),
            family=self.family,
            instance=self.default_envelope,
        )
        self.assertTrue(form.is_valid(), form.errors)

    def test_blank_emoji_is_rejected(self):
        form = EnvelopeForm(self._data(emoji=""), family=self.family)
        self.assertFalse(form.is_valid())
        self.assertEqual(
            form.errors["emoji"], ["Выберите значок или введите символ."]
        )


class PlanFormTests(BudgetTestCase):
    def test_fields_only_for_active_categories(self):
        self.cafe.is_archived = True
        self.cafe.save(update_fields=["is_archived"])
        form = PlanForm(family=self.family, month=self.month)
        self.assertIn(f"plan_{self.groceries.pk}", form.fields)
        self.assertNotIn(f"plan_{self.cafe.pk}", form.fields)
        self.assertEqual(len(form.fields), 11)

    def test_initial_values_are_prefilled(self):
        self.make_plan(category=self.groceries, amount="25000.50")
        form = PlanForm(family=self.family, month=self.month)
        self.assertEqual(form.initial[f"plan_{self.groceries.pk}"], "25000.5")
        self.assertEqual(form.initial[f"plan_{self.cafe.pk}"], "")

    def test_save_creates_updates_and_deletes_limits(self):
        self.make_plan(category=self.cafe, amount="5000")
        data = {
            f"plan_{self.groceries.pk}": "30 000",
            f"plan_{self.cafe.pk}": "",  # пусто — лимит удаляется
            f"plan_{self.transport.pk}": "0",  # ноль — тоже удаление
        }
        form = PlanForm(data, family=self.family, month=self.month)
        self.assertTrue(form.is_valid(), form.errors)
        saved = form.save()
        self.assertEqual(saved, 1)
        plans = {p.category_id: p.amount for p in CategoryPlan.objects.filter(family=self.family, month=self.month)}
        self.assertEqual(plans, {self.groceries.pk: Decimal("30000.00")})

    def test_save_updates_existing_plan(self):
        self.make_plan(category=self.groceries, amount="10000")
        form = PlanForm(
            {f"plan_{self.groceries.pk}": "12000,50"}, family=self.family, month=self.month
        )
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.save(), 1)
        plan = CategoryPlan.objects.get(family=self.family, category=self.groceries, month=self.month)
        self.assertEqual(plan.amount, Decimal("12000.50"))

    def test_negative_value_is_rejected(self):
        form = PlanForm(
            {f"plan_{self.groceries.pk}": "-100"}, family=self.family, month=self.month
        )
        self.assertFalse(form.is_valid())
        self.assertEqual(
            form.errors[f"plan_{self.groceries.pk}"],
            ["Сумма не может быть отрицательной."],
        )

    def test_invalid_text_is_rejected(self):
        form = PlanForm(
            {f"plan_{self.groceries.pk}": "abc"}, family=self.family, month=self.month
        )
        self.assertFalse(form.is_valid())
        self.assertIn(f"plan_{self.groceries.pk}", form.errors)

    def test_month_is_normalized_to_first_day(self):
        form = PlanForm({f"plan_{self.groceries.pk}": "1000"}, family=self.family, month=date(self.today.year, self.today.month, 15))
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        plan = CategoryPlan.objects.get(category=self.groceries)
        self.assertEqual(plan.month.day, 1)

    def test_other_family_plans_are_not_touched(self):
        self.make_plan(category=self.other_category, month=self.month, amount="9999", family=self.other_family)
        form = PlanForm({}, family=self.family, month=self.month)
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.save(), 0)
        self.assertTrue(
            CategoryPlan.objects.filter(family=self.other_family, amount=Decimal("9999.00")).exists()
        )

    def test_archived_category_plan_is_not_deleted_by_save(self):
        self.make_plan(category=self.cafe, amount="5000")
        self.cafe.is_archived = True
        self.cafe.save(update_fields=["is_archived"])
        form = PlanForm({}, family=self.family, month=self.month)
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        self.assertTrue(CategoryPlan.objects.filter(category=self.cafe, month=self.month).exists())
