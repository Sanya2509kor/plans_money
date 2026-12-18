from django.contrib.messages import get_messages
from django.test import TestCase, override_settings
from django.urls import reverse

from budget.models import Category, Envelope, Family, Membership
from budget.services import create_family

from .models import User


class AccountsTestBase(TestCase):
    password = "StrongPass!42"

    def setUp(self):
        self.user = User.objects.create_user(
            email="alex@example.com", name="Алексей Тестов", password=self.password
        )


class LoginTests(AccountsTestBase):
    def test_login_page_uses_mobile_template(self):
        response = self.client.get(reverse("accounts:login"))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "accounts/login.html")
        self.assertContains(response, "С возвращением")

    def test_login_by_email_redirects_to_onboarding_without_family(self):
        response = self.client.post(
            reverse("accounts:login"),
            {"username": "alex@example.com", "password": self.password},
        )
        self.assertRedirects(response, reverse("accounts:onboarding"))
        self.assertIn("_auth_user_id", self.client.session)

    def test_login_with_family_redirects_to_dashboard(self):
        create_family(name="Семья Тестовых", currency="₽", user=self.user)
        response = self.client.post(
            reverse("accounts:login"),
            {"username": "alex@example.com", "password": self.password},
        )
        self.assertRedirects(response, reverse("budget:dashboard"))

    def test_login_email_is_case_insensitive(self):
        response = self.client.post(
            reverse("accounts:login"),
            {"username": "ALEX@Example.com", "password": self.password},
        )
        self.assertEqual(response.status_code, 302)
        self.assertIn("_auth_user_id", self.client.session)

    def test_login_keeps_safe_next(self):
        create_family(name="Семья Тестовых", currency="₽", user=self.user)
        response = self.client.post(
            reverse("accounts:login") + "?next=/expenses/",
            {"username": "alex@example.com", "password": self.password, "next": "/expenses/"},
        )
        self.assertRedirects(response, "/expenses/", fetch_redirect_response=False)

    def test_login_ignores_external_next(self):
        create_family(name="Семья Тестовых", currency="₽", user=self.user)
        response = self.client.post(
            reverse("accounts:login"),
            {
                "username": "alex@example.com",
                "password": self.password,
                "next": "https://evil.example/phish",
            },
        )
        self.assertRedirects(response, reverse("budget:dashboard"))

    def test_login_wrong_password_shows_error(self):
        response = self.client.post(
            reverse("accounts:login"),
            {"username": "alex@example.com", "password": "wrong-password"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Неверный email или пароль")
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_login_rejects_non_email(self):
        response = self.client.post(
            reverse("accounts:login"),
            {"username": "not-an-email", "password": self.password},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Похоже, в email опечатка")
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_authenticated_user_is_redirected_away_from_login(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("accounts:login"))
        self.assertRedirects(response, reverse("accounts:onboarding"))


class RegisterTests(AccountsTestBase):
    def test_register_page_renders(self):
        response = self.client.get(reverse("accounts:register"))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "accounts/register.html")

    def test_register_creates_user_logs_in_and_redirects_to_onboarding(self):
        response = self.client.post(
            reverse("accounts:register"),
            {
                "name": "  Мария   Иванова ",
                "email": "Maria@Example.com",
                "password1": self.password,
                "password2": self.password,
            },
        )
        self.assertRedirects(response, reverse("accounts:onboarding"))
        user = User.objects.get(email="maria@example.com")
        self.assertEqual(user.name, "Мария Иванова")
        self.assertTrue(user.check_password(self.password))
        self.assertEqual(int(self.client.session["_auth_user_id"]), user.pk)

    def test_register_keeps_safe_next(self):
        response = self.client.post(
            reverse("accounts:register") + "?next=/start/?code=ABCD2345",
            {
                "name": "Мария Иванова",
                "email": "maria@example.com",
                "password1": self.password,
                "password2": self.password,
                "next": "/start/?code=ABCD2345",
            },
        )
        self.assertRedirects(response, "/start/?code=ABCD2345", fetch_redirect_response=False)

    def test_register_duplicate_email_rejected(self):
        response = self.client.post(
            reverse("accounts:register"),
            {
                "name": "Другой Алексей",
                "email": "ALEX@example.com",
                "password1": self.password,
                "password2": self.password,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Пользователь с таким email уже зарегистрирован")
        self.assertEqual(User.objects.count(), 1)

    def test_register_password_mismatch(self):
        response = self.client.post(
            reverse("accounts:register"),
            {
                "name": "Мария",
                "email": "maria@example.com",
                "password1": self.password,
                "password2": "AnotherPass!99",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Пароли не совпадают")
        self.assertEqual(User.objects.count(), 1)

    def test_register_weak_password_rejected(self):
        response = self.client.post(
            reverse("accounts:register"),
            {
                "name": "Мария",
                "email": "maria@example.com",
                "password1": "12345678",
                "password2": "12345678",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(User.objects.count(), 1)
        self.assertContains(response, "password1")


class OnboardingTests(AccountsTestBase):
    def test_requires_login(self):
        response = self.client.get(reverse("accounts:onboarding"))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("accounts:login"), response["Location"])

    def test_renders_two_cards(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("accounts:onboarding"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Создать семью")
        self.assertContains(response, "Присоединиться по коду")

    def test_create_family_makes_user_admin_and_seeds_defaults(self):
        self.client.force_login(self.user)
        response = self.client.post(
            reverse("accounts:onboarding"),
            {"action": "create", "family_name": "  Семья   Тестовых ", "currency": "₽"},
        )
        self.assertRedirects(response, reverse("budget:dashboard"))
        family = Family.objects.get()
        self.assertEqual(family.name, "Семья Тестовых")
        membership = Membership.objects.get(user=self.user)
        self.assertEqual(membership.family, family)
        self.assertTrue(membership.is_admin)
        self.assertEqual(Category.objects.filter(family=family).count(), 12)
        self.assertTrue(Envelope.objects.get(family=family).is_default)
        messages = [str(m) for m in get_messages(response.wsgi_request)]
        self.assertTrue(any(family.invite_code in m for m in messages))

    def test_create_family_short_name_rejected(self):
        self.client.force_login(self.user)
        response = self.client.post(
            reverse("accounts:onboarding"),
            {"action": "create", "family_name": "Я", "currency": "₽"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Название семьи слишком короткое")
        self.assertFalse(Family.objects.exists())

    def test_join_family_by_code_ignores_case_and_spaces(self):
        owner = User.objects.create_user(email="owner@example.com", name="Владелец", password=self.password)
        family = create_family(name="Семья Друзей", currency="₽", user=owner)
        code = family.invite_code
        spaced = f" {code[:4].lower()} {code[4:].lower()} "
        self.client.force_login(self.user)
        response = self.client.post(
            reverse("accounts:onboarding"), {"action": "join", "code": spaced}
        )
        self.assertRedirects(response, reverse("budget:dashboard"))
        membership = Membership.objects.get(user=self.user)
        self.assertEqual(membership.family, family)
        self.assertFalse(membership.is_admin)
        self.assertEqual(family.memberships.count(), 2)

    def test_join_invalid_code_shows_error(self):
        self.client.force_login(self.user)
        response = self.client.post(
            reverse("accounts:onboarding"), {"action": "join", "code": "NOPE1234"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Семья с таким кодом не найдена")
        self.assertFalse(Membership.objects.exists())

    def test_prefilled_code_from_link(self):
        owner = User.objects.create_user(email="owner@example.com", name="Владелец", password=self.password)
        family = create_family(name="Семья Друзей", currency="₽", user=owner)
        self.client.force_login(self.user)
        response = self.client.get(reverse("accounts:onboarding") + f"?code={family.invite_code.lower()}")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["prefill_code"], family.invite_code)
        self.assertContains(response, family.invite_code)

    def test_member_with_family_is_redirected_to_dashboard(self):
        create_family(name="Семья Тестовых", currency="₽", user=self.user)
        self.client.force_login(self.user)
        response = self.client.get(reverse("accounts:onboarding"))
        self.assertRedirects(response, reverse("budget:dashboard"))

    def test_unknown_action_shows_error(self):
        self.client.force_login(self.user)
        response = self.client.post(reverse("accounts:onboarding"), {"action": "hack"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Не удалось определить действие")


class LogoutTests(AccountsTestBase):
    def test_logout_requires_post(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("accounts:logout"))
        self.assertEqual(response.status_code, 405)
        self.assertIn("_auth_user_id", self.client.session)

    def test_logout_clears_session_and_redirects_to_login(self):
        self.client.force_login(self.user)
        response = self.client.post(reverse("accounts:logout"))
        self.assertRedirects(response, reverse("accounts:login"))
        self.assertNotIn("_auth_user_id", self.client.session)


class ProfileTests(AccountsTestBase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.user)

    def test_profile_page_renders(self):
        response = self.client.get(reverse("accounts:profile"))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "accounts/profile.html")
        self.assertContains(response, self.user.email)

    def test_profile_update(self):
        response = self.client.post(
            reverse("accounts:profile"),
            {"name": "Алексей  Новый", "email": "new@example.com"},
        )
        self.assertRedirects(response, reverse("accounts:profile"))
        self.user.refresh_from_db()
        self.assertEqual(self.user.name, "Алексей Новый")
        self.assertEqual(self.user.email, "new@example.com")

    def test_profile_duplicate_email_rejected(self):
        User.objects.create_user(email="busy@example.com", name="Занято", password=self.password)
        response = self.client.post(
            reverse("accounts:profile"),
            {"name": "Алексей", "email": "busy@example.com"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Пользователь с таким email уже зарегистрирован")
        self.user.refresh_from_db()
        self.assertEqual(self.user.email, "alex@example.com")

    def test_profile_has_link_to_family_only_when_member(self):
        response = self.client.get(reverse("accounts:profile"))
        self.assertNotContains(response, reverse("budget:family"))
        create_family(name="Семья Тестовых", currency="₽", user=self.user)
        response = self.client.get(reverse("accounts:profile"))
        self.assertContains(response, reverse("budget:family"))

    def test_profile_hides_push_section_without_keys(self):
        create_family(name="Семья Тестовых", currency="₽", user=self.user)
        with override_settings(WEBPUSH_VAPID_PUBLIC_KEY="", WEBPUSH_VAPID_PRIVATE_KEY=""):
            response = self.client.get(reverse("accounts:profile"))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "data-push-root")
        self.assertNotContains(response, "Включить уведомления")

    def test_profile_shows_push_section_only_for_family_members(self):
        with override_settings(
            WEBPUSH_VAPID_PUBLIC_KEY="pub-key", WEBPUSH_VAPID_PRIVATE_KEY="priv-key"
        ):
            response = self.client.get(reverse("accounts:profile"))
            self.assertNotContains(response, "data-push-root")

            create_family(name="Семья Тестовых", currency="₽", user=self.user)
            response = self.client.get(reverse("accounts:profile"))
            self.assertContains(response, "data-push-root")
            self.assertContains(response, 'data-push-key="pub-key"')
            self.assertContains(response, reverse("budget:push_subscribe"))
            self.assertContains(response, reverse("budget:push_unsubscribe"))
            self.assertContains(response, "Уведомления")
            self.assertContains(response, "Включить уведомления")


class PasswordChangeTests(AccountsTestBase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.user)
        self.url = reverse("accounts:password_change")

    def test_password_change_page_renders(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "accounts/password_change.html")

    def test_password_change_success(self):
        new_password = "BrandNewPass!77"
        response = self.client.post(
            self.url,
            {
                "old_password": self.password,
                "new_password1": new_password,
                "new_password2": new_password,
            },
        )
        self.assertRedirects(response, reverse("accounts:profile"))
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(new_password))
        self.assertIn("_auth_user_id", self.client.session)

    def test_password_change_wrong_old_password(self):
        response = self.client.post(
            self.url,
            {
                "old_password": "TotallyWrong!1",
                "new_password1": "BrandNewPass!77",
                "new_password2": "BrandNewPass!77",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(self.password))

    def test_password_change_requires_login(self):
        self.client.logout()
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("accounts:login"), response["Location"])
