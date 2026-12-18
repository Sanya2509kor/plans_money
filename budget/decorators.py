from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect

from .models import Membership


def family_required(view_func):
    """Пускать только авторизованных участников семьи; иначе — онбординг."""

    @wraps(view_func)
    @login_required
    def wrapper(request, *args, **kwargs):
        membership = (
            Membership.objects.select_related("family").filter(user=request.user).first()
        )
        if membership is None:
            return redirect("accounts:onboarding")
        request.membership = membership
        request.family = membership.family
        return view_func(request, *args, **kwargs)

    return wrapper


def family_admin_required(view_func):
    """Только организатор семьи."""

    @wraps(view_func)
    @family_required
    def wrapper(request, *args, **kwargs):
        if not request.membership.is_admin:
            raise PermissionDenied("Это действие доступно только организатору семьи.")
        return view_func(request, *args, **kwargs)

    return wrapper
