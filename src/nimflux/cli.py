"""Command line front end.

    nimflux "a lighthouse in a storm, cinematic" --fullhd
    nimflux batch prompts.txt --fullhd -d out/
    nimflux serve
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time

from . import api, cloudflare, models, quota, sizes

PRESETS = {
    # name: (steps, cfg_scale). Measured on the free endpoint; see api.py.
    "draft": (8, 4.5),
    "good": (24, 5.0),
    "best": (32, 5.0),
}

DEFAULT_DIR = os.path.join(os.path.expanduser("~"), "Pictures", "nimflux")


def slug(text, words=5):
    bits = re.findall(r"[a-z0-9]+", text.lower())[:words]
    return "-".join(bits) or "image"


def resolve_frame(args):
    if args.size:
        return sizes.parse_size(args.size)
    ratio = sizes.parse_aspect(args.aspect) if args.aspect else sizes.ASPECTS["16:9"]
    return sizes.best_frame(ratio)


def one(prompt, args, index=0):
    model = models.get(getattr(args, "model", None) or models.DEFAULT_MODEL)
    if model.takes_size:
        width, height = resolve_frame(args)
    else:
        width, height = model.native
        if args.size or args.aspect:
            print("note: %s always answers %dx%d; --size/--aspect ignored"
                  % (model.label, width, height), file=sys.stderr)

    preset_steps, cfg = PRESETS[args.preset]
    if args.steps is not None:
        steps = args.steps
    elif model.provider == "nvidia":
        steps = preset_steps
    else:
        steps = model.default_steps
    if args.cfg is not None:
        cfg = args.cfg

    started = time.time()
    if model.provider == "nvidia":
        data = api.generate(prompt, width, height, steps=steps, cfg_scale=cfg, timeout=args.timeout)
    else:
        try:
            data = cloudflare.generate(model, prompt, width, height, steps=steps, timeout=args.timeout)
        except cloudflare.QuotaExhausted:
            quota.mark_exhausted("cloudflare")
            raise
    quota.record(model.key, models.image_cost(model, width, height, steps))

    folder = args.dir or DEFAULT_DIR
    os.makedirs(folder, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    base = "%s-%s%s" % (stamp, slug(prompt), "" if index == 0 else "-%d" % (index + 1))
    raw = os.path.join(folder, base + ".jpg")
    with open(raw, "wb") as fh:
        fh.write(data)

    result = {
        "prompt": prompt,
        "file": raw,
        "frame": "%dx%d" % (width, height),
        "model": model.key,
        "provider": model.provider,
        "steps": steps,
        "cfg": cfg if model.provider == "nvidia" else None,
        "seconds": round(time.time() - started, 1),
    }

    if args.fullhd or args.width:
        from .finish import finish_image

        target_w = args.width or 1920
        target_h = args.height or (1080 if target_w == 1920 else round(target_w * height / width / 2) * 2)
        done = finish_image(raw, os.path.join(folder, base + "-%dx%d.jpg" % (target_w, target_h)),
                            width=target_w, height=target_h, method=args.method)
        result["final"] = done["file"]
        result["upscale"] = done["method"]
        if done["note"]:
            result["note"] = done["note"]
    else:
        result["final"] = raw

    return result


def build_parser():
    p = argparse.ArgumentParser(
        prog="nimflux",
        description="Free FLUX image generation tuned for quality, with a Full-HD finish.",
    )
    p.add_argument("prompt", nargs="?", help="what to draw, in English works best")
    p.add_argument("--aspect", help="16:9, 9:16, 4:3, 1:1, 21:9, or a number like 1.85")
    p.add_argument("--size", help="exact frame, e.g. 1360x768 (must fit the endpoint limits)")
    p.add_argument("--model", default=models.DEFAULT_MODEL,
                   help="which model (see: nimflux models). default: %s" % models.DEFAULT_MODEL)
    p.add_argument("--preset", choices=sorted(PRESETS), default="best")
    p.add_argument("--steps", type=int, help="override the preset (24-32 is the good range)")
    p.add_argument("--cfg", type=float, help="override the preset (4.5-5 is the good range)")
    p.add_argument("--n", type=int, default=1, help="how many variations")
    p.add_argument("-d", "--dir", help="output folder (default ~/Pictures/nimflux)")
    p.add_argument("--fullhd", action="store_true", help="finish at 1920x1080")
    p.add_argument("--width", type=int, help="finish width, implies upscaling")
    p.add_argument("--height", type=int, help="finish height (default: derived from the frame)")
    p.add_argument("--method", choices=["auto", "onnx", "ncnn", "lanczos"], default="auto")
    p.add_argument("--timeout", type=int, default=180)
    p.add_argument("--json", action="store_true", help="print machine-readable output")
    return p


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)

    # subcommands that do not generate
    if argv and argv[0] in ("serve", "sizes", "fetch-model", "batch", "version", "models"):
        cmd, rest = argv[0], argv[1:]
        if cmd == "version":
            from . import __version__
            print(__version__)
            return 0
        if cmd == "models":
            return run_models(rest)
        if cmd == "sizes":
            for name, (w, h) in sizes.catalogue():
                print("%-6s %4dx%-4d %9d px  %.4f" % (name, w, h, w * h, w / h))
            return 0
        if cmd == "fetch-model":
            from .finish import fetch_model
            print(fetch_model())
            return 0
        if cmd == "serve":
            from .serve import main as serve_main
            return serve_main(rest)
        if cmd == "batch":
            return run_batch(rest)

    args = build_parser().parse_args(argv)
    if not args.prompt:
        build_parser().print_help()
        return 2

    results = []
    for i in range(max(1, args.n)):
        try:
            results.append(one(args.prompt, args, index=i))
        except api.ContentFiltered as exc:
            print("filtered: %s" % exc, file=sys.stderr)
            return 3
        except (api.NimError, cloudflare.CloudflareError) as exc:
            print("error: %s" % exc, file=sys.stderr)
            return 1

    for r in results:
        if args.json:
            print(json.dumps(r, ensure_ascii=False))
        else:
            print(r["final"])
            extra = "" if r["cfg"] is None else ", cfg %.2f" % r["cfg"]
            print("  %s · %s, steps %d%s, %.1fs"
                  % (r["frame"], r["model"], r["steps"], extra, r["seconds"]), file=sys.stderr)
            if r.get("upscale"):
                print("  upscaled with %s" % r["upscale"], file=sys.stderr)
    return 0


def run_batch(argv):
    p = argparse.ArgumentParser(prog="nimflux batch")
    p.add_argument("file", help="one prompt per line, # starts a comment")
    p.add_argument("--aspect")
    p.add_argument("--size")
    p.add_argument("--model", default=models.DEFAULT_MODEL,
                   help="which model (see: nimflux models). default: %s" % models.DEFAULT_MODEL)
    p.add_argument("--preset", choices=sorted(PRESETS), default="best")
    p.add_argument("--steps", type=int)
    p.add_argument("--cfg", type=float)
    p.add_argument("-d", "--dir")
    p.add_argument("--fullhd", action="store_true")
    p.add_argument("--width", type=int)
    p.add_argument("--height", type=int)
    p.add_argument("--method", choices=["auto", "onnx", "ncnn", "lanczos"], default="auto")
    p.add_argument("--timeout", type=int, default=180)
    p.add_argument("--json", action="store_true")
    args = p.parse_args(argv)
    args.n = 1

    with open(args.file, encoding="utf-8") as fh:
        prompts = [ln.strip() for ln in fh if ln.strip() and not ln.lstrip().startswith("#")]

    failures = 0
    for i, prompt in enumerate(prompts):
        try:
            r = one(prompt, args)
        except (api.NimError, cloudflare.CloudflareError, OSError) as exc:
            failures += 1
            print("[%d/%d] FAILED %s: %s" % (i + 1, len(prompts), prompt[:60], exc), file=sys.stderr)
            continue
        print("[%d/%d] %s" % (i + 1, len(prompts), r["final"]), file=sys.stderr)
    return 1 if failures else 0


def run_models(argv):
    p = argparse.ArgumentParser(prog="nimflux models",
                                description="What each model costs and how many are left today.")
    p.add_argument("--size", help="price this frame instead of the model's native one")
    p.add_argument("--steps", type=int)
    p.add_argument("--json", action="store_true")
    args = p.parse_args(argv)

    width = height = None
    if args.size:
        width, height = sizes.parse_size(args.size)
    rows = quota.summary(width, height, args.steps)

    if args.json:
        print(json.dumps(rows, ensure_ascii=False))
        return 0

    print("%-14s %-11s %-24s %10s %9s  %s" % ("model", "provider", "name", "cost/img", "left today", "note"))
    for r in rows:
        print("%-14s %-11s %-24s %10.2f %9d  %s"
              % (r["key"], r["provider"], r["label"], r["cost"], r["remaining"], r["note"]))
    print()
    print("cost is in requests (nvidia) or neurons (cloudflare); both budgets are 10,000/day.")
    print("'left today' counts what nimflux has spent since 00:00 UTC.")
    for provider in quota.exhausted_providers():
        print("%s reported its daily free allocation used up; it resets at 00:00 UTC." % provider)
    return 0
