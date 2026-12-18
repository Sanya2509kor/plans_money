from datetime import date
from decimal import Decimal

from django import forms
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Case, IntegerField, Q, Value, When
from django.utils import timezone

from accounts.models import User

from .constants import COLOR_CHOICES, COLOR_PALETTE, CURRENCY_CHOICES
from .formatting import format_input_number, month_start
from .models import (
    Category,
    CategoryPlan,
    Contribution,
    Envelope,
    Expense,
    Family,
    Membership,
)

MONEY_MAX = Decimal("9999999999.99")


class MoneyField(forms.DecimalField):
    """Сумма в рублях/валюте: принимает «1 500,50», «1500.50», «1500» и т. п."""

    def __init__(self, *args, **kwargs):
        min_value = kwargs.pop("min_value", Decimal("0.01"))
        kwargs.setdefault("max_value", MONEY_MAX)
        kwargs.setdefault("max_digits", 12)
        kwargs.setdefault("decimal_places", 2)
        error_messages = dict(kwargs.pop("error_messages", {}))
        error_messages.setdefault("invalid", "Введите сумму цифрами, например 1500 или 1500,50.")
        error_messages.setdefault("max_digits", "Слишком большая сумма.")
        error_messages.setdefault("max_decimal_places", "Не больше двух знаков после запятой.")
        error_messages.setdefault("max_whole_digits", "Слишком большая сумма.")
        error_messages.setdefault("max_value", "Слишком большая сумма.")
        if min_value is not None and Decimal(min_value) == 0:
            error_messages.setdefault("min_value", "Сумма не может быть отрицательной.")
        else:
            error_messages.setdefault("min_value", "Сумма должна быть больше нуля.")
        kwargs["error_messages"] = error_messages
        super().__init__(*args, min_value=min_value, **kwargs)

    def run_validators(self, value):
        # max_digits и max_value могут сработать одновременно — не дублируем текст ошибки.
        try:
            super().run_validators(value)
        except ValidationError as error:
            raise ValidationError(list(dict.fromkeys(error.messages))) from error

    def to_python(self, value):
        if value in self.empty_values:
            return None
        if isinstance(value, Decimal):
            return value
        if isinstance(value, (int, float)):
            return super().to_python(value)

        text = str(value).strip()
        for char in (" ", " ", " ", "\t"):
            text = text.replace(char, "")
        for symbol in ("₽", "₸", "₴", "$", "€", "£", "руб.", "руб", "Br", "br", "BR"):
            text = text.replace(symbol, "")
        text = text.replace("−", "-").replace("–", "-")

        if "," in text and "." in text:
            # Десятичный разделитель — тот, что стоит правее; второй считается разделителем тысяч.
            if text.rfind(",") > text.rfind("."):
                text = text.replace(".", "").replace(",", ".")
            else:
                text = text.replace(",", "")
        elif "," in text:
            parts = text.split(",")
            if len(parts) == 2:
                text = f"{parts[0]}.{parts[1]}"
            elif all(part.isdigit() and len(part) == 3 for part in parts[1:]) and parts[0].isdigit():
                text = "".join(parts)
        elif text.count(".") > 1:
            parts = text.split(".")
            if all(part.isdigit() and len(part) == 3 for part in parts[1:]) and parts[0].isdigit():
                text = "".join(parts)

        return super().to_python(text)


def _name_taken(model, family: Family, name: str, exclude_pk=None) -> bool:
    """Проверка уникальности названия без учёта регистра (работает и для кириллицы)."""
    queryset = model.objects.filter(family=family)
    if exclude_pk:
        queryset = queryset.exclude(pk=exclude_pk)
    target = name.casefold()
    return any(existing.casefold() == target for existing in queryset.values_list("name", flat=True))


class MemberChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        return obj.name


class EnvelopeChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        return f"{obj.emoji} {obj.name}"


def member_queryset(family: Family, include_user_id: int | None = None):
    """Участники семьи в порядке вступления (+ бывший участник для редактирования)."""
    members = [
        membership.user
        for membership in Membership.objects.filter(family=family)
        .select_related("user")
        .order_by("joined_at", "id")
    ]
    ids = [user.pk for user in members]
    if include_user_id and include_user_id not in ids:
        ids.append(include_user_id)
    if not ids:
        return User.objects.none()
    ordering = Case(
        *[When(pk=pk, then=Value(index)) for index, pk in enumerate(ids)],
        output_field=IntegerField(),
    )
    return User.objects.filter(pk__in=ids).order_by(ordering)


# ---------------------------------------------------------------------------
# Авторизация и семья
# ---------------------------------------------------------------------------


class RegisterForm(forms.ModelForm):
    name = forms.CharField(
        label="Как вас зовут",
        max_length=60,
        widget=forms.TextInput(
            attrs={"class": "input", "placeholder": "Например, Алексей", "autocomplete": "name", "autofocus": True}
        ),
        error_messages={"required": "Введите имя."},
    )
    email = forms.EmailField(
        label="Email",
        widget=forms.EmailInput(attrs={"class": "input", "placeholder": "you@example.com", "autocomplete": "email"}),
        error_messages={"required": "Введите email.", "invalid": "Похоже, в email опечатка."},
    )
    password1 = forms.CharField(
        label="Пароль",
        widget=forms.PasswordInput(attrs={"class": "input", "placeholder": "Минимум 8 символов", "autocomplete": "new-password"}),
        help_text="Минимум 8 символов, не только цифры.",
        error_messages={"required": "Придумайте пароль."},
    )
    password2 = forms.CharField(
        label="Повторите пароль",
        widget=forms.PasswordInput(attrs={"class": "input", "placeholder": "Ещё раз", "autocomplete": "new-password"}),
        error_messages={"required": "Повторите пароль."},
    )

    class Meta:
        model = User
        fields = ("name", "email")

    def clean_name(self):
        name = " ".join(self.cleaned_data["name"].split())
        if not name:
            raise forms.ValidationError("Введите имя.")
        return name

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("Пользователь с таким email уже зарегистрирован. Попробуйте войти.")
        return email

    def clean(self):
        cleaned = super().clean()
        password1 = cleaned.get("password1")
        password2 = cleaned.get("password2")
        if password1 and password2 and password1 != password2:
            self.add_error("password2", "Пароли не совпадают.")
        if password1:
            from django.contrib.auth.password_validation import validate_password

            try:
                validate_password(password1, User(email=cleaned.get("email", ""), name=cleaned.get("name", "")))
            except forms.ValidationError as error:
                self.add_error("password1", error)
        return cleaned

    def save(self, commit=True):
        user = super().save(commit=False)
        user.email = self.cleaned_data["email"]
        user.name = self.cleaned_data["name"]
        user.set_password(self.cleaned_data["password1"])
        if commit:
            user.save()
        return user


class FamilyCreateForm(forms.Form):
    family_name = forms.CharField(
        label="Название семьи",
        max_length=80,
        widget=forms.TextInput(
            attrs={"class": "input", "placeholder": "Например, семья Соколовых", "autocomplete": "off", "maxlength": 80}
        ),
        error_messages={"required": "Придумайте название семьи."},
    )
    currency = forms.ChoiceField(
        label="Валюта",
        choices=CURRENCY_CHOICES,
        initial="₽",
        widget=forms.Select(attrs={"class": "select"}),
        error_messages={"invalid_choice": "Выберите валюту из списка."},
    )

    def clean_family_name(self):
        name = " ".join(self.cleaned_data["family_name"].split())
        if len(name) < 2:
            raise forms.ValidationError("Название семьи слишком короткое.")
        return name


class JoinFamilyForm(forms.Form):
    code = forms.CharField(
        label="Код приглашения",
        max_length=16,
        widget=forms.TextInput(
            attrs={
                "class": "input input--code",
                "placeholder": "НАПРИМЕР, ABCD2345",
                "autocomplete": "off",
                "autocapitalize": "characters",
                "spellcheck": "false",
                "maxlength": 16,
            }
        ),
        error_messages={"required": "Введите код приглашения."},
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.family = None

    def clean_code(self):
        code = "".join(self.cleaned_data["code"].split()).upper()
        if not code:
            raise forms.ValidationError("Введите код приглашения.")
        family = Family.objects.filter(invite_code=code).first()
        if family is None:
            raise forms.ValidationError("Семья с таким кодом не найдена. Проверьте код и попробуйте ещё раз.")
        self.family = family
        return code


class ProfileForm(forms.ModelForm):
    class Meta:
        model = User
        fields = ("name", "email")
        widgets = {
            "name": forms.TextInput(attrs={"class": "input", "autocomplete": "name", "maxlength": 60}),
            "email": forms.EmailInput(attrs={"class": "input", "autocomplete": "email"}),
        }
        error_messages = {
            "name": {"required": "Введите имя."},
            "email": {"required": "Введите email.", "invalid": "Похоже, в email опечатка."},
        }

    def clean_name(self):
        name = " ".join(self.cleaned_data["name"].split())
        if not name:
            raise forms.ValidationError("Введите имя.")
        return name

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("Пользователь с таким email уже зарегистрирован.")
        return email


class FamilySettingsForm(forms.ModelForm):
    class Meta:
        model = Family
        fields = ("name", "currency")
        widgets = {
            "name": forms.TextInput(attrs={"class": "input", "maxlength": 80, "autocomplete": "off"}),
            "currency": forms.Select(attrs={"class": "select"}),
        }
        error_messages = {
            "name": {"required": "Введите название семьи."},
            "currency": {"invalid_choice": "Выберите валюту из списка."},
        }

    def clean_name(self):
        name = " ".join(self.cleaned_data["name"].split())
        if len(name) < 2:
            raise forms.ValidationError("Название семьи слишком короткое.")
        return name


# ---------------------------------------------------------------------------
# Траты и пополнения
# ---------------------------------------------------------------------------


class ExpenseForm(forms.ModelForm):
    amount = MoneyField(label="Сумма")
    category = forms.ModelChoiceField(
        queryset=Category.objects.none(),
        widget=forms.RadioSelect,
        error_messages={
            "required": "Выберите категорию.",
            "invalid_choice": "Выберите категорию из списка.",
        },
    )
    spent_at = forms.DateField(
        label="Когда",
        widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date", "class": "input"}),
        error_messages={"invalid": "Укажите дату в формате ДД.ММ.ГГГГ."},
    )
    member = MemberChoiceField(
        queryset=User.objects.none(),
        label="Кто потратил",
        empty_label="Выберите участника",
        widget=forms.Select(attrs={"class": "select"}),
        error_messages={
            "required": "Выберите, кто потратил.",
            "invalid_choice": "Выберите участника семьи.",
        },
    )
    envelope = EnvelopeChoiceField(
        queryset=Envelope.objects.none(),
        label="Из конверта",
        empty_label="Выберите конверт",
        widget=forms.Select(attrs={"class": "select"}),
        error_messages={
            "required": "Выберите конверт.",
            "invalid_choice": "Выберите конверт из списка.",
        },
    )
    comment = forms.CharField(
        label="Комментарий",
        required=False,
        max_length=200,
        widget=forms.TextInput(
            attrs={
                "class": "input",
                "placeholder": "Например: Пятёрочка, продукты на неделю",
                "autocomplete": "off",
                "maxlength": 200,
            }
        ),
    )

    class Meta:
        model = Expense
        fields = ["amount", "category", "spent_at", "member", "envelope", "comment"]

    def __init__(self, *args, family: Family, **kwargs):
        super().__init__(*args, **kwargs)
        self.family = family
        instance = self.instance if self.instance and self.instance.pk else None

        category_filter = Q(family=family) & (Q(is_archived=False) | Q(pk=instance.category_id if instance else None))
        category_qs = Category.objects.filter(category_filter).order_by("id")
        self.fields["category"].queryset = category_qs
        self.category_choices = list(category_qs)

        self.fields["envelope"].queryset = Envelope.objects.filter(family=family).order_by("-is_default", "id")
        self.fields["member"].queryset = member_queryset(
            family, include_user_id=instance.member_id if instance else None
        )

    def clean_spent_at(self):
        value = self.cleaned_data["spent_at"]
        if value > timezone.localdate():
            raise forms.ValidationError("Дата траты не может быть в будущем.")
        return value

    def clean_comment(self):
        return " ".join(self.cleaned_data.get("comment", "").split())


class ContributionForm(forms.ModelForm):
    amount = MoneyField(label="Сумма")
    envelope = EnvelopeChoiceField(
        queryset=Envelope.objects.none(),
        label="В какой конверт",
        empty_label="Выберите конверт",
        widget=forms.Select(attrs={"class": "select"}),
        error_messages={
            "required": "Выберите конверт.",
            "invalid_choice": "Выберите конверт из списка.",
        },
    )
    member = MemberChoiceField(
        queryset=User.objects.none(),
        label="Кто пополнил",
        empty_label="Выберите участника",
        widget=forms.Select(attrs={"class": "select"}),
        error_messages={
            "required": "Выберите, кто пополнил.",
            "invalid_choice": "Выберите участника семьи.",
        },
    )
    contributed_at = forms.DateField(
        label="Когда",
        widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date", "class": "input"}),
        error_messages={"invalid": "Укажите дату в формате ДД.ММ.ГГГГ."},
    )
    comment = forms.CharField(
        label="Комментарий",
        required=False,
        max_length=200,
        widget=forms.TextInput(
            attrs={
                "class": "input",
                "placeholder": "Например: зарплата, аванс, подработка",
                "autocomplete": "off",
                "maxlength": 200,
            }
        ),
    )

    class Meta:
        model = Contribution
        fields = ["amount", "envelope", "member", "contributed_at", "comment"]

    def __init__(self, *args, family: Family, **kwargs):
        super().__init__(*args, **kwargs)
        self.family = family
        instance = self.instance if self.instance and self.instance.pk else None
        self.fields["envelope"].queryset = Envelope.objects.filter(family=family).order_by("-is_default", "id")
        self.fields["member"].queryset = member_queryset(
            family, include_user_id=instance.member_id if instance else None
        )

    def clean_contributed_at(self):
        value = self.cleaned_data["contributed_at"]
        if value > timezone.localdate():
            raise forms.ValidationError("Дата пополнения не может быть в будущем.")
        return value

    def clean_comment(self):
        return " ".join(self.cleaned_data.get("comment", "").split())


# ---------------------------------------------------------------------------
# Категории, конверты, план
# ---------------------------------------------------------------------------


class CategoryForm(forms.ModelForm):
    emoji = forms.CharField(
        label="Значок",
        max_length=16,
        widget=forms.TextInput(
            attrs={"class": "input emoji-input", "autocomplete": "off", "maxlength": 16, "placeholder": "🛒"}
        ),
        error_messages={"required": "Выберите значок или введите символ."},
    )
    color = forms.ChoiceField(
        label="Цвет",
        choices=COLOR_CHOICES,
        widget=forms.RadioSelect,
        error_messages={"invalid_choice": "Выберите цвет из палитры."},
    )

    class Meta:
        model = Category
        fields = ("name", "emoji", "color")
        widgets = {
            "name": forms.TextInput(
                attrs={"class": "input", "placeholder": "Например, Спорт", "autocomplete": "off", "maxlength": 40}
            )
        }
        error_messages = {"name": {"required": "Введите название категории."}}

    def __init__(self, *args, family: Family, **kwargs):
        super().__init__(*args, **kwargs)
        self.family = family
        if not self.is_bound and not (self.instance and self.instance.pk):
            self.initial["emoji"] = "🛒"
            self.initial["color"] = COLOR_PALETTE[0]

    def clean_name(self):
        name = " ".join(self.cleaned_data["name"].split())
        if not name:
            raise forms.ValidationError("Введите название категории.")
        exclude_pk = self.instance.pk if self.instance and self.instance.pk else None
        if _name_taken(Category, self.family, name, exclude_pk):
            raise forms.ValidationError("Категория с таким названием уже есть.")
        return name

    def clean_emoji(self):
        emoji = self.cleaned_data["emoji"].strip()
        if not emoji:
            raise forms.ValidationError("Выберите значок или введите символ.")
        return emoji


class EnvelopeForm(forms.ModelForm):
    emoji = forms.CharField(
        label="Значок",
        max_length=16,
        widget=forms.TextInput(
            attrs={"class": "input emoji-input", "autocomplete": "off", "maxlength": 16, "placeholder": "✉️"}
        ),
        error_messages={"required": "Выберите значок или введите символ."},
    )
    color = forms.ChoiceField(
        label="Цвет",
        choices=COLOR_CHOICES,
        widget=forms.RadioSelect,
        error_messages={"invalid_choice": "Выберите цвет из палитры."},
    )
    goal_amount = MoneyField(label="Цель накоплений", required=False, min_value=Decimal("0.01"))

    class Meta:
        model = Envelope
        fields = ("name", "emoji", "color", "goal_amount", "note")
        widgets = {
            "name": forms.TextInput(
                attrs={"class": "input", "placeholder": "Например, Отпуск на море", "autocomplete": "off", "maxlength": 50}
            ),
            "note": forms.TextInput(
                attrs={
                    "class": "input",
                    "placeholder": "Коротко опишите цель или назначение",
                    "autocomplete": "off",
                    "maxlength": 120,
                }
            ),
        }
        error_messages = {"name": {"required": "Введите название конверта."}}

    def __init__(self, *args, family: Family, **kwargs):
        super().__init__(*args, **kwargs)
        self.family = family
        if not self.is_bound and not (self.instance and self.instance.pk):
            self.initial["emoji"] = "✉️"
            self.initial["color"] = COLOR_PALETTE[0]

    def clean_name(self):
        name = " ".join(self.cleaned_data["name"].split())
        if not name:
            raise forms.ValidationError("Введите название конверта.")
        exclude_pk = self.instance.pk if self.instance and self.instance.pk else None
        if _name_taken(Envelope, self.family, name, exclude_pk):
            raise forms.ValidationError("Конверт с таким названием уже есть.")
        return name

    def clean_emoji(self):
        emoji = self.cleaned_data["emoji"].strip()
        if not emoji:
            raise forms.ValidationError("Выберите значок или введите символ.")
        return emoji

    def clean_note(self):
        return " ".join(self.cleaned_data.get("note", "").split())


class PlanForm(forms.Form):
    """Массовое редактирование плана: по одному полю на активную категорию."""

    def __init__(self, *args, family: Family, month: date, **kwargs):
        super().__init__(*args, **kwargs)
        self.family = family
        self.month = month_start(month)
        self.categories = list(Category.objects.filter(family=family, is_archived=False).order_by("id"))
        existing = {
            plan.category_id: plan.amount
            for plan in CategoryPlan.objects.filter(family=family, month=self.month)
        }
        for category in self.categories:
            field_name = f"plan_{category.pk}"
            self.fields[field_name] = MoneyField(
                label=category.name,
                required=False,
                min_value=Decimal("0"),
            )
            if not self.is_bound:
                self.initial[field_name] = (
                    format_input_number(existing[category.pk]) if category.pk in existing else ""
                )

    def save(self) -> int:
        """Сохраняет план: пустое поле или 0 удаляет лимит категории."""
        saved = 0
        with transaction.atomic():
            for category in self.categories:
                amount = self.cleaned_data.get(f"plan_{category.pk}") or Decimal("0")
                lookup = {"family": self.family, "category": category, "month": self.month}
                if amount > 0:
                    CategoryPlan.objects.update_or_create(
                        **lookup, defaults={"amount": amount.quantize(Decimal("0.01"))}
                    )
                    saved += 1
                else:
                    CategoryPlan.objects.filter(**lookup).delete()
        return saved
