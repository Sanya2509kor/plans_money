"""Форматирование денег, дат и месяцев по-русски (без зависимости от локали ОС)."""

import calendar
import re
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP

from django.utils import timezone

NBSP = " "

MONTHS_NOM = [
    "Январь", "Февраль", "Март", "Апрель", "Май", "Июнь",
    "Июль", "Август", "Сентябрь", "Октябрь", "Ноябрь", "Декабрь",
]
MONTHS_LOW = [m.lower() for m in MONTHS_NOM]
MONTHS_GEN = [
    "января", "февраля", "марта", "апреля", "мая", "июня",
    "июля", "августа", "сентября", "октября", "ноября", "декабря",
]
MONTHS_PREP = [
    "январе", "феврале", "марте", "апреле", "мае", "июне",
    "июле", "августе", "сентябре", "октябре", "ноябре", "декабре",
]
MONTHS_SHORT_GEN = [
    "янв", "фев", "мар", "апр", "мая", "июн",
    "июл", "авг", "сен", "окт", "ноя", "дек",
]
WEEKDAYS = [
    "понедельник", "вторник", "среда", "четверг",
    "пятница", "суббота", "воскресенье",
]
WEEKDAYS_SHORT = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]


def add_months(month: date, delta: int) -> date:
    """Прибавляет месяцы к дате, возвращая первое число нужного месяца."""
    index = month.year * 12 + (month.month - 1) + delta
    return date(index // 12, index % 12 + 1, 1)


def month_start(value: date) -> date:
    return value.replace(day=1)


def parse_month(raw, today: date | None = None) -> date:
    """Разбирает `YYYY-MM` или `YYYY-MM-DD`; при ошибке возвращает текущий месяц."""
    today = today or timezone.localdate()
    if raw:
        match = re.fullmatch(r"(\d{4})-(\d{1,2})(?:-\d{1,2})?", str(raw).strip())
        if match:
            year, month_num = int(match.group(1)), int(match.group(2))
            if 2000 <= year <= 2100 and 1 <= month_num <= 12:
                return date(year, month_num, 1)
    return today.replace(day=1)


def parse_date(raw) -> date | None:
    """Строгий разбор даты `YYYY-MM-DD`."""
    if not raw:
        return None
    text = str(raw).strip()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def month_title(value: date) -> str:
    return f"{MONTHS_NOM[value.month - 1]} {value.year}"


def date_label(value: date) -> str:
    return f"{value.day} {MONTHS_GEN[value.month - 1]}"


def weekday_label(value: date) -> str:
    return WEEKDAYS[value.weekday()]


def relative_short(value: date, today: date | None = None) -> str:
    today = today or timezone.localdate()
    if value == today:
        return "Сегодня"
    if value == today - timedelta(days=1):
        return "Вчера"
    if value == today + timedelta(days=1):
        return "Завтра"
    label = f"{value.day} {MONTHS_SHORT_GEN[value.month - 1]}"
    if value.year != today.year:
        label += f" {value.year}"
    return label


def day_heading(value: date, today: date | None = None) -> dict:
    """Заголовок группы трат за день: дата, относительная метка, день недели."""
    today = today or timezone.localdate()
    rel = ""
    if value == today:
        rel = "Сегодня"
    elif value == today - timedelta(days=1):
        rel = "Вчера"
    return {
        "title": date_label(value),
        "relative": rel,
        "weekday": weekday_label(value),
    }


def month_context(month: date, today: date | None = None) -> dict:
    """Набор переменных для переключателя месяцев и заголовков."""
    today = today or timezone.localdate()
    month = month.replace(day=1)
    current = today.replace(day=1)
    prev_month = add_months(month, -1)
    next_month = add_months(month, 1)
    return {
        "month": month,
        "today": today,
        "current_month": current,
        "prev_month": prev_month,
        "next_month": next_month,
        "month_param": month.isoformat(),
        "prev_param": prev_month.isoformat(),
        "next_param": next_month.isoformat(),
        "month_title": month_title(month),
        "month_name_low": MONTHS_LOW[month.month - 1],
        "month_gen": MONTHS_GEN[month.month - 1],
        "month_in": MONTHS_PREP[month.month - 1],
        "is_current_month": month == current,
        "days_in_month": calendar.monthrange(month.year, month.month)[1],
        "prev_month_title": month_title(prev_month),
        "prev_month_name_low": MONTHS_LOW[prev_month.month - 1],
        "prev_month_gen": MONTHS_GEN[prev_month.month - 1],
        "weekdays_short": WEEKDAYS_SHORT,
    }


def format_money(value, currency: str = "") -> str:
    """12345.5 -> «12 345,50 ₽»; целые суммы — без копеек. Минус — типографский."""
    if value is None or value == "":
        amount = Decimal("0")
    elif isinstance(value, Decimal):
        amount = value
    else:
        amount = Decimal(str(value))
    amount = amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    negative = amount < 0
    amount = abs(amount)
    cents_total = int(amount * 100)
    whole, cents = divmod(cents_total, 100)
    whole_str = f"{whole:,}".replace(",", NBSP)
    if cents:
        number = f"{whole_str},{cents:02d}"
    else:
        number = whole_str
    sign = "−" if negative else ""
    suffix = f"{NBSP}{currency}" if currency else ""
    return f"{sign}{number}{suffix}"


def format_input_number(value) -> str:
    """Число для подстановки в value поля ввода: без пробелов и лишних нулей."""
    if value is None or value == "":
        return ""
    if isinstance(value, Decimal):
        if value == value.to_integral_value():
            return str(int(value))
        return format(value.normalize(), "f")
    if isinstance(value, int):
        return str(value)
    return str(value)


def compact_money(value) -> str:
    """Короткая сумма для ячейки календаря: 850, 1,3к, 12к, 1,2м."""
    if value is None:
        return ""
    amount = value if isinstance(value, Decimal) else Decimal(str(value))
    if amount <= 0:
        return ""
    if amount < 1000:
        return str(int(amount.quantize(Decimal("1"), rounding=ROUND_HALF_UP)))
    if amount < 10000:
        short = (amount / Decimal(1000)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
        text = format(short, "f").replace(".", ",").rstrip("0").rstrip(",")
        return f"{text}к"
    if amount < 1_000_000:
        short = (amount / Decimal(1000)).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
        return f"{short}к"
    short = (amount / Decimal(1_000_000)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    text = format(short, "f").replace(".", ",").rstrip("0").rstrip(",")
    return f"{text}м"


def share_label(share: float) -> str:
    """Подпись доли в процентах: 42%, 3,5%, <0,1%."""
    if share <= 0:
        return "0%"
    if share < 0.1:
        return "<0,1%"
    if share < 9.95:
        return f"{share:.1f}%".replace(".", ",")
    return f"{share:.0f}%"


def plural_ru(number, one: str, few: str, many: str) -> str:
    n = abs(int(number))
    if n % 10 == 1 and n % 100 != 11:
        return one
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return few
    return many


def money_plus(value, currency: str = "") -> str:
    return "+" + format_money(value, currency)


def money_minus(value, currency: str = "") -> str:
    return "−" + format_money(value, currency)
