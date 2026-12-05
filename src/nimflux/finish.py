"""Turn a ~1 megapixel render into a true 1920x1080 (or larger) file.

Three paths, best first:

  onnx     Real-ESRGAN x4 on the GPU through onnxruntime (DirectML on Windows,
           CoreML on macOS, CUDA/TensorRT if present). ~20 s for a 1376x768
           source on an RTX A2000. Needs pillow, numpy, onnxruntime and the
           67 MB model (`nimflux fetch-model`).
  ncnn     the realesrgan-ncnn-vulkan binary, if it is on PATH. ~85 s, no
           Python deps beyond pillow.
  lanczos  plain Pillow resize. Instant, no detail gained, but never fails.

Whatever the path, the result is center-cropped to the target aspect and
resampled to the exact output size. Cropping beats stretching: a 1360x768
render is 1.7708:1, which needs only an 8-pixel crop to become exactly 16:9.

Honesty note that belongs in a README and not in marketing: at ~1.4x Real-ESRGAN
does not recover detail that was never rendered (measured 26.5 dB PSNR against
30.0 dB for plain Lanczos). It removes the softness and the aliasing, which is
what makes the file look expensive at 100%. For hero art where sharpness is the
point, generate at native 1920 on a provider that allows it.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile

MODEL_URL = "https://huggingface.co/SceneWorks/real-esrgan-onnx/resolve/main/real_esrgan_x4.onnx"
MODEL_SHA256 = "5c586662929cbc686c1a5c38d9c060dbdb4ea5863a1f7672b8c0761e6b89c033"
MODEL_BYTES = 67_051_616


def cache_dir():
    root = os.environ.get("NIMFLUX_CACHE") or os.path.join(
        os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"), "nimflux"
    )
    os.makedirs(root, exist_ok=True)
    return root


def model_path():
    explicit = os.environ.get("NIMFLUX_MODEL")
    if explicit:
        return explicit
    return os.path.join(cache_dir(), "real_esrgan_x4.onnx")


def fetch_model(quiet=False):
    """Download the Real-ESRGAN x4 ONNX weights once (67 MB, BSD-3)."""
    import hashlib
    import urllib.request

    dest = model_path()
    if os.path.isfile(dest) and os.path.getsize(dest) == MODEL_BYTES:
        return dest
    tmp = dest + ".part"
    if not quiet:
        print("downloading Real-ESRGAN x4 (67 MB) ...", file=sys.stderr)
    with urllib.request.urlopen(MODEL_URL, timeout=300) as resp, open(tmp, "wb") as fh:
        shutil.copyfileobj(resp, fh)
    digest = hashlib.sha256(open(tmp, "rb").read()).hexdigest()
    if digest != MODEL_SHA256:
        os.remove(tmp)
        raise RuntimeError("model checksum mismatch: " + digest)
    os.replace(tmp, dest)
    return dest


# ---------------------------------------------------------------- onnx path


def _run_tiled(arr, session, scale, tile=256, overlap=24):
    import numpy as np

    _, _, h, w = arr.shape
    iname = session.get_inputs()[0].name
    out = np.zeros((1, 3, h * scale, w * scale), dtype=np.float32)
    for y in range(0, h, tile):
        for x in range(0, w, tile):
            x0, y0 = max(0, x - overlap), max(0, y - overlap)
            x1, y1 = min(w, x + tile + overlap), min(h, y + tile + overlap)
            res = session.run(None, {iname: arr[:, :, y0:y1, x0:x1]})[0]
            cx, cy = (x - x0) * scale, (y - y0) * scale
            cw = (min(w, x + tile) - x) * scale
            ch = (min(h, y + tile) - y) * scale
            out[:, :, y * scale:y * scale + ch, x * scale:x * scale + cw] = res[:, :, cy:cy + ch, cx:cx + cw]
    return out


def _esrgan_onnx(im, model=None):
    import numpy as np
    import onnxruntime as ort
    from PIL import Image

    model = model or model_path()
    if not os.path.isfile(model):
        raise FileNotFoundError("model not found: %s (run: nimflux fetch-model)" % model)

    prefer = ["DmlExecutionProvider", "CoreMLExecutionProvider", "CUDAExecutionProvider", "CPUExecutionProvider"]
    available = ort.get_available_providers()
    providers = [p for p in prefer if p in available] or available
    opts = ort.SessionOptions()
    opts.log_severity_level = 3
    session = ort.InferenceSession(model, opts, providers=providers)

    arr = np.asarray(im.convert("RGB")).astype(np.float32) / 255.0
    arr = arr.transpose(2, 0, 1)[None]
    big = _run_tiled(arr, session, 4)
    big = np.clip(big[0], 0, 1).transpose(1, 2, 0)
    return Image.fromarray((big * 255 + 0.5).astype(np.uint8)), providers[0]


def _esrgan_ncnn(im, binary):
    from PIL import Image

    with tempfile.TemporaryDirectory() as tmp:
        src = os.path.join(tmp, "in.png")
        dst = os.path.join(tmp, "out.png")
        im.save(src)
        cmd = [binary, "-i", src, "-o", dst, "-n", "realesrgan-x4plus", "-s", "4", "-f", "png"]
        subprocess.run(cmd, check=True, capture_output=True)
        return Image.open(dst).convert("RGB"), "ncnn"


# ---------------------------------------------------------------- pipeline


def crop_to_ratio(im, ratio):
    from PIL import Image  # noqa: F401  (kept for type clarity)

    w, h = im.size
    if w / h > ratio:
        new_w = int(round(h * ratio))
        left = (w - new_w) // 2
        return im.crop((left, 0, left + new_w, h))
    new_h = int(round(w / ratio))
    top = (h - new_h) // 2
    return im.crop((0, top, w, top + new_h))


def finish_image(src, out, width=1920, height=1080, method="auto", model=None, esrgan_bin=None, quality=93):
    """Upscale `src` and write it as exactly width x height at `out`.

    method: auto | onnx | ncnn | lanczos
    Returns a dict describing what happened.
    """
    from PIL import Image

    Image.MAX_IMAGE_PIXELS = None
    im = Image.open(src)
    im = im.convert("RGB")
    used = "lanczos"
    note = ""

    if method in ("auto", "onnx"):
        try:
            im, provider = _esrgan_onnx(im, model=model)
            used = "onnx (" + provider + ")"
        except Exception as exc:  # missing deps, missing model, GPU hiccup
            if method == "onnx":
                raise
            note = "onnx unavailable (%s); " % (exc,)

    if used == "lanczos" and method in ("auto", "ncnn"):
        binary = esrgan_bin or shutil.which("realesrgan-ncnn-vulkan")
        if binary:
            try:
                im, used = _esrgan_ncnn(im, binary)
            except Exception as exc:
                note += "ncnn failed (%s); " % (exc,)
        elif method == "ncnn":
            raise FileNotFoundError("realesrgan-ncnn-vulkan not found on PATH")

    im = crop_to_ratio(im, width / height)
    im = im.resize((width, height), Image.LANCZOS)
    out = os.path.abspath(out)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    if out.lower().endswith((".jpg", ".jpeg")):
        im.save(out, quality=quality, subsampling=0, optimize=True)
    else:
        im.save(out)
    return {"file": out, "size": "%dx%d" % (width, height), "method": used, "note": note.strip()}
