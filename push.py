"""Sends a web push about the current digest to the phone.

  python push.py            # send now
  python push.py 120        # send in 120 seconds (time to lock the phone)

Reads the signing key and the phone's subscription from VAPID_PRIVATE_KEY and PUSH_SUBSCRIPTION
(GitHub secrets), or locally from .secrets/vapid.pem and .secrets/subscription.json.
"""
import json
import os
import sys
import time
from datetime import datetime

from py_vapid import Vapid
from pywebpush import WebPushException, webpush

from digest import OUT, ROOT, plural


def secret(env, filename):
    return os.environ.get(env) or (ROOT / ".secrets" / filename).read_text(encoding="utf-8")


def main():
    key = Vapid.from_pem(secret("VAPID_PRIVATE_KEY", "vapid.pem").strip().encode())
    subscription = json.loads(secret("PUSH_SUBSCRIPTION", "subscription.json"))
    digest = json.loads((OUT / "digest.json").read_text(encoding="utf-8"))
    n = digest["count"]
    payload = {
        "title": f"☀️ {n} {plural(n, 'подія', 'події', 'подій')} за ніч" if n else "☀️ За ніч нічого важливого",
        "body": " · ".join(e["title"] for e in digest["top"][:3]),
    }
    time.sleep(int(sys.argv[1]) if len(sys.argv) > 1 else 0)
    try:
        r = webpush(
            subscription,
            json.dumps(payload, ensure_ascii=False),
            vapid_private_key=key,
            vapid_claims={"sub": "https://maaak7.github.io"},
            ttl=4 * 3600,  # the default 0 drops the push if the phone is offline
            headers={"Urgency": "high"},
        )
    except WebPushException as e:
        status = e.response.status_code if e.response is not None else "немає"
        # do not print the exception: logs are public
        hint = " Підписка більше не діє: увімкни сповіщення на сторінці ще раз." if status in (404, 410) else ""
        sys.exit(f"[!] Пуш не надіслано, відповідь: {status}.{hint}")
    print(f"{datetime.now():%H:%M:%S} пуш надіслано, відповідь {r.status_code}")


if __name__ == "__main__":
    main()
