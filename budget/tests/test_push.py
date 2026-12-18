import importlib.util
import json
import os
import re
from decimal import Decimal
from io import StringIO
from unittest import mock, skipUnless

from django.core.management import call_command
from django.test import SimpleTestCase, override_settings
from django.urls import reverse

from accounts.models import User
from budget import push
from budget.formatting import format_money
from budget.models import Membership, PushSubscription

from .base import PASSWORD, BudgetTestCase

VAPID_SETTINGS = {
    "WEBPUSH_VAPID_PUBLIC_KEY": "test-public-key",
    "WEBPUSH_VAPID_PRIVATE_KEY": "test-private-key",
    "WEBPUSH_VAPID_SUBJECT": "mailto:test@example.com",
}
ENDPOINT = "https://fcm.googleapis.com/fcm/send/test-endpoint-1"
HAS_PYWEBPUSH = importlib.util.find_spec("pywebpush") is not None
HAS_PYVAPID = importlib.util.find_spec("py_vapid") is not None
HAS_CRYPTOGRAPHY = importlib.util.find_spec("cryptography") is not None


class FakeResponse:
    def __init__(self, status_code):
        self.status_code = status_code


class FakeWebPushError(Exception):
    def __init__(self, status_code):
        super().__init__(f"HTTP {status_code}")
        self.response = FakeResponse(status_code)


class PushTestBase(BudgetTestCase):
    def make_subscription(self, user=None, family=None, endpoint=ENDPOINT, **kwargs):
        return PushSubscription.objects.create(
            user=user or self.user,
            family=family or self.family,
            endpoint=endpoint,
            p256dh=kwargs.pop("p256dh", "p256dh-key"),
            auth=kwargs.pop("auth", "auth-key"),
            **kwargs,
        )

    def make_third_member(self):
        third = User.objects.create_user(
            email="third@test.ru", name="Дарья Тестова", password=PASSWORD
        )
        Membership.objects.create(user=third, family=self.family, role=Membership.Role.MEMBER)
        return third

    def post_json(self, url, data):
        return self.client.post(url, data=json.dumps(data), content_type="application/json")


# ---------------------------------------------------------------------------
# Модель и настройки
# ---------------------------------------------------------------------------


class PushConfiguredTests(SimpleTestCase):
    def test_disabled_without_keys(self):
        with override_settings(WEBPUSH_VAPID_PUBLIC_KEY="", WEBPUSH_VAPID_PRIVATE_KEY=""):
            self.assertFalse(push.push_configured())
            self.assertEqual(
                push.client_config(), {"push_configured": False, "push_public_key": ""}
            )

    def test_disabled_with_only_one_key(self):
        with override_settings(WEBPUSH_VAPID_PUBLIC_KEY="pub", WEBPUSH_VAPID_PRIVATE_KEY=""):
            self.assertFalse(push.push_configured())
        with override_settings(WEBPUSH_VAPID_PUBLIC_KEY="", WEBPUSH_VAPID_PRIVATE_KEY="priv"):
            self.assertFalse(push.push_configured())

    def test_client_config_with_keys(self):
        with override_settings(**VAPID_SETTINGS):
            self.assertTrue(push.push_configured())
            self.assertEqual(
                push.client_config(),
                {"push_configured": True, "push_public_key": "test-public-key"},
            )


# ---------------------------------------------------------------------------
# Тексты уведомлений
# ---------------------------------------------------------------------------


class PayloadTests(PushTestBase):
    def test_expense_payload(self):
        vacation = self.make_envelope(name="Отпуск")
        expense = self.make_expense(
            amount="1234.50",
            member=self.member,
            category=self.cafe,
            envelope=vacation,
            comment="Ужин с друзьями",
        )
        payload = push.expense_payload(expense, "₽")
        self.assertEqual(
            payload["title"], f"Мария Тестова: трата {format_money(expense.amount, '₽')}"
        )
        self.assertEqual(
            payload["body"],
            f"{self.cafe.emoji} {self.cafe.name} · Ужин с друзьями · из конверта «Отпуск»",
        )
        self.assertEqual(
            payload["url"],
            reverse("budget:expense_list") + f"?month={self.month.isoformat()}",
        )
        self.assertEqual(payload["tag"], f"expense-{expense.pk}")

    def test_expense_payload_without_comment_and_with_other_currency(self):
        expense = self.make_expense(
            amount="10",
            member=self.user,
            category=self.cafe,
            envelope=self.default_envelope,
            comment="",
        )
        payload = push.expense_payload(expense, "$")
        self.assertEqual(payload["title"], f"Алексей Тестов: трата {format_money(expense.amount, '$')}")
        self.assertEqual(
            payload["body"],
            f"{self.cafe.emoji} {self.cafe.name} · из конверта «{self.default_envelope.name}»",
        )

    def test_long_comment_is_shortened(self):
        expense = self.make_expense(
            member=self.member,
            category=self.cafe,
            envelope=self.default_envelope,
            comment="очень длинный комментарий " * 10,
        )
        payload = push.expense_payload(expense, "₽")
        self.assertIn("…", payload["body"])
        comment_part = payload["body"].split(" · ")[1]
        self.assertLessEqual(len(comment_part), push.COMMENT_MAX_LENGTH)
        self.assertTrue(comment_part.endswith("…"))

    def test_shorten_normalizes_spaces(self):
        self.assertEqual(push._shorten("  ужин \n с   друзьями "), "ужин с друзьями")
        self.assertEqual(push._shorten(""), "")
        self.assertEqual(push._shorten(None), "")

    def test_contribution_payload(self):
        vacation = self.make_envelope(name="Отпуск")
        contribution = self.make_contribution(
            amount="5000", member=self.member, envelope=vacation, comment="Зарплата"
        )
        payload = push.contribution_payload(contribution, "₽")
        self.assertEqual(
            payload["title"],
            f"Мария Тестова: пополнение +{format_money(contribution.amount, '₽')}",
        )
        self.assertEqual(payload["body"], "Конверт «Отпуск» · Зарплата")
        self.assertEqual(
            payload["url"], reverse("budget:envelope_detail", args=[vacation.pk])
        )
        self.assertEqual(payload["tag"], f"contribution-{contribution.pk}")

    def test_contribution_payload_without_comment(self):
        contribution = self.make_contribution(
            amount="500", member=self.user, envelope=self.default_envelope, comment=""
        )
        payload = push.contribution_payload(contribution, "₽")
        self.assertEqual(payload["body"], f"Конверт «{self.default_envelope.name}»")


# ---------------------------------------------------------------------------
# Рассылка и отправка
# ---------------------------------------------------------------------------


@override_settings(**VAPID_SETTINGS)
class NotifyTests(PushTestBase):
    def setUp(self):
        super().setUp()
        self.third = self.make_third_member()
        self.sub_admin = self.make_subscription(user=self.user, endpoint="https://push.test/admin")
        self.sub_member = self.make_subscription(
            user=self.member, endpoint="https://push.test/member"
        )
        self.sub_third = self.make_subscription(user=self.third, endpoint="https://push.test/third")
        self.sub_outsider = self.make_subscription(
            user=self.outsider,
            family=self.other_family,
            endpoint="https://push.test/outsider",
        )

    def sent_endpoints(self, send_mock):
        return sorted(call.args[0]["endpoint"] for call in send_mock.call_args_list)

    def test_expense_notifies_other_members_but_not_actor(self):
        expense = self.make_expense(amount="1500", member=self.user, created_by=self.user)
        with mock.patch("budget.push._webpush_send") as send:
            sent = push.notify_expense(expense, actor_id=self.user.pk)
        self.assertEqual(sent, 2)
        self.assertEqual(
            self.sent_endpoints(send),
            ["https://push.test/member", "https://push.test/third"],
        )
        info, payload = send.call_args.args
        self.assertEqual(info["keys"], {"p256dh": "p256dh-key", "auth": "auth-key"})
        self.assertEqual(
            payload["title"], f"Алексей Тестов: трата {format_money(expense.amount, '₽')}"
        )

    def test_expense_for_another_member_skips_that_member(self):
        expense = self.make_expense(amount="1500", member=self.member, created_by=self.user)
        with mock.patch("budget.push._webpush_send") as send:
            sent = push.notify_expense(expense, actor_id=self.user.pk)
        self.assertEqual(sent, 1)
        self.assertEqual(self.sent_endpoints(send), ["https://push.test/third"])

    def test_contribution_notifies_family_except_actor(self):
        contribution = self.make_contribution(
            amount="5000", member=self.member, created_by=self.member
        )
        with mock.patch("budget.push._webpush_send") as send:
            sent = push.notify_contribution(contribution, actor_id=self.member.pk)
        self.assertEqual(sent, 2)
        self.assertEqual(
            self.sent_endpoints(send),
            ["https://push.test/admin", "https://push.test/third"],
        )
        payload = send.call_args.args[1]
        self.assertIn("пополнение", payload["title"])
        self.assertIn("Конверт «", payload["body"])

    def test_several_devices_of_one_member_each_get_push(self):
        self.make_subscription(user=self.user, endpoint="https://push.test/admin-tablet")
        contribution = self.make_contribution(member=self.member, created_by=self.member)
        with mock.patch("budget.push._webpush_send") as send:
            sent = push.notify_contribution(contribution, actor_id=self.member.pk)
        self.assertEqual(sent, 3)
        self.assertEqual(
            self.sent_endpoints(send),
            [
                "https://push.test/admin",
                "https://push.test/admin-tablet",
                "https://push.test/third",
            ],
        )

    def test_skips_when_not_configured(self):
        expense = self.make_expense(member=self.member, created_by=self.user)
        contribution = self.make_contribution(member=self.member, created_by=self.user)
        with override_settings(WEBPUSH_VAPID_PUBLIC_KEY="", WEBPUSH_VAPID_PRIVATE_KEY=""):
            with mock.patch("budget.push._webpush_send") as send:
                self.assertEqual(push.notify_expense(expense, actor_id=self.user.pk), 0)
                self.assertEqual(push.notify_contribution(contribution, actor_id=self.user.pk), 0)
                self.assertEqual(push.notify_family(self.family, {"title": "x"}), 0)
        send.assert_not_called()

    def test_stale_subscription_deleted_on_gone(self):
        def fail(info, payload):
            raise FakeWebPushError(410)

        with mock.patch("budget.push._webpush_send", side_effect=fail):
            sent = push.notify_expense(
                self.make_expense(member=self.user, created_by=self.user), actor_id=self.user.pk
            )
        self.assertEqual(sent, 0)
        # Рассылка была участнику и третьему члену — обе подписки удалены;
        # подписка самого автора траты и чужая семья не тронуты.
        self.assertEqual(
            list(PushSubscription.objects.filter(family=self.family)), [self.sub_admin]
        )
        self.assertTrue(PushSubscription.objects.filter(pk=self.sub_outsider.pk).exists())

    def test_stale_subscription_deleted_on_not_found(self):
        kept = self.make_subscription(user=self.user, endpoint="https://push.test/kept")

        def fail(info, payload):
            if info["endpoint"] == "https://push.test/member":
                raise FakeWebPushError(404)

        with mock.patch("budget.push._webpush_send", side_effect=fail):
            sent = push.notify_expense(
                self.make_expense(member=self.user, created_by=self.user), actor_id=self.user.pk
            )
        self.assertEqual(sent, 1)
        self.assertFalse(PushSubscription.objects.filter(pk=self.sub_member.pk).exists())
        self.assertTrue(PushSubscription.objects.filter(pk=self.sub_admin.pk).exists())
        self.assertTrue(PushSubscription.objects.filter(pk=self.sub_third.pk).exists())
        self.assertTrue(PushSubscription.objects.filter(pk=kept.pk).exists())

    def test_temporary_error_keeps_subscription(self):
        with mock.patch("budget.push._webpush_send", side_effect=FakeWebPushError(500)):
            with self.assertLogs("budget.push", level="WARNING") as logs:
                sent = push.notify_expense(
                    self.make_expense(member=self.user, created_by=self.user),
                    actor_id=self.user.pk,
                )
        self.assertEqual(sent, 0)
        self.assertEqual(len(logs.records), 2)
        self.assertEqual(PushSubscription.objects.filter(family=self.family).count(), 3)

    def test_unexpected_error_does_not_break_delivery(self):
        calls = []

        def flaky(info, payload):
            calls.append(info["endpoint"])
            if len(calls) == 1:
                raise RuntimeError("boom")

        with mock.patch("budget.push._webpush_send", side_effect=flaky):
            with self.assertLogs("budget.push", level="WARNING"):
                sent = push.notify_expense(
                    self.make_expense(member=self.user, created_by=self.user),
                    actor_id=self.user.pk,
                )
        self.assertEqual(sent, 1)
        self.assertEqual(PushSubscription.objects.filter(family=self.family).count(), 3)

    def test_send_push_returns_true_on_success(self):
        with mock.patch("budget.push._webpush_send") as send:
            ok = push.send_push(self.sub_admin, {"title": "Привет"})
        self.assertTrue(ok)
        send.assert_called_once_with(
            {
                "endpoint": "https://push.test/admin",
                "keys": {"p256dh": "p256dh-key", "auth": "auth-key"},
            },
            {"title": "Привет"},
        )


@skipUnless(HAS_PYWEBPUSH, "нужен пакет pywebpush")
@override_settings(**VAPID_SETTINGS)
class WebpushSendTests(PushTestBase):
    def test_webpush_send_passes_settings_and_payload(self):
        sub = self.make_subscription()
        with mock.patch("pywebpush.webpush") as webpush_mock:
            push._webpush_send(push.subscription_info(sub), {"title": "Привет", "body": "Тест"})
        kwargs = webpush_mock.call_args.kwargs
        self.assertEqual(kwargs["subscription_info"]["endpoint"], ENDPOINT)
        self.assertEqual(kwargs["subscription_info"]["keys"]["p256dh"], "p256dh-key")
        self.assertEqual(json.loads(kwargs["data"]), {"title": "Привет", "body": "Тест"})
        self.assertEqual(kwargs["vapid_private_key"], "test-private-key")
        self.assertEqual(kwargs["vapid_claims"], {"sub": "mailto:test@example.com"})
        self.assertEqual(kwargs["ttl"], push.PUSH_TTL)
        self.assertEqual(kwargs["timeout"], push.PUSH_TIMEOUT)

    def test_real_pywebpush_encrypts_with_generated_keys(self):
        if not (HAS_PYVAPID and HAS_CRYPTOGRAPHY):
            self.skipTest("нужны py_vapid и cryptography")
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        from py_vapid import Vapid, b64urlencode

        vapid = Vapid()
        vapid.generate_keys()
        private_raw = vapid.private_key.private_numbers().private_value.to_bytes(32, "big")
        subscriber_key = ec.generate_private_key(ec.SECP256R1())
        p256dh = b64urlencode(
            subscriber_key.public_key().public_bytes(
                serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
            )
        )
        auth = b64urlencode(os.urandom(16))

        response = mock.Mock(status_code=201, text="", reason="Created", headers={})
        settings_override = {
            "WEBPUSH_VAPID_PUBLIC_KEY": b64urlencode(
                vapid.public_key.public_bytes(
                    serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
                )
            ),
            "WEBPUSH_VAPID_PRIVATE_KEY": b64urlencode(private_raw),
            "WEBPUSH_VAPID_SUBJECT": "mailto:test@example.com",
        }
        info = {"endpoint": ENDPOINT, "keys": {"p256dh": p256dh, "auth": auth}}
        with override_settings(**settings_override), mock.patch(
            "requests.post", return_value=response
        ) as post_mock:
            push._webpush_send(info, {"title": "Привет", "body": "Проверка"})

        self.assertEqual(post_mock.call_count, 1)
        args, kwargs = post_mock.call_args
        self.assertEqual(args[0], ENDPOINT)
        headers = kwargs["headers"]
        self.assertIn("Authorization", headers)
        self.assertTrue(headers["Authorization"].startswith("vapid t="))
        self.assertEqual(headers["Content-Encoding"], "aes128gcm")
        self.assertEqual(headers["TTL"], str(push.PUSH_TTL))
        self.assertEqual(kwargs["timeout"], push.PUSH_TIMEOUT)
        self.assertIsInstance(kwargs["data"], bytes)


# ---------------------------------------------------------------------------
# Представления: подписка и отписка
# ---------------------------------------------------------------------------


class PushSubscribeViewTests(PushTestBase):
    def setUp(self):
        super().setUp()
        self.url = reverse("budget:push_subscribe")
        self.payload = {
            "endpoint": ENDPOINT,
            "keys": {"p256dh": "p256dh-key", "auth": "auth-key"},
        }

    def test_requires_login(self):
        response = self.post_json(self.url, self.payload)
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("accounts:login"), response.url)
        self.assertFalse(PushSubscription.objects.exists())

    def test_requires_family(self):
        loner = User.objects.create_user(
            email="loner@test.ru", name="Одинокий", password=PASSWORD
        )
        self.client.force_login(loner)
        response = self.post_json(self.url, self.payload)
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("accounts:onboarding"), response.url)
        self.assertFalse(PushSubscription.objects.exists())

    def test_get_not_allowed(self):
        self.login_member()
        self.assertEqual(self.client.get(self.url).status_code, 405)

    def test_subscribe_creates_subscription(self):
        self.login_member()
        response = self.post_json(self.url, self.payload)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"ok": True})
        sub = PushSubscription.objects.get()
        self.assertEqual(sub.user, self.member)
        self.assertEqual(sub.family, self.family)
        self.assertEqual(sub.endpoint, ENDPOINT)
        self.assertEqual(sub.p256dh, "p256dh-key")
        self.assertEqual(sub.auth, "auth-key")

    def test_subscribe_saves_user_agent(self):
        self.login_member()
        self.client.post(
            self.url,
            data=json.dumps(self.payload),
            content_type="application/json",
            HTTP_USER_AGENT="KonvertikTest/1.0",
        )
        self.assertEqual(PushSubscription.objects.get().user_agent, "KonvertikTest/1.0")

    def test_subscribe_updates_existing_endpoint(self):
        self.login_admin()
        self.post_json(self.url, self.payload)
        self.login_member()
        response = self.post_json(
            self.url,
            {**self.payload, "keys": {"p256dh": "new-p256dh", "auth": "new-auth"}},
        )
        self.assertEqual(response.status_code, 200)
        sub = PushSubscription.objects.get()
        self.assertEqual(sub.user, self.member)
        self.assertEqual(sub.family, self.family)
        self.assertEqual(sub.p256dh, "new-p256dh")
        self.assertEqual(sub.auth, "new-auth")

    def test_invalid_payloads_rejected(self):
        self.login_member()
        bad_payloads = [
            {"endpoint": "http://insecure.example/x", "keys": {"p256dh": "a", "auth": "b"}},
            {"endpoint": "", "keys": {"p256dh": "a", "auth": "b"}},
            {"endpoint": ENDPOINT, "keys": {"p256dh": "", "auth": "b"}},
            {"endpoint": ENDPOINT, "keys": {"p256dh": "a", "auth": ""}},
            {"endpoint": ENDPOINT, "keys": {"p256dh": "a"}},
            {"endpoint": ENDPOINT, "keys": "nope"},
            {"endpoint": ENDPOINT},
            {"keys": {"p256dh": "a", "auth": "b"}},
            {"endpoint": "https://" + "x" * 1100, "keys": {"p256dh": "a", "auth": "b"}},
            {"endpoint": ENDPOINT, "keys": {"p256dh": "x" * 201, "auth": "b"}},
            {"endpoint": ENDPOINT, "keys": {"p256dh": "a", "auth": "x" * 101}},
        ]
        for data in bad_payloads:
            response = self.post_json(self.url, data)
            self.assertEqual(response.status_code, 400, data)
            self.assertFalse(response.json()["ok"])
        response = self.client.post(self.url, "not json", content_type="application/json")
        self.assertEqual(response.status_code, 400)
        response = self.client.post(
            self.url, json.dumps([1, 2]), content_type="application/json"
        )
        self.assertEqual(response.status_code, 400)
        self.assertFalse(PushSubscription.objects.exists())

    def test_unsubscribe_deletes_only_own_subscription(self):
        admin_sub = self.make_subscription(user=self.user, endpoint="https://push.test/admin")
        member_sub = self.make_subscription(user=self.member, endpoint="https://push.test/member")
        self.login_member()
        url = reverse("budget:push_unsubscribe")

        response = self.post_json(url, {"endpoint": admin_sub.endpoint})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(PushSubscription.objects.filter(pk=admin_sub.pk).exists())

        response = self.post_json(url, {"endpoint": member_sub.endpoint})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"ok": True})
        self.assertFalse(PushSubscription.objects.filter(pk=member_sub.pk).exists())
        self.assertTrue(PushSubscription.objects.filter(pk=admin_sub.pk).exists())

    def test_unsubscribe_handles_bad_body(self):
        self.make_subscription(user=self.member, endpoint="https://push.test/member")
        self.login_member()
        url = reverse("budget:push_unsubscribe")
        for body in ("not json", "[]", "{}", json.dumps({"endpoint": 5})):
            response = self.client.post(url, body, content_type="application/json")
            self.assertEqual(response.status_code, 200)
        self.assertEqual(PushSubscription.objects.count(), 1)


# ---------------------------------------------------------------------------
# Интеграция с тратами и пополнениями
# ---------------------------------------------------------------------------


class PushFlowTests(PushTestBase):
    def test_creating_expense_notifies_family(self):
        self.login_admin()
        with mock.patch("budget.push.notify_expense") as notify:
            response = self.client.post(reverse("budget:expense_create"), self.expense_post_data())
        self.assertEqual(response.status_code, 302)
        notify.assert_called_once()
        expense = notify.call_args.args[0]
        self.assertEqual(expense.amount, Decimal("1500"))
        self.assertEqual(notify.call_args.kwargs, {"actor_id": self.user.pk})

    def test_creating_contribution_notifies_family(self):
        self.login_admin()
        with mock.patch("budget.push.notify_contribution") as notify:
            response = self.client.post(
                reverse("budget:contribution_create"), self.contribution_post_data()
            )
        self.assertEqual(response.status_code, 302)
        notify.assert_called_once()
        contribution = notify.call_args.args[0]
        self.assertEqual(contribution.family, self.family)
        self.assertEqual(notify.call_args.kwargs, {"actor_id": self.user.pk})

    def test_editing_expense_does_not_notify(self):
        expense = self.make_expense(member=self.member)
        self.login_admin()
        with mock.patch("budget.push.notify_expense") as notify:
            response = self.client.post(
                reverse("budget:expense_edit", args=[expense.pk]),
                self.expense_post_data(amount="2000"),
            )
        self.assertEqual(response.status_code, 302)
        notify.assert_not_called()

    def test_editing_contribution_does_not_notify(self):
        contribution = self.make_contribution(member=self.member)
        self.login_admin()
        with mock.patch("budget.push.notify_contribution") as notify:
            response = self.client.post(
                reverse("budget:contribution_edit", args=[contribution.pk]),
                self.contribution_post_data(amount="6000"),
            )
        self.assertEqual(response.status_code, 302)
        notify.assert_not_called()

    @override_settings(**VAPID_SETTINGS)
    def test_new_contribution_sends_push_to_admin_device(self):
        admin_sub = self.make_subscription(user=self.user, endpoint="https://push.test/admin")
        member_sub = self.make_subscription(user=self.member, endpoint="https://push.test/member")
        self.login_member()
        with mock.patch("budget.push._webpush_send") as send:
            response = self.client.post(
                reverse("budget:contribution_create"), self.contribution_post_data()
            )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(send.call_count, 1)
        info, payload = send.call_args.args
        self.assertEqual(info["endpoint"], admin_sub.endpoint)
        self.assertNotEqual(info["endpoint"], member_sub.endpoint)
        self.assertEqual(payload["title"], f"Мария Тестова: пополнение +{format_money('5000', '₽')}")

    @override_settings(**VAPID_SETTINGS)
    def test_new_expense_sends_push_to_admin_device(self):
        admin_sub = self.make_subscription(user=self.user, endpoint="https://push.test/admin")
        self.make_subscription(user=self.member, endpoint="https://push.test/member")
        self.login_member()
        with mock.patch("budget.push._webpush_send") as send:
            response = self.client.post(
                reverse("budget:expense_create"), self.expense_post_data(envelope=self.default_envelope.pk)
            )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(send.call_count, 1)
        self.assertEqual(send.call_args.args[0]["endpoint"], admin_sub.endpoint)
        payload = send.call_args.args[1]
        self.assertIn("Мария Тестова: трата", payload["title"])
        self.assertIn("из конверта", payload["body"])

    @override_settings(**VAPID_SETTINGS)
    def test_push_failure_does_not_break_expense_creation(self):
        self.make_subscription(user=self.user, endpoint="https://push.test/admin")
        self.login_member()
        with mock.patch("budget.push._webpush_send", side_effect=RuntimeError("push down")):
            with self.assertLogs("budget.push", level="WARNING"):
                response = self.client.post(
                    reverse("budget:expense_create"), self.expense_post_data()
                )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.family.expenses.count(), 1)


# ---------------------------------------------------------------------------
# Очистка подписок при выходе из семьи и исключении
# ---------------------------------------------------------------------------


class PushCleanupTests(PushTestBase):
    def test_removed_member_loses_subscriptions(self):
        sub = self.make_subscription(user=self.member, endpoint="https://push.test/member")
        admin_sub = self.make_subscription(user=self.user, endpoint="https://push.test/admin")
        self.login_admin()
        response = self.client.post(reverse("budget:member_remove", args=[self.member.pk]))
        self.assertEqual(response.status_code, 302)
        self.assertFalse(PushSubscription.objects.filter(pk=sub.pk).exists())
        self.assertTrue(PushSubscription.objects.filter(pk=admin_sub.pk).exists())

    def test_member_leaving_loses_subscriptions(self):
        sub = self.make_subscription(user=self.member, endpoint="https://push.test/member")
        admin_sub = self.make_subscription(user=self.user, endpoint="https://push.test/admin")
        self.login_member()
        response = self.client.post(reverse("budget:family_leave"))
        self.assertRedirects(response, reverse("accounts:onboarding"), fetch_redirect_response=False)
        self.assertFalse(PushSubscription.objects.filter(pk=sub.pk).exists())
        self.assertTrue(PushSubscription.objects.filter(pk=admin_sub.pk).exists())

    def test_admin_leaving_loses_subscriptions(self):
        sub = self.make_subscription(user=self.user, endpoint="https://push.test/admin")
        member_sub = self.make_subscription(user=self.member, endpoint="https://push.test/member")
        self.login_admin()
        response = self.client.post(reverse("budget:family_leave"))
        self.assertEqual(response.status_code, 302)
        self.assertFalse(PushSubscription.objects.filter(pk=sub.pk).exists())
        self.assertTrue(PushSubscription.objects.filter(pk=member_sub.pk).exists())


# ---------------------------------------------------------------------------
# Service worker
# ---------------------------------------------------------------------------


class ServiceWorkerViewTests(PushTestBase):
    def test_service_worker_served_from_root_without_login(self):
        response = self.client.get("/sw.js")
        self.assertEqual(response.status_code, 200)
        self.assertIn("javascript", response["Content-Type"])
        self.assertEqual(response["Service-Worker-Allowed"], "/")
        self.assertEqual(response["Cache-Control"], "no-cache")
        content = response.content.decode("utf-8")
        self.assertIn("addEventListener(\"push\"", content)
        self.assertIn("showNotification", content)
        self.assertIn("notificationclick", content)

    def test_service_worker_url_reversed(self):
        self.assertEqual(reverse("budget:service_worker"), "/sw.js")


# ---------------------------------------------------------------------------
# Команда webpush_keys
# ---------------------------------------------------------------------------


@skipUnless(HAS_PYVAPID and HAS_CRYPTOGRAPHY, "нужны py_vapid и cryptography")
class WebpushKeysCommandTests(SimpleTestCase):
    def test_generates_env_lines(self):
        out = StringIO()
        call_command("webpush_keys", stdout=out)
        text = out.getvalue()
        public = re.search(r"^WEBPUSH_VAPID_PUBLIC_KEY=(\S+)$", text, re.M).group(1)
        private = re.search(r"^WEBPUSH_VAPID_PRIVATE_KEY=(\S+)$", text, re.M).group(1)
        self.assertIn("WEBPUSH_VAPID_SUBJECT=mailto:admin@example.com", text)
        self.assertEqual(len(private), 43)
        self.assertGreaterEqual(len(public), 80)

        # Ключи — рабочая пара: из приватного восстанавливается тот же публичный.
        from cryptography.hazmat.primitives import serialization
        from py_vapid import Vapid, b64urlencode

        restored = Vapid.from_string(private)
        restored_public = b64urlencode(
            restored.public_key.public_bytes(
                serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
            )
        )
        self.assertEqual(restored_public, public)
        self.assertIn(".env", text)

    def test_subject_option(self):
        out = StringIO()
        call_command("webpush_keys", "--subject", "mailto:family@example.ru", stdout=out)
        self.assertIn("WEBPUSH_VAPID_SUBJECT=mailto:family@example.ru", out.getvalue())
