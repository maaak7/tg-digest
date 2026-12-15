"""Sends a push about the current digest to the phone. Run by hand for now.

  python push.py            # send now
  python push.py 120        # send in 120 seconds (time to lock the phone)

Needs .secrets/vapid.pem (signing key) and .secrets/subscription.json (copied from the page); never commit them.
"""
import json
import sys
import time
from datetime import datetime
from pathlib import Path

from pywebpush import WebPushException, webpush

SECRETS = Path(__file__).parent / ".secrets"
DIGEST = Path(__file__).parent / "docs" / "digest.json"

sub = json.loads((SECRETS / "subscription.json").read_text())
digest = json.loads(DIGEST.read_text(encoding="utf-8"))
time.sleep(int(sys.argv[1]) if len(sys.argv) > 1 else 0)

payload = {
    "title": f"☀️ {digest['count']} подій за ніч",
    "body": " · ".join(e["title"] for e in digest["top"][:3]),
}
try:
    r = webpush(
        sub,
        json.dumps(payload, ensure_ascii=False),
        vapid_private_key=str(SECRETS / "vapid.pem"),
        vapid_claims={"sub": "https://maaak7.github.io"},
        ttl=4 * 3600,  # the default 0 drops the push if the phone is offline
        headers={"Urgency": "high"},
    )
    print(f"{datetime.now():%H:%M:%S} надіслано, відповідь {r.status_code}")
except WebPushException as e:
    sys.exit(f"Не вдалося: {e}")
