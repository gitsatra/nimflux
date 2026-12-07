"""How many images are left today, per model.

Both providers give 10,000 of something a day (requests on NVIDIA's trial,
neurons on Cloudflare's free plan) and neither exposes a "remaining" endpoint.
So nimflux keeps its own ledger of what it spent, and subtracts.

    ~/.cache/nimflux/usage.json   {"2026-12-07": {"klein3": 12, "cf-schnell": 57.6}}

Units are whatever the provider bills in, so the numbers add up per model and
never across providers. The ledger is pruned to 30 days on every write.
"""

from __future__ import annotations

import json
import os
import time

from . import models

KEEP_DAYS = 30

# A provider can say "you are done for today" before the sum of nimflux's own
# spend reaches the budget — the free allocation is per account, not per tool.
# That is stored on the day as a list of providers, not as fake spend.
EXHAUSTED = "_exhausted"


def ledger_path():
    root = os.environ.get("NIMFLUX_CACHE") or os.path.join(
        os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"), "nimflux"
    )
    return os.path.join(root, "usage.json")


def _today():
    return time.strftime("%Y-%m-%d", time.gmtime())  # Cloudflare resets at 00:00 UTC


def load():
    path = ledger_path()
    if not os.path.isfile(path):
        return {}
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (ValueError, OSError):
        return {}


def save(data):
    path = ledger_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    cut = time.strftime("%Y-%m-%d", time.gmtime(time.time() - KEEP_DAYS * 86400))
    fresh = {day: spend for day, spend in data.items() if day >= cut}
    tmp = path + ".part"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(fresh, fh, indent=1, sort_keys=True)
    os.replace(tmp, path)


def record(key, units):
    """Add what one image cost to today's ledger."""
    data = load()
    day = data.setdefault(_today(), {})
    day[key] = round(day.get(key, 0) + float(units), 2)
    save(data)
    return day[key]


def spent_today(key):
    return float(load().get(_today(), {}).get(key, 0.0))


def mark_exhausted(provider):
    """Remember that a provider refused today's work as out of budget."""
    data = load()
    day = data.setdefault(_today(), {})
    have = day.setdefault(EXHAUSTED, [])
    if provider not in have:
        have.append(provider)
    save(data)


def exhausted_providers():
    return list(load().get(_today(), {}).get(EXHAUSTED, []))


def remaining(model, width=None, height=None, steps=None):
    """How many more images of this kind fit in today's budget."""
    if model.provider in exhausted_providers():
        return 0
    cost = models.image_cost(model, width, height, steps)
    if cost <= 0:
        return 0
    budget = models.DAY_BUDGET.get(model.provider, 0)
    left = budget - spent_today(model.key)
    return max(0, int(left // cost))


def summary(width=None, height=None, steps=None):
    """Every model with what it costs and what is left — for `nimflux models`."""
    rows = []
    for row in models.catalogue(width, height, steps):
        model = models.MODELS[row["key"]]
        row["spent"] = round(spent_today(model.key), 2)
        row["remaining"] = remaining(model, width, height, steps)
        rows.append(row)
    return rows
