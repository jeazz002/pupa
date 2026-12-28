"""SMTP transport. Development uses Mailpit; production requires TLS."""
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
import os
import smtplib
import ssl
from urllib.parse import urlsplit


class MailDeliveryError(Exception):
    pass


def send_verification_email(address: str, url: str):
    return send_account_email(address, url, False)

def send_account_email(address: str, url: str, reset: bool):
    host = os.getenv('SMTP_HOST', '127.0.0.1')
    security = os.getenv('SMTP_SECURITY', 'none').lower()
    production = os.getenv('APP_ENV') == 'production'
    if security not in ('none', 'starttls', 'ssl') or (production and security == 'none'):
        raise MailDeliveryError('SMTP requires a valid TLS configuration')
    port = int(os.getenv('SMTP_PORT', '465' if security == 'ssl' else '587' if security == 'starttls' else '1025'))
    message = EmailMessage()
    message['Subject'] = 'Сброс пароля — connexion' if reset else 'Подтвердите почту — connexion'
    message['From'] = os.getenv('SMTP_FROM', 'connexion <no-reply@connexion.local>')
    message['To'] = address
    message['Date'] = formatdate(localtime=False)
    message['Message-ID'] = make_msgid(domain='connexion.local')
    message.set_content(f'''Подтвердите вашу почту в connexion.

Откройте ссылку и нажмите «Подтвердить адрес»:
{url}

Ссылка действует 30 минут и используется один раз.
Если вы не регистрировались, просто проигнорируйте это письмо.
''')
    if reset:
        message.set_content(f'Сброс пароля connexion. Ссылка действует 15 минут.\n{url}\nЕсли вы не запрашивали сброс, проигнорируйте письмо.')
    try:
        context = ssl.create_default_context()
        connection = smtplib.SMTP_SSL(host, port, timeout=10, context=context) if security == 'ssl' else smtplib.SMTP(host, port, timeout=10)
        with connection as smtp:
            smtp.ehlo()
            if security == 'starttls':
                smtp.starttls(context=context)
                smtp.ehlo()
            username = os.getenv('SMTP_USERNAME', '')
            if username:
                smtp.login(username, os.environ['SMTP_PASSWORD'])
            smtp.send_message(message)
    except (OSError, smtplib.SMTPException, KeyError) as error:
        # Do not expose SMTP credentials, message content or token in API errors.
        raise MailDeliveryError('SMTP delivery failed') from error


def local_delivery_only():
    return os.getenv('SMTP_HOST', '127.0.0.1') in ('127.0.0.1', 'localhost') and os.getenv('SMTP_PORT', '1025') == '1025'


def local_mail_preview():
    local_origin = urlsplit(os.getenv('APP_ORIGIN', 'http://localhost:8000')).hostname in ('localhost', '127.0.0.1', '::1')
    if os.getenv('APP_ENV') != 'production' and local_origin and local_delivery_only():
        return 'http://localhost:8025'
    return None
