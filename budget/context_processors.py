from .models import Membership


def family_context(request):
    """Добавляет семью, членство и валюту во все шаблоны."""
    user = getattr(request, "user", None)
    if not user or not user.is_authenticated:
        return {}
    family = getattr(request, "family", None)
    membership = getattr(request, "membership", None)
    if family is None:
        membership = Membership.objects.select_related("family").filter(user=user).first()
        family = membership.family if membership else None
    return {
        "family": family,
        "membership": membership,
        "currency": family.currency if family else "",
    }
