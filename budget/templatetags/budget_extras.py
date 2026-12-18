from decimal import Decimal, InvalidOperation

from django import template

from budget.formatting import format_input_number, format_money, plural_ru

register = template.Library()


@register.filter
def money(value, currency=""):
    """Денежная сумма: {{ amount|money:currency }} или {{ amount|money }}."""
    return format_money(value, currency)


@register.filter
def input_amount(value):
    """Значение для поля ввода суммы."""
    return format_input_number(value)


@register.filter
def hex_alpha(value, alpha="0.15"):
    """#10B981 + 0.15 -> rgba(16, 185, 129, 0.15)."""
    text = str(value or "").strip().lstrip("#")
    if len(text) == 3:
        text = "".join(ch * 2 for ch in text)
    try:
        red, green, blue = int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16)
        alpha_value = float(alpha)
    except (ValueError, InvalidOperation, IndexError):
        red, green, blue = 100, 116, 139
        alpha_value = 0.15
    return f"rgba({red}, {green}, {blue}, {alpha_value:.2f})"


@register.filter
def ru_plural(number, variants):
    """{{ n|ru_plural:"трата,траты,трат" }}"""
    parts = [part.strip() for part in str(variants).split(",")]
    while len(parts) < 3:
        parts.append(parts[-1] if parts else "")
    try:
        value = int(number)
    except (TypeError, ValueError):
        value = 0
    return plural_ru(value, parts[0], parts[1], parts[2])


@register.simple_tag(takes_context=True)
def query_replace(context, **kwargs):
    """Собирает query string текущего запроса, заменяя/удаляя (None) параметры."""
    request = context.get("request")
    params = request.GET.copy() if request is not None else {}
    for key, value in kwargs.items():
        if value is None:
            params.pop(key, None)
        else:
            params[key] = value
    encoded = params.urlencode() if hasattr(params, "urlencode") else ""
    return f"?{encoded}" if encoded else "?"
