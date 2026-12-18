from decimal import Decimal

from django.template import Context, Template
from django.test import RequestFactory, SimpleTestCase

from budget.formatting import NBSP


def render(template_string, **context):
    return Template("{% load budget_extras %}" + template_string).render(Context(context))


class MoneyFilterTests(SimpleTestCase):
    def test_money_with_currency(self):
        self.assertEqual(render("{{ amount|money:currency }}", amount=Decimal("1500"), currency="₽"), f"1{NBSP}500{NBSP}₽")

    def test_money_without_currency(self):
        self.assertEqual(render("{{ amount|money }}", amount=Decimal("1500.5")), f"1{NBSP}500,50")

    def test_money_none(self):
        self.assertEqual(render("{{ amount|money }}", amount=None), "0")


class InputAmountFilterTests(SimpleTestCase):
    def test_integral_decimal_has_no_fraction(self):
        self.assertEqual(render("{{ amount|input_amount }}", amount=Decimal("1500.00")), "1500")

    def test_fraction_keeps_significant_digits(self):
        self.assertEqual(render("{{ amount|input_amount }}", amount=Decimal("1500.50")), "1500.5")


class HexAlphaFilterTests(SimpleTestCase):
    def test_default_alpha(self):
        self.assertEqual(render("{{ color|hex_alpha }}", color="#10B981"), "rgba(16, 185, 129, 0.15)")

    def test_custom_alpha(self):
        self.assertEqual(render('{{ color|hex_alpha:"0.3" }}', color="#F97316"), "rgba(249, 115, 22, 0.30)")

    def test_short_hex(self):
        self.assertEqual(render("{{ color|hex_alpha }}", color="#fff"), "rgba(255, 255, 255, 0.15)")

    def test_invalid_falls_back(self):
        self.assertEqual(render("{{ color|hex_alpha }}", color="oops"), "rgba(100, 116, 139, 0.15)")
        self.assertEqual(render("{{ color|hex_alpha }}", color=None), "rgba(100, 116, 139, 0.15)")


class RuPluralFilterTests(SimpleTestCase):
    def test_variants(self):
        cases = [
            (1, "трата"),
            (2, "траты"),
            (5, "трат"),
            (11, "трат"),
            (21, "трата"),
            (0, "трат"),
        ]
        for number, word in cases:
            with self.subTest(number=number):
                self.assertEqual(
                    render('{{ n|ru_plural:"трата,траты,трат" }}', n=number), word
                )

    def test_non_numeric_treated_as_zero(self):
        self.assertEqual(render('{{ n|ru_plural:"трата,траты,трат" }}', n="abc"), "трат")


class QueryReplaceTagTests(SimpleTestCase):
    def _request(self, url="/expenses/?month=2026-01-01&member=3"):
        return RequestFactory().get(url)

    def test_replaces_and_removes_params(self):
        request = self._request()
        html = render(
            "{% query_replace month='2026-02-01' member=None %}",
            request=request,
        )
        self.assertEqual(html, "?month=2026-02-01")

    def test_adds_new_param(self):
        request = self._request("/expenses/")
        html = render("{% query_replace category=5 %}", request=request)
        self.assertEqual(html, "?category=5")

    def test_no_params_returns_question_mark(self):
        request = self._request("/expenses/")
        html = render("{% query_replace member=None %}", request=request)
        self.assertEqual(html, "?")

    def test_without_request_returns_question_mark(self):
        html = render("{% query_replace month='2026-02-01' %}")
        self.assertEqual(html, "?")
