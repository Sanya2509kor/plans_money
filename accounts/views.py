from django.contrib import messages
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView, PasswordChangeView
from django.db import IntegrityError, transaction
from django.shortcuts import redirect, render
from django.urls import reverse, reverse_lazy
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from budget import push
from budget.models import Membership
from budget.services import create_family, greeting_for_now

from .forms import EmailLoginForm, StyledPasswordChangeForm


def _safe_next(request, default: str = "") -> str:
    candidate = request.POST.get("next") or request.GET.get("next") or ""
    if candidate and url_has_allowed_host_and_scheme(
        candidate,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return candidate
    return default


def _has_family(user) -> bool:
    return Membership.objects.filter(user=user).exists()


class AppLoginView(LoginView):
    template_name = "accounts/login.html"
    authentication_form = EmailLoginForm
    redirect_authenticated_user = True

    def get_success_url(self):
        redirect_to = self.get_redirect_url()
        if redirect_to:
            return redirect_to
        if _has_family(self.request.user):
            return reverse("budget:dashboard")
        return reverse("accounts:onboarding")


def register_view(request):
    from budget.forms import RegisterForm

    if request.user.is_authenticated:
        return redirect("budget:dashboard" if _has_family(request.user) else "accounts:onboarding")

    next_url = _safe_next(request)
    if request.method == "POST":
        form = RegisterForm(request.POST)
        if form.is_valid():
            user = form.save()
            login(request, user, backend="django.contrib.auth.backends.ModelBackend")
            messages.success(request, f"Добро пожаловать в «Конвертик», {user.short_name}!")
            if next_url:
                return redirect(next_url)
            return redirect("accounts:onboarding")
    else:
        form = RegisterForm()
    return render(request, "accounts/register.html", {"form": form, "next_url": next_url})


@require_POST
def logout_view(request):
    logout(request)
    messages.info(request, "Вы вышли из аккаунта. Возвращайтесь скорее!")
    return redirect("accounts:login")


@login_required
def onboarding(request):
    from budget.forms import FamilyCreateForm, JoinFamilyForm

    if _has_family(request.user):
        return redirect("budget:dashboard")

    prefill_code = (request.GET.get("code") or "").strip().upper()[:16]
    create_form = FamilyCreateForm()
    join_form = JoinFamilyForm(initial={"code": prefill_code})

    if request.method == "POST":
        action = request.POST.get("action")
        if action == "create":
            create_form = FamilyCreateForm(request.POST)
            if create_form.is_valid():
                family = create_family(
                    name=create_form.cleaned_data["family_name"],
                    currency=create_form.cleaned_data["currency"],
                    user=request.user,
                )
                messages.success(
                    request,
                    f"Семья «{family.name}» создана! Вы — организатор. Код приглашения: {family.invite_code}.",
                )
                return redirect("budget:dashboard")
        elif action == "join":
            join_form = JoinFamilyForm(request.POST)
            if join_form.is_valid():
                try:
                    with transaction.atomic():
                        if _has_family(request.user):
                            return redirect("budget:dashboard")
                        Membership.objects.create(
                            user=request.user,
                            family=join_form.family,
                            role=Membership.Role.MEMBER,
                        )
                except IntegrityError:
                    return redirect("budget:dashboard")
                messages.success(request, f"Вы присоединились к семье «{join_form.family.name}»!")
                return redirect("budget:dashboard")
        else:
            messages.error(request, "Не удалось определить действие. Попробуйте ещё раз.")

    return render(
        request,
        "accounts/onboarding.html",
        {
            "create_form": create_form,
            "join_form": join_form,
            "prefill_code": prefill_code,
            "greeting": greeting_for_now(),
        },
    )


@login_required
def profile_view(request):
    from budget.forms import ProfileForm

    if request.method == "POST":
        form = ProfileForm(request.POST, instance=request.user)
        if form.is_valid():
            form.save()
            messages.success(request, "Профиль обновлён.")
            return redirect("accounts:profile")
    else:
        form = ProfileForm(instance=request.user)
    context = {"form": form, "active_tab": "", "hide_fab": True, **push.client_config()}
    return render(request, "accounts/profile.html", context)


class AppPasswordChangeView(PasswordChangeView):
    template_name = "accounts/password_change.html"
    form_class = StyledPasswordChangeForm
    success_url = reverse_lazy("accounts:profile")

    def form_valid(self, form):
        response = super().form_valid(form)
        messages.success(self.request, "Пароль изменён. Теперь входите с новым паролем.")
        return response
