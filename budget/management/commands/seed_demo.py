"""Демонстрационные данные для «Конвертика».

Создаёт семью Соколовых с тремя участниками, категориями, конвертами,
планами и реалистичными тратами за два прошлых месяца и текущий месяц
по сегодняшний день. Генератор детерминированный (фиксированный seed),
поэтому повторный запуск с --reset даёт те же суммы.
"""

import calendar
import random
from datetime import date
from decimal import Decimal

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from accounts.models import User
from budget.formatting import add_months
from budget.models import (
    Category,
    CategoryPlan,
    Contribution,
    Envelope,
    Expense,
    Family,
    Membership,
)
from budget.services import create_family

DEMO_PASSWORD = "demo12345"
DEMO_INVITE_CODE = "DEMO2026"
DEMO_FAMILY_NAME = "Семья Соколовых"

DEMO_USERS = [
    ("alexey@konvertik.ru", "Алексей Соколов", Membership.Role.ADMIN),
    ("maria@konvertik.ru", "Мария Соколова", Membership.Role.MEMBER),
    ("darya@konvertik.ru", "Дарья Соколова", Membership.Role.MEMBER),
]
DEMO_EMAILS = [email for email, _, _ in DEMO_USERS]

PLANS = {
    "Продукты": Decimal("45000"),
    "Кафе и рестораны": Decimal("13000"),
    "Транспорт": Decimal("8000"),
    "Жильё и ЖКХ": Decimal("35000"),
    "Здоровье": Decimal("6000"),
    "Одежда": Decimal("10000"),
    "Дети": Decimal("12000"),
    "Развлечения": Decimal("8000"),
    "Связь и интернет": Decimal("2500"),
    "Красота": Decimal("5000"),
    "Подарки": Decimal("4000"),
    "Другое": Decimal("4000"),
}

COMMENTS = {
    "Продукты": [
        "Пятёрочка", "Магнит", "Лента", "ВкусВилл", "Ашан", "Рынок",
        "Овощи и фрукты", "Молочное и хлеб", "Продукты на неделю",
    ],
    "Кафе и рестораны": [
        "Кофейня", "Обед в кафе", "Пиццерия", "Суши", "Столовая",
        "Бургерная", "Чай с булочкой", "Бизнес-ланч",
    ],
    "Транспорт": ["Метро", "Автобус", "Такси", "Каршеринг", "Парковка"],
    "Здоровье": ["Аптека", "Витамины", "Стоматолог", "Анализы", "Массаж"],
    "Одежда": ["Куртка зимняя", "Кроссовки", "Джинсы", "Свитер", "Носки и бельё", "Шарф"],
    "Дети": ["Канцелярия", "Кружок рисования", "Конструктор", "Школьные обеды", "Секция плавания", "Настольная игра"],
    "Развлечения": ["Кино", "Боулинг", "Каток", "Настольные игры", "Парк аттракционов", "Квест"],
    "Красота": ["Парикмахерская", "Косметика", "Маникюр", "Крем для лица"],
    "Подарки": ["Цветы", "Подарок коллеге", "Свеча и открытка", "Сладости в подарок"],
    "Другое": ["Хозтовары", "Химчистка", "Мелкий ремонт", "Батарейки и мелочи", "Корм для кота"],
}

MEMBER_WEIGHTS = {
    "Продукты": {"alexey": 4, "maria": 5, "darya": 1},
    "Кафе и рестораны": {"alexey": 4, "maria": 4, "darya": 2},
    "Транспорт": {"alexey": 4, "maria": 3, "darya": 3},
    "Здоровье": {"alexey": 3, "maria": 7},
    "Одежда": {"alexey": 3, "maria": 4, "darya": 3},
    "Дети": {"alexey": 2, "maria": 8},
    "Развлечения": {"alexey": 4, "maria": 2, "darya": 4},
    "Красота": {"maria": 6, "darya": 4},
    "Подарки": {"alexey": 4, "maria": 6},
    "Другое": {"alexey": 5, "maria": 5},
}


def money(rng, low, high, kopecks_chance=0.35):
    value = Decimal(rng.randint(low, high))
    if rng.random() < kopecks_chance:
        value += rng.choice([Decimal("0.49"), Decimal("0.99")])
    return value


class Command(BaseCommand):
    help = "Создаёт демонстрационную семью с тратами, планами и конвертами."

    def add_arguments(self, parser):
        parser.add_argument(
            "--reset",
            action="store_true",
            help="Удалить прежние демо-данные и создать их заново.",
        )

    @transaction.atomic
    def handle(self, *args, **options):
        if options["reset"]:
            self._reset()

        if Family.objects.filter(invite_code=DEMO_INVITE_CODE).exists() or User.objects.filter(
            email__in=DEMO_EMAILS
        ).exists():
            self.stdout.write(
                self.style.WARNING(
                    "Демо-данные уже существуют. Запустите с флагом --reset, чтобы пересоздать."
                )
            )
            return

        today = timezone.localdate()
        stats = self._create_demo(today)

        self.stdout.write(self.style.SUCCESS("Демо-данные созданы!"))
        self.stdout.write("")
        self.stdout.write(f"  Семья: {DEMO_FAMILY_NAME} (код приглашения {DEMO_INVITE_CODE})")
        self.stdout.write(f"  Трат: {stats['expenses']}, пополнений: {stats['contributions']}, планов: {stats['plans']}")
        self.stdout.write("")
        self.stdout.write("  Аккаунты (пароль у всех — demo12345):")
        for email, name, role in DEMO_USERS:
            role_label = "организатор" if role == Membership.Role.ADMIN else "участник"
            self.stdout.write(f"    {email} — {name} ({role_label})")

    def _reset(self):
        demo_users = list(User.objects.filter(email__in=DEMO_EMAILS))
        demo_families = Family.objects.filter(invite_code=DEMO_INVITE_CODE)
        family_ids = set(demo_families.values_list("pk", flat=True))
        if demo_users:
            family_ids.update(Family.objects.filter(created_by__in=demo_users).values_list("pk", flat=True))

        if family_ids:
            Expense.objects.filter(family_id__in=family_ids).delete()
            Contribution.objects.filter(family_id__in=family_ids).delete()
            CategoryPlan.objects.filter(family_id__in=family_ids).delete()
            Family.objects.filter(pk__in=family_ids).delete()

        if demo_users:
            # На случай, если демо-пользователей добавили в другие семьи
            Expense.objects.filter(member__in=demo_users).delete()
            Contribution.objects.filter(member__in=demo_users).delete()
            Membership.objects.filter(user__in=demo_users).delete()
            User.objects.filter(pk__in=[u.pk for u in demo_users]).delete()

        self.stdout.write("Прежние демо-данные удалены.")

    def _create_demo(self, today: date) -> dict:
        rng = random.Random(20261217)

        users = {}
        roles = {}
        for email, name, role in DEMO_USERS:
            key = email.split("@")[0]
            users[key] = User.objects.create_user(email=email, name=name, password=DEMO_PASSWORD)
            roles[key] = role

        family = create_family(name=DEMO_FAMILY_NAME, currency="₽", user=users["alexey"])
        family.invite_code = DEMO_INVITE_CODE
        family.save(update_fields=["invite_code"])

        for key in ("maria", "darya"):
            Membership.objects.create(
                user=users[key], family=family, role=Membership.Role.MEMBER
            )

        categories = {c.name: c for c in Category.objects.filter(family=family)}
        envelopes_list = list(Envelope.objects.filter(family=family))
        default_env = next(e for e in envelopes_list if e.is_default)

        vacation = Envelope.objects.create(
            family=family,
            name="Отпуск на море",
            emoji="🏖️",
            color="#06B6D4",
            goal_amount=Decimal("120000"),
            note="Копим на летний отпуск",
        )
        kitchen = Envelope.objects.create(
            family=family,
            name="Ремонт кухни",
            emoji="🔧",
            color="#F97316",
            goal_amount=Decimal("80000"),
            note="Новая кухня к осени",
        )

        current_month = today.replace(day=1)
        months = [
            ("prev2", add_months(current_month, -2), False),
            ("prev1", add_months(current_month, -1), False),
            ("current", current_month, True),
        ]

        # --- Планы -----------------------------------------------------
        plans = []
        for _, month, is_current in months:
            for name, amount in PLANS.items():
                value = amount
                if name == "Продукты" and not is_current:
                    value = Decimal("44000") if _ == "prev2" else Decimal("45000")
                plans.append(
                    CategoryPlan(family=family, category=categories[name], month=month, amount=value)
                )
        CategoryPlan.objects.bulk_create(plans)

        # --- Пополнения ------------------------------------------------
        contributions = []

        def add_contrib(month, day, key, envelope, amount, comment):
            if month == current_month and day > today.day:
                return
            dt = date(month.year, month.month, min(day, calendar.monthrange(month.year, month.month)[1]))
            contributions.append(
                Contribution(
                    family=family,
                    envelope=envelope,
                    member=users[key],
                    amount=Decimal(amount),
                    contributed_at=dt,
                    comment=comment,
                    created_by=users[key],
                )
            )

        prev2, prev1 = months[0][1], months[1][1]

        add_contrib(prev2, 5, "alexey", default_env, 65000, "Зарплата")
        add_contrib(prev2, 10, "maria", default_env, 48000, "Зарплата")
        add_contrib(prev2, 20, "maria", default_env, 6000, "Подработка")
        add_contrib(prev2, 6, "alexey", vacation, 15000, "На отпуск")
        add_contrib(prev2, 6, "maria", vacation, 10000, "На отпуск")
        add_contrib(prev2, 7, "alexey", kitchen, 15000, "На ремонт кухни")
        add_contrib(prev2, 7, "maria", kitchen, 10000, "На ремонт кухни")

        add_contrib(prev1, 5, "alexey", default_env, 65000, "Зарплата")
        add_contrib(prev1, 20, "alexey", default_env, 15000, "Премия")
        add_contrib(prev1, 10, "maria", default_env, 48000, "Зарплата")
        add_contrib(prev1, 15, "darya", default_env, 3000, "Карманные")
        add_contrib(prev1, 6, "alexey", vacation, 15000, "На отпуск")
        add_contrib(prev1, 6, "maria", vacation, 10000, "На отпуск")
        add_contrib(prev1, 25, "alexey", vacation, 5000, "Бонус")
        add_contrib(prev1, 7, "alexey", kitchen, 12000, "На ремонт кухни")
        add_contrib(prev1, 7, "maria", kitchen, 8000, "На ремонт кухни")

        add_contrib(current_month, 5, "alexey", default_env, 65000, "Зарплата")
        add_contrib(current_month, 10, "maria", default_env, 48000, "Зарплата")
        add_contrib(current_month, 15, "darya", default_env, 3000, "Карманные")
        add_contrib(current_month, 6, "alexey", vacation, 15000, "На отпуск")
        add_contrib(current_month, 6, "maria", vacation, 10000, "На отпуск")
        add_contrib(current_month, 7, "alexey", kitchen, 12000, "На ремонт кухни")
        add_contrib(current_month, 7, "maria", kitchen, 8000, "На ремонт кухни")

        Contribution.objects.bulk_create(contributions)

        # --- Траты -----------------------------------------------------
        expenses = []

        def add_expense(day, key, category, amount, comment, envelope=None):
            expenses.append(
                Expense(
                    family=family,
                    category=categories[category],
                    envelope=envelope or default_env,
                    member=users[key],
                    amount=amount,
                    spent_at=day,
                    comment=comment,
                    created_by=users[key],
                )
            )

        def pick_member(category):
            weights = MEMBER_WEIGHTS.get(category)
            if not weights:
                return "alexey"
            keys = list(weights.keys())
            return rng.choices(keys, weights=[weights[k] for k in keys], k=1)[0]

        def pick_comment(category):
            return rng.choice(COMMENTS[category])

        for tag, month, is_current in months:
            last_day = calendar.monthrange(month.year, month.month)[1]
            if is_current:
                last_day = today.day

            for day_num in range(1, last_day + 1):
                day = date(month.year, month.month, day_num)
                is_weekend = day.weekday() >= 5

                # Продукты
                p_grocery = 0.62 if is_weekend else 0.42
                if rng.random() < p_grocery:
                    count = 2 if rng.random() < 0.25 else 1
                    for _i in range(count):
                        add_expense(
                            day,
                            pick_member("Продукты"),
                            "Продукты",
                            money(rng, 650, 3900),
                            pick_comment("Продукты"),
                        )

                # Кафе и рестораны
                if is_current:
                    p_cafe = 0.42 if is_weekend else 0.26
                else:
                    p_cafe = 0.30 if is_weekend else 0.18
                if rng.random() < p_cafe:
                    add_expense(
                        day,
                        pick_member("Кафе и рестораны"),
                        "Кафе и рестораны",
                        money(rng, 450, 2600),
                        pick_comment("Кафе и рестораны"),
                    )

                # Транспорт
                p_transport = 0.30 if not is_weekend else 0.20
                if rng.random() < p_transport:
                    if is_weekend and rng.random() < 0.55:
                        add_expense(day, pick_member("Транспорт"), "Транспорт", money(rng, 250, 1200, 0.2), rng.choice(["Такси", "Каршеринг"]))
                    else:
                        add_expense(day, pick_member("Транспорт"), "Транспорт", money(rng, 60, 450, 0.05), rng.choice(["Метро", "Автобус", "Метро", "Такси"]))
                if day.weekday() == 5 and rng.random() < 0.5:
                    add_expense(day, "alexey", "Транспорт", money(rng, 2200, 3200, 0.1), "Бензин")

                # Здоровье
                if rng.random() < 0.05:
                    add_expense(day, pick_member("Здоровье"), "Здоровье", money(rng, 400, 2800), pick_comment("Здоровье"))

                # Одежда
                if rng.random() < 0.055:
                    add_expense(day, pick_member("Одежда"), "Одежда", money(rng, 1200, 5500), pick_comment("Одежда"))

                # Дети
                if rng.random() < 0.075:
                    add_expense(day, pick_member("Дети"), "Дети", money(rng, 600, 3000), pick_comment("Дети"))

                # Развлечения
                p_fun = 0.36 if is_weekend else 0.04
                if rng.random() < p_fun:
                    add_expense(day, pick_member("Развлечения"), "Развлечения", money(rng, 700, 3200), pick_comment("Развлечения"))

                # Красота
                if rng.random() < 0.06:
                    add_expense(day, pick_member("Красота"), "Красота", money(rng, 900, 3500), pick_comment("Красота"))

                # Подарки
                if rng.random() < 0.015:
                    add_expense(day, pick_member("Подарки"), "Подарки", money(rng, 900, 3200), pick_comment("Подарки"))

                # Другое
                if rng.random() < 0.04:
                    add_expense(day, pick_member("Другое"), "Другое", money(rng, 300, 1800), pick_comment("Другое"))

                # Коммунальные и связь
                if day_num == 8:
                    add_expense(day, "alexey", "Жильё и ЖКХ", money(rng, 7800, 9200, 0.0), "Квартплата")
                if day_num == 12:
                    add_expense(day, "alexey", "Связь и интернет", Decimal("750"), "Домашний интернет")
                if day_num == 15:
                    add_expense(day, "maria", "Связь и интернет", Decimal("550"), "Мобильная связь")

                # Разовые крупные покупки по месяцам
                if tag == "prev2" and day_num == 14:
                    add_expense(day, "alexey", "Жильё и ЖКХ", Decimal("12000"), "Плитка и затирка", envelope=kitchen)
                if tag == "prev1" and day_num == 16:
                    add_expense(day, "maria", "Жильё и ЖКХ", Decimal("6500"), "Смеситель и мойка", envelope=kitchen)
                if tag == "prev1" and day_num == 21:
                    add_expense(day, "alexey", "Подарки", Decimal("3800"), "Подарок Анне")
                if tag == "prev1" and day_num == 22:
                    add_expense(day, "alexey", "Развлечения", Decimal("2800"), "Экскурсия в океанариум", envelope=vacation)
                if tag == "current":
                    last_day_safe = last_day
                    cafe_day = min(13, last_day_safe)
                    gifts_day = min(15, last_day_safe)
                    if day_num == cafe_day:
                        add_expense(day, "maria", "Кафе и рестораны", Decimal("7500"), "Ужин в ресторане")
                    if day_num == gifts_day:
                        add_expense(day, "alexey", "Подарки", Decimal("4500"), "Новогодние подарки")
                    if day_num == min(10, last_day_safe):
                        add_expense(day, "alexey", "Жильё и ЖКХ", Decimal("9000"), "Столешница", envelope=kitchen)

        Expense.objects.bulk_create(expenses)

        return {
            "expenses": len(expenses),
            "contributions": len(contributions),
            "plans": len(plans),
        }
