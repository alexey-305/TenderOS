"""
Отправка email (раздел 3 правок пользователя: "Необходимо реализовать систему
автоматических уведомлений на электронную почту пользователя").

Та же дисциплина, что и в app/services/ai_analysis.py (AIServiceUnavailableError
при отсутствующем ключе): без настроенного SMTP честно поднимаем
EmailServiceUnavailableError, а не делаем вид, что письмо ушло. Вызывающий код
(app/services/notifications.py) обязан на эту ошибку реагировать явным
fallback — на внутреннее уведомление (channel=INTERNAL), а не молчанием, см.
комментарий в app/services/search_monitoring.py, которому мы здесь следуем.
"""

from __future__ import annotations

import logging
import smtplib
from dataclasses import dataclass
from email.message import EmailMessage

from app.config import get_settings

logger = logging.getLogger("email")


class EmailServiceUnavailableError(RuntimeError):
    """SMTP не настроен (нет SMTP_HOST в .env) либо сама отправка не удалась."""


@dataclass
class OutgoingEmail:
    to_email: str
    subject: str
    body_text: str


def send_email(message: OutgoingEmail) -> None:
    settings = get_settings()
    if not settings.smtp_host or not settings.smtp_from_email:
        raise EmailServiceUnavailableError(
            "SMTP не настроен — укажите SMTP_HOST/SMTP_FROM_EMAIL (и при необходимости "
            "SMTP_USERNAME/SMTP_PASSWORD) в .env"
        )

    msg = EmailMessage()
    msg["Subject"] = message.subject
    msg["From"] = settings.smtp_from_email
    msg["To"] = message.to_email
    msg.set_content(message.body_text)

    try:
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=15) as client:
            if settings.smtp_use_tls:
                client.starttls()
            if settings.smtp_username:
                client.login(settings.smtp_username, settings.smtp_password)
            client.send_message(msg)
    except (smtplib.SMTPException, OSError) as exc:
        # Реальная сетевая/авторизационная ошибка SMTP-сервера — не превращаем
        # её в молчаливый успех, пробрасываем как недоступность сервиса, чтобы
        # вызывающий код применил тот же честный fallback, что и при
        # отсутствующей настройке.
        raise EmailServiceUnavailableError(f"Не удалось отправить письмо через SMTP: {exc}") from exc

    logger.info("Письмо отправлено: to=%s subject=%r", message.to_email, message.subject)
