"""Which models nimflux can drive, what one image costs, and how many are left.

Two providers, two different currencies:

  nvidia      the free NIM trial. Budget is counted in *requests*: the trial
              allows 10,000 a day and 40 a minute. As of 2026-12-07 a free
              key only has `flux-3-image-klein` provisioned; the SDXL and
              FLUX.1 functions answer 404 "not found for account".

  cloudflare  Workers AI. Budget is counted in *neurons*: 10,000 a day, free,
              resetting at 00:00 UTC. Each model bills differently — per
              512x512 tile, per step, or per megapixel — see the rates below,
              which are quoted from Cloudflare's pricing page.

The neuron numbers here are the published rates, not guesses; the "left today"
count is (budget - what this tool has spent today) / cost, which is exact for
Cloudflare only if every image came through nimflux. Anything you generated in
the Cloudflare dashboard is invisible to it. Treat it as a good estimate and
read the real number at dash.cloudflare.com when it matters.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

# What a day costs: requests for nvidia, neurons for cloudflare.
DAY_BUDGET = {"nvidia": 10_000, "cloudflare": 10_000}


@dataclass(frozen=True)
class Model:
    key: str
    provider: str
    id: str
    label: str
    note: str
    transport: str = "json"          # nvidia | json | multipart | binary
    native: tuple = (1024, 1024)     # frame the provider actually returns
    takes_size: bool = False         # honours width/height
    takes_steps: bool = False        # honours a step count
    default_steps: int = 4
    unit: str = "neurons"


MODELS = {
    "klein3": Model(
        key="klein3",
        provider="nvidia",
        id="black-forest-labs/flux-3-image-klein",
        label="FLUX.3 klein",
        note="best quality, any frame up to 1.06 MP",
        transport="nvidia",
        takes_size=True,
        takes_steps=True,
        default_steps=32,
        unit="requests",
    ),
    "cf-schnell": Model(
        key="cf-schnell",
        provider="cloudflare",
        id="@cf/black-forest-labs/flux-1-schnell",
        label="FLUX.1 schnell",
        note="fast, 1024x1024 fixed, cheapest per image",
        takes_size=False,
        takes_steps=True,
        default_steps=4,
    ),
    "cf-klein-4b": Model(
        key="cf-klein-4b",
        provider="cloudflare",
        id="@cf/black-forest-labs/flux-2-klein-4b",
        label="FLUX.2 klein 4B",
        note="Apache-2.0, commercial use, 1024x1024",
        transport="multipart",
    ),
    "cf-klein-9b": Model(
        key="cf-klein-9b",
        provider="cloudflare",
        id="@cf/black-forest-labs/flux-2-klein-9b",
        label="FLUX.2 klein 9B",
        note="sharpest Cloudflare model, ~7 images a day on free neurons",
        transport="multipart",
    ),
    "cf-flux-2-dev": Model(
        key="cf-flux-2-dev",
        provider="cloudflare",
        id="@cf/black-forest-labs/flux-2-dev",
        label="FLUX.2 dev",
        note="high fidelity but very expensive in neurons",
        transport="multipart",
        default_steps=28,
    ),
    "cf-phoenix": Model(
        key="cf-phoenix",
        provider="cloudflare",
        id="@cf/leonardo/phoenix-1.0",
        label="Leonardo Phoenix",
        note="stylised, returns the image directly",
        transport="binary",
        takes_steps=True,
    ),
    "cf-lucid": Model(
        key="cf-lucid",
        provider="cloudflare",
        id="@cf/leonardo/lucid-origin",
        label="Leonardo Lucid Origin",
        note="clean product and concept art",
        takes_steps=True,
    ),
}

DEFAULT_MODEL = "klein3"


def get(key):
    try:
        return MODELS[key]
    except KeyError:
        raise KeyError("unknown model %r. Try: %s" % (key, ", ".join(MODELS)))


def provider_of(key):
    return get(key).provider


def _tiles(width, height):
    """512x512 tiles covered by a frame, rounded up — Cloudflare bills per tile."""
    return max(1, math.ceil(width / 512)) * max(1, math.ceil(height / 512))


def _megapixels(width, height):
    return max(1.0, (width * height) / 1_048_576.0)


def image_cost(model, width=None, height=None, steps=None):
    """What one image costs, in the provider's own unit."""
    if model.provider == "nvidia":
        return 1
    width = width or model.native[0]
    height = height or model.native[1]
    steps = model.default_steps if steps is None else steps
    tiles = _tiles(width, height)

    if model.key == "cf-schnell":
        return 4.80 * tiles + 9.60 * steps
    if model.key == "cf-klein-4b":
        return 5.37 * tiles + 26.05 * tiles
    if model.key == "cf-klein-9b":
        return 1363.64 + 181.82 * (_megapixels(width, height) - 1.0)
    if model.key == "cf-flux-2-dev":
        return (18.75 + 37.50) * tiles * steps
    if model.key == "cf-phoenix":
        return 530.00 * tiles + 10.00 * steps
    if model.key == "cf-lucid":
        return 636.00 * tiles + 12.00 * steps
    return 0.0


def cheapest(provider=None, width=None, height=None, steps=None):
    """The model that gives the most images for the day's budget."""
    best, best_cost = None, None
    for m in MODELS.values():
        if provider and m.provider != provider:
            continue
        cost = image_cost(m, width, height, steps)
        if cost <= 0:
            continue
        if best_cost is None or cost < best_cost:
            best, best_cost = m, cost
    return best


def catalogue(width=None, height=None, steps=None):
    """Rows for `nimflux models`: key, provider, label, cost, note."""
    rows = []
    for m in MODELS.values():
        rows.append({
            "key": m.key,
            "provider": m.provider,
            "id": m.id,
            "label": m.label,
            "unit": m.unit,
            "cost": round(image_cost(m, width, height, steps), 2),
            "note": m.note,
        })
    return rows
