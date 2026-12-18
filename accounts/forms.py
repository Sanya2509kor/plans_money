from django import forms
from django.contrib.auth.forms import AuthenticationForm, PasswordChangeForm


class EmailLoginForm(AuthenticationForm):
    username = forms.EmailField(
        label="Email",
        widget=forms.EmailInput(
            attrs={
                "class": "input",
                "placeholder": "you@example.com",
                "autocomplete": "email",
                "autofocus": True,
            }
        ),
        error_messages={"required": "Введите email.", "invalid": "Похоже, в email опечатка."},
    )
    password = forms.CharField(
        label="Пароль",
        widget=forms.PasswordInput(
            attrs={"class": "input", "placeholder": "Ваш пароль", "autocomplete": "current-password"}
        ),
        error_messages={"required": "Введите пароль."},
    )
    error_messages = {
        "invalid_login": "Неверный email или пароль. Проверьте данные и попробуйте ещё раз.",
        "inactive": "Этот аккаунт отключён.",
    }

    def clean_username(self):
        # Email хранится в нижнем регистре — вход не зависит от регистра.
        return self.cleaned_data["username"].strip().lower()


class StyledPasswordChangeForm(PasswordChangeForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["old_password"].label = "Текущий пароль"
        self.fields["old_password"].widget.attrs.update(
            {"class": "input", "placeholder": "Пароль, с которым вы входите", "autocomplete": "current-password"}
        )
        self.fields["new_password1"].label = "Новый пароль"
        self.fields["new_password1"].widget.attrs.update(
            {"class": "input", "placeholder": "Минимум 8 символов", "autocomplete": "new-password"}
        )
        self.fields["new_password1"].help_text = "Минимум 8 символов, не только цифры."
        self.fields["new_password2"].label = "Повторите новый пароль"
        self.fields["new_password2"].widget.attrs.update(
            {"class": "input", "placeholder": "Ещё раз", "autocomplete": "new-password"}
        )
        self.fields["new_password2"].help_text = ""
