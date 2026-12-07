"""Cloudflare Workers AI image generation.

    POST https://api.cloudflare.com/client/v4/accounts/{account}/ai/run/{model}
    Auth: Authorization: Bearer <api token>   (Neurons: 10,000/day free)

The six image models do not share one request shape, which is the part the
documentation makes you find out by trial:

  flux-1-schnell      JSON  {"prompt", "steps"}          -> {"result": {"image": b64}}
  flux-2-*            multipart form, field "prompt"     -> {"result": {"image": b64}}
  leonardo phoenix    JSON  {"prompt", "steps"}          -> raw image bytes
  leonardo lucid      JSON  {"prompt", "steps"}          -> {"result": {"image": b64}}

All of them return 1024x1024 and none of them honours width/height, so nimflux
renders at the native frame and lets the Full-HD finish do the cropping.

Credentials are looked up in this order:
  CLOUDFLARE_ACCOUNT_ID / CLOUDFLARE_API_TOKEN (or CF_ACCOUNT_ID / CF_API_TOKEN)
  ~/.config/nimflux/cloudflare.account and cloudflare.token
  ~/.config/img/cloudflare.account and cloudflare.token
"""

from __future__ import annotations

import base64
import json
import os
import socket
import time
import urllib.error
import urllib.request
import uuid

API = "https://api.cloudflare.com/client/v4/accounts/%s/ai/run/%s"

ACCOUNT_ENV = ("CLOUDFLARE_ACCOUNT_ID", "CF_ACCOUNT_ID")
TOKEN_ENV = ("CLOUDFLARE_API_TOKEN", "CF_API_TOKEN")
CRED_FILES = (
    (os.path.join("~", ".config", "nimflux", "cloudflare.account"),
     os.path.join("~", ".config", "nimflux", "cloudflare.token")),
    (os.path.join("~", ".config", "img", "cloudflare.account"),
     os.path.join("~", ".config", "img", "cloudflare.token")),
)


class CloudflareError(RuntimeError):
    pass


class QuotaExhausted(CloudflareError):
    """The day's 10,000 free neurons are gone; they reset at 00:00 UTC."""


EXHAUSTED = (
    "Cloudflare's 10,000 free neurons for today are used up; they reset at "
    "00:00 UTC. Use --model klein3 (NVIDIA) until then."
)


def _exhausted(detail):
    """Tell a spent daily allocation apart from a per-minute rate limit.

    Both answer 429. The allocation one carries error code 4006 and the text
    "daily free allocation", and retrying it is pointless.
    """
    low = (detail or "").lower()
    if "daily free allocation" in low:
        return True
    try:
        data = json.loads(detail)
    except ValueError:
        return False
    for error in data.get("errors") or []:
        if str(error.get("code")) == "4006":
            return True
    return False


def _read(path):
    path = os.path.expanduser(path)
    if os.path.isfile(path):
        with open(path, encoding="utf-8") as fh:
            return fh.read().strip()
    return ""


def find_credentials(account=None, token=None):
    account = account or next((os.environ[k] for k in ACCOUNT_ENV if os.environ.get(k)), "")
    token = token or next((os.environ[k] for k in TOKEN_ENV if os.environ.get(k)), "")
    if account and token:
        return account.strip(), token.strip()
    for account_file, token_file in CRED_FILES:
        account = account or _read(account_file)
        token = token or _read(token_file)
        if account and token:
            return account, token
    raise CloudflareError(
        "no Cloudflare credentials. Set CLOUDFLARE_ACCOUNT_ID and CLOUDFLARE_API_TOKEN, "
        "or write them to ~/.config/nimflux/cloudflare.account and cloudflare.token"
    )


def _multipart(fields):
    boundary = "----nimflux" + uuid.uuid4().hex
    chunks = []
    for name, value in fields.items():
        chunks.append(("--%s\r\nContent-Disposition: form-data; name=\"%s\"\r\n\r\n%s\r\n"
                       % (boundary, name, value)).encode("utf-8"))
    chunks.append(("--%s--\r\n" % boundary).encode("utf-8"))
    return b"".join(chunks), "multipart/form-data; boundary=" + boundary


def _decode(payload, content_type):
    """Pull the image out of whichever envelope this model uses."""
    if content_type and content_type.lower().startswith("image/"):
        return payload
    try:
        data = json.loads(payload)
    except ValueError:
        raise CloudflareError("unexpected reply: %r" % payload[:200])

    if not data.get("success", True):
        errors = data.get("errors") or [{}]
        raise CloudflareError("; ".join(str(e.get("message", e)) for e in errors))

    result = data.get("result", data)
    if isinstance(result, dict) and "image" in result:
        blob = result["image"]
    elif isinstance(result, str):
        blob = result
    else:
        raise CloudflareError("no image in reply: %r" % str(data)[:200])

    if isinstance(blob, str) and blob.startswith("data:"):
        blob = blob.split(",", 1)[-1]
    try:
        return base64.b64decode(blob)
    except Exception:
        raise CloudflareError("image was not base64")


def generate(model, prompt, width=1024, height=1024, steps=None,
             timeout=180, retries=2, account=None, token=None):
    """Return the image bytes for one prompt."""
    account, token = find_credentials(account, token)
    steps = model.default_steps if steps is None else steps
    url = API % (account, model.id)

    last = None
    for attempt in range(retries + 1):
        try:
            if model.transport == "multipart":
                body, ctype = _multipart({"prompt": prompt})
            else:
                payload = {"prompt": prompt}
                if model.takes_steps:
                    payload["steps"] = steps
                body = json.dumps(payload).encode("utf-8")
                ctype = "application/json"

            request = urllib.request.Request(url, data=body, headers={
                "Authorization": "Bearer " + token,
                "Content-Type": ctype,
                "Accept": "application/json",
            })
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return _decode(response.read(), response.headers.get("Content-Type"))
        except urllib.error.HTTPError as exc:
            detail = exc.read()[:300].decode("utf-8", "replace")
            if exc.code in (401, 403):
                raise CloudflareError(
                    "Cloudflare rejected the token (%s). It needs the "
                    "'Workers AI: Read' permission on this account." % exc.code)
            if exc.code == 429:
                if _exhausted(detail):
                    raise QuotaExhausted(EXHAUSTED)
                last = CloudflareError("rate limited (429); slow down")
            elif exc.code == 400:
                raise CloudflareError("bad request: " + detail)
            else:
                last = CloudflareError("HTTP %s: %s" % (exc.code, detail))
        except (urllib.error.URLError, socket.timeout, TimeoutError) as exc:
            last = CloudflareError("network: %s" % exc)
        if attempt < retries:
            time.sleep(1.5 * (attempt + 1))
    raise last or CloudflareError("Cloudflare request failed")
