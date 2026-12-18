import re
from decimal import Decimal
from urllib.parse import unquote

from django.contrib.messages import get_messages
from django.urls import reverse

from accounts.models import User
from budget import services
from budget.constants import COLOR_PALETTE
from budget.models import Category, CategoryPlan, Contribution, Envelope, Expense, Membership

from .base import BudgetTestCase


def messages_of(response):
    return [str(message) for message in get_messages(response.wsgi_request)]


class FamilyViewTests(BudgetTestCase):
    def test_family_page_renders_for_member(self):
        self.make_expense(amount="1500", member=self.user, comment="Пятёрочка")
        self.make_expense(amount="500", member=self.member, category=self.cafe, comment="Кофе")
        self.login_member()
        response = self.client.get(reverse("budget:family"))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "budget/family.html")
        self.assertEqual(response.context["active_tab"], "family")
        self.assertEqual(response.context["members_count"], 2)
        self.assertEqual(response.context["categories_count"], 12)
        self.assertFalse(response.context["sole_admin"])
        stats = response.context["member_stats"]
        self.assertEqual([item["user"] for item in stats], [self.user, self.member])
        self.assertEqual(stats[0]["spent"], Decimal("1500.00"))
        self.assertEqual(stats[1]["spent"], Decimal("500.00"))

    def test_invite_text_and_link(self):
        self.login_admin()
        response = self.client.get(reverse("budget:family"))
        code = self.family.invite_code
        self.assertIn(code, response.context["share_text"])
        self.assertIn("Тестовая семья", response.context["share_text"])
        self.assertIn(f"?code={code}", response.context["share_url"])
        self.assertTrue(response.context["share_url"].startswith("http://testserver"))
        # Кнопка «Поделиться» видна всегда: без Web Share API скрипт копирует текст и ссылку.
        share_button = re.search(r"<button[^>]*data-share-text[^>]*>", response.content.decode())
        self.assertIsNotNone(share_button)
        self.assertNotIn(" hidden", share_button.group(0))

    def test_sole_admin_flag(self):
        Membership.objects.filter(user=self.member).delete()
        self.login_admin()
        response = self.client.get(reverse("budget:family"))
        self.assertTrue(response.context["sole_admin"])
        self.assertEqual(response.context["members_count"], 1)

    def test_member_stats_follow_month_param(self):
        prev_month = services.add_months(self.month, -1)
        self.make_expense(amount="700", member=self.user, spent_at=prev_month)
        self.make_expense(amount="1500", member=self.user, spent_at=self.today)
        self.login_admin()
        response = self.client.get(reverse("budget:family") + f"?month={prev_month.isoformat()}")
        stats = response.context["member_stats"]
        self.assertEqual(stats[0]["spent"], Decimal("700.00"))
        self.assertEqual(stats[1]["spent"], Decimal("0.00"))


class AdminAccessTests(BudgetTestCase):
    def setUp(self):
        super().setUp()
        self.client.raise_request_exception = False
        self.empty_envelope = self.make_envelope(name="Пустой")
        self.login_member()

    def test_member_gets_403_on_admin_pages(self):
        urls = [
            reverse("budget:envelope_create"),
            reverse("budget:envelope_edit", args=[self.default_envelope.pk]),
            reverse("budget:envelope_delete", args=[self.empty_envelope.pk]),
            reverse("budget:family_settings"),
            reverse("budget:category_list"),
            reverse("budget:category_create"),
            reverse("budget:category_edit", args=[self.cafe.pk]),
            reverse("budget:category_delete", args=[self.cafe.pk]),
        ]
        for url in urls:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 403)

    def test_member_cannot_post_admin_actions(self):
        old_code = self.family.invite_code
        cases = [
            (
                reverse("budget:envelope_create"),
                {"name": "Хакерский", "emoji": "💰", "color": COLOR_PALETTE[0], "goal_amount": "", "note": ""},
            ),
            (
                reverse("budget:envelope_edit", args=[self.default_envelope.pk]),
                {"name": "Взлом", "emoji": "💰", "color": COLOR_PALETTE[0], "goal_amount": "", "note": ""},
            ),
            (reverse("budget:envelope_delete", args=[self.empty_envelope.pk]), {}),
            (
                reverse("budget:family_settings"),
                {"name": "Захват семьи", "currency": "₽"},
            ),
            (reverse("budget:family_invite_regenerate"), {}),
            (reverse("budget:member_remove", args=[self.user.pk]), {}),
            (
                reverse("budget:category_create"),
                {"name": "Хакерская", "emoji": "😈", "color": COLOR_PALETTE[0]},
            ),
            (
                reverse("budget:category_edit", args=[self.cafe.pk]),
                {"name": "Изменено", "emoji": "😈", "color": COLOR_PALETTE[0]},
            ),
            (reverse("budget:category_toggle", args=[self.cafe.pk]), {}),
            (reverse("budget:category_delete", args=[self.cafe.pk]), {}),
        ]
        for url, data in cases:
            with self.subTest(url=url):
                self.assertEqual(self.client.post(url, data).status_code, 403)

        self.family.refresh_from_db()
        self.assertEqual(self.family.invite_code, old_code)
        self.assertEqual(self.family.name, "Тестовая семья")
        self.assertEqual(Membership.objects.filter(family=self.family).count(), 2)
        self.assertEqual(Category.objects.filter(family=self.family).count(), 12)
        self.assertEqual(Envelope.objects.filter(family=self.family).count(), 2)
        self.assertEqual(Envelope.objects.get(pk=self.default_envelope.pk).name, "Семейный конверт")
        self.cafe.refresh_from_db()
        self.assertEqual(self.cafe.name, "Кафе и рестораны")
        self.assertFalse(self.cafe.is_archived)

    def test_anonymous_gets_redirect_on_admin_pages(self):
        self.client.logout()
        for url in (reverse("budget:category_list"), reverse("budget:family_settings")):
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 302)
                self.assertIn(reverse("accounts:login"), response["Location"])


class EnvelopeAdminTests(BudgetTestCase):
    def setUp(self):
        super().setUp()
        self.login_admin()

    def _data(self, **overrides):
        data = {
            "name": "Отпуск",
            "emoji": "🏖️",
            "color": COLOR_PALETTE[2],
            "goal_amount": "50000",
            "note": "На море",
        }
        data.update(overrides)
        return data

    def test_create_get(self):
        response = self.client.get(reverse("budget:envelope_create"))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "budget/envelope_form.html")
        self.assertIsNone(response.context["envelope"])
        self.assertIn("🏖️", response.context["emoji_presets"])
        self.assertIn(COLOR_PALETTE[0], response.context["palette"])
        self.assertEqual(response.context["back_url"], reverse("budget:envelope_list"))

    def test_create_post_creates_envelope(self):
        response = self.client.post(reverse("budget:envelope_create"), self._data())
        envelope = Envelope.objects.get(name="Отпуск")
        self.assertRedirects(response, reverse("budget:envelope_detail", args=[envelope.pk]))
        self.assertEqual(envelope.family, self.family)
        self.assertFalse(envelope.is_default)
        self.assertEqual(envelope.goal_amount, Decimal("50000.00"))
        self.assertEqual(envelope.note, "На море")
        self.assertEqual(envelope.emoji, "🏖️")
        self.assertIn("Конверт «Отпуск» создан.", messages_of(response))

    def test_create_post_without_goal(self):
        response = self.client.post(reverse("budget:envelope_create"), self._data(goal_amount="", note=""))
        envelope = Envelope.objects.get(name="Отпуск")
        self.assertEqual(response.status_code, 302)
        self.assertIsNone(envelope.goal_amount)
        self.assertEqual(envelope.note, "")

    def test_create_duplicate_name_rejected(self):
        response = self.client.post(
            reverse("budget:envelope_create"), self._data(name="семейный конверт")
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.context["form"].errors["name"], ["Конверт с таким названием уже есть."]
        )
        self.assertEqual(Envelope.objects.filter(family=self.family).count(), 1)

    def test_create_negative_goal_rejected(self):
        response = self.client.post(reverse("budget:envelope_create"), self._data(goal_amount="-10"))
        self.assertEqual(response.status_code, 200)
        self.assertIn("goal_amount", response.context["form"].errors)
        self.assertFalse(Envelope.objects.filter(name="Отпуск").exists())

    def test_edit_get_shows_can_delete_flag(self):
        vacation = self.make_envelope(name="Отпуск")
        response = self.client.get(reverse("budget:envelope_edit", args=[vacation.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["envelope"], vacation)
        self.assertTrue(response.context["can_delete"])
        self.assertEqual(
            response.context["back_url"], reverse("budget:envelope_detail", args=[vacation.pk])
        )

        response = self.client.get(reverse("budget:envelope_edit", args=[self.default_envelope.pk]))
        self.assertFalse(response.context["can_delete"])

    def test_edit_post_updates_envelope(self):
        vacation = self.make_envelope(name="Отпуск", goal_amount=Decimal("50000"))
        response = self.client.post(
            reverse("budget:envelope_edit", args=[vacation.pk]),
            self._data(name="Отпуск на юг", emoji="✈️", goal_amount="", note=""),
        )
        self.assertRedirects(response, reverse("budget:envelope_detail", args=[vacation.pk]))
        vacation.refresh_from_db()
        self.assertEqual(vacation.name, "Отпуск на юг")
        self.assertEqual(vacation.emoji, "✈️")
        self.assertIsNone(vacation.goal_amount)
        self.assertEqual(vacation.note, "")
        self.assertIn("Конверт обновлён.", messages_of(response))

    def test_edit_duplicate_name_rejected(self):
        vacation = self.make_envelope(name="Отпуск")
        response = self.client.post(
            reverse("budget:envelope_edit", args=[vacation.pk]),
            self._data(name="Семейный конверт"),
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("name", response.context["form"].errors)
        vacation.refresh_from_db()
        self.assertEqual(vacation.name, "Отпуск")

    def test_edit_and_delete_other_family_is_404(self):
        self.assertEqual(
            self.client.get(reverse("budget:envelope_edit", args=[self.other_envelope.pk])).status_code,
            404,
        )
        self.assertEqual(
            self.client.post(
                reverse("budget:envelope_edit", args=[self.other_envelope.pk]), self._data()
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.get(reverse("budget:envelope_delete", args=[self.other_envelope.pk])).status_code,
            404,
        )

    def test_default_envelope_cannot_be_deleted(self):
        url = reverse("budget:envelope_delete", args=[self.default_envelope.pk])
        detail = reverse("budget:envelope_detail", args=[self.default_envelope.pk])
        for method in (self.client.get, self.client.post):
            response = method(url)
            self.assertRedirects(response, detail)
            self.assertIn(
                "Этот конверт нельзя удалить: он основной или в нём уже есть операции. История сохранена.",
                messages_of(response),
            )
        self.assertTrue(Envelope.objects.filter(pk=self.default_envelope.pk).exists())

    def test_non_empty_envelope_cannot_be_deleted(self):
        vacation = self.make_envelope(name="Отпуск")
        self.make_contribution(amount="100", envelope=vacation)
        url = reverse("budget:envelope_delete", args=[vacation.pk])
        detail = reverse("budget:envelope_detail", args=[vacation.pk])
        for method in (self.client.get, self.client.post):
            response = method(url)
            self.assertRedirects(response, detail)
            self.assertIn("Этот конверт нельзя удалить", " ".join(messages_of(response)))
        self.assertTrue(Envelope.objects.filter(pk=vacation.pk).exists())

    def test_envelope_with_only_expense_cannot_be_deleted(self):
        vacation = self.make_envelope(name="Отпуск")
        self.make_expense(amount="100", envelope=vacation)
        response = self.client.post(reverse("budget:envelope_delete", args=[vacation.pk]))
        self.assertRedirects(response, reverse("budget:envelope_detail", args=[vacation.pk]))
        self.assertTrue(Envelope.objects.filter(pk=vacation.pk).exists())

    def test_empty_custom_envelope_delete_flow(self):
        vacation = self.make_envelope(name="Отпуск")
        url = reverse("budget:envelope_delete", args=[vacation.pk])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "budget/confirm_delete.html")
        self.assertEqual(response.context["title"], "Удалить конверт?")
        self.assertEqual(response.context["object_title"], "Отпуск")
        self.assertEqual(
            response.context["cancel_url"], reverse("budget:envelope_detail", args=[vacation.pk])
        )

        response = self.client.post(url)
        self.assertRedirects(response, reverse("budget:envelope_list"))
        self.assertFalse(Envelope.objects.filter(pk=vacation.pk).exists())
        self.assertIn("Конверт «Отпуск» удалён.", messages_of(response))

    def test_deleted_envelope_frees_up_its_name(self):
        vacation = self.make_envelope(name="Отпуск")
        self.client.post(reverse("budget:envelope_delete", args=[vacation.pk]))
        response = self.client.post(reverse("budget:envelope_create"), self._data(name="Отпуск"))
        self.assertEqual(response.status_code, 302)
        self.assertTrue(Envelope.objects.filter(family=self.family, name="Отпуск").exists())


class FamilySettingsTests(BudgetTestCase):
    def setUp(self):
        super().setUp()
        self.login_admin()

    def test_get_renders_form(self):
        response = self.client.get(reverse("budget:family_settings"))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "budget/family_settings.html")
        self.assertEqual(response.context["back_url"], reverse("budget:family"))
        self.assertEqual(response.context["form"].instance, self.family)

    def test_post_updates_name_and_currency(self):
        response = self.client.post(
            reverse("budget:family_settings"), {"name": "  Семья   Ивановых ", "currency": "$"}
        )
        self.assertRedirects(response, reverse("budget:family_settings"))
        self.family.refresh_from_db()
        self.assertEqual(self.family.name, "Семья Ивановых")
        self.assertEqual(self.family.currency, "$")
        self.assertIn("Настройки семьи сохранены.", messages_of(response))

    def test_post_short_name_rejected(self):
        response = self.client.post(
            reverse("budget:family_settings"), {"name": "Я", "currency": "₽"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.context["form"].errors["name"], ["Название семьи слишком короткое."]
        )
        self.family.refresh_from_db()
        self.assertEqual(self.family.name, "Тестовая семья")

    def test_post_invalid_currency_rejected(self):
        response = self.client.post(
            reverse("budget:family_settings"), {"name": "Семья", "currency": "BTC"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("currency", response.context["form"].errors)
        self.family.refresh_from_db()
        self.assertEqual(self.family.currency, "₽")

    def test_regenerate_invite_code(self):
        old_code = self.family.invite_code
        response = self.client.post(reverse("budget:family_invite_regenerate"))
        self.assertRedirects(response, reverse("budget:family_settings"))
        self.family.refresh_from_db()
        self.assertNotEqual(self.family.invite_code, old_code)
        self.assertIn(
            f"Код приглашения обновлён: {self.family.invite_code}. Старый код больше не действует.",
            messages_of(response),
        )

    def test_regenerate_requires_post(self):
        response = self.client.get(reverse("budget:family_invite_regenerate"))
        self.assertEqual(response.status_code, 405)

    def test_old_code_stops_working_after_regeneration(self):
        old_code = self.family.invite_code
        self.client.post(reverse("budget:family_invite_regenerate"))
        self.family.refresh_from_db()
        newbie = User.objects.create_user(email="newbie@test.ru", name="Новичок", password="StrongPass!42")
        self.client.force_login(newbie)
        response = self.client.post(
            reverse("accounts:onboarding"), {"action": "join", "code": old_code}
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Семья с таким кодом не найдена")
        self.assertFalse(Membership.objects.filter(user=newbie).exists())

        response = self.client.post(
            reverse("accounts:onboarding"), {"action": "join", "code": self.family.invite_code}
        )
        self.assertRedirects(response, reverse("budget:dashboard"))
        membership = Membership.objects.get(user=newbie)
        self.assertEqual(membership.family, self.family)
        self.assertFalse(membership.is_admin)


class MemberManagementTests(BudgetTestCase):
    def test_remove_member_keeps_history(self):
        expense = self.make_expense(amount="500", member=self.member, comment="Трата участника")
        contribution = self.make_contribution(amount="1000", member=self.member)
        self.login_admin()
        url = reverse("budget:member_remove", args=[self.member.pk])
        response = self.client.post(url)
        self.assertRedirects(response, reverse("budget:family"))
        self.assertFalse(Membership.objects.filter(user=self.member).exists())
        self.assertTrue(Expense.objects.filter(pk=expense.pk).exists())
        self.assertTrue(Contribution.objects.filter(pk=contribution.pk).exists())
        self.assertIn(
            "Участник «Мария Тестова» исключён из семьи. Прошлые операции сохранены.",
            messages_of(response),
        )

    def test_removed_member_can_no_longer_access_family(self):
        self.login_admin()
        self.client.post(reverse("budget:member_remove", args=[self.member.pk]))
        self.client.force_login(self.member)
        response = self.client.get(reverse("budget:dashboard"))
        self.assertRedirects(response, reverse("accounts:onboarding"))

    def test_admin_cannot_remove_self(self):
        self.login_admin()
        response = self.client.post(reverse("budget:member_remove", args=[self.user.pk]))
        self.assertRedirects(response, reverse("budget:family"))
        self.assertTrue(Membership.objects.filter(user=self.user, family=self.family).exists())
        self.assertIn(
            "Нельзя исключить самого себя. Используйте «Покинуть семью».", messages_of(response)
        )

    def test_remove_unknown_or_foreign_user_is_404(self):
        self.login_admin()
        self.assertEqual(
            self.client.post(reverse("budget:member_remove", args=[99999])).status_code, 404
        )
        self.assertEqual(
            self.client.post(reverse("budget:member_remove", args=[self.outsider.pk])).status_code, 404
        )
        self.assertTrue(Membership.objects.filter(user=self.outsider, family=self.other_family).exists())

    def test_remove_requires_post(self):
        self.login_admin()
        response = self.client.get(reverse("budget:member_remove", args=[self.member.pk]))
        self.assertEqual(response.status_code, 405)
        self.assertTrue(Membership.objects.filter(user=self.member).exists())

    def test_member_leaves_family(self):
        self.login_member()
        response = self.client.post(reverse("budget:family_leave"))
        self.assertRedirects(response, reverse("accounts:onboarding"))
        self.assertFalse(Membership.objects.filter(user=self.member).exists())
        self.assertIn("Вы покинули семью.", messages_of(response))
        self.user.refresh_from_db()
        self.assertTrue(Membership.objects.get(user=self.user).is_admin)

    def test_member_leave_requires_post(self):
        self.login_member()
        self.assertEqual(self.client.get(reverse("budget:family_leave")).status_code, 405)
        self.assertTrue(Membership.objects.filter(user=self.member).exists())

    def test_admin_leaves_and_promotes_earliest_member(self):
        third = User.objects.create_user(email="third@test.ru", name="Третий", password="StrongPass!42")
        Membership.objects.create(user=third, family=self.family)
        self.login_admin()
        response = self.client.post(reverse("budget:family_leave"))
        self.assertRedirects(response, reverse("accounts:onboarding"))
        self.assertFalse(Membership.objects.filter(user=self.user).exists())
        self.member.membership.refresh_from_db()
        self.assertEqual(self.member.membership.role, Membership.Role.ADMIN)
        third.membership.refresh_from_db()
        self.assertEqual(third.membership.role, Membership.Role.MEMBER)
        self.assertIn("Вы покинули семью. Новый организатор — Мария Тестова.", messages_of(response))

    def test_sole_admin_cannot_leave(self):
        Membership.objects.filter(user=self.member).delete()
        self.login_admin()
        response = self.client.post(reverse("budget:family_leave"))
        self.assertRedirects(response, reverse("budget:family"))
        self.assertTrue(Membership.objects.filter(user=self.user).exists())
        self.assertIn(
            "Вы единственный участник семьи — покинуть её нельзя. Пригласите близких.",
            messages_of(response),
        )

    def test_left_admin_is_redirected_to_onboarding(self):
        self.login_admin()
        self.client.post(reverse("budget:family_leave"))
        response = self.client.get(reverse("budget:dashboard"))
        self.assertRedirects(response, reverse("accounts:onboarding"))


class CategoryAdminTests(BudgetTestCase):
    def setUp(self):
        super().setUp()
        self.login_admin()

    def test_category_list_groups_active_and_archived(self):
        self.cafe.is_archived = True
        self.cafe.save(update_fields=["is_archived"])
        response = self.client.get(reverse("budget:category_list"))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "budget/category_list.html")
        self.assertEqual(response.context["back_url"], reverse("budget:family"))
        self.assertEqual(len(response.context["categories_active"]), 11)
        self.assertEqual(response.context["categories_archived"], [self.cafe])
        self.assertNotIn(self.cafe, response.context["categories_active"])

    def test_category_list_shows_other_family_categories(self):
        self.make_category(name="Чужая категория", family=self.other_family)
        response = self.client.get(reverse("budget:category_list"))
        names = [c.name for c in response.context["categories_active"]]
        self.assertNotIn("Чужая категория", names)

    def test_create_get(self):
        response = self.client.get(reverse("budget:category_create"))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "budget/category_form.html")
        self.assertIsNone(response.context["category"])
        self.assertEqual(response.context["form"].initial["emoji"], "🛒")
        self.assertEqual(response.context["form"].initial["color"], COLOR_PALETTE[0])
        self.assertIn("🛒", response.context["emoji_presets"])
        self.assertIn(COLOR_PALETTE[0], response.context["palette"])
        self.assertEqual(response.context["back_url"], reverse("budget:category_list"))

    def test_create_post_adds_category(self):
        data = {"name": "  Спорт ", "emoji": "⚽", "color": COLOR_PALETTE[3]}
        response = self.client.post(reverse("budget:category_create"), data)
        self.assertRedirects(response, reverse("budget:category_list"))
        category = Category.objects.get(family=self.family, name="Спорт")
        self.assertEqual(category.emoji, "⚽")
        self.assertEqual(category.color, COLOR_PALETTE[3])
        self.assertFalse(category.is_archived)
        self.assertIn("Категория «Спорт» добавлена.", messages_of(response))

    def test_create_keeps_safe_next(self):
        url = reverse("budget:category_create") + "?next=/expenses/new/"
        response = self.client.post(url, {"name": "Спорт", "emoji": "⚽", "color": COLOR_PALETTE[0], "next": "/expenses/new/"})
        self.assertRedirects(response, "/expenses/new/")
        self.assertEqual(self.client.get(url).context["next_url"], "/expenses/new/")

    def test_create_ignores_external_next(self):
        data = {
            "name": "Спорт",
            "emoji": "⚽",
            "color": COLOR_PALETTE[0],
            "next": "https://evil.example/phish",
        }
        response = self.client.post(reverse("budget:category_create"), data)
        self.assertRedirects(response, reverse("budget:category_list"))

    def test_create_duplicate_rejected(self):
        data = {"name": "продукты", "emoji": "⚽", "color": COLOR_PALETTE[0]}
        response = self.client.post(reverse("budget:category_create"), data)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.context["form"].errors["name"], ["Категория с таким названием уже есть."]
        )
        self.assertEqual(Category.objects.filter(family=self.family).count(), 12)

    def test_create_blank_emoji_rejected(self):
        response = self.client.post(
            reverse("budget:category_create"),
            {"name": "Спорт", "emoji": " ", "color": COLOR_PALETTE[0]},
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("emoji", response.context["form"].errors)
        self.assertFalse(Category.objects.filter(name="Спорт").exists())

    def test_edit_get_can_delete_flag(self):
        response = self.client.get(reverse("budget:category_edit", args=[self.cafe.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["can_delete"])
        self.assertEqual(
            response.context["back_url"], reverse("budget:category_list")
        )

        self.make_expense(amount="100", category=self.cafe)
        response = self.client.get(reverse("budget:category_edit", args=[self.cafe.pk]))
        self.assertFalse(response.context["can_delete"])

    def test_edit_post_updates_category(self):
        response = self.client.post(
            reverse("budget:category_edit", args=[self.cafe.pk]),
            {"name": "Кафе и бары", "emoji": "🍸", "color": COLOR_PALETTE[4]},
        )
        self.assertRedirects(response, reverse("budget:category_list"))
        self.cafe.refresh_from_db()
        self.assertEqual(self.cafe.name, "Кафе и бары")
        self.assertEqual(self.cafe.emoji, "🍸")
        self.assertEqual(self.cafe.color, COLOR_PALETTE[4])
        self.assertIn("Категория обновлена.", messages_of(response))

    def test_edit_keeps_safe_next(self):
        next_url = "/expenses/?category=%d" % self.cafe.pk
        response = self.client.post(
            reverse("budget:category_edit", args=[self.cafe.pk]) + f"?next={next_url}",
            {"name": "Кафе и бары", "emoji": "🍸", "color": COLOR_PALETTE[4], "next": next_url},
        )
        self.assertRedirects(response, next_url, fetch_redirect_response=False)

    def test_edit_duplicate_name_rejected(self):
        response = self.client.post(
            reverse("budget:category_edit", args=[self.cafe.pk]),
            {"name": "Продукты", "emoji": "☕", "color": COLOR_PALETTE[0]},
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("name", response.context["form"].errors)
        self.cafe.refresh_from_db()
        self.assertEqual(self.cafe.name, "Кафе и рестораны")

    def test_edit_other_family_category_is_404(self):
        self.assertEqual(
            self.client.get(reverse("budget:category_edit", args=[self.other_category.pk])).status_code,
            404,
        )
        self.assertEqual(
            self.client.post(
                reverse("budget:category_edit", args=[self.other_category.pk]),
                {"name": "Взлом", "emoji": "X", "color": COLOR_PALETTE[0]},
            ).status_code,
            404,
        )

    def test_toggle_archives_and_removes_current_and_future_plans(self):
        prev_month = services.add_months(self.month, -1)
        next_month = services.add_months(self.month, 1)
        self.make_plan(category=self.cafe, month=prev_month, amount="5000")
        self.make_plan(category=self.cafe, month=self.month, amount="6000")
        self.make_plan(category=self.cafe, month=next_month, amount="7000")
        self.make_plan(category=self.groceries, month=self.month, amount="30000")
        expense = self.make_expense(amount="450", category=self.cafe)

        url = reverse("budget:category_toggle", args=[self.cafe.pk])
        response = self.client.post(url)
        self.assertRedirects(response, reverse("budget:category_list"))
        self.cafe.refresh_from_db()
        self.assertTrue(self.cafe.is_archived)
        remaining = list(
            CategoryPlan.objects.filter(category=self.cafe).values_list("month", flat=True)
        )
        self.assertEqual(remaining, [prev_month])
        self.assertTrue(Expense.objects.filter(pk=expense.pk).exists())
        self.assertTrue(CategoryPlan.objects.filter(category=self.groceries).exists())
        self.assertIn(
            "Категория «Кафе и рестораны» скрыта. Прошлые траты и планы сохранены.",
            messages_of(response),
        )

        response = self.client.post(url)
        self.assertRedirects(response, reverse("budget:category_list"))
        self.cafe.refresh_from_db()
        self.assertFalse(self.cafe.is_archived)
        self.assertIn("Категория «Кафе и рестораны» снова доступна.", messages_of(response))

    def test_toggle_requires_post(self):
        response = self.client.get(reverse("budget:category_toggle", args=[self.cafe.pk]))
        self.assertEqual(response.status_code, 405)
        self.cafe.refresh_from_db()
        self.assertFalse(self.cafe.is_archived)

    def test_delete_unused_category_flow(self):
        sport = self.make_category(name="Спорт")
        url = reverse("budget:category_delete", args=[sport.pk])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "budget/confirm_delete.html")
        self.assertEqual(response.context["title"], "Удалить категорию?")
        self.assertEqual(response.context["object_title"], "Спорт")

        response = self.client.post(url)
        self.assertRedirects(response, reverse("budget:category_list"))
        self.assertFalse(Category.objects.filter(pk=sport.pk).exists())
        self.assertIn("Категория «Спорт» удалена.", messages_of(response))

    def test_delete_unused_with_next_redirects_there(self):
        sport = self.make_category(name="Спорт")
        next_url = "/expenses/new/"
        response = self.client.post(
            reverse("budget:category_delete", args=[sport.pk]) + f"?next={next_url}",
            {"next": next_url},
        )
        self.assertRedirects(response, next_url, fetch_redirect_response=False)
        self.assertFalse(Category.objects.filter(pk=sport.pk).exists())

    def test_delete_category_used_by_expense_is_blocked(self):
        self.make_expense(amount="100", category=self.cafe)
        url = reverse("budget:category_delete", args=[self.cafe.pk])
        edit_url = reverse("budget:category_edit", args=[self.cafe.pk])
        for method in (self.client.get, self.client.post):
            response = method(url)
            self.assertRedirects(response, edit_url)
            self.assertIn(
                "Категорию нельзя удалить: она используется в тратах или плане. Её можно архивировать — история сохранится.",
                messages_of(response),
            )
        self.assertTrue(Category.objects.filter(pk=self.cafe.pk).exists())

    def test_delete_category_used_by_plan_is_blocked(self):
        self.make_plan(category=self.cafe, month=self.month, amount="5000")
        url = reverse("budget:category_delete", args=[self.cafe.pk])
        response = self.client.post(url)
        self.assertRedirects(response, reverse("budget:category_edit", args=[self.cafe.pk]))
        self.assertTrue(Category.objects.filter(pk=self.cafe.pk).exists())

    def test_archive_then_delete_when_only_current_plans_exist(self):
        self.make_plan(category=self.cafe, month=self.month, amount="5000")
        self.client.post(reverse("budget:category_toggle", args=[self.cafe.pk]))
        self.assertFalse(CategoryPlan.objects.filter(category=self.cafe).exists())
        url = reverse("budget:category_delete", args=[self.cafe.pk])
        self.assertEqual(self.client.get(url).status_code, 200)
        response = self.client.post(url)
        self.assertRedirects(response, reverse("budget:category_list"))
        self.assertFalse(Category.objects.filter(pk=self.cafe.pk).exists())

    def test_delete_other_family_category_is_404(self):
        self.assertEqual(
            self.client.get(reverse("budget:category_delete", args=[self.other_category.pk])).status_code,
            404,
        )
        self.assertEqual(
            self.client.post(reverse("budget:category_delete", args=[self.other_category.pk])).status_code,
            404,
        )
        self.assertTrue(Category.objects.filter(pk=self.other_category.pk).exists())

    def test_member_cannot_see_admin_links_in_family_page(self):
        self.client.force_login(self.member)
        response = self.client.get(reverse("budget:family"))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, reverse("budget:category_list"))
        self.assertNotContains(response, reverse("budget:family_settings"))
        self.assertContains(response, "меняет организатор")
