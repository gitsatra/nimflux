# Handoff — set this up on a new machine and prove it works

For an AI agent with shell access, or a person who wants the same result. Follow it in order; each step has a check, and later steps assume the earlier check passed.

If you are an agent: do not skip the checks, do not edit the gallery flags, and never write a credential into the project folder.

## 0. What this is

`nimflux` is a small command line tool that generates images through two free hosted APIs and finishes them at a true 1920×1080:

- **NVIDIA** — FLUX.3 klein on the free NIM trial. 10,000 requests/day, 40/min.
- **Cloudflare Workers AI** — six models (FLUX.1 schnell, FLUX.2 klein 4B / 9B / dev, Leonardo Phoenix, Lucid Origin). 10,000 neurons/day, reset at 00:00 UTC.

No local diffusion model, no GPU needed to render. The only optional GPU part is the upscaler, and it falls back to Lanczos on its own.

## 1. Prerequisites

- Python 3.9 or newer (`python --version`). On Windows, the `py` launcher works too.
- `git` on PATH — the install pulls from GitHub.
- Optional, for a fast Full-HD finish: a GPU with DirectML (Windows), CoreML (macOS) or CUDA (Linux).

## 2. Install

```bash
pip install "git+https://github.com/gitsatra/nimflux[upscale]"
```

The `[upscale]` extra pulls Pillow, numpy and onnxruntime. On Windows, if you want the GPU upscaler instead of the CPU one:

```bash
pip uninstall -y onnxruntime
pip install pillow numpy onnxruntime-directml
```

Check it installed:

```bash
nimflux version        # -> 0.1.0
nimflux --help         # usage, flags
```

If `nimflux` is not found, the scripts directory is not on PATH; `python -m nimflux.cli` will **not** work (there is no `__main__` guard) — use `python -c "from nimflux.cli import main; main()"` as the fallback.

## 3. Credentials

Two providers, one pair each. Either environment variables or files — files are better for a machine that runs this often.

**NVIDIA** (get one free at build.nvidia.com; it starts with `nvapi-`):

```bash
export NVAPI_KEY=nvapi-...                        # or ~/.bashrc / ~/.zshrc
# or
mkdir -p ~/.config/nimflux && echo nvapi-... > ~/.config/nimflux/key
```

**Cloudflare** (dashboard → Workers AI → Use REST API; the token needs `Workers AI: Read`):

```bash
export CLOUDFLARE_ACCOUNT_ID=...
export CLOUDFLARE_API_TOKEN=...
# or
echo ... > ~/.config/nimflux/cloudflare.account
echo ... > ~/.config/nimflux/cloudflare.token
```

Lookup order is: environment, then `~/.config/nimflux/`, then `~/.config/img/`. Nothing is read from the current directory, and nothing is ever written there.

Windows, per-user, takes effect in a new terminal:

```
setx NVAPI_KEY "nvapi-..."
setx CLOUDFLARE_ACCOUNT_ID "..."
setx CLOUDFLARE_API_TOKEN "..."
```

## 4. Prove it works — three checks

**a. The catalogue, no network needed:**

```bash
nimflux models
```

Expected: a table with seven rows, `klein3` first, cost and `left today` columns, and a note that cost is in requests (NVIDIA) or neurons (Cloudflare).

**b. One image per provider.** Use trivial prompts; these are checks, not art.

```bash
nimflux "a red apple on a wooden table" --preset draft -d /tmp/nimflux-check
nimflux "a red apple on a wooden table" --model cf-schnell -d /tmp/nimflux-check
```

Expected on stderr: a line like `1360x768 · klein3, steps 8, cfg 4.50, 6.0s` and `1024x1024 · cf-schnell, steps 4, 4.1s`, then the path of a real JPEG. **Open both files** — a JPEG that decodes to a grey box is not a pass.

If Cloudflare answers `Cloudflare's 10,000 free neurons for today are used up`, the account's free allocation is spent — by this tool or by anything else on that account, since the budget is per account and resets at 00:00 UTC. That is not an install problem: confirm that `nimflux models` now shows 0 for every `cf-` row, and re-check after 00:00 UTC. NVIDIA's `klein3` keeps working meanwhile.

**c. The Full-HD finish:**

```bash
nimflux "a lighthouse in a storm, cinematic" --fullhd -d /tmp/nimflux-check
```

The first run downloads ~67 MB of Real-ESRGAN weights (`nimflux fetch-model` does it explicitly). Expected: an extra `upscaled with onnx (DmlExecutionProvider)` / `(CPUExecutionProvider)` / `lanczos` line and a `-1920x1080.jpg` next to the raw render. Check the final file really is 1920×1080 and looks like the raw one, not a smear.

## 5. Everyday use

```bash
nimflux "cyberpunk samurai in neon rain" --fullhd
nimflux "album cover" --aspect 1:1 --width 2048 --height 2048
nimflux "phone wallpaper" --aspect 9:16 --width 1440
nimflux "gem explosion on blue" -n 4 --fullhd
nimflux batch prompts.txt --model cf-klein-4b --fullhd -d posters/
nimflux serve                    # local web UI on 127.0.0.1:8010
```

| Flag | Meaning |
| --- | --- |
| `--model KEY` | `klein3`, `cf-schnell`, `cf-klein-4b`, `cf-klein-9b`, `cf-flux-2-dev`, `cf-phoenix`, `cf-lucid` |
| `--aspect` / `--size` | Frame selection, NVIDIA only. Cloudflare models always answer 1024×1024 and say so. |
| `--preset draft\|good\|best` | 8/4.5, 24/5.0, 32/5.0 — NVIDIA only. |
| `--steps`, `--cfg` | Override; 24–32 steps and cfg 4.5–5.0 is the measured good range. |
| `--fullhd` | Finish at 1920×1080. `--width`/`--height` for anything else. |
| `--method auto\|onnx\|ncnn\|lanczos` | Upscaler choice; `auto` degrades gracefully. |
| `-d DIR` | Output folder, default `~/Pictures/nimflux`. |
| `--json` | One JSON object per image: `file`, `final`, `frame`, `model`, `provider`, `steps`, `seconds`. |

## 6. Quality rules that are not optional

1. **steps 24–32, cfg 4.5–5.0** on NVIDIA. The default `steps=4` gives a visible woven texture; this is the single biggest lever.
2. **Never send an over-cap frame.** Each side 512–1568 in steps of 16, and `width × height ≤ 1,062,400`. An oversized request does not error — it hangs. Let the tool choose the frame.
3. **`--fullhd` before any text is added.** Never send a file with lettering through the upscaler: it invents glyph edges and the text turns to mush. Generate art only, then set names, prices and domains as vector/PIL text over the finished 1920×1080 file.
4. **Cloudflare models are fixed at 1024×1024.** `--fullhd` still works (render, upscale, crop); `--aspect` does not.
5. **Do not bother with `negative_prompt`, `seed` or `scheduler`** on NVIDIA — ignored or rejected. Re-roll instead.
6. **Watch the safety filter.** Real named military units, gore and some colour words (`violet`) come back `CONTENT_FILTERED`. Rephrase ("armored futuristic soldier", "purple") instead of retrying the same prompt.

## 7. Models and daily budgets

| Key | Provider | Cost per image | Images/day, free plan |
| --- | --- | --- | --- |
| `klein3` | NVIDIA | 1 request | 10,000 |
| `cf-schnell` | Cloudflare | 57.6 neurons | ~173 |
| `cf-klein-4b` | Cloudflare | 125.7 | ~79 |
| `cf-klein-9b` | Cloudflare | 1363.6 | ~7 |
| `cf-phoenix` | Cloudflare | 2160 | ~4 |
| `cf-lucid` | Cloudflare | 2592 | ~3 |
| `cf-flux-2-dev` | Cloudflare | 6300 | ~1 |

`left today` is computed from a local ledger (`~/.cache/nimflux/usage.json`) because neither provider exposes a remaining-quota endpoint. It is exact for images made through nimflux; anything generated in the Cloudflare dashboard is invisible to it.

Budget one model before a batch — `cf-flux-2-dev` at one image a day will not finish a folder.

## 8. Known failures and what they mean

| Symptom | Cause | Fix |
| --- | --- | --- |
| `function ... not found for account` (404, NVIDIA) | The free key has only `flux-3-image-klein` provisioned. SDXL / FLUX.1 are not available on it. | Use `klein3`, or a paid NVIDIA subscription. |
| Request hangs, no reply | Frame over 1,062,400 px or a side off the 16-px grid. | Drop `--size`, let the tool pick. |
| `Cloudflare rejected the token (403)` | Token missing `Workers AI: Read`, or belongs to another account. | Recreate the token in the right account. |
| `bad request: ...` (400) from Cloudflare | The model got a field it does not accept. The six models do not share one request shape; let `cloudflare.py` build the body. | Do not hand-roll the HTTP call. |
| `rate limited (429)` | Per-minute limit, or the day's neurons are gone. | Wait a minute; if it persists, read the message — see the next row. |
| `Cloudflare's 10,000 free neurons for today are used up` | The account's allocation for the UTC day is spent, by this tool or anything else. | Use `klein3` until 00:00 UTC; `nimflux models` shows 0 for the `cf-` rows. |
| `nimflux: command not found` | Scripts dir not on PATH. | `python -c "from nimflux.cli import main; main()"` |
| Upscaled output looks smeared | Source was already soft, or `--method lanczos`. | Render at `best`, use the onnx method, and remember the finish is polish, not new detail. |

## 9. Rules for an agent working on someone else's machine

- **Never** put a key, token or account ID into the project folder, a git commit, a log file you keep, or a chat message. Environment or `~/.config/nimflux/` only.
- Ask before spending: a batch of 200 images on `cf-klein-9b` is a month of the free budget. Run `nimflux models` and say what it will cost before starting.
- Do not modify the quality presets to "make it faster" — they are measured, and `steps=4` is the defect this tool exists to avoid.
- Do not republish generated images if the output is going into something sold; see the licence section of the README (NVIDIA trial output and klein 9B are not cleared for commercial use; FLUX.1 schnell and FLUX.2 klein 4B are Apache-2.0).
- Report honestly: the path of each file, the model used, and any `filtered` / `error` line verbatim.

## 10. Definition of done

- [ ] `nimflux version` prints a version.
- [ ] `nimflux models` prints seven rows with non-zero `left today`.
- [ ] One NVIDIA image and one Cloudflare image exist, open, and look like the prompt.
- [ ] One `--fullhd` image exists at exactly 1920×1080.
- [ ] No credential exists anywhere inside the working copy (`git status` is clean, `grep -r nvapi` finds nothing).
- [ ] `nimflux models` shows the spend from the checks above (proves the ledger works).
