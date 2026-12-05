"""Thin client for NVIDIA's free FLUX endpoint.

Endpoint: POST https://ai.api.nvidia.com/v1/genai/black-forest-labs/flux-3-image-klein
Auth:     Authorization: Bearer nvapi-...   (free key from build.nvidia.com)
Reply:    {"artifacts": [{"base64": "...", "finishReason": "SUCCESS"}]}

Measured behaviour worth knowing (all reproduced, not folklore):
  * `steps` below ~16 looks soft; 24-32 is the good range; 4 gives a woven
    canvas texture. Default here is 32.
  * `cfg_scale` around 4.5-5.0 keeps the prompt without blowing highlights;
    above ~7 colours bloom. Below 4 the prompt loses hold.
  * `negative_prompt` is accepted and ignored -- it changes nothing.
  * `seed` and `scheduler` are rejected outright (extra_forbidden), so a render
    cannot be reproduced exactly. Re-roll instead.
  * Over-cap requests do not 4xx; they hang. Callers must pick a valid frame
    first (see sizes.best_frame).
  * The safety filter returns finishReason=CONTENT_FILTERED with no image.
    Softening the wording is the only fix.
"""

from __future__ import annotations

import base64
import json
import os
import socket
import time
import urllib.error
import urllib.request

URL = "https://ai.api.nvidia.com/v1/genai/black-forest-labs/flux-3-image-klein"

KEY_ENV = "NVAPI_KEY"
# First match wins. The last one keeps people who already generated images with
# the older skill working without setting anything.
KEY_FILES = (
    os.path.join("~", ".config", "nimflux", "key"),
    os.path.join("~", ".config", "img", "nvidia.key"),
)


class NimError(RuntimeError):
    pass


class ContentFiltered(NimError):
    pass


def find_key(explicit=None):
    if explicit:
        return explicit.strip()
    value = os.environ.get(KEY_ENV, "").strip()
    if value:
        return value
    for raw in KEY_FILES:
        path = os.path.expanduser(raw)
        if os.path.isfile(path):
            with open(path, encoding="utf-8") as fh:
                value = fh.read().strip()
            if value:
                return value
    raise NimError(
        "no API key. Get a free one at https://build.nvidia.com (it starts with nvapi-) "
        "and either export %s=nvapi-... or write it to ~/.config/nimflux/key" % KEY_ENV
    )


def generate(
    prompt,
    width,
    height,
    steps=32,
    cfg_scale=5.0,
    timeout=180,
    retries=2,
    key=None,
):
    """Return image bytes (PNG/JPEG as the service sends them)."""
    from .sizes import is_valid

    if not is_valid(width, height):
        raise NimError("%dx%d is outside the endpoint's limits; use sizes.best_frame" % (width, height))

    body = {
        "prompt": prompt,
        "width": width,
        "height": height,
        "steps": int(steps),
        "cfg_scale": float(cfg_scale),
    }
    data = json.dumps(body).encode("utf-8")
    headers = {
        "Authorization": "Bearer " + find_key(key),
        "Accept": "application/json",
        "Content-Type": "application/json",
    }

    last = None
    for attempt in range(retries + 1):
        req = urllib.request.Request(URL, data=data, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
            break
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:800]
            if exc.code in (401, 403):
                raise NimError("key refused (%s): %s" % (exc.code, detail))
            if exc.code == 422:
                raise NimError("bad parameters: " + detail)
            if exc.code == 429:
                raise NimError("rate limited (40 requests/min, 10,000/day on the free key)")
            last = NimError("http %s: %s" % (exc.code, detail))
        except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError) as exc:
            last = NimError("network: %s" % (exc,))
        if attempt < retries:
            time.sleep(2 + 3 * attempt)
    else:
        raise last

    payload = json.loads(raw.decode("utf-8"))
    artifacts = payload.get("artifacts") or []
    if not artifacts or not artifacts[0].get("base64"):
        reason = artifacts[0].get("finishReason") if artifacts else "no artefact"
        if reason == "CONTENT_FILTERED":
            raise ContentFiltered(
                "the safety filter blocked this prompt; soften the wording "
                "(gear and uniforms usually pass, named real units and gore do not)"
            )
        raise NimError("no image returned: %s" % reason)
    return base64.b64decode(artifacts[0]["base64"])
