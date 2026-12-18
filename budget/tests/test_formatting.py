from datetime import date
from decimal import Decimal

from django.test import SimpleTestCase

from budget.formatting import (
    NBSP,
    add_months,
    compact_money,
    date_label,
    day_heading,
    format_input_number,
    format_money,
    money_minus,
    money_plus,
    month_context,
    month_title,
    parse_date,
    parse_month,
    plural_ru,
    relative_short,
    share_label,
    weekday_label,
)


class FormatMoneyTests(SimpleTestCase):
    def test_whole_number_with_currency(self):
        self.assertEqual(format_money(Decimal("1500"), "₽"), f"1{NBSP}500{NBSP}₽")

    def test_kopecks_and_thousands(self):
        self.assertEqual(
            format_money(Decimal("12345.5"), "₽"), f"12{NBSP}345,50{NBSP}₽"
        )

    def test_zero(self):
        self.assertEqual(format_money(Decimal("0"), "₽"), f"0{NBSP}₽")

    def test_none_and_empty(self):
        self.assertEqual(format_money(None), "0")
        self.assertEqual(format_money(""), "0")

    def test_string_and_float_input(self):
        self.assertEqual(format_money("1000000"), f"1{NBSP}000{NBSP}000")
        self.assertEqual(format_money(2.5), "2,50")

    def test_negative_uses_typographic_minus(self):
        result = format_money(Decimal("-2500.5"), "₽")
        self.assertTrue(result.startswith("−"))
        self.assertEqual(result, f"−2{NBSP}500,50{NBSP}₽")

    def test_rounding_half_up(self):
        self.assertEqual(format_money(Decimal("10.005")), "10,01")

    def test_kopeck_part_is_zero_padded(self):
        self.assertEqual(format_money(Decimal("5.05")), "5,05")

    def test_money_plus_and_minus(self):
        self.assertEqual(money_plus(Decimal("300"), "₽"), f"+300{NBSP}₽")
        self.assertEqual(money_minus(Decimal("300"), "₽"), f"−300{NBSP}₽")


class CompactMoneyTests(SimpleTestCase):
    def test_empty_for_zero(self):
        self.assertEqual(compact_money(Decimal("0")), "")
        self.assertEqual(compact_money(None), "")

    def test_under_thousand(self):
        self.assertEqual(compact_money(Decimal("850")), "850")
        self.assertEqual(compact_money(Decimal("999.4")), "999")

    def test_thousands(self):
        self.assertEqual(compact_money(Decimal("1000")), "1к")
        self.assertEqual(compact_money(Decimal("1500")), "1,5к")
        self.assertEqual(compact_money(Decimal("10000")), "10к")
        self.assertEqual(compact_money(Decimal("125000")), "125к")

    def test_millions(self):
        self.assertEqual(compact_money(Decimal("1000000")), "1м")
        self.assertEqual(compact_money(Decimal("1250000")), "1,3м")


class ShareLabelTests(SimpleTestCase):
    def test_values(self):
        self.assertEqual(share_label(0), "0%")
        self.assertEqual(share_label(-5), "0%")
        self.assertEqual(share_label(0.04), "<0,1%")
        self.assertEqual(share_label(3.45), "3,5%")
        self.assertEqual(share_label(42.4), "42%")
        self.assertEqual(share_label(100), "100%")
        self.assertEqual(share_label(139.2), "139%")


class PluralTests(SimpleTestCase):
    def test_russian_plurals(self):
        forms = ("трата", "траты", "трат")
        expected = {
            0: "трат",
            1: "трата",
            2: "траты",
            3: "траты",
            4: "траты",
            5: "трат",
            11: "трат",
            12: "трат",
            14: "трат",
            21: "трата",
            22: "траты",
            25: "трат",
            101: "трата",
            102: "траты",
            111: "трат",
        }
        for number, word in expected.items():
            with self.subTest(number=number):
                self.assertEqual(plural_ru(number, *forms), word)


class DateFormattingTests(SimpleTestCase):
    def test_add_months_rolls_over_year(self):
        self.assertEqual(add_months(date(2026, 12, 15), 1), date(2027, 1, 1))
        self.assertEqual(add_months(date(2026, 1, 31), -2), date(2025, 11, 1))
        self.assertEqual(add_months(date(2026, 3, 1), -1), date(2026, 2, 1))

    def test_parse_month(self):
        today = date(2026, 12, 17)
        self.assertEqual(parse_month("2026-03", today), date(2026, 3, 1))
        self.assertEqual(parse_month("2026-3", today), date(2026, 3, 1))
        self.assertEqual(parse_month("2026-03-15", today), date(2026, 3, 1))
        for bad in (None, "", "abc", "1999-01", "2026-13", "2101-01", "01-2026"):
            with self.subTest(raw=bad):
                self.assertEqual(parse_month(bad, today), date(2026, 12, 1))

    def test_parse_date_is_strict(self):
        self.assertEqual(parse_date("2026-12-17"), date(2026, 12, 17))
        for bad in (None, "", "17.12.2026", "2026-2-3", "2026-02-30", "2026-12-17T00:00"):
            with self.subTest(raw=bad):
                self.assertIsNone(parse_date(bad))

    def test_month_title_and_labels(self):
        self.assertEqual(month_title(date(2026, 12, 1)), "Декабрь 2026")
        self.assertEqual(date_label(date(2026, 12, 17)), "17 декабря")
        self.assertEqual(weekday_label(date(2026, 12, 17)), "четверг")

    def test_relative_short(self):
        today = date(2026, 12, 17)
        self.assertEqual(relative_short(today, today), "Сегодня")
        self.assertEqual(relative_short(date(2026, 12, 16), today), "Вчера")
        self.assertEqual(relative_short(date(2026, 12, 18), today), "Завтра")
        self.assertEqual(relative_short(date(2026, 12, 10), today), "10 дек")
        self.assertEqual(relative_short(date(2025, 12, 10), today), "10 дек 2025")

    def test_day_heading(self):
        today = date(2026, 12, 17)
        self.assertEqual(
            day_heading(today, today),
            {"title": "17 декабря", "relative": "Сегодня", "weekday": "четверг"},
        )
        self.assertEqual(
            day_heading(date(2026, 12, 16), today),
            {"title": "16 декабря", "relative": "Вчера", "weekday": "среда"},
        )
        self.assertEqual(
            day_heading(date(2026, 12, 10), today),
            {"title": "10 декабря", "relative": "", "weekday": "четверг"},
        )

    def test_format_input_number(self):
        self.assertEqual(format_input_number(Decimal("1500.00")), "1500")
        self.assertEqual(format_input_number(Decimal("1500.50")), "1500.5")
        self.assertEqual(format_input_number(Decimal("0.99")), "0.99")
        self.assertEqual(format_input_number(None), "")
        self.assertEqual(format_input_number(""), "")


class MonthContextTests(SimpleTestCase):
    def test_december_context(self):
        ctx = month_context(date(2026, 12, 1), today=date(2026, 12, 17))
        self.assertEqual(ctx["month_param"], "2026-12-01")
        self.assertEqual(ctx["prev_param"], "2026-11-01")
        self.assertEqual(ctx["next_param"], "2027-01-01")
        self.assertEqual(ctx["month_title"], "Декабрь 2026")
        self.assertEqual(ctx["month_name_low"], "декабрь")
        self.assertEqual(ctx["month_gen"], "декабря")
        self.assertEqual(ctx["month_in"], "декабре")
        self.assertTrue(ctx["is_current_month"])
        self.assertEqual(ctx["days_in_month"], 31)
        self.assertEqual(ctx["prev_month_title"], "Ноябрь 2026")
        self.assertEqual(ctx["prev_month_name_low"], "ноябрь")
        self.assertEqual(len(ctx["weekdays_short"]), 7)
        self.assertEqual(ctx["weekdays_short"][0], "Пн")

    def test_other_month_is_not_current(self):
        ctx = month_context(date(2026, 11, 1), today=date(2026, 12, 17))
        self.assertFalse(ctx["is_current_month"])

    def test_february_leap_year(self):
        ctx = month_context(date(2028, 2, 1), today=date(2028, 2, 10))
        self.assertEqual(ctx["days_in_month"], 29)
