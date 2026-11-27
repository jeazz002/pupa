# Email Verification Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Реализовать подтверждение почты, проверяемое локально без внешнего сервиса.

**Architecture:** Добавочная миграция PostgreSQL, ограниченные сессии до подтверждения, отдельные модули SMTP и проверки токенов. Интерфейс использует существующий стиль и форму входа.

**Tech Stack:** FastAPI, psycopg, PostgreSQL, email-validator, Python smtplib, Mailpit.

**Spec:** docs/superpowers/specs/2026-11-27-email-verification-design.md

## Global Constraints

- Одноразовая ссылка на 30 минут, cooldown 60 секунд, не более 4 писем в час на аккаунт.
- Сохранить существующие аккаунты и связи; не выдавать доступ в кабинет без подтверждения.
- Внешний сервис подключается позже; никаких внешних писем в текущей задаче.

## Review Focus

- Старый аккаунт без email должен иметь безопасный путь добавления адреса после пароля.
- Повторная отправка и смена адреса не должны сохранять действительность старых ссылок.
- SMTP-сбой должен позволять повторить отправку без потери аккаунта.
- Открытие ссылки без нажатия кнопки не должно потреблять токен.
- Подтверждение не должно автоматически авторизовать владельца ссылки; прежние сессии отзываются.

### Task 1: Сервер и миграция

**Files:** migrations/002_email_verification.sql, scripts/migrate.py, app/mailer.py, app/verification.py, app/main.py, tests/conftest.py, tests/test_email_verification.py, tests/test_auth.py.

**Interfaces:** `send_verification_email(address, url)`, `deliver_verification(conn, user, address=None)`, `pending_view(user, csrf)`; POST `/api/auth/verification/send`, POST `/api/auth/verify-email`.

- [x] Добавить и запустить тест регистрации без доступа до подтверждения; увидеть отказ старой реализации.
- [x] Добавить миграцию, SMTP-транспорт и проверку email/token/session.
- [x] Проверить истечение, повтор токена, cooldown, смену адреса, старый аккаунт и SMTP-сбой на PostgreSQL.

### Task 2: Интерфейс и локальная почта

**Files:** static/index.html, static/app.js, static/styles.css, compose.yaml, .env.example, scripts/setup_env.py, README.md, tests/navigation.test.mjs.

**Interfaces:** Ответы регистрации/входа со статусом `verification_required`; экран ожидания и обработка `#verify=` без автоматического POST.

- [x] Добавить экран ожидания, редактирование адреса, resend и явное подтверждение.
- [x] Сохранить рабочий выход через название и кнопку для ограниченных сессий.
- [x] Запустить Mailpit, проверить реальное письмо, подтверждение, повторный вход и мобильный экран.
- [x] Обновить инструкцию локальной проверки и подключения внешнего SMTP.
