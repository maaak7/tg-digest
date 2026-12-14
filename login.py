"""One-time Telegram login. Run locally, enter your phone number and the code.

    TG_API_ID=123 TG_API_HASH=abc python login.py

The script prints a session string. It gives FULL access to your account: put it
only into GitHub secrets (TG_SESSION), never show it to anyone and never commit it.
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