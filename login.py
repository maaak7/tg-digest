"""Одноразовий вхід у Telegram. Запусти локально, введи номер і код.

    TG_API_ID=123 TG_API_HASH=abc python login.py

Скрипт надрукує рядок сесії. Це ПОВНИЙ доступ до акаунта: клади його тільки
в секрети GitHub (TG_SESSION), нікому не показуй і не коміть.
"""
import os
from telethon.sync import TelegramClient
from telethon.sessions import StringSession

api_id = int(os.environ["TG_API_ID"])
api_hash = os.environ["TG_API_HASH"]

with TelegramClient(StringSession(), api_id, api_hash) as client:
    print("\n=== TG_SESSION (скопіюй у секрети GitHub) ===")
    print(client.session.save())
    print("\n=== Твої канали (для channels.txt) ===")
    for d in client.iter_dialogs():
        if d.is_channel and not d.is_group:
            username = getattr(d.entity, "username", None)
            print(f"@{username}" if username else f"(приватний) {d.name} id={d.entity.id}")
