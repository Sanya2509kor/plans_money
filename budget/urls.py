from django.urls import path

from . import views

app_name = "budget"

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    # Траты
    path("expenses/", views.expense_list, name="expense_list"),
    path("expenses/new/", views.expense_create, name="expense_create"),
    path("expenses/<int:pk>/edit/", views.expense_edit, name="expense_edit"),
    path("expenses/<int:pk>/delete/", views.expense_delete, name="expense_delete"),
    path("calendar/", views.calendar_view, name="calendar"),
    # План
    path("plan/", views.plan_view, name="plan"),
    path("plan/edit/", views.plan_edit, name="plan_edit"),
    path("plan/copy/", views.plan_copy, name="plan_copy"),
    # Конверты и пополнения
    path("envelopes/", views.envelope_list, name="envelope_list"),
    path("envelopes/new/", views.envelope_create, name="envelope_create"),
    path("envelopes/<int:pk>/", views.envelope_detail, name="envelope_detail"),
    path("envelopes/<int:pk>/edit/", views.envelope_edit, name="envelope_edit"),
    path("envelopes/<int:pk>/delete/", views.envelope_delete, name="envelope_delete"),
    path("contributions/new/", views.contribution_create, name="contribution_create"),
    path("contributions/<int:pk>/edit/", views.contribution_edit, name="contribution_edit"),
    path("contributions/<int:pk>/delete/", views.contribution_delete, name="contribution_delete"),
    # Семья
    path("family/", views.family_view, name="family"),
    path("family/settings/", views.family_settings, name="family_settings"),
    path("family/invite/regenerate/", views.family_invite_regenerate, name="family_invite_regenerate"),
    path("family/members/<int:user_id>/remove/", views.member_remove, name="member_remove"),
    path("family/leave/", views.family_leave, name="family_leave"),
    # Категории
    path("family/categories/", views.category_list, name="category_list"),
    path("family/categories/new/", views.category_create, name="category_create"),
    path("family/categories/<int:pk>/edit/", views.category_edit, name="category_edit"),
    path("family/categories/<int:pk>/toggle/", views.category_toggle, name="category_toggle"),
    path("family/categories/<int:pk>/delete/", views.category_delete, name="category_delete"),
    # PWA и push-уведомления
    path("sw.js", views.service_worker, name="service_worker"),
    path("push/subscribe/", views.push_subscribe, name="push_subscribe"),
    path("push/unsubscribe/", views.push_unsubscribe, name="push_unsubscribe"),
]
