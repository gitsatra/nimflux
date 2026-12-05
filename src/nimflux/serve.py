"""A local web UI: `nimflux serve`, then open http://127.0.0.1:8010.

This is the "service" form of the tool -- one process, no Node, no build step,
no account beyond the free API key. It binds to localhost by default; pass
--host 0.0.0.0 only on a network you trust, because anyone who can reach it can
spend your daily quotas.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import api, sizes
from .cli import PRESETS, slug

PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>nimflux</title>
<style>
:root{--bg:#0b0d12;--panel:#141821;--line:#232a38;--text:#e8ecf4;--dim:#8b95a8;--accent:#4f8cff}
*{box-sizing:border-box}
body{margin:0;background:radial-gradient(1200px 700px at 20% -10%,#172034 0%,var(--bg) 55%);
  color:var(--text);font:15px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif}
.wrap{max-width:1080px;margin:0 auto;padding:32px 20px 80px}
h1{font-size:22px;margin:0 0 4px;letter-spacing:-.02em}
.sub{color:var(--dim);margin:0 0 24px;font-size:13px}
.panel{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:18px}
textarea{width:100%;min-height:96px;resize:vertical;background:#0d1118;color:var(--text);
  border:1px solid var(--line);border-radius:10px;padding:12px;font:inherit;outline:none}
textarea:focus{border-color:var(--accent)}
.row{display:flex;flex-wrap:wrap;gap:10px;align-items:center;margin-top:12px}
label{color:var(--dim);font-size:12px;text-transform:uppercase;letter-spacing:.06em}
select,input[type=number]{background:#0d1118;color:var(--text);border:1px solid var(--line);
  border-radius:8px;padding:8px 10px;font:inherit}
button{background:var(--accent);color:#fff;border:0;border-radius:9px;padding:11px 20px;
  font:600 15px/1 system-ui;cursor:pointer}
button:disabled{opacity:.5;cursor:default}
.chip{border:1px solid var(--line);background:#0d1118;color:var(--dim);border-radius:999px;
  padding:7px 14px;font-size:13px;cursor:pointer}
.chip[aria-pressed=true]{border-color:var(--accent);color:var(--text);background:#16233c}
#status{color:var(--dim);font-size:13px;margin-left:auto}
.gallery{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:14px;margin-top:22px}
figure{margin:0;background:var(--panel);border:1px solid var(--line);border-radius:12px;overflow:hidden}
figure img{width:100%;display:block;aspect-ratio:16/9;object-fit:cover}
figcaption{padding:9px 12px;font-size:12px;color:var(--dim);display:flex;justify-content:space-between;gap:8px}
figcaption a{color:var(--accent);text-decoration:none}
</style></head><body><div class="wrap">
<h1>nimflux</h1>
<p class="sub">Free FLUX render at the largest legal frame, finished at 1920x1080.</p>

<div class="panel">
  <textarea id="prompt" placeholder="a lone lighthouse in a storm, cinematic, volumetric light, 35mm"></textarea>
  <div class="row">
    <label for="aspect">aspect</label>
    <select id="aspect">__ASPECTS__</select>
    <label for="preset">quality</label>
    <select id="preset">__PRESETS__</select>
    <button class="chip" id="hd" aria-pressed="true" type="button">Full HD finish</button>
    <button id="go">Generate</button>
    <span id="status"></span>
  </div>
</div>
<div class="gallery" id="gallery"></div>

<script>
const $ = s => document.querySelector(s);
let hd = true;
$('#hd').onclick = e => { hd = !hd; e.currentTarget.setAttribute('aria-pressed', hd); };
$('#go').onclick = async () => {
  const prompt = $('#prompt').value.trim();
  if (!prompt) return;
  const btn = $('#go'); btn.disabled = true;
  $('#status').textContent = 'rendering…';
  const t0 = Date.now();
  try {
    const r = await fetch('/api/generate', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({prompt, aspect: $('#aspect').value,
                            preset: $('#preset').value, fullhd: hd})
    });
    const d = await r.json();
    if (!r.ok) throw new Error(d.error || r.status);
    $('#status').textContent = Math.round((Date.now() - t0) / 1000) + 's';
    const fig = document.createElement('figure');
    fig.innerHTML = `<img src="${d.url}" alt="">
      <figcaption><span>${d.frame} · ${d.steps} steps</span>
      <a href="${d.url}" download>download</a></figcaption>`;
    $('#gallery').prepend(fig);
  } catch (e) {
    $('#status').textContent = 'failed: ' + e.message;
  } finally { btn.disabled = false; }
};
$('#prompt').addEventListener('keydown', e => {
  if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) $('#go').click();
});
</script></div></body></html>
"""


def _options():
    aspects = "".join('<option value="%s">%s</option>' % (n, n) for n in sizes.ASPECTS)
    presets = "".join('<option value="%s"%s>%s</option>'
                      % (n, " selected" if n == "best" else "", n) for n in ("draft", "good", "best"))
    return aspects, presets


class Handler(BaseHTTPRequestHandler):
    server_version = "nimflux"
    outdir = "."
    lock = threading.Lock()

    def log_message(self, fmt, *args):  # keep the terminal quiet-ish
        pass

    def _json(self, code, payload):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = urllib.parse.urlparse(self.path).path
        if path in ("/", "/index.html"):
            aspects, presets = _options()
            page = PAGE.replace("__ASPECTS__", aspects).replace("__PRESETS__", presets)
            body = page.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        if path.startswith("/files/"):
            name = os.path.basename(urllib.parse.unquote(path[len("/files/"):]))
            full = os.path.join(self.outdir, name)
            if not os.path.isfile(full):
                self._json(404, {"error": "not found"})
                return
            with open(full, "rb") as fh:
                body = fh.read()
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg" if name.endswith(".jpg") else "image/png")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "max-age=3600")
            self.end_headers()
            self.wfile.write(body)
            return

        self._json(404, {"error": "not found"})

    def do_POST(self):
        if urllib.parse.urlparse(self.path).path != "/api/generate":
            self._json(404, {"error": "not found"})
            return
        length = int(self.headers.get("Content-Length") or 0)
        if length > 64_000:
            self._json(413, {"error": "too large"})
            return
        try:
            req = json.loads(self.rfile.read(length).decode("utf-8"))
        except Exception:
            self._json(400, {"error": "bad json"})
            return

        prompt = str(req.get("prompt") or "").strip()
        if not prompt:
            self._json(400, {"error": "prompt is empty"})
            return

        try:
            if req.get("size"):
                width, height = sizes.parse_size(req["size"])
            else:
                width, height = sizes.best_frame(sizes.parse_aspect(req.get("aspect") or "16:9"))
        except ValueError as exc:
            self._json(400, {"error": str(exc)})
            return

        steps, cfg = PRESETS.get(req.get("preset") or "best", PRESETS["best"])
        try:
            data = api.generate(prompt, width, height, steps=steps, cfg_scale=cfg, timeout=180)
        except api.ContentFiltered as exc:
            self._json(422, {"error": str(exc)})
            return
        except api.NimError as exc:
            self._json(502, {"error": str(exc)})
            return

        base = "%s-%s" % (time.strftime("%Y%m%d-%H%M%S"), slug(prompt))
        with self.lock:
            name = base + ".jpg"
            n = 1
            while os.path.exists(os.path.join(self.outdir, name)):
                n += 1
                name = "%s-%d.jpg" % (base, n)
            with open(os.path.join(self.outdir, name), "wb") as fh:
                fh.write(data)

        result = {"file": name, "url": "/files/" + urllib.parse.quote(name),
                  "frame": "%dx%d" % (width, height), "steps": steps, "cfg": cfg}

        if req.get("fullhd"):
            from .finish import finish_image

            try:
                done = finish_image(os.path.join(self.outdir, name),
                                    os.path.join(self.outdir, name.replace(".jpg", "-1920.jpg")),
                                    width=1920, height=1080, method="auto")
                result["url"] = "/files/" + urllib.parse.quote(os.path.basename(done["file"]))
                result["file"] = os.path.basename(done["file"])
                result["upscale"] = done["method"]
            except Exception as exc:
                result["warning"] = "upscale failed: %s" % (exc,)

        self._json(200, result)


def main(argv=None):
    p = argparse.ArgumentParser(prog="nimflux serve")
    p.add_argument("--port", type=int, default=8010)
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("-d", "--dir", default=os.path.join(os.path.expanduser("~"), "Pictures", "nimflux"))
    args = p.parse_args(argv)

    os.makedirs(args.dir, exist_ok=True)
    Handler.outdir = args.dir
    srv = ThreadingHTTPServer((args.host, args.port), Handler)
    print("nimflux serving http://%s:%d  (saving to %s)" % (args.host, args.port, args.dir))
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
    return 0
