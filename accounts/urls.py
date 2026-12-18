from django.urls import path

from . import views

app_name = "accounts"

urlpatterns = [
    path("login/", views.AppLoginView.as_view(), name="login"),
    path("register/", views.register_view, name="register"),
    path("logout/", views.logout_view, name="logout"),
    path("start/", views.onboarding, name="onboarding"),
    path("profile/", views.profile_view, name="profile"),
    path("password/", views.AppPasswordChangeView.as_view(), name="password_change"),
]
