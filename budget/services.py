"""Бизнес-логика «Конвертика»: агрегаты, планирование, конверты, семья."""

import calendar
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP

from django.db import transaction
from django.db.models import Count, Sum
from django.urls import reverse
from django.utils import timezone

from accounts.models import User

from .constants import (
    DEFAULT_CATEGORIES,
    DEFAULT_ENVELOPE_COLOR,
    DEFAULT_ENVELOPE_EMOJI,
    DEFAULT_ENVELOPE_NAME,
)
from .formatting import (
    add_months,
    compact_money,
    date_label,
    day_heading,
    format_money,
    month_start,
    parse_date,
    relative_short,
    share_label,
    weekday_label,
)
from .models import (
    Category,
    CategoryPlan,
    Contribution,
    Envelope,
    Expense,
    Family,
    Membership,
    generate_invite_code,
)

ZERO = Decimal("0.00")


# ---------------------------------------------------------------------------
# Семья и участники
# ---------------------------------------------------------------------------


@transaction.atomic
def create_family(*, name: str, currency: str, user: User) -> Family:
    """Создаёт семью, делает пользователя организатором и наполняет справочники."""
    family = Family.objects.create(name=name.strip(), currency=currency, created_by=user)
    Membership.objects.create(family=family, user=user, role=Membership.Role.ADMIN)
    Category.objects.bulk_create(
        [Category(family=family, name=cat_name, emoji=emoji, color=color) for cat_name, emoji, color in DEFAULT_CATEGORIES]
    )
    Envelope.objects.create(
        family=family,
        name=DEFAULT_ENVELOPE_NAME,
        emoji=DEFAULT_ENVELOPE_EMOJI,
        color=DEFAULT_ENVELOPE_COLOR,
        note="Общая касса семьи",
        is_default=True,
    )
    return family


def regenerate_invite_code(family: Family) -> str:
    family.invite_code = generate_invite_code()
    family.save(update_fields=["invite_code"])
    return family.invite_code


def family_members(family: Family) -> list[User]:
    """Текущие участники в порядке вступления."""
    return [m.user for m in Membership.objects.filter(family=family).select_related("user").order_by("joined_at", "id")]


# ---------------------------------------------------------------------------
# Вспомогательные выборки
# ---------------------------------------------------------------------------


def spent_by_category(family: Family, start: date, end: date) -> dict[int, dict]:
    rows = (
        Expense.objects.filter(family=family, spent_at__gte=start, spent_at__lt=end)
        .values("category_id")
        .annotate(total=Sum("amount"), count=Count("id"))
    )
    return {row["category_id"]: {"total": row["total"] or ZERO, "count": row["count"]} for row in rows}


def _monthly_total(model, family: Family, date_field: str, start: date, end: date) -> Decimal:
    return (
        model.objects.filter(family=family, **{f"{date_field}__gte": start, f"{date_field}__lt": end}).aggregate(
            total=Sum("amount")
        )["total"]
        or ZERO
    )


def total_balance(family: Family) -> dict:
    contributed = Contribution.objects.filter(family=family).aggregate(total=Sum("amount"))["total"] or ZERO
    spent = Expense.objects.filter(family=family).aggregate(total=Sum("amount"))["total"] or ZERO
    return {"contributed": contributed, "spent": spent, "balance": contributed - spent}


def greeting_for_now() -> str:
    hour = timezone.localtime().hour
    if 5 <= hour < 12:
        return "Доброе утро"
    if 12 <= hour < 18:
        return "Добрый день"
    if 18 <= hour < 23:
        return "Добрый вечер"
    return "Доброй ночи"


# ---------------------------------------------------------------------------
# Участники: кто сколько потратил и на что
# ---------------------------------------------------------------------------


def member_stats(family: Family, start: date, end: date) -> list[dict]:
    """Статистика по участникам за период: траты, пополнения, разбивка по категориям.

    Включает текущих участников (даже с нулями) и бывших участников,
    у которых есть операции в выбранном периоде.
    """
    memberships = list(
        Membership.objects.filter(family=family).select_related("user").order_by("joined_at", "id")
    )
    membership_by_user = {m.user_id: m for m in memberships}
    current_ids = [m.user_id for m in memberships]

    spent_rows = list(
        Expense.objects.filter(family=family, spent_at__gte=start, spent_at__lt=end)
        .values(
            "member_id",
            "category_id",
            "category__name",
            "category__emoji",
            "category__color",
        )
        .annotate(total=Sum("amount"), count=Count("id"))
    )
    contrib_rows = list(
        Contribution.objects.filter(family=family, contributed_at__gte=start, contributed_at__lt=end)
        .values("member_id")
        .annotate(total=Sum("amount"))
    )

    contributed_map = {row["member_id"]: row["total"] or ZERO for row in contrib_rows}
    spent_map: dict[int, Decimal] = defaultdict(lambda: ZERO)
    count_map: dict[int, int] = defaultdict(int)
    cats_map: dict[int, dict[int, dict]] = defaultdict(dict)

    for row in spent_rows:
        uid = row["member_id"]
        amount = row["total"] or ZERO
        spent_map[uid] += amount
        count_map[uid] += row["count"]
        cats_map[uid][row["category_id"]] = {
            "id": row["category_id"],
            "name": row["category__name"],
            "emoji": row["category__emoji"],
            "color": row["category__color"],
            "total": amount,
            "count": row["count"],
        }

    all_ids = set(current_ids) | set(spent_map) | set(contributed_map)
    users = User.objects.in_bulk(all_ids)
    total_spent = sum(spent_map.values(), ZERO)

    stats: list[dict] = []
    for uid in all_ids:
        user = users.get(uid)
        if user is None:
            continue
        member_spent = spent_map.get(uid, ZERO)
        categories = []
        for cat in cats_map.get(uid, {}).values():
            cat_share = float(cat["total"] / member_spent * 100) if member_spent > 0 else 0.0
            categories.append(
                {
                    **cat,
                    "share": round(cat_share, 1),
                    "share_str": f"{cat_share:.1f}",
                    "share_label": share_label(cat_share),
                }
            )
        categories.sort(key=lambda c: (-c["total"], c["name"]))
        share = float(member_spent / total_spent * 100) if total_spent > 0 else 0.0
        membership = membership_by_user.get(uid)
        contributed = contributed_map.get(uid, ZERO)
        stats.append(
            {
                "user": user,
                "user_id": uid,
                "is_current": membership is not None,
                "is_admin": bool(membership and membership.is_admin),
                "joined_at": membership.joined_at if membership else None,
                "spent": member_spent,
                "contributed": contributed,
                "expense_count": count_map.get(uid, 0),
                "categories": categories,
                "top_categories": categories[:2],
                "extra_categories_count": max(0, len(categories) - 2),
                "share": round(share, 1),
                "share_str": f"{share:.1f}",
                "share_label": share_label(share),
                "net": contributed - member_spent,
            }
        )

    position = {uid: index for index, uid in enumerate(current_ids)}
    stats.sort(
        key=lambda item: (
            0 if item["is_current"] else 1,
            position.get(item["user_id"], 10_000),
            item["user"].name,
        )
    )
    return stats


# ---------------------------------------------------------------------------
# План на месяц
# ---------------------------------------------------------------------------


def plan_data(family: Family, month: date, today: date | None = None) -> dict:
    """План и факт по категориям за месяц."""
    today = today or timezone.localdate()
    start = month_start(month)
    end = add_months(start, 1)
    days_in_month = calendar.monthrange(start.year, start.month)[1]

    categories = {c.pk: c for c in Category.objects.filter(family=family)}
    plans = {p.category_id: p for p in CategoryPlan.objects.filter(family=family, month=start)}
    spent_map = spent_by_category(family, start, end)

    planned_total = sum((p.amount for p in plans.values()), ZERO)
    spent_total = sum((item["total"] for item in spent_map.values()), ZERO)
    unbudgeted_total = sum(
        (spent_map[cid]["total"] for cid in spent_map if cid not in plans), ZERO
    )

    rows: list[dict] = []
    relevant_ids = (set(plans) | set(spent_map)) & set(categories)
    for cid in sorted(relevant_ids, key=lambda pk: (1 if categories[pk].is_archived else 0, pk)):
        category = categories[cid]
        plan_amount = plans[cid].amount if cid in plans else ZERO
        spent = spent_map.get(cid, {}).get("total", ZERO)
        count = spent_map.get(cid, {}).get("count", 0)
        row = {
            "category": category,
            "plan": plan_amount,
            "spent": spent,
            "count": count,
            "has_plan": plan_amount > 0,
            "remaining": None,
            "is_over": False,
            "over_amount": ZERO,
            "pct": 0.0,
            "pct_label": "0%",
            "bar_width": "0.0",
            "is_warning": False,
        }
        if plan_amount > 0:
            diff = plan_amount - spent
            pct = float(spent / plan_amount * 100)
            row.update(
                remaining=diff if diff >= 0 else ZERO,
                is_over=diff < 0,
                over_amount=-diff if diff < 0 else ZERO,
                pct=round(pct, 1),
                pct_label=share_label(pct),
                bar_width=f"{min(pct, 100.0):.1f}",
                is_warning=diff >= 0 and pct >= 90,
            )
        rows.append(row)

    idle_categories = [
        categories[cid]
        for cid in sorted(categories)
        if cid not in plans and cid not in spent_map and not categories[cid].is_archived
    ]

    remaining = planned_total - spent_total
    is_over = planned_total > 0 and remaining < 0
    remaining_positive = remaining if remaining >= 0 else ZERO
    over_total = -remaining if is_over else ZERO
    pct_total = float(spent_total / planned_total * 100) if planned_total > 0 else 0.0
    pct_clipped = min(pct_total, 100.0)

    allowance = None
    allowance_days = None
    if planned_total > 0 and remaining > 0:
        if today < start:
            allowance_days = days_in_month
        elif start <= today < end:
            allowance_days = days_in_month - today.day + 1
        if allowance_days:
            allowance = (remaining / allowance_days).quantize(Decimal("1"), rounding=ROUND_HALF_UP)

    prev_month = add_months(start, -1)
    prev_plans_count = CategoryPlan.objects.filter(family=family, month=prev_month).count()

    return {
        "month": start,
        "rows": rows,
        "idle_categories": idle_categories,
        "active_categories_count": sum(1 for c in categories.values() if not c.is_archived),
        "planned": planned_total,
        "spent": spent_total,
        "remaining": remaining_positive,
        "over_total": over_total,
        "is_over": is_over,
        "unbudgeted": unbudgeted_total,
        "has_plan": planned_total > 0,
        "pct": round(pct_total, 1),
        "pct_int": int(round(pct_total)),
        "pct_label": share_label(pct_total) if pct_total > 0 else "0%",
        "ring_pct": f"{pct_clipped:.1f}",
        "bar_width": f"{pct_clipped:.1f}",
        "is_warning": planned_total > 0 and not is_over and pct_total >= 80,
        "allowance": allowance,
        "allowance_days": allowance_days,
        "days_in_month": days_in_month,
        "prev_month": prev_month,
        "prev_plans_count": prev_plans_count,
        "can_copy_previous": prev_plans_count > 0 and planned_total == 0,
    }


def copy_plan(family: Family, source_month: date, target_month: date) -> int:
    """Переносит план с одного месяца на другой. Возвращает число категорий."""
    source = list(
        CategoryPlan.objects.filter(family=family, month=month_start(source_month)).select_related("category")
    )
    if not source:
        return 0
    target = month_start(target_month)
    with transaction.atomic():
        for plan in source:
            if plan.category.is_archived:
                continue
            CategoryPlan.objects.update_or_create(
                family=family,
                category_id=plan.category_id,
                month=target,
                defaults={"amount": plan.amount},
            )
    return len(source)


def archive_category_plans(category: Category, from_month: date) -> None:
    """Убирает планы архивной категории начиная с указанного месяца."""
    CategoryPlan.objects.filter(category=category, month__gte=month_start(from_month)).delete()


def category_in_use(category: Category) -> bool:
    return category.expenses.exists() or category.plans.exists()


# ---------------------------------------------------------------------------
# Конверты
# ---------------------------------------------------------------------------


def envelope_can_delete(envelope: Envelope) -> bool:
    if envelope.is_default:
        return False
    return not envelope.contributions.exists() and not envelope.expenses.exists()


def _goal_fields(envelope: Envelope, balance: Decimal) -> dict:
    goal = envelope.goal_amount
    if not goal or goal <= 0:
        return {
            "goal_amount": None,
            "goal_pct_str": "0.0",
            "goal_pct_int": 0,
            "goal_left": None,
            "goal_reached": False,
        }
    pct = float(balance / goal * 100)
    clipped = max(0.0, min(pct, 100.0))
    return {
        "goal_amount": goal,
        "goal_pct_str": f"{clipped:.1f}",
        "goal_pct_int": int(round(clipped)),
        "goal_left": max(goal - balance, ZERO),
        "goal_reached": balance >= goal,
    }


def _envelope_maps(family: Family) -> tuple[dict[int, Decimal], dict[int, Decimal]]:
    contrib_map = {
        row["envelope_id"]: row["total"] or ZERO
        for row in Contribution.objects.filter(family=family)
        .values("envelope_id")
        .annotate(total=Sum("amount"))
    }
    expense_map = {
        row["envelope_id"]: row["total"] or ZERO
        for row in Expense.objects.filter(family=family)
        .values("envelope_id")
        .annotate(total=Sum("amount"))
    }
    return contrib_map, expense_map


def envelopes_overview(family: Family) -> dict:
    envelopes = list(Envelope.objects.filter(family=family).order_by("-is_default", "id"))
    contrib_map, expense_map = _envelope_maps(family)
    items = []
    total_contributed = ZERO
    total_spent = ZERO
    for envelope in envelopes:
        contributed = contrib_map.get(envelope.pk, ZERO)
        spent = expense_map.get(envelope.pk, ZERO)
        balance = contributed - spent
        total_contributed += contributed
        total_spent += spent
        items.append(
            {
                "id": envelope.pk,
                "envelope": envelope,
                "name": envelope.name,
                "emoji": envelope.emoji,
                "color": envelope.color,
                "note": envelope.note,
                "is_default": envelope.is_default,
                "contributed": contributed,
                "spent": spent,
                "balance": balance,
                **_goal_fields(envelope, balance),
            }
        )
    return {
        "envelopes": items,
        "total_contributed": total_contributed,
        "total_spent": total_spent,
        "total_balance": total_contributed - total_spent,
    }


def envelope_detail_data(family: Family, envelope: Envelope) -> dict:
    contributions_qs = Contribution.objects.filter(family=family, envelope=envelope)
    expenses_qs = Expense.objects.filter(family=family, envelope=envelope)
    contributed = contributions_qs.aggregate(total=Sum("amount"))["total"] or ZERO
    spent = expenses_qs.aggregate(total=Sum("amount"))["total"] or ZERO
    balance = contributed - spent
    contributions = list(
        contributions_qs.select_related("member").order_by("-contributed_at", "-created_at", "-id")
    )
    expenses_count = expenses_qs.count()
    recent_expenses = list(
        expenses_qs.select_related("category", "member").order_by("-spent_at", "-created_at", "-id")[:12]
    )
    return {
        "id": envelope.pk,
        "envelope": envelope,
        "name": envelope.name,
        "emoji": envelope.emoji,
        "color": envelope.color,
        "note": envelope.note,
        "is_default": envelope.is_default,
        "contributed": contributed,
        "spent": spent,
        "balance": balance,
        "contributions": contributions,
        "contributions_count": len(contributions),
        "recent_expenses": recent_expenses,
        "expenses_count": expenses_count,
        "can_delete": envelope_can_delete(envelope),
        **_goal_fields(envelope, balance),
    }


# ---------------------------------------------------------------------------
# Последние операции
# ---------------------------------------------------------------------------


@dataclass
class Operation:
    kind: str
    pk: int
    emoji: str
    color: str
    title: str
    member_name: str
    subtitle: str
    date: date
    date_short: str
    amount: Decimal
    is_income: bool
    edit_url: str
    sort_key: tuple


def recent_operations(family: Family, limit: int = 6, today: date | None = None) -> list[Operation]:
    """Последние траты и пополнения, объединённые в одну ленту."""
    today = today or timezone.localdate()
    expenses = list(
        Expense.objects.filter(family=family)
        .select_related("category", "member", "envelope")
        .order_by("-spent_at", "-created_at", "-id")[:limit]
    )
    contributions = list(
        Contribution.objects.filter(family=family)
        .select_related("envelope", "member")
        .order_by("-contributed_at", "-created_at", "-id")[:limit]
    )
    operations: list[Operation] = []
    for expense in expenses:
        comment = expense.comment.strip()
        operations.append(
            Operation(
                kind="expense",
                pk=expense.pk,
                emoji=expense.category.emoji,
                color=expense.category.color,
                title=comment or expense.category.name,
                member_name=expense.member.name,
                subtitle=expense.category.name if comment else "",
                date=expense.spent_at,
                date_short=relative_short(expense.spent_at, today),
                amount=expense.amount,
                is_income=False,
                edit_url=reverse("budget:expense_edit", args=[expense.pk]),
                sort_key=(expense.spent_at, expense.created_at, expense.pk),
            )
        )
    for contribution in contributions:
        comment = contribution.comment.strip()
        operations.append(
            Operation(
                kind="contribution",
                pk=contribution.pk,
                emoji=contribution.envelope.emoji,
                color=contribution.envelope.color,
                title=comment or "Пополнение конверта",
                member_name=contribution.member.name,
                subtitle=f"«{contribution.envelope.name}»",
                date=contribution.contributed_at,
                date_short=relative_short(contribution.contributed_at, today),
                amount=contribution.amount,
                is_income=True,
                edit_url=reverse("budget:contribution_edit", args=[contribution.pk]),
                sort_key=(contribution.contributed_at, contribution.created_at, contribution.pk),
            )
        )
    operations.sort(key=lambda op: op.sort_key, reverse=True)
    return operations[:limit]


# ---------------------------------------------------------------------------
# Обзор (дашборд)
# ---------------------------------------------------------------------------


def dashboard_data(family: Family, month: date, today: date | None = None) -> dict:
    today = today or timezone.localdate()
    start = month_start(month)
    end = add_months(start, 1)
    days_in_month = calendar.monthrange(start.year, start.month)[1]

    expenses = list(
        Expense.objects.filter(family=family, spent_at__gte=start, spent_at__lt=end).select_related(
            "category", "member", "envelope"
        )
    )
    total_spent = _monthly_total(Expense, family, "spent_at", start, end)
    total_contributed = _monthly_total(Contribution, family, "contributed_at", start, end)
    balances = total_balance(family)

    # Траты по дням месяца
    daily_map: dict[int, Decimal] = defaultdict(lambda: ZERO)
    for expense in expenses:
        daily_map[expense.spent_at.day] += expense.amount
    max_day = max(daily_map.values(), default=ZERO)
    daily = []
    for day in range(1, days_in_month + 1):
        value = date(start.year, start.month, day)
        amount = daily_map.get(day, ZERO)
        if max_day > 0 and amount > 0:
            height = max(3.0, min(float(amount / max_day * 100), 100.0))
            height_str = f"{height:.1f}"
        else:
            height_str = "0"
        daily.append(
            {
                "date": value,
                "iso": value.isoformat(),
                "day": day,
                "amount": amount,
                "height": height_str,
                "is_today": value == today,
                "is_future": value > today,
                "is_peak": amount > 0 and amount == max_day,
                "show_label": day == 1 or day % 5 == 0 or day == days_in_month,
            }
        )
    peak = next((item for item in daily if item["is_peak"]), None)

    # На что потратили
    category_map: dict[int, dict] = {}
    for expense in expenses:
        cid = expense.category_id
        if cid not in category_map:
            category_map[cid] = {
                "id": cid,
                "name": expense.category.name,
                "emoji": expense.category.emoji,
                "color": expense.category.color,
                "total": ZERO,
                "count": 0,
            }
        category_map[cid]["total"] += expense.amount
        category_map[cid]["count"] += 1
    by_category = []
    for item in category_map.values():
        share = float(item["total"] / total_spent * 100) if total_spent > 0 else 0.0
        bar_width = max(min(share, 100.0), 2.0) if share > 0 else 0.0
        item.update(
            share=round(share, 1),
            share_label=share_label(share),
            bar_width=f"{bar_width:.1f}",
        )
        by_category.append(item)
    by_category.sort(key=lambda item: (-item["total"], item["name"]))

    # Кто сколько потратил
    by_member = member_stats(family, start, end)
    by_member.sort(key=lambda item: (-item["spent"], -item["contributed"], item["user"].name))

    plan = plan_data(family, month, today)
    recent = recent_operations(family, limit=6, today=today)

    return {
        "month_spent": total_spent,
        "month_contributed": total_contributed,
        "month_net": total_contributed - total_spent,
        "total_balance": balances["balance"],
        "all_time_contributed": balances["contributed"],
        "all_time_spent": balances["spent"],
        "daily": daily,
        "daily_has_data": max_day > 0,
        "peak": peak,
        "by_category": by_category,
        "by_category_top": by_category[:5],
        "by_category_more": by_category[5:],
        "by_member": by_member,
        "plan": plan,
        "recent_ops": recent,
        "expenses_count": len(expenses),
    }


# ---------------------------------------------------------------------------
# Календарь трат
# ---------------------------------------------------------------------------


def calendar_data(family: Family, month: date, day_raw=None, today: date | None = None) -> dict:
    today = today or timezone.localdate()
    start = month_start(month)
    end = add_months(start, 1)
    days_in_month = calendar.monthrange(start.year, start.month)[1]

    expenses = list(
        Expense.objects.filter(family=family, spent_at__gte=start, spent_at__lt=end)
        .select_related("category", "member", "envelope")
        .order_by("-spent_at", "-created_at", "-id")
    )
    daily_totals: dict[int, Decimal] = defaultdict(lambda: ZERO)
    daily_counts: dict[int, int] = defaultdict(int)
    for expense in expenses:
        daily_totals[expense.spent_at.day] += expense.amount
        daily_counts[expense.spent_at.day] += 1
    max_day = max(daily_totals.values(), default=ZERO)

    cells: dict[int, dict] = {}
    for day in range(1, days_in_month + 1):
        value = date(start.year, start.month, day)
        amount = daily_totals.get(day, ZERO)
        if amount > 0 and max_day > 0:
            ratio = float(amount / max_day)
            if ratio <= 0.25:
                level = 1
            elif ratio <= 0.5:
                level = 2
            elif ratio <= 0.75:
                level = 3
            else:
                level = 4
        else:
            level = 0
        cells[day] = {
            "date": value,
            "iso": value.isoformat(),
            "day": day,
            "amount": amount,
            "count": daily_counts.get(day, 0),
            "level": level,
            "amount_compact": compact_money(amount) if amount > 0 else "",
            "is_today": value == today,
            "is_future": value > today,
            "is_selected": False,
        }

    weeks: list[list[dict | None]] = []
    week: list[dict | None] = [None] * start.weekday()
    for day in range(1, days_in_month + 1):
        week.append(cells[day])
        if len(week) == 7:
            weeks.append(week)
            week = []
    if week:
        week.extend([None] * (7 - len(week)))
        weeks.append(week)

    selected = parse_date(day_raw)
    if selected is None or not (start <= selected < end):
        if start == today.replace(day=1):
            selected = today
        elif daily_totals:
            best_day = max(daily_totals.items(), key=lambda item: (item[1], -item[0]))[0]
            selected = date(start.year, start.month, best_day)
        else:
            selected = None

    selected_ctx = None
    if selected is not None:
        cells[selected.day]["is_selected"] = True
        selected_expenses = [expense for expense in expenses if expense.spent_at == selected]
        previous_day = selected - timedelta(days=1) if selected > start else None
        next_day = selected + timedelta(days=1) if selected < end - timedelta(days=1) else None
        selected_ctx = {
            "date": selected,
            "iso": selected.isoformat(),
            "label": date_label(selected),
            "weekday": weekday_label(selected),
            "is_today": selected == today,
            "is_future": selected > today,
            "expenses": selected_expenses,
            "total": daily_totals.get(selected.day, ZERO),
            "count": len(selected_expenses),
            "prev_day_iso": previous_day.isoformat() if previous_day else "",
            "prev_day_label": date_label(previous_day) if previous_day else "",
            "next_day_iso": next_day.isoformat() if next_day else "",
            "next_day_label": date_label(next_day) if next_day else "",
        }

    return {
        "weeks": weeks,
        "calendar_cells": list(cells.values()),
        "calendar_has_data": max_day > 0,
        "calendar_selected": selected_ctx,
        "calendar_month_total": sum(daily_totals.values(), ZERO),
        "calendar_month_count": len(expenses),
    }


# ---------------------------------------------------------------------------
# Списки трат
# ---------------------------------------------------------------------------


def group_expenses_by_day(expenses, today: date | None = None) -> list[dict]:
    """Группирует уже отсортированные по убыванию даты траты по дням."""
    today = today or timezone.localdate()
    groups: list[dict] = []
    for expense in expenses:
        if not groups or groups[-1]["date"] != expense.spent_at:
            heading = day_heading(expense.spent_at, today)
            groups.append(
                {
                    "date": expense.spent_at,
                    **heading,
                    "items": [],
                    "total": ZERO,
                }
            )
        groups[-1]["items"].append(expense)
        groups[-1]["total"] += expense.amount
    return groups
