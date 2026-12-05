import base64
import hashlib
import json
import os
import time
import urllib.request

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from server import MAX_BODY, signature

ORIGIN = "https://amirhossein-danesh.ir"
SYNC_PATH = "/focus/api/sync"


def derive(label, key):
    return hashlib.sha256(f"Focus Tracker {label}\n{key}".encode()).digest()


def encode(key, row_id, revision, row):
    if row is None:
        return None
    data = json.dumps(row, ensure_ascii=False, separators=(",", ":")).encode()
    nonce = os.urandom(12)
    protected = AESGCM(key).encrypt(nonce, data, f"{row_id}:{revision}".encode())
    return base64.urlsafe_b64encode(nonce + protected).decode().rstrip("=")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_):
        return None


def upload(store, secret, origin=ORIGIN):
    pending = store.pending()
    if not pending:
        return False
    secret = secret.strip()
    encryption_key = derive("encryption", secret)
    items, sent = [], []
    for item in pending:
        cipher = encode(encryption_key, item["id"], item["revision"], item["row"])
        items.append({"id": item["id"], "revision": item["revision"], "cipher": cipher})
        if len(json.dumps(items)) > MAX_BODY:
            items.pop()
            break
        sent.append(item)
    body = json.dumps(items, separators=(",", ":")).encode()
    stamp = str(int(time.time()))
    headers = {"Content-Type": "application/json", "X-Focus-Time": stamp,
               "X-Focus-Signature": signature(derive("signing", secret), stamp, "POST", SYNC_PATH, body)}
    request = urllib.request.Request(origin + SYNC_PATH, body, headers, method="POST")
    with urllib.request.build_opener(NoRedirect).open(request, timeout=8) as response:
        if response.status != 200 or json.load(response) != {"ok": True}:
            raise ValueError("Invalid synchronization acknowledgement")
    store.acknowledge(sent)
    return True
