"""Frame selection for the NVIDIA NIM FLUX endpoint.

The endpoint accepts each side only in 512..1568, in multiples of 16, and the
whole image must stay at or under 1,062,400 pixels. Asking for more does not
return an error -- the request hangs -- so the caller must pick a valid frame
before sending anything.

`best_frame()` solves that: give it the aspect ratio you want and it returns the
largest legal frame that keeps the ratio, so nothing has to be cropped later.
"""

MIN_SIDE = 512
MAX_SIDE = 1568
STEP = 16
MAX_PIXELS = 1_062_400

# Ratio names people actually ask for.
ASPECTS = {
    "16:9": 16 / 9,
    "9:16": 9 / 16,
    "3:2": 3 / 2,
    "2:3": 2 / 3,
    "4:3": 4 / 3,
    "3:4": 3 / 4,
    "1:1": 1.0,
    "4:5": 4 / 5,
    "5:4": 5 / 4,
    "21:9": 21 / 9,
    "2:1": 2.0,
}


def _sides():
    return range(MIN_SIDE, MAX_SIDE + 1, STEP)


def is_valid(width, height):
    return (
        MIN_SIDE <= width <= MAX_SIDE
        and MIN_SIDE <= height <= MAX_SIDE
        and width % STEP == 0
        and height % STEP == 0
        and width * height <= MAX_PIXELS
    )


def best_frame(ratio, min_side=MIN_SIDE, tolerance=0.005):
    """Largest legal frame within `tolerance` of `ratio`.

    Almost exact is good enough -- a 0.4% aspect error is invisible and the
    pixels it buys are not. Within tolerance the biggest frame wins; outside it
    the closest frame wins. 16:9 therefore lands on 1360x768 (1.7708:1,
    1,044,480 px) rather than the exactly-16:9 but 13% smaller 1280x720, and it
    crops to 1920x1080 by losing 8 pixels of width.
    """
    if ratio <= 0:
        raise ValueError("ratio must be positive")
    candidates = []
    for w in _sides():
        if w < min_side:
            continue
        h0 = int(round(w / ratio / STEP)) * STEP
        for h in (h0 - STEP, h0, h0 + STEP):
            if h < max(min_side, MIN_SIDE) or h > MAX_SIDE or w * h > MAX_PIXELS:
                continue
            candidates.append((abs((w / h) / ratio - 1.0), w, h))
    if not candidates:
        raise ValueError("no legal frame for ratio %r" % (ratio,))
    tight = [c for c in candidates if c[0] <= tolerance]
    if tight:
        _, w, h = max(tight, key=lambda c: c[1] * c[2])
        return w, h
    _, w, h = min(candidates, key=lambda c: (c[0], -(c[1] * c[2])))
    return w, h


def parse_aspect(text):
    """'16:9' or '1.78' -> float."""
    text = str(text).strip()
    if ":" in text:
        a, b = text.split(":", 1)
        return float(a) / float(b)
    return float(text)


def parse_size(text):
    """'1376x768' -> (1376, 768); validates against the endpoint limits."""
    try:
        w, h = (int(p) for p in str(text).lower().replace("*", "x").split("x"))
    except ValueError:
        raise ValueError("--size must look like 1280x720")
    if not is_valid(w, h):
        raise ValueError(
            "%dx%d is not accepted: each side %d-%d in steps of %d, total under %d pixels"
            % (w, h, MIN_SIDE, MAX_SIDE, STEP, MAX_PIXELS)
        )
    return w, h


def catalogue():
    """Every named aspect with the frame this tool would pick for it."""
    return [(name, best_frame(ratio)) for name, ratio in ASPECTS.items()]
