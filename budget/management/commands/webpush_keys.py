"""Генерация пары ключей VAPID для Web Push-уведомлений.

Выводит строки для .env: публичный ключ (его видит браузер), приватный ключ
(им подписываются запросы к push-сервисам) и subject (контакт администратора).
"""

from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Генерирует ключи VAPID для push-уведомлений и печатает строки для .env."

    def add_arguments(self, parser):
        parser.add_argument(
            "--subject",
            default="mailto:admin@example.com",
            help="Контакт администратора для push-сервисов (mailto:… или https://…).",
        )

    def handle(self, *args, **options):
        try:
            from cryptography.hazmat.primitives import serialization
            from py_vapid import Vapid, b64urlencode
        except ImportError as exc:
            raise CommandError(
                "Нужен пакет pywebpush: установите зависимости командой "
                "pip install -r requirements.txt"
            ) from exc

        vapid = Vapid()
        vapid.generate_keys()
        private_raw = vapid.private_key.private_numbers().private_value.to_bytes(32, "big")
        public_raw = vapid.public_key.public_bytes(
            serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
        )

        self.stdout.write("# Скопируйте строки в .env (или задайте переменные окружения):")
        self.stdout.write(f"WEBPUSH_VAPID_PUBLIC_KEY={b64urlencode(public_raw)}")
        self.stdout.write(f"WEBPUSH_VAPID_PRIVATE_KEY={b64urlencode(private_raw)}")
        self.stdout.write(f"WEBPUSH_VAPID_SUBJECT={options['subject']}")
        self.stdout.write("")
        self.stdout.write(
            self.style.WARNING(
                "После замены ключей уже включённые уведомления перестанут приходить — "
                "их нужно включить заново в профиле на каждом устройстве."
            )
        )
