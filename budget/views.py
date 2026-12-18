import json
from pathlib import Path

from django.conf import settings
from django.contrib import messages
from django.db.models import RestrictedError
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from accounts.models import User

from . import push, services
from .constants import COLOR_PALETTE, EMOJI_PRESETS
from .decorators import family_admin_required, family_required
from .formatting import (
    MONTHS_LOW,
    add_months,
    date_label,
    format_money,
    month_context,
    parse_date,
    parse_month,
    plural_ru,
)
from .forms import (
    CategoryForm,
    ContributionForm,
    EnvelopeForm,
    ExpenseForm,
    FamilySettingsForm,
    PlanForm,
)
from .models import (
    Category,
    CategoryPlan,
    Contribution,
    Envelope,
    Expense,
    Membership,
    PushSubscription,
)

ZERO = services.ZERO


def _safe_next(request, default: str = "") -> str:
    candidate = request.POST.get("next") or request.GET.get("next") or ""
    if candidate and url_has_allowed_host_and_scheme(
        candidate,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return candidate
    return default


def _int_param(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------------------
# Обзор
# ---------------------------------------------------------------------------


@family_required
def dashboard(request):
    today = timezone.localdate()
    month = parse_month(request.GET.get("month"), today)
    ctx = month_context(month, today)
    ctx.update(services.dashboard_data(request.family, month, today))
    ctx.update(
        {
            "active_tab": "overview",
            "greeting": services.greeting_for_now(),
            "members_count": Membership.objects.filter(family=request.family).count(),
        }
    )
    return render(request, "budget/dashboard.html", ctx)


# ---------------------------------------------------------------------------
# Траты
# ---------------------------------------------------------------------------


@family_required
def expense_list(request):
    today = timezone.localdate()
    family = request.family
    month = parse_month(request.GET.get("month"), today)
    start = month.replace(day=1)
    end = add_months(start, 1)

    base_qs = Expense.objects.filter(family=family, spent_at__gte=start, spent_at__lt=end)
    month_has_expenses = base_qs.exists()

    memberships = list(
        Membership.objects.filter(family=family).select_related("user").order_by("joined_at", "id")
    )
    filter_members = [membership.user for membership in memberships]
    current_ids = [user.pk for user in filter_members]
    extra_ids = set(
        base_qs.exclude(member_id__in=current_ids).values_list("member_id", flat=True)
    )
    if extra_ids:
        filter_members.extend(User.objects.filter(pk__in=extra_ids).order_by("name"))

    all_categories = list(Category.objects.filter(family=family).order_by("is_archived", "id"))
    all_envelopes = list(Envelope.objects.filter(family=family).order_by("-is_default", "id"))

    selected_member = _int_param(request.GET.get("member"))
    if selected_member not in {user.pk for user in filter_members}:
        selected_member = None
    selected_category = _int_param(request.GET.get("category"))
    if selected_category not in {category.pk for category in all_categories}:
        selected_category = None
    selected_envelope = _int_param(request.GET.get("envelope"))
    if selected_envelope not in {envelope.pk for envelope in all_envelopes}:
        selected_envelope = None
    query = (request.GET.get("q") or "").strip()[:100]

    queryset = base_qs.select_related("category", "member", "envelope")
    if selected_member:
        queryset = queryset.filter(member_id=selected_member)
    if selected_category:
        queryset = queryset.filter(category_id=selected_category)
    if selected_envelope:
        queryset = queryset.filter(envelope_id=selected_envelope)
    expenses = list(queryset.order_by("-spent_at", "-created_at", "-id"))
    if query:
        # Сравниваем в Python: LIKE в SQLite не учитывает регистр кириллицы.
        needle = query.casefold()
        expenses = [
            expense
            for expense in expenses
            if needle in expense.comment.casefold()
            or needle in expense.category.name.casefold()
            or needle in expense.member.name.casefold()
            or needle in expense.envelope.name.casefold()
        ]
    total = sum((expense.amount for expense in expenses), ZERO)
    groups = services.group_expenses_by_day(expenses, today)
    advanced_filters_count = sum(
        1 for value in (selected_category, selected_envelope, query) if value
    )

    ctx = month_context(month, today)
    ctx.update(
        {
            "active_tab": "expenses",
            "groups": groups,
            "filtered_total": total,
            "filtered_count": len(expenses),
            "filter_members": filter_members,
            "all_categories": all_categories,
            "all_envelopes": all_envelopes,
            "selected_member": selected_member,
            "selected_category": selected_category,
            "selected_envelope": selected_envelope,
            "query": query,
            "advanced_filters_count": advanced_filters_count,
            "has_filters": bool(selected_member or advanced_filters_count),
            "month_has_expenses": month_has_expenses,
        }
    )
    return render(request, "budget/expense_list.html", ctx)


@family_required
def expense_create(request):
    today = timezone.localdate()
    family = request.family
    next_url = _safe_next(request)
    list_url = reverse("budget:expense_list") + f"?month={today.replace(day=1).isoformat()}"
    source_envelope = None

    if request.method == "POST":
        form = ExpenseForm(request.POST, family=family)
        if form.is_valid():
            expense = form.save(commit=False)
            expense.family = family
            expense.created_by = request.user
            expense.save()
            push.notify_expense(expense, actor_id=request.user.pk)
            messages.success(
                request,
                f"Трата на {format_money(expense.amount, family.currency)} записана "
                f"в категорию «{expense.category.name}».",
            )
            if next_url:
                return redirect(next_url)
            return redirect(
                reverse("budget:expense_list")
                + f"?month={expense.spent_at.replace(day=1).isoformat()}"
            )
    else:
        initial = {"member": request.user.pk, "spent_at": today}
        envelope = Envelope.objects.filter(family=family).order_by("-is_default", "id").first()
        envelope_id = _int_param(request.GET.get("envelope"))
        if envelope_id:
            chosen = Envelope.objects.filter(family=family, pk=envelope_id).first()
            if chosen:
                envelope = chosen
                source_envelope = chosen
        if envelope:
            initial["envelope"] = envelope.pk

        category_id = _int_param(request.GET.get("category"))
        if category_id and Category.objects.filter(
            family=family, pk=category_id, is_archived=False
        ).exists():
            initial["category"] = category_id

        wanted_date = parse_date(request.GET.get("date"))
        if wanted_date and wanted_date <= today:
            initial["spent_at"] = wanted_date
        form = ExpenseForm(family=family, initial=initial)

    back_url = next_url or (
        reverse("budget:envelope_detail", args=[source_envelope.pk])
        if source_envelope
        else list_url
    )
    return render(
        request,
        "budget/expense_form.html",
        {
            "form": form,
            "expense": None,
            "back_url": back_url,
            "next_url": next_url,
            "active_tab": "expenses",
        },
    )


@family_required
def expense_edit(request, pk):
    family = request.family
    expense = get_object_or_404(
        Expense.objects.select_related("category", "member", "envelope"), pk=pk, family=family
    )
    next_url = _safe_next(request)
    list_url = reverse("budget:expense_list") + f"?month={expense.spent_at.replace(day=1).isoformat()}"
    back_url = next_url or list_url

    if request.method == "POST":
        form = ExpenseForm(request.POST, family=family, instance=expense)
        if form.is_valid():
            updated = form.save()
            messages.success(request, "Трата обновлена.")
            if next_url:
                return redirect(next_url)
            return redirect(
                reverse("budget:expense_list")
                + f"?month={updated.spent_at.replace(day=1).isoformat()}"
            )
    else:
        form = ExpenseForm(family=family, instance=expense)

    return render(
        request,
        "budget/expense_form.html",
        {
            "form": form,
            "expense": expense,
            "back_url": back_url,
            "next_url": next_url,
            "active_tab": "expenses",
        },
    )


@family_required
def expense_delete(request, pk):
    expense = get_object_or_404(
        Expense.objects.select_related("category", "member"), pk=pk, family=request.family
    )
    next_url = _safe_next(request)
    default_url = reverse("budget:expense_list") + f"?month={expense.spent_at.replace(day=1).isoformat()}"
    cancel_url = next_url or default_url

    if request.method == "POST":
        title = expense.comment or expense.category.name
        try:
            expense.delete()
        except RestrictedError:
            messages.error(request, "Не удалось удалить трату. Попробуйте ещё раз.")
        else:
            messages.success(request, f"Трата «{title}» удалена.")
        return redirect(cancel_url)

    context = {
        "eyebrow": "Удаление траты",
        "title": "Удалить трату?",
        "object_emoji": expense.category.emoji,
        "object_color": expense.category.color,
        "object_title": expense.comment or expense.category.name,
        "object_meta": (
            f"{format_money(expense.amount, request.family.currency)} · "
            f"{date_label(expense.spent_at)} · {expense.member.name}"
        ),
        "message": "Трата исчезнет из списка, статистики и баланса конверта. Это действие нельзя отменить.",
        "confirm_label": "Удалить трату",
        "cancel_url": cancel_url,
    }
    return render(request, "budget/confirm_delete.html", context)


@family_required
def calendar_view(request):
    today = timezone.localdate()
    month = parse_month(request.GET.get("month"), today)
    ctx = month_context(month, today)
    ctx.update(services.calendar_data(request.family, month, request.GET.get("day"), today))
    ctx.update({"active_tab": "expenses", "drop_day": True})
    return render(request, "budget/calendar.html", ctx)


# ---------------------------------------------------------------------------
# План на месяц
# ---------------------------------------------------------------------------


@family_required
def plan_view(request):
    today = timezone.localdate()
    month = parse_month(request.GET.get("month"), today)
    ctx = month_context(month, today)
    ctx.update({"plan": services.plan_data(request.family, month, today), "active_tab": "plan"})
    return render(request, "budget/plan.html", ctx)


@family_required
def plan_edit(request):
    today = timezone.localdate()
    family = request.family
    raw_month = request.POST.get("month") if request.method == "POST" else request.GET.get("month")
    month = parse_month(raw_month, today)
    ctx = month_context(month, today)

    if request.method == "POST":
        form = PlanForm(request.POST, family=family, month=month)
        if form.is_valid():
            form.save()
            messages.success(request, f"План на {ctx['month_name_low']} сохранён.")
            return redirect(reverse("budget:plan") + f"?month={month.isoformat()}")
    else:
        form = PlanForm(family=family, month=month)

    start = month.replace(day=1)
    spent_map = services.spent_by_category(family, start, add_months(start, 1))
    rows = []
    for category in form.categories:
        rows.append(
            {
                "category": category,
                "field": form[f"plan_{category.pk}"],
                "spent": spent_map.get(category.pk, {}).get("total", ZERO),
            }
        )

    ctx.update(
        {
            "form": form,
            "rows": rows,
            "active_tab": "plan",
            "back_url": reverse("budget:plan") + f"?month={month.isoformat()}",
        }
    )
    return render(request, "budget/plan_edit.html", ctx)


@family_required
@require_POST
def plan_copy(request):
    today = timezone.localdate()
    family = request.family
    month = parse_month(request.POST.get("month"), today)
    previous = add_months(month, -1)

    if CategoryPlan.objects.filter(family=family, month=month).exists():
        messages.info(request, "План на этот месяц уже заполнен — измените его вручную.")
    else:
        count = services.copy_plan(family, previous, month)
        if count:
            messages.success(
                request,
                f"План за {MONTHS_LOW[previous.month - 1]} перенесён: "
                f"{count} {plural_ru(count, 'категория', 'категории', 'категорий')}.",
            )
        else:
            messages.info(request, "За прошлый месяц плана нет — составьте план с нуля.")
    return redirect(reverse("budget:plan") + f"?month={month.isoformat()}")


# ---------------------------------------------------------------------------
# Конверты и пополнения
# ---------------------------------------------------------------------------


@family_required
def envelope_list(request):
    ctx = services.envelopes_overview(request.family)
    ctx.update({"active_tab": "envelopes"})
    return render(request, "budget/envelope_list.html", ctx)


@family_required
def envelope_detail(request, pk):
    envelope = get_object_or_404(Envelope, pk=pk, family=request.family)
    ctx = services.envelope_detail_data(request.family, envelope)
    ctx.update({"active_tab": "envelopes"})
    return render(request, "budget/envelope_detail.html", ctx)


@family_admin_required
def envelope_create(request):
    family = request.family
    if request.method == "POST":
        form = EnvelopeForm(request.POST, family=family)
        if form.is_valid():
            envelope = form.save(commit=False)
            envelope.family = family
            envelope.is_default = False
            envelope.save()
            messages.success(request, f"Конверт «{envelope.name}» создан.")
            return redirect("budget:envelope_detail", pk=envelope.pk)
    else:
        form = EnvelopeForm(family=family)
    return render(
        request,
        "budget/envelope_form.html",
        {
            "form": form,
            "envelope": None,
            "emoji_presets": EMOJI_PRESETS,
            "palette": COLOR_PALETTE,
            "back_url": reverse("budget:envelope_list"),
            "active_tab": "envelopes",
        },
    )


@family_admin_required
def envelope_edit(request, pk):
    family = request.family
    envelope = get_object_or_404(Envelope, pk=pk, family=family)
    if request.method == "POST":
        form = EnvelopeForm(request.POST, family=family, instance=envelope)
        if form.is_valid():
            form.save()
            messages.success(request, "Конверт обновлён.")
            return redirect("budget:envelope_detail", pk=envelope.pk)
    else:
        form = EnvelopeForm(family=family, instance=envelope)
    return render(
        request,
        "budget/envelope_form.html",
        {
            "form": form,
            "envelope": envelope,
            "can_delete": services.envelope_can_delete(envelope),
            "emoji_presets": EMOJI_PRESETS,
            "palette": COLOR_PALETTE,
            "back_url": reverse("budget:envelope_detail", args=[envelope.pk]),
            "active_tab": "envelopes",
        },
    )


@family_admin_required
def envelope_delete(request, pk):
    family = request.family
    envelope = get_object_or_404(Envelope, pk=pk, family=family)
    detail_url = reverse("budget:envelope_detail", args=[envelope.pk])

    if not services.envelope_can_delete(envelope):
        messages.error(
            request,
            "Этот конверт нельзя удалить: он основной или в нём уже есть операции. История сохранена.",
        )
        return redirect(detail_url)

    if request.method == "POST":
        name = envelope.name
        try:
            envelope.delete()
        except RestrictedError:
            messages.error(request, "Не удалось удалить конверт: в нём есть операции.")
            return redirect(detail_url)
        messages.success(request, f"Конверт «{name}» удалён.")
        return redirect("budget:envelope_list")

    context = {
        "eyebrow": "Удаление конверта",
        "title": "Удалить конверт?",
        "object_emoji": envelope.emoji,
        "object_color": envelope.color,
        "object_title": envelope.name,
        "object_meta": "В конверте нет ни пополнений, ни трат",
        "message": "Пустой конверт будет удалён безвозвратно.",
        "confirm_label": "Удалить конверт",
        "cancel_url": detail_url,
    }
    return render(request, "budget/confirm_delete.html", context)


@family_required
def contribution_create(request):
    today = timezone.localdate()
    family = request.family
    source_envelope = None

    if request.method == "POST":
        form = ContributionForm(request.POST, family=family)
        if form.is_valid():
            contribution = form.save(commit=False)
            contribution.family = family
            contribution.created_by = request.user
            contribution.save()
            push.notify_contribution(contribution, actor_id=request.user.pk)
            messages.success(
                request,
                f"Конверт «{contribution.envelope.name}» пополнен на "
                f"+{format_money(contribution.amount, family.currency)}.",
            )
            return redirect("budget:envelope_detail", pk=contribution.envelope_id)
        posted_envelope = _int_param(request.POST.get("envelope"))
        if posted_envelope:
            source_envelope = Envelope.objects.filter(family=family, pk=posted_envelope).first()
    else:
        initial = {"member": request.user.pk, "contributed_at": today}
        envelope = Envelope.objects.filter(family=family).order_by("-is_default", "id").first()
        envelope_id = _int_param(request.GET.get("envelope"))
        if envelope_id:
            chosen = Envelope.objects.filter(family=family, pk=envelope_id).first()
            if chosen:
                envelope = chosen
                source_envelope = chosen
        if envelope:
            initial["envelope"] = envelope.pk
        wanted_date = parse_date(request.GET.get("date"))
        if wanted_date and wanted_date <= today:
            initial["contributed_at"] = wanted_date
        form = ContributionForm(family=family, initial=initial)

    back_url = (
        reverse("budget:envelope_detail", args=[source_envelope.pk])
        if source_envelope
        else reverse("budget:envelope_list")
    )
    return render(
        request,
        "budget/contribution_form.html",
        {
            "form": form,
            "contribution": None,
            "back_url": back_url,
            "active_tab": "envelopes",
        },
    )


@family_required
def contribution_edit(request, pk):
    family = request.family
    contribution = get_object_or_404(
        Contribution.objects.select_related("envelope", "member"), pk=pk, family=family
    )
    if request.method == "POST":
        form = ContributionForm(request.POST, family=family, instance=contribution)
        if form.is_valid():
            updated = form.save()
            messages.success(request, "Пополнение обновлено.")
            return redirect("budget:envelope_detail", pk=updated.envelope_id)
    else:
        form = ContributionForm(family=family, instance=contribution)
    return render(
        request,
        "budget/contribution_form.html",
        {
            "form": form,
            "contribution": contribution,
            "back_url": reverse("budget:envelope_detail", args=[contribution.envelope_id]),
            "active_tab": "envelopes",
        },
    )


@family_required
def contribution_delete(request, pk):
    contribution = get_object_or_404(
        Contribution.objects.select_related("envelope", "member"), pk=pk, family=request.family
    )
    envelope = contribution.envelope
    cancel_url = reverse("budget:envelope_detail", args=[envelope.pk])

    if request.method == "POST":
        try:
            contribution.delete()
        except RestrictedError:
            messages.error(request, "Не удалось удалить пополнение. Попробуйте ещё раз.")
        else:
            messages.success(request, "Пополнение удалено.")
        return redirect(cancel_url)

    context = {
        "eyebrow": "Удаление пополнения",
        "title": "Удалить пополнение?",
        "object_emoji": envelope.emoji,
        "object_color": envelope.color,
        "object_title": contribution.comment or f"Пополнение в «{envelope.name}»",
        "object_meta": (
            f"+{format_money(contribution.amount, request.family.currency)} · "
            f"{date_label(contribution.contributed_at)} · {contribution.member.name}"
        ),
        "message": "Сумма уменьшит баланс конверта, а запись исчезнет из истории. Это действие нельзя отменить.",
        "confirm_label": "Удалить пополнение",
        "cancel_url": cancel_url,
    }
    return render(request, "budget/confirm_delete.html", context)


# ---------------------------------------------------------------------------
# Семья
# ---------------------------------------------------------------------------


@family_required
def family_view(request):
    today = timezone.localdate()
    family = request.family
    month = parse_month(request.GET.get("month"), today)
    start = month.replace(day=1)
    end = add_months(start, 1)

    stats = services.member_stats(family, start, end)
    members_count = sum(1 for item in stats if item["is_current"])
    categories_count = Category.objects.filter(family=family, is_archived=False).count()
    share_url = request.build_absolute_uri(
        reverse("accounts:onboarding") + f"?code={family.invite_code}"
    )
    share_text = (
        f"Присоединяйтесь к нашему семейному бюджету «{family.name}» в «Конвертике»! "
        f"Код приглашения: {family.invite_code}."
    )

    ctx = month_context(month, today)
    ctx.update(
        {
            "active_tab": "family",
            "member_stats": stats,
            "members_count": members_count,
            "categories_count": categories_count,
            "share_url": share_url,
            "share_text": share_text,
            "sole_admin": request.membership.is_admin and members_count <= 1,
        }
    )
    return render(request, "budget/family.html", ctx)


@family_admin_required
def family_settings(request):
    family = request.family
    if request.method == "POST":
        form = FamilySettingsForm(request.POST, instance=family)
        if form.is_valid():
            form.save()
            messages.success(request, "Настройки семьи сохранены.")
            return redirect("budget:family_settings")
    else:
        form = FamilySettingsForm(instance=family)
    return render(
        request,
        "budget/family_settings.html",
        {
            "form": form,
            "active_tab": "family",
            "back_url": reverse("budget:family"),
        },
    )


@family_admin_required
@require_POST
def family_invite_regenerate(request):
    code = services.regenerate_invite_code(request.family)
    messages.success(
        request, f"Код приглашения обновлён: {code}. Старый код больше не действует."
    )
    return redirect("budget:family_settings")


@family_admin_required
@require_POST
def member_remove(request, user_id):
    membership = get_object_or_404(
        Membership.objects.select_related("user"), family=request.family, user_id=user_id
    )
    if membership.user_id == request.user.pk:
        messages.error(request, "Нельзя исключить самого себя. Используйте «Покинуть семью».")
    else:
        name = membership.user.name
        removed_user_id = membership.user_id
        membership.delete()
        PushSubscription.objects.filter(
            user_id=removed_user_id, family=request.family
        ).delete()
        messages.success(
            request, f"Участник «{name}» исключён из семьи. Прошлые операции сохранены."
        )
    return redirect("budget:family")


@family_required
@require_POST
def family_leave(request):
    membership = request.membership
    members = list(
        Membership.objects.filter(family=request.family)
        .select_related("user")
        .order_by("joined_at", "id")
    )
    if membership.is_admin:
        others = [item for item in members if item.user_id != request.user.pk]
        if not others:
            messages.error(
                request,
                "Вы единственный участник семьи — покинуть её нельзя. Пригласите близких.",
            )
            return redirect("budget:family")
        new_admin = others[0]
        new_admin.role = Membership.Role.ADMIN
        new_admin.save(update_fields=["role"])
        new_admin_name = new_admin.user.name
        membership.delete()
        PushSubscription.objects.filter(user=request.user, family=request.family).delete()
        messages.success(request, f"Вы покинули семью. Новый организатор — {new_admin_name}.")
    else:
        membership.delete()
        PushSubscription.objects.filter(user=request.user, family=request.family).delete()
        messages.success(request, "Вы покинули семью.")
    return redirect("accounts:onboarding")


# ---------------------------------------------------------------------------
# Категории
# ---------------------------------------------------------------------------


@family_admin_required
def category_list(request):
    categories = list(Category.objects.filter(family=request.family).order_by("id"))
    return render(
        request,
        "budget/category_list.html",
        {
            "active_tab": "family",
            "back_url": reverse("budget:family"),
            "categories_active": [category for category in categories if not category.is_archived],
            "categories_archived": [category for category in categories if category.is_archived],
        },
    )


@family_admin_required
def category_create(request):
    family = request.family
    next_url = _safe_next(request)
    if request.method == "POST":
        form = CategoryForm(request.POST, family=family)
        if form.is_valid():
            category = form.save(commit=False)
            category.family = family
            category.save()
            messages.success(request, f"Категория «{category.name}» добавлена.")
            return redirect(next_url or reverse("budget:category_list"))
    else:
        form = CategoryForm(family=family)
    return render(
        request,
        "budget/category_form.html",
        {
            "form": form,
            "category": None,
            "emoji_presets": EMOJI_PRESETS,
            "palette": COLOR_PALETTE,
            "back_url": next_url or reverse("budget:category_list"),
            "next_url": next_url,
            "active_tab": "family",
        },
    )


@family_admin_required
def category_edit(request, pk):
    family = request.family
    category = get_object_or_404(Category, pk=pk, family=family)
    next_url = _safe_next(request)
    if request.method == "POST":
        form = CategoryForm(request.POST, family=family, instance=category)
        if form.is_valid():
            form.save()
            messages.success(request, "Категория обновлена.")
            return redirect(next_url or reverse("budget:category_list"))
    else:
        form = CategoryForm(family=family, instance=category)
    return render(
        request,
        "budget/category_form.html",
        {
            "form": form,
            "category": category,
            "can_delete": not services.category_in_use(category),
            "emoji_presets": EMOJI_PRESETS,
            "palette": COLOR_PALETTE,
            "back_url": next_url or reverse("budget:category_list"),
            "next_url": next_url,
            "active_tab": "family",
        },
    )


@family_admin_required
@require_POST
def category_toggle(request, pk):
    category = get_object_or_404(Category, pk=pk, family=request.family)
    category.is_archived = not category.is_archived
    category.save(update_fields=["is_archived"])
    if category.is_archived:
        services.archive_category_plans(category, timezone.localdate().replace(day=1))
        messages.success(
            request,
            f"Категория «{category.name}» скрыта. Прошлые траты и планы сохранены.",
        )
    else:
        messages.success(request, f"Категория «{category.name}» снова доступна.")
    return redirect("budget:category_list")


@family_admin_required
def category_delete(request, pk):
    category = get_object_or_404(Category, pk=pk, family=request.family)
    next_url = _safe_next(request)
    edit_url = reverse("budget:category_edit", args=[category.pk])

    if services.category_in_use(category):
        messages.error(
            request,
            "Категорию нельзя удалить: она используется в тратах или плане. "
            "Её можно архивировать — история сохранится.",
        )
        return redirect(edit_url)

    if request.method == "POST":
        name = category.name
        try:
            category.delete()
        except RestrictedError:
            messages.error(request, "Категорию нельзя удалить: она используется.")
            return redirect(edit_url)
        messages.success(request, f"Категория «{name}» удалена.")
        return redirect(next_url or reverse("budget:category_list"))

    context = {
        "eyebrow": "Удаление категории",
        "title": "Удалить категорию?",
        "object_emoji": category.emoji,
        "object_color": category.color,
        "object_title": category.name,
        "object_meta": "Категория пока не используется ни в тратах, ни в планах",
        "message": "Категория будет удалена безвозвратно. Если она ещё понадобится, её можно просто архивировать.",
        "confirm_label": "Удалить категорию",
        "cancel_url": edit_url,
    }
    return render(request, "budget/confirm_delete.html", context)


# ---------------------------------------------------------------------------
# PWA и push-уведомления
# ---------------------------------------------------------------------------


def service_worker(request):
    """Отдаёт service worker с корня сайта: иначе его scope ограничен /static/js/."""
    path = Path(settings.BASE_DIR) / "static" / "js" / "sw.js"
    try:
        content = path.read_text(encoding="utf-8")
    except OSError:
        raise Http404("Service worker не найден")
    response = HttpResponse(content, content_type="application/javascript; charset=utf-8")
    response["Service-Worker-Allowed"] = "/"
    response["Cache-Control"] = "no-cache"
    return response


def _read_json(request):
    """Тело POST-запроса как JSON-объект или None, если это не JSON-объект."""
    try:
        data = json.loads(request.body.decode("utf-8") or "{}")
    except (ValueError, UnicodeDecodeError):
        return None
    return data if isinstance(data, dict) else None


def _clean_subscription(data):
    """Достаёт endpoint и ключи подписки; None, если данные некорректны."""
    endpoint = data.get("endpoint")
    keys = data.get("keys")
    if not isinstance(endpoint, str) or not endpoint.startswith("https://"):
        return None
    endpoint = endpoint.strip()
    if not endpoint or len(endpoint) > 1024:
        return None
    if not isinstance(keys, dict):
        return None
    p256dh = keys.get("p256dh")
    auth = keys.get("auth")
    if not isinstance(p256dh, str) or not isinstance(auth, str):
        return None
    p256dh, auth = p256dh.strip(), auth.strip()
    if not p256dh or not auth or len(p256dh) > 200 or len(auth) > 100:
        return None
    return endpoint, p256dh, auth


@family_required
@require_POST
def push_subscribe(request):
    """Сохраняет подписку браузера на push-уведомления за текущим участником."""
    data = _read_json(request)
    parsed = _clean_subscription(data) if data is not None else None
    if parsed is None:
        return JsonResponse({"ok": False, "error": "Некорректные данные подписки."}, status=400)
    endpoint, p256dh, auth = parsed
    PushSubscription.objects.update_or_create(
        endpoint=endpoint,
        defaults={
            "user": request.user,
            "family": request.family,
            "p256dh": p256dh,
            "auth": auth,
            "user_agent": (request.META.get("HTTP_USER_AGENT") or "")[:255],
        },
    )
    return JsonResponse({"ok": True})


@family_required
@require_POST
def push_unsubscribe(request):
    """Удаляет подписку текущего пользователя по endpoint."""
    data = _read_json(request)
    endpoint = data.get("endpoint") if data else None
    if isinstance(endpoint, str) and endpoint:
        PushSubscription.objects.filter(endpoint=endpoint, user=request.user).delete()
    return JsonResponse({"ok": True})
