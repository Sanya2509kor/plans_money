"""Web Push-уведомления «Конвертика»: кто-то из семьи потратил или пополнил конверт.

Отправка идёт через pywebpush (VAPID). Если ключи не заданы в окружении
(WEBPUSH_VAPID_PUBLIC_KEY / WEBPUSH_VAPID_PRIVATE_KEY), уведомления просто
не отправляются, а сайт работает как обычно.
"""

import json
import logging

from django.conf import settings
from django.urls import reverse

from .formatting import format_money
from .models import PushSubscription

logger = logging.getLogger(__name__)

# Сколько времени push-сервис хранит уведомление, если телефон был офлайн.
PUSH_TTL = 12 * 60 * 60
# Таймаут запроса к push-сервису (секунды), чтобы не задерживать ответ пользователю.
PUSH_TIMEOUT = 5
# Максимальная длина комментария в тексте уведомления.
COMMENT_MAX_LENGTH = 70


def push_configured() -> bool:
    """Настроены ли ключи VAPID (без них браузер не может подписаться)."""
    return bool(
        getattr(settings, "WEBPUSH_VAPID_PUBLIC_KEY", "")
        and getattr(settings, "WEBPUSH_VAPID_PRIVATE_KEY", "")
    )


def client_config() -> dict:
    """Данные для профиля: показывать ли блок уведомлений и с каким ключом."""
    configured = push_configured()
    return {
        "push_configured": configured,
        "push_public_key": settings.WEBPUSH_VAPID_PUBLIC_KEY if configured else "",
    }


def _shorten(text: str, limit: int = COMMENT_MAX_LENGTH) -> str:
    text = " ".join((text or "").split())
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "…"


def expense_payload(expense, currency: str) -> dict:
    """Текст push-уведомления о новой трате."""
    amount = format_money(expense.amount, currency)
    comment = _shorten(expense.comment)
    parts = [f"{expense.category.emoji} {expense.category.name}"]
    if comment:
        parts.append(comment)
    parts.append(f"из конверта «{expense.envelope.name}»")
    month = expense.spent_at.replace(day=1).isoformat()
    return {
        "title": f"{expense.member.name}: трата {amount}",
        "body": " · ".join(parts),
        "url": reverse("budget:expense_list") + f"?month={month}",
        "tag": f"expense-{expense.pk}",
    }


def contribution_payload(contribution, currency: str) -> dict:
    """Текст push-уведомления о пополнении конверта."""
    amount = format_money(contribution.amount, currency)
    comment = _shorten(contribution.comment)
    body = f"Конверт «{contribution.envelope.name}»"
    if comment:
        body += f" · {comment}"
    return {
        "title": f"{contribution.member.name}: пополнение +{amount}",
        "body": body,
        "url": reverse("budget:envelope_detail", args=[contribution.envelope_id]),
        "tag": f"contribution-{contribution.pk}",
    }


def subscription_info(subscription: PushSubscription) -> dict:
    """Данные подписки в формате, который ждёт pywebpush."""
    return {
        "endpoint": subscription.endpoint,
        "keys": {"p256dh": subscription.p256dh, "auth": subscription.auth},
    }


def _webpush_send(subscription_info: dict, payload: dict) -> None:
    """Непосредственная отправка через pywebpush (импорт ленивый)."""
    from pywebpush import webpush

    webpush(
        subscription_info=subscription_info,
        data=json.dumps(payload, ensure_ascii=False),
        vapid_private_key=settings.WEBPUSH_VAPID_PRIVATE_KEY,
        vapid_claims={"sub": settings.WEBPUSH_VAPID_SUBJECT},
        ttl=PUSH_TTL,
        timeout=PUSH_TIMEOUT,
    )


def send_push(subscription: PushSubscription, payload: dict) -> bool:
    """Отправляет уведомление на одно устройство.

    Возвращает True при успехе. Устаревшую подписку (404/410 от push-сервиса)
    удаляет, чтобы не копить мёртвые записи. Ошибки не пробрасывает.
    """
    try:
        _webpush_send(subscription_info(subscription), payload)
    except Exception as exc:  # уведомления не должны ломать основное действие
        status = getattr(getattr(exc, "response", None), "status_code", None)
        if status in (404, 410):
            logger.info("Push-подписка %s устарела (HTTP %s) — удаляем.", subscription.pk, status)
            subscription.delete()
            return False
        logger.warning("Не удалось отправить push-уведомление: %s", exc)
        return False
    return True


def notify_family(family, payload: dict, exclude_user_ids=()) -> int:
    """Рассылает уведомление подписанным устройствам семьи, кроме указанных пользователей."""
    if not push_configured():
        return 0
    subscriptions = PushSubscription.objects.filter(family=family)
    excluded = [user_id for user_id in exclude_user_ids if user_id]
    if excluded:
        subscriptions = subscriptions.exclude(user_id__in=excluded)
    # Список, а не queryset: устаревшие подписки удаляются прямо в цикле.
    sent = 0
    for subscription in list(subscriptions):
        if send_push(subscription, payload):
            sent += 1
    return sent


def notify_expense(expense, actor_id=None) -> int:
    """Уведомить семью о новой трате (кроме того, кто записал, и самого тратящего)."""
    if not push_configured():
        return 0
    payload = expense_payload(expense, expense.family.currency)
    return notify_family(expense.family, payload, exclude_user_ids=(actor_id, expense.member_id))


def notify_contribution(contribution, actor_id=None) -> int:
    """Уведомить семью о пополнении конверта (кроме записавшего и пополнившего)."""
    if not push_configured():
        return 0
    payload = contribution_payload(contribution, contribution.family.currency)
    return notify_family(
        contribution.family, payload, exclude_user_ids=(actor_id, contribution.member_id)
    )
