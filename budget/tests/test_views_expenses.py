from datetime import timedelta
from decimal import Decimal
from urllib.parse import unquote

from django.contrib.messages import get_messages
from django.urls import reverse

from accounts.models import User
from budget import services
from budget.formatting import MONTHS_LOW
from budget.models import CategoryPlan, Contribution, Expense, Membership

from .base import BudgetTestCase


def messages_of(response):
    return [str(message) for message in get_messages(response.wsgi_request)]


class AccessTests(BudgetTestCase):
    def test_anonymous_is_redirected_to_login(self):
        urls = [
            reverse("budget:dashboard"),
            reverse("budget:expense_list"),
            reverse("budget:expense_create"),
            reverse("budget:calendar"),
            reverse("budget:plan"),
            reverse("budget:plan_edit"),
            reverse("budget:envelope_list"),
            reverse("budget:envelope_detail", args=[self.default_envelope.pk]),
            reverse("budget:contribution_create"),
            reverse("budget:family"),
            reverse("budget:category_list"),
        ]
        for url in urls:
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 302)
                self.assertTrue(response["Location"].startswith(reverse("accounts:login")))
                self.assertIn(url, unquote(response["Location"]))

    def test_user_without_family_is_redirected_to_onboarding(self):
        loner = User.objects.create_user(email="loner@test.ru", name="Одинокий", password="StrongPass!42")
        self.client.force_login(loner)
        for url in (
            reverse("budget:dashboard"),
            reverse("budget:expense_list"),
            reverse("budget:plan"),
            reverse("budget:envelope_list"),
            reverse("budget:family"),
        ):
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertRedirects(response, reverse("accounts:onboarding"))

    def test_member_can_open_every_regular_page(self):
        self.login_member()
        for url in (
            reverse("budget:dashboard"),
            reverse("budget:expense_list"),
            reverse("budget:expense_create"),
            reverse("budget:calendar"),
            reverse("budget:plan"),
            reverse("budget:plan_edit"),
            reverse("budget:envelope_list"),
            reverse("budget:envelope_detail", args=[self.default_envelope.pk]),
            reverse("budget:contribution_create"),
            reverse("budget:family"),
        ):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)


class DashboardViewTests(BudgetTestCase):
    def test_dashboard_renders_for_current_month(self):
        self.login_admin()
        self.make_expense(amount="1500", comment="Пятёрочка")
        response = self.client.get(reverse("budget:dashboard"))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "budget/dashboard.html")
        self.assertEqual(response.context["active_tab"], "overview")
        self.assertEqual(response.context["month"], self.month)
        self.assertTrue(response.context["is_current_month"])
        self.assertEqual(response.context["month_spent"], Decimal("1500.00"))
        self.assertEqual(response.context["expenses_count"], 1)
        self.assertIn("by_category", response.context)
        self.assertIn("by_member", response.context)
        self.assertIn("plan", response.context)
        self.assertIn("recent_ops", response.context)
        self.assertEqual(response.context["members_count"], 2)
        self.assertIn(response.context["greeting"], [
            "Доброе утро", "Добрый день", "Добрый вечер", "Доброй ночи",
        ])

    def test_dashboard_month_query_param(self):
        self.login_admin()
        prev_month = services.add_months(self.month, -1)
        self.make_expense(amount="700", spent_at=prev_month)
        self.make_expense(amount="1500", spent_at=self.today)
        response = self.client.get(reverse("budget:dashboard") + f"?month={prev_month.isoformat()}")
        self.assertEqual(response.context["month"], prev_month)
        self.assertFalse(response.context["is_current_month"])
        self.assertEqual(response.context["month_spent"], Decimal("700.00"))

    def test_dashboard_invalid_month_falls_back_to_current(self):
        self.login_admin()
        response = self.client.get(reverse("budget:dashboard") + "?month=oops")
        self.assertEqual(response.context["month"], self.month)

    def test_dashboard_for_member(self):
        self.login_member()
        response = self.client.get(reverse("budget:dashboard"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["members_count"], 2)


class ExpenseListViewTests(BudgetTestCase):
    def setUp(self):
        super().setUp()
        self.prev_month = services.add_months(self.month, -1)
        self.vacation = self.make_envelope(name="Отпуск")
        self.e1 = self.make_expense(amount="1500", category=self.groceries, member=self.user, comment="Пятёрочка")
        self.e2 = self.make_expense(
            amount="450", category=self.cafe, member=self.member, spent_at=self.today - timedelta(days=1), comment="Кофейня"
        )
        self.e3 = self.make_expense(
            amount="2500",
            category=self.groceries,
            member=self.member,
            envelope=self.vacation,
            spent_at=self.today - timedelta(days=2),
            comment="Лента",
        )
        self.old = self.make_expense(amount="999", spent_at=self.prev_month, comment="Прошлый месяц")

    def test_lists_only_current_month_by_default(self):
        self.login_admin()
        response = self.client.get(reverse("budget:expense_list"))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "budget/expense_list.html")
        self.assertEqual(response.context["month"], self.month)
        self.assertTrue(response.context["month_has_expenses"])
        self.assertEqual(response.context["filtered_count"], 3)
        self.assertEqual(response.context["filtered_total"], Decimal("4450.00"))
        self.assertEqual(len(response.context["groups"]), 3)
        self.assertEqual(response.context["groups"][0]["date"], self.today)
        self.assertEqual(response.context["groups"][0]["total"], Decimal("1500.00"))
        self.assertFalse(response.context["has_filters"])

    def test_month_param_selects_previous_month(self):
        self.login_admin()
        response = self.client.get(reverse("budget:expense_list") + f"?month={self.prev_month.isoformat()}")
        self.assertEqual(response.context["filtered_count"], 1)
        self.assertEqual(response.context["filtered_total"], Decimal("999.00"))
        self.assertEqual(response.context["groups"][0]["items"], [self.old])

    def test_empty_month_without_expenses(self):
        self.login_admin()
        empty_month = services.add_months(self.month, 1)
        response = self.client.get(reverse("budget:expense_list") + f"?month={empty_month.isoformat()}")
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.context["month_has_expenses"])
        self.assertEqual(response.context["groups"], [])
        self.assertEqual(response.context["filtered_total"], Decimal("0.00"))

    def test_filter_by_member(self):
        self.login_admin()
        response = self.client.get(reverse("budget:expense_list") + f"?member={self.member.pk}")
        self.assertEqual(response.context["selected_member"], self.member.pk)
        self.assertEqual(response.context["filtered_count"], 2)
        self.assertEqual(response.context["filtered_total"], Decimal("2950.00"))
        self.assertTrue(response.context["has_filters"])
        self.assertEqual(response.context["advanced_filters_count"], 0)

    def test_filter_by_category(self):
        self.login_admin()
        response = self.client.get(reverse("budget:expense_list") + f"?category={self.groceries.pk}")
        self.assertEqual(response.context["selected_category"], self.groceries.pk)
        self.assertEqual(response.context["filtered_count"], 2)
        self.assertEqual(response.context["filtered_total"], Decimal("4000.00"))
        self.assertEqual(response.context["advanced_filters_count"], 1)

    def test_filter_by_envelope(self):
        self.login_admin()
        response = self.client.get(reverse("budget:expense_list") + f"?envelope={self.vacation.pk}")
        self.assertEqual(response.context["filtered_count"], 1)
        self.assertEqual(response.context["groups"][0]["items"], [self.e3])

    def test_combined_filters(self):
        self.login_admin()
        response = self.client.get(
            reverse("budget:expense_list")
            + f"?member={self.member.pk}&category={self.groceries.pk}"
        )
        self.assertEqual(response.context["filtered_count"], 1)
        self.assertEqual(response.context["groups"][0]["items"], [self.e3])

    def test_search_matches_comment_case_insensitively(self):
        self.login_admin()
        response = self.client.get(reverse("budget:expense_list") + "?q=пятёрочка")
        self.assertEqual(response.context["query"], "пятёрочка")
        self.assertEqual(response.context["filtered_count"], 1)
        self.assertEqual(response.context["groups"][0]["items"], [self.e1])
        self.assertEqual(response.context["advanced_filters_count"], 1)

    def test_search_matches_category_member_and_envelope_names(self):
        self.login_admin()
        cases = {
            "КАФЕ": [self.e2],
            "мария": [self.e2, self.e3],
            "отпуск": [self.e3],
        }
        for query, expected in cases.items():
            with self.subTest(query=query):
                response = self.client.get(reverse("budget:expense_list") + f"?q={query}")
                self.assertEqual(response.context["filtered_count"], len(expected))
                found = [item for group in response.context["groups"] for item in group["items"]]
                self.assertEqual(found, expected)

    def test_search_without_matches(self):
        self.login_admin()
        response = self.client.get(reverse("budget:expense_list") + "?q=несуществующее")
        self.assertEqual(response.context["filtered_count"], 0)
        self.assertEqual(response.context["groups"], [])
        self.assertTrue(response.context["has_filters"])

    def test_invalid_filter_values_are_ignored(self):
        self.login_admin()
        response = self.client.get(
            reverse("budget:expense_list")
            + f"?member=99999&category=abc&envelope={self.other_envelope.pk}"
        )
        self.assertIsNone(response.context["selected_member"])
        self.assertIsNone(response.context["selected_category"])
        self.assertIsNone(response.context["selected_envelope"])
        self.assertEqual(response.context["filtered_count"], 3)
        self.assertFalse(response.context["has_filters"])

    def test_former_member_with_expenses_appears_in_filter(self):
        former = User.objects.create_user(email="former@test.ru", name="Бывший", password="StrongPass!42")
        Membership.objects.create(user=former, family=self.family)
        self.make_expense(amount="300", member=former, comment="Старая трата")
        Membership.objects.filter(user=former).delete()
        self.login_admin()
        response = self.client.get(reverse("budget:expense_list"))
        self.assertIn(former, response.context["filter_members"])
        self.assertNotIn(self.outsider, response.context["filter_members"])
        filtered = self.client.get(reverse("budget:expense_list") + f"?member={former.pk}")
        self.assertEqual(filtered.context["filtered_count"], 1)

    def test_other_family_expenses_are_not_visible(self):
        self.make_expense(
            amount="777",
            category=self.other_category,
            envelope=self.other_envelope,
            family=self.other_family,
            member=self.outsider,
            comment="Чужая трата",
        )
        self.login_admin()
        response = self.client.get(reverse("budget:expense_list") + "?q=чужая")
        self.assertEqual(response.context["filtered_count"], 0)


class ExpenseCreateViewTests(BudgetTestCase):
    def test_get_prefills_current_user_today_and_default_envelope(self):
        self.login_admin()
        response = self.client.get(reverse("budget:expense_create"))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "budget/expense_form.html")
        form = response.context["form"]
        self.assertEqual(form.initial["member"], self.user.pk)
        self.assertEqual(form.initial["spent_at"], self.today)
        self.assertEqual(form.initial["envelope"], self.default_envelope.pk)
        self.assertIsNone(response.context["expense"])
        self.assertEqual(response.context["next_url"], "")
        self.assertIn(reverse("budget:expense_list"), response.context["back_url"])

    def test_get_respects_envelope_query_and_sets_back_url(self):
        vacation = self.make_envelope(name="Отпуск")
        self.login_admin()
        response = self.client.get(reverse("budget:expense_create") + f"?envelope={vacation.pk}")
        self.assertEqual(response.context["form"].initial["envelope"], vacation.pk)
        self.assertEqual(
            response.context["back_url"], reverse("budget:envelope_detail", args=[vacation.pk])
        )

    def test_get_ignores_other_family_envelope(self):
        self.login_admin()
        response = self.client.get(
            reverse("budget:expense_create") + f"?envelope={self.other_envelope.pk}"
        )
        self.assertEqual(response.context["form"].initial["envelope"], self.default_envelope.pk)

    def test_get_respects_past_date_and_ignores_future(self):
        self.login_admin()
        past = self.today - timedelta(days=3)
        response = self.client.get(reverse("budget:expense_create") + f"?date={past.isoformat()}")
        self.assertEqual(response.context["form"].initial["spent_at"], past)

        tomorrow = self.today + timedelta(days=1)
        response = self.client.get(reverse("budget:expense_create") + f"?date={tomorrow.isoformat()}")
        self.assertEqual(response.context["form"].initial["spent_at"], self.today)

        response = self.client.get(reverse("budget:expense_create") + "?date=garbage")
        self.assertEqual(response.context["form"].initial["spent_at"], self.today)

    def test_get_respects_active_category_and_ignores_archived(self):
        self.login_admin()
        response = self.client.get(reverse("budget:expense_create") + f"?category={self.cafe.pk}")
        self.assertEqual(response.context["form"].initial["category"], self.cafe.pk)

        self.cafe.is_archived = True
        self.cafe.save(update_fields=["is_archived"])
        response = self.client.get(reverse("budget:expense_create") + f"?category={self.cafe.pk}")
        self.assertNotIn("category", response.context["form"].initial)

        response = self.client.get(
            reverse("budget:expense_create") + f"?category={self.other_category.pk}"
        )
        self.assertNotIn("category", response.context["form"].initial)

    def test_get_keeps_safe_next(self):
        self.login_admin()
        response = self.client.get(reverse("budget:expense_create") + "?next=/calendar/")
        self.assertEqual(response.context["next_url"], "/calendar/")
        self.assertEqual(response.context["back_url"], "/calendar/")

    def test_post_creates_expense(self):
        self.login_member()
        response = self.client.post(reverse("budget:expense_create"), self.expense_post_data(amount="1 500,50"))
        self.assertRedirects(
            response, reverse("budget:expense_list") + f"?month={self.month.isoformat()}"
        )
        expense = Expense.objects.get()
        self.assertEqual(expense.family, self.family)
        self.assertEqual(expense.created_by, self.member)
        self.assertEqual(expense.member, self.member)
        self.assertEqual(expense.category, self.groceries)
        self.assertEqual(expense.envelope, self.default_envelope)
        self.assertEqual(expense.amount, Decimal("1500.50"))
        self.assertEqual(expense.spent_at, self.today)
        self.assertEqual(expense.comment, "Пятёрочка")
        self.assertTrue(any("записана в категорию «Продукты»" in m for m in messages_of(response)))

    def test_post_with_next_redirects_back(self):
        self.login_admin()
        data = self.expense_post_data()
        data["next"] = "/calendar/"
        response = self.client.post(reverse("budget:expense_create"), data)
        self.assertRedirects(response, "/calendar/")

    def test_post_with_external_next_is_ignored(self):
        self.login_admin()
        data = self.expense_post_data()
        data["next"] = "https://evil.example/phish"
        response = self.client.post(reverse("budget:expense_create"), data)
        self.assertRedirects(
            response,
            reverse("budget:expense_list") + f"?month={self.month.isoformat()}",
            fetch_redirect_response=False,
        )

    def test_post_for_previous_month_redirects_to_that_month(self):
        self.login_admin()
        prev_month = services.add_months(self.month, -1)
        data = self.expense_post_data(spent_at=prev_month.isoformat())
        response = self.client.post(reverse("budget:expense_create"), data)
        self.assertRedirects(
            response, reverse("budget:expense_list") + f"?month={prev_month.isoformat()}"
        )

    def test_invalid_post_does_not_create_expense(self):
        self.login_admin()
        response = self.client.post(reverse("budget:expense_create"), self.expense_post_data(amount="0"))
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Expense.objects.exists())
        self.assertIn("amount", response.context["form"].errors)

    def test_post_with_other_family_category_rejected(self):
        self.login_admin()
        response = self.client.post(
            reverse("budget:expense_create"), self.expense_post_data(category=self.other_category.pk)
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Expense.objects.exists())
        self.assertIn("category", response.context["form"].errors)

    def test_post_future_date_rejected(self):
        self.login_admin()
        tomorrow = self.today + timedelta(days=1)
        response = self.client.post(
            reverse("budget:expense_create"), self.expense_post_data(spent_at=tomorrow.isoformat())
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Expense.objects.exists())
        self.assertEqual(
            response.context["form"].errors["spent_at"], ["Дата траты не может быть в будущем."]
        )


class ExpenseEditViewTests(BudgetTestCase):
    def setUp(self):
        super().setUp()
        self.expense = self.make_expense(
            amount="1500", category=self.groceries, member=self.user, comment="Пятёрочка"
        )
        self.url = reverse("budget:expense_edit", args=[self.expense.pk])

    def test_get_renders_form_with_instance(self):
        self.login_admin()
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["expense"], self.expense)
        self.assertEqual(response.context["form"].instance, self.expense)

    def test_post_updates_expense(self):
        self.login_member()
        response = self.client.post(
            self.url, self.expense_post_data(amount="2000", category=self.cafe.pk, comment="Ужин")
        )
        self.assertRedirects(
            response, reverse("budget:expense_list") + f"?month={self.month.isoformat()}"
        )
        self.expense.refresh_from_db()
        self.assertEqual(self.expense.amount, Decimal("2000.00"))
        self.assertEqual(self.expense.category, self.cafe)
        self.assertEqual(self.expense.member, self.member)
        self.assertEqual(self.expense.comment, "Ужин")
        self.assertIn("Трата обновлена.", messages_of(response))

    def test_post_moving_to_previous_month_redirects_there(self):
        self.login_admin()
        prev_month = services.add_months(self.month, -1)
        response = self.client.post(self.url, self.expense_post_data(spent_at=prev_month.isoformat()))
        self.assertRedirects(
            response, reverse("budget:expense_list") + f"?month={prev_month.isoformat()}"
        )

    def test_post_with_next_redirects_back(self):
        self.login_admin()
        data = self.expense_post_data()
        data["next"] = "/calendar/"
        response = self.client.post(self.url, data)
        self.assertRedirects(response, "/calendar/")

    def test_invalid_post_keeps_expense(self):
        self.login_admin()
        response = self.client.post(self.url, self.expense_post_data(amount="-10"))
        self.assertEqual(response.status_code, 200)
        self.expense.refresh_from_db()
        self.assertEqual(self.expense.amount, Decimal("1500.00"))

    def test_other_family_cannot_edit(self):
        self.login_outsider()
        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.assertEqual(self.client.post(self.url, self.expense_post_data()).status_code, 404)
        self.expense.refresh_from_db()
        self.assertEqual(self.expense.amount, Decimal("1500.00"))

    def test_former_member_expense_still_editable(self):
        former = User.objects.create_user(email="former@test.ru", name="Бывший", password="StrongPass!42")
        Membership.objects.create(user=former, family=self.family)
        old = self.make_expense(amount="100", member=former, comment="Старая")
        Membership.objects.filter(user=former).delete()
        self.login_admin()
        url = reverse("budget:expense_edit", args=[old.pk])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        data = self.expense_post_data(member=former.pk, amount="150", comment="Старая")
        response = self.client.post(url, data)
        self.assertEqual(response.status_code, 302)
        old.refresh_from_db()
        self.assertEqual(old.amount, Decimal("150.00"))
        self.assertEqual(old.member, former)


class ExpenseDeleteViewTests(BudgetTestCase):
    def setUp(self):
        super().setUp()
        self.expense = self.make_expense(amount="1500", comment="Пятёрочка")
        self.url = reverse("budget:expense_delete", args=[self.expense.pk])

    def test_get_shows_confirmation(self):
        self.login_admin()
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "budget/confirm_delete.html")
        self.assertEqual(response.context["title"], "Удалить трату?")
        self.assertEqual(response.context["object_title"], "Пятёрочка")
        self.assertEqual(response.context["confirm_label"], "Удалить трату")
        self.assertContains(response, "Пятёрочка")

    def test_post_deletes_expense(self):
        self.login_member()
        response = self.client.post(self.url)
        self.assertRedirects(
            response, reverse("budget:expense_list") + f"?month={self.month.isoformat()}"
        )
        self.assertFalse(Expense.objects.filter(pk=self.expense.pk).exists())
        self.assertIn("Трата «Пятёрочка» удалена.", messages_of(response))

    def test_title_falls_back_to_category_name(self):
        expense = self.make_expense(amount="300", category=self.cafe, comment="")
        self.login_admin()
        response = self.client.get(reverse("budget:expense_delete", args=[expense.pk]))
        self.assertEqual(response.context["object_title"], "Кафе и рестораны")
        response = self.client.post(reverse("budget:expense_delete", args=[expense.pk]))
        self.assertIn("Трата «Кафе и рестораны» удалена.", messages_of(response))

    def test_next_is_used_for_cancel_and_redirect(self):
        self.login_admin()
        response = self.client.get(self.url + "?next=/calendar/")
        self.assertEqual(response.context["cancel_url"], "/calendar/")
        response = self.client.post(self.url + "?next=/calendar/")
        self.assertRedirects(response, "/calendar/")

    def test_other_family_cannot_delete(self):
        self.login_outsider()
        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.assertEqual(self.client.post(self.url).status_code, 404)
        self.assertTrue(Expense.objects.filter(pk=self.expense.pk).exists())


class CalendarViewTests(BudgetTestCase):
    def test_calendar_renders_current_month(self):
        self.login_admin()
        self.make_expense(amount="1500", comment="Пятёрочка")
        response = self.client.get(reverse("budget:calendar"))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "budget/calendar.html")
        self.assertEqual(response.context["active_tab"], "expenses")
        self.assertEqual(response.context["month"], self.month)
        self.assertTrue(response.context["calendar_has_data"])
        self.assertEqual(response.context["calendar_month_total"], Decimal("1500.00"))
        self.assertTrue(response.context["drop_day"])
        self.assertEqual(response.context["calendar_selected"]["date"], self.today)

    def test_calendar_day_and_month_params(self):
        self.login_admin()
        target = self.month.replace(day=5)
        self.make_expense(amount="100", spent_at=target, comment="Пятого числа")
        response = self.client.get(
            reverse("budget:calendar") + f"?month={self.month.isoformat()}&day={target.isoformat()}"
        )
        selected = response.context["calendar_selected"]
        self.assertEqual(selected["date"], target)
        self.assertEqual(selected["count"], 1)
        self.assertContains(response, f"{selected['label']}, <span>{selected['weekday']}</span>", html=False)

    def test_calendar_invalid_month_falls_back(self):
        self.login_admin()
        response = self.client.get(reverse("budget:calendar") + "?month=bad")
        self.assertEqual(response.context["month"], self.month)
        self.assertEqual(response.status_code, 200)


class PlanViewTests(BudgetTestCase):
    def test_plan_renders(self):
        self.login_member()
        self.make_plan(category=self.groceries, amount="30000")
        response = self.client.get(reverse("budget:plan"))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "budget/plan.html")
        self.assertEqual(response.context["active_tab"], "plan")
        self.assertEqual(response.context["plan"]["planned"], Decimal("30000.00"))

    def test_plan_month_param(self):
        self.login_admin()
        prev_month = services.add_months(self.month, -1)
        response = self.client.get(reverse("budget:plan") + f"?month={prev_month.isoformat()}")
        self.assertEqual(response.context["plan"]["month"], prev_month)


class PlanEditViewTests(BudgetTestCase):
    def test_get_renders_rows_for_all_active_categories(self):
        self.login_member()
        self.make_plan(category=self.groceries, amount="30000")
        response = self.client.get(reverse("budget:plan_edit"))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "budget/plan_edit.html")
        self.assertEqual(len(response.context["rows"]), 12)
        first_row = response.context["rows"][0]
        self.assertEqual(first_row["category"], self.groceries)
        self.assertEqual(first_row["field"].value(), "30000")

    def test_get_shows_spent_for_category(self):
        self.login_admin()
        self.make_expense(amount="1200", category=self.groceries)
        response = self.client.get(reverse("budget:plan_edit"))
        row = response.context["rows"][0]
        self.assertEqual(row["spent"], Decimal("1200.00"))

    def test_get_with_month_param(self):
        self.login_admin()
        prev_month = services.add_months(self.month, -1)
        response = self.client.get(reverse("budget:plan_edit") + f"?month={prev_month.isoformat()}")
        self.assertEqual(response.context["month"], prev_month)
        self.assertEqual(
            response.context["back_url"], reverse("budget:plan") + f"?month={prev_month.isoformat()}"
        )

    def test_post_saves_plan_and_redirects(self):
        self.login_member()
        data = {
            "month": self.month.isoformat(),
            f"plan_{self.groceries.pk}": "30 000",
            f"plan_{self.cafe.pk}": "8000,50",
        }
        response = self.client.post(reverse("budget:plan_edit"), data)
        self.assertRedirects(response, reverse("budget:plan") + f"?month={self.month.isoformat()}")
        plans = {p.category_id: p.amount for p in CategoryPlan.objects.filter(family=self.family)}
        self.assertEqual(
            plans, {self.groceries.pk: Decimal("30000.00"), self.cafe.pk: Decimal("8000.50")}
        )
        messages = messages_of(response)
        self.assertTrue(any(m.startswith("План на ") and m.endswith(" сохранён.") for m in messages))

    def test_post_blank_and_zero_remove_existing_plans(self):
        self.login_admin()
        self.make_plan(category=self.groceries, amount="10000")
        self.make_plan(category=self.cafe, amount="5000")
        data = {
            "month": self.month.isoformat(),
            f"plan_{self.groceries.pk}": "",
            f"plan_{self.cafe.pk}": "0",
        }
        response = self.client.post(reverse("budget:plan_edit"), data)
        self.assertEqual(response.status_code, 302)
        self.assertFalse(CategoryPlan.objects.filter(family=self.family).exists())

    def test_post_negative_value_shows_error(self):
        self.login_admin()
        data = {"month": self.month.isoformat(), f"plan_{self.groceries.pk}": "-500"}
        response = self.client.post(reverse("budget:plan_edit"), data)
        self.assertEqual(response.status_code, 200)
        self.assertIn(f"plan_{self.groceries.pk}", response.context["form"].errors)
        self.assertFalse(CategoryPlan.objects.exists())

    def test_post_month_from_hidden_field(self):
        self.login_admin()
        prev_month = services.add_months(self.month, -1)
        data = {"month": prev_month.isoformat(), f"plan_{self.groceries.pk}": "10000"}
        response = self.client.post(reverse("budget:plan_edit"), data)
        self.assertRedirects(response, reverse("budget:plan") + f"?month={prev_month.isoformat()}")
        self.assertTrue(CategoryPlan.objects.filter(month=prev_month, category=self.groceries).exists())


class PlanCopyViewTests(BudgetTestCase):
    def test_get_not_allowed(self):
        self.login_admin()
        response = self.client.get(reverse("budget:plan_copy"))
        self.assertEqual(response.status_code, 405)

    def test_post_copies_previous_plan(self):
        self.login_member()
        prev_month = services.add_months(self.month, -1)
        self.make_plan(category=self.groceries, month=prev_month, amount="30000")
        self.make_plan(category=self.cafe, month=prev_month, amount="8000")
        response = self.client.post(reverse("budget:plan_copy"), {"month": self.month.isoformat()})
        self.assertRedirects(response, reverse("budget:plan") + f"?month={self.month.isoformat()}")
        self.assertEqual(CategoryPlan.objects.filter(family=self.family, month=self.month).count(), 2)
        prev_name = MONTHS_LOW[prev_month.month - 1]
        self.assertIn(f"План за {prev_name} перенесён: 2 категории.", messages_of(response))

    def test_post_when_current_plan_exists_shows_info(self):
        self.login_admin()
        prev_month = services.add_months(self.month, -1)
        self.make_plan(category=self.groceries, month=prev_month, amount="30000")
        self.make_plan(category=self.cafe, month=self.month, amount="5000")
        response = self.client.post(reverse("budget:plan_copy"), {"month": self.month.isoformat()})
        self.assertRedirects(response, reverse("budget:plan") + f"?month={self.month.isoformat()}")
        self.assertIn(
            "План на этот месяц уже заполнен — измените его вручную.", messages_of(response)
        )
        self.assertFalse(
            CategoryPlan.objects.filter(family=self.family, month=self.month, category=self.groceries).exists()
        )

    def test_post_without_previous_plan_shows_info(self):
        self.login_admin()
        response = self.client.post(reverse("budget:plan_copy"), {"month": self.month.isoformat()})
        self.assertRedirects(response, reverse("budget:plan") + f"?month={self.month.isoformat()}")
        self.assertIn("За прошлый месяц плана нет — составьте план с нуля.", messages_of(response))
        self.assertFalse(CategoryPlan.objects.filter(month=self.month).exists())


class EnvelopeViewTests(BudgetTestCase):
    def setUp(self):
        super().setUp()
        self.vacation = self.make_envelope(name="Отпуск", goal_amount=Decimal("100000"), note="На море")
        self.make_contribution(amount="5000")
        self.make_expense(amount="1200")
        self.make_contribution(amount="30000", envelope=self.vacation, member=self.member)
        self.make_expense(amount="2000", envelope=self.vacation, category=self.cafe, member=self.member)

    def test_envelope_list_shows_overview(self):
        self.login_member()
        response = self.client.get(reverse("budget:envelope_list"))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "budget/envelope_list.html")
        self.assertEqual(response.context["active_tab"], "envelopes")
        self.assertEqual(response.context["total_balance"], Decimal("31800.00"))
        self.assertEqual(len(response.context["envelopes"]), 2)

    def test_envelope_detail_shows_operations(self):
        self.login_member()
        response = self.client.get(reverse("budget:envelope_detail", args=[self.vacation.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "budget/envelope_detail.html")
        self.assertEqual(response.context["name"], "Отпуск")
        self.assertEqual(response.context["balance"], Decimal("28000.00"))
        self.assertEqual(response.context["contributions_count"], 1)
        self.assertEqual(response.context["expenses_count"], 1)
        self.assertFalse(response.context["can_delete"])
        self.assertEqual(response.context["goal_pct_int"], 28)

    def test_envelope_detail_other_family_is_404(self):
        self.login_admin()
        response = self.client.get(reverse("budget:envelope_detail", args=[self.other_envelope.pk]))
        self.assertEqual(response.status_code, 404)

    def test_contribution_create_get_prefills(self):
        self.login_member()
        response = self.client.get(reverse("budget:contribution_create"))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "budget/contribution_form.html")
        form = response.context["form"]
        self.assertEqual(form.initial["member"], self.member.pk)
        self.assertEqual(form.initial["contributed_at"], self.today)
        self.assertEqual(form.initial["envelope"], self.default_envelope.pk)
        self.assertEqual(response.context["back_url"], reverse("budget:envelope_list"))

    def test_contribution_create_get_respects_envelope_and_date(self):
        self.login_admin()
        past = self.today - timedelta(days=2)
        response = self.client.get(
            reverse("budget:contribution_create")
            + f"?envelope={self.vacation.pk}&date={past.isoformat()}"
        )
        self.assertEqual(response.context["form"].initial["envelope"], self.vacation.pk)
        self.assertEqual(response.context["form"].initial["contributed_at"], past)
        self.assertEqual(
            response.context["back_url"], reverse("budget:envelope_detail", args=[self.vacation.pk])
        )

    def test_contribution_create_get_ignores_other_family_envelope(self):
        self.login_admin()
        response = self.client.get(
            reverse("budget:contribution_create") + f"?envelope={self.other_envelope.pk}"
        )
        self.assertEqual(response.context["form"].initial["envelope"], self.default_envelope.pk)

    def test_contribution_create_post_creates_and_redirects_to_envelope(self):
        self.login_member()
        data = self.contribution_post_data(envelope=self.vacation.pk, amount="2 500,50")
        response = self.client.post(reverse("budget:contribution_create"), data)
        self.assertRedirects(response, reverse("budget:envelope_detail", args=[self.vacation.pk]))
        contribution = Contribution.objects.get(amount=Decimal("2500.50"))
        self.assertEqual(contribution.family, self.family)
        self.assertEqual(contribution.created_by, self.member)
        self.assertEqual(contribution.member, self.member)
        self.assertEqual(contribution.envelope, self.vacation)
        self.assertEqual(contribution.comment, "Зарплата")
        self.assertTrue(any("пополнен на +" in m for m in messages_of(response)))

    def test_contribution_create_future_date_rejected(self):
        self.login_admin()
        tomorrow = self.today + timedelta(days=1)
        response = self.client.post(
            reverse("budget:contribution_create"),
            self.contribution_post_data(contributed_at=tomorrow.isoformat()),
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Contribution.objects.filter(contributed_at=tomorrow).exists())
        self.assertEqual(
            response.context["form"].errors["contributed_at"],
            ["Дата пополнения не может быть в будущем."],
        )

    def test_contribution_create_invalid_post_keeps_envelope_back_url(self):
        self.login_admin()
        response = self.client.post(
            reverse("budget:contribution_create"),
            self.contribution_post_data(envelope=self.vacation.pk, amount="0"),
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.context["back_url"], reverse("budget:envelope_detail", args=[self.vacation.pk])
        )

    def test_contribution_create_other_family_envelope_rejected(self):
        self.login_admin()
        response = self.client.post(
            reverse("budget:contribution_create"),
            self.contribution_post_data(envelope=self.other_envelope.pk),
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("envelope", response.context["form"].errors)


class ContributionEditDeleteViewTests(BudgetTestCase):
    def setUp(self):
        super().setUp()
        self.vacation = self.make_envelope(name="Отпуск")
        self.contribution = self.make_contribution(
            amount="5000", envelope=self.vacation, member=self.user, comment="Аванс"
        )
        self.edit_url = reverse("budget:contribution_edit", args=[self.contribution.pk])
        self.delete_url = reverse("budget:contribution_delete", args=[self.contribution.pk])

    def test_edit_get(self):
        self.login_admin()
        response = self.client.get(self.edit_url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["contribution"], self.contribution)
        self.assertEqual(
            response.context["back_url"], reverse("budget:envelope_detail", args=[self.vacation.pk])
        )

    def test_edit_post_updates(self):
        self.login_member()
        response = self.client.post(
            self.edit_url,
            self.contribution_post_data(amount="7000", comment="Премия", envelope=self.vacation.pk),
        )
        self.assertRedirects(response, reverse("budget:envelope_detail", args=[self.vacation.pk]))
        self.contribution.refresh_from_db()
        self.assertEqual(self.contribution.amount, Decimal("7000.00"))
        self.assertEqual(self.contribution.member, self.member)
        self.assertEqual(self.contribution.comment, "Премия")
        self.assertIn("Пополнение обновлено.", messages_of(response))

    def test_edit_post_moving_to_other_envelope_redirects_to_it(self):
        self.login_admin()
        data = self.contribution_post_data(envelope=self.default_envelope.pk)
        response = self.client.post(self.edit_url, data)
        self.assertRedirects(
            response, reverse("budget:envelope_detail", args=[self.default_envelope.pk])
        )
        self.contribution.refresh_from_db()
        self.assertEqual(self.contribution.envelope, self.default_envelope)

    def test_edit_invalid_post_keeps_values(self):
        self.login_admin()
        response = self.client.post(self.edit_url, self.contribution_post_data(amount="-1"))
        self.assertEqual(response.status_code, 200)
        self.contribution.refresh_from_db()
        self.assertEqual(self.contribution.amount, Decimal("5000.00"))

    def test_edit_other_family_is_404(self):
        self.login_outsider()
        self.assertEqual(self.client.get(self.edit_url).status_code, 404)
        self.assertEqual(
            self.client.post(self.edit_url, self.contribution_post_data()).status_code, 404
        )

    def test_delete_get_shows_confirmation(self):
        self.login_admin()
        response = self.client.get(self.delete_url)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "budget/confirm_delete.html")
        self.assertEqual(response.context["title"], "Удалить пополнение?")
        self.assertEqual(response.context["object_title"], "Аванс")
        self.assertEqual(
            response.context["cancel_url"], reverse("budget:envelope_detail", args=[self.vacation.pk])
        )

    def test_delete_object_title_without_comment(self):
        plain = self.make_contribution(amount="100", envelope=self.vacation, comment="")
        self.login_admin()
        response = self.client.get(reverse("budget:contribution_delete", args=[plain.pk]))
        self.assertEqual(response.context["object_title"], "Пополнение в «Отпуск»")

    def test_delete_post_removes_contribution(self):
        self.login_member()
        response = self.client.post(self.delete_url)
        self.assertRedirects(response, reverse("budget:envelope_detail", args=[self.vacation.pk]))
        self.assertFalse(Contribution.objects.filter(pk=self.contribution.pk).exists())
        self.assertIn("Пополнение удалено.", messages_of(response))

    def test_delete_other_family_is_404(self):
        self.login_outsider()
        self.assertEqual(self.client.get(self.delete_url).status_code, 404)
        self.assertEqual(self.client.post(self.delete_url).status_code, 404)
        self.assertTrue(Contribution.objects.filter(pk=self.contribution.pk).exists())
