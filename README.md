# nimflux

**Free text-to-image that actually looks good, finished at true 1920×1080.**

FLUX on NVIDIA's free API, with the settings that were measured to work instead of the defaults that were shipped. One command, no GPU needed for the render, no account beyond a free API key.

```bash
nimflux "a lone lighthouse in a storm, cinematic, volumetric light, 35mm" --fullhd
```

```
1360x768, steps 32, cfg 5.00, 11.8s
upscaled with onnx (DmlExecutionProvider)
→ ~/Pictures/nimflux/20261205-144514-a-lone-lighthouse-1920x1080.jpg
```

![four images made with nimflux at 1920x1080](docs/showcase.jpg)

<sub>Every frame above: 1360×768 render, Real-ESRGAN x4, cropped and exported at 1920×1080.</sub>

## Why another FLUX wrapper

The free NVIDIA endpoint is generous — 40 requests/min, 10,000/day — but its defaults are tuned for latency, not for looking good, and its limits are documented nowhere obvious. Every wrapper I found sends `steps=4` and gets a soft, woven-canvas-looking image, or asks for a size the endpoint silently refuses to answer.

Everything in this tool comes from measurement on the live endpoint:

| What | Why it matters |
| --- | --- |
| `steps` 24–32 | The single biggest lever. 4 gives a visible woven texture, 8 is clean but soft, 16 is good, 24–32 is best, above 32 adds almost nothing. Default here: **32**. |
| `cfg_scale` 4.5–5.0 | The prompt holds without colours blooming. Above ~7 highlights blow out; below 4 the model drifts. Default: **5.0**. |
| Largest legal frame | Each side must be 512–1568 in steps of 16, and the whole image must stay at or under **1,062,400 px**. |
| 1360×768 for 16:9 | Not 1376×768. 1360×768 is 1.7708:1 — the ideal 1080p source, needing an 8-pixel crop instead of a 2% stretch — and it is 13% more pixels than the exactly-16:9 1280×720. |
| `negative_prompt` | Accepted and **ignored**. A red apple stays red with "red, apple, fruit" negated. Don't waste tokens on it. |
| `seed`, `scheduler` | Rejected (`extra_forbidden`). A render cannot be reproduced exactly — re-roll instead. |
| Over-cap requests | They do not return a 4xx. They **hang**. This tool never sends one. |

## Prior art, and why this exists

Sixteen open-source projects that touch NVIDIA NIM image generation were found and read (Geragera, xiaoqianran/nvidia-nim-flux, NIMGEN, nvidia-nim-mcp, nova-ops-nim-mcp, nvidia-media-mcp, HalimLabs3, CAPI, neuroforge, Hermes' NIM plugin, and others). Every one is a transport wrapper: prompt in, JPEG out. None of them:

- checks the **product** of width × height, so several accept 1344×1344 (1.8 MP) and then hang, because the endpoint does not return an error for an oversized request;
- derives the frame from the aspect ratio — you pick from a hard-coded list, or nothing is sent at all;
- clamps steps into a range that was actually tested for quality;
- has any upscaler or a 1920×1080 export.

On the other side of the gap, `imaginAIry` can do `-w 1920 -h 1080 --upscale` in one command, and ComfyUI can be wired to do it — but both run a diffusion model on your own GPU with multi-gigabyte downloads, not a free hosted API. AI Horde is free and has server-side upscalers, but caps out below 1080p and no client crops to an exact frame. Tensor.art is the closest website (FLUX + 4× upscale, free daily credits), and it is a website: no batch, no script, no reproducibility.

nimflux is the missing glue, and it is small on purpose.

## Install

```bash
pip install git+https://github.com/gitsatra/nimflux      # core: no dependencies at all
pip install "git+https://github.com/gitsatra/nimflux[upscale]"   # + the Full HD finish
```

On Windows, for a GPU finish, use `onnxruntime-directml` instead of `onnxruntime`:

```bash
pip install pillow numpy onnxruntime-directml
```

Get a free key at [build.nvidia.com](https://build.nvidia.com) — it starts with `nvapi-`:

```bash
export NVAPI_KEY=nvapi-...                 # or
mkdir -p ~/.config/nimflux && echo nvapi-... > ~/.config/nimflux/key
```

## Usage

```bash
# the default: 16:9, best quality, original size
nimflux "a red fox sitting in fresh snow at dawn, 85mm"

# Full HD, ready to publish
nimflux "cyberpunk samurai in neon rain" --fullhd

# a specific shape
nimflux "album cover" --aspect 1:1 --fullhd --width 2048 --height 2048
nimflux "phone wallpaper" --aspect 9:16 --width 1440

# four variations of one idea
nimflux "gem explosion on blue" -n 4 --fullhd

# a folder full of ideas
nimflux batch prompts.txt --fullhd -d posters/

# the local web UI
nimflux serve            # http://127.0.0.1:8010
```

| Flag | Meaning |
| --- | --- |
| `--aspect 16:9` | Any `w:h` or a number like `1.85`. The frame is chosen for you. |
| `--size 1024x1024` | An exact frame; validated against the endpoint limits before sending. |
| `--preset draft\|good\|best` | `8/4.5`, `24/5.0`, `32/5.0`. |
| `--steps`, `--cfg` | Override the preset. |
| `--fullhd` | Finish at 1920×1080. |
| `--width`, `--height` | Finish at another size; implies upscaling. |
| `--method auto\|onnx\|ncnn\|lanczos` | How to upscale. `auto` tries the GPU, then an ncnn binary on PATH, then plain Lanczos. |
| `-d DIR` | Output folder (default `~/Pictures/nimflux`). |
| `--json` | Machine-readable result. |

`nimflux sizes` prints every aspect with the frame this tool chooses for it. `nimflux fetch-model` downloads the 67 MB Real-ESRGAN weights once.

## How the Full HD finish works

The endpoint cannot output 1920 pixels of anything — 1376×768 is already past its pixel cap. So the tool renders at the largest legal frame, then:

1. **Real-ESRGAN x4** on the local GPU (onnxruntime DirectML / CoreML / CUDA), tiled at 256 px with overlap, ~20 s for a 1360×768 source.
2. **Center-crop to the target aspect** — a few pixels, because the frame was chosen for that.
3. **Resample to exactly 1920×1080** and save JPEG q93, sRGB, no chroma subsampling.

Be clear about what this is: at ~1.4×, Real-ESRGAN does **not** recover detail that was never rendered (it measures 26.5 dB PSNR against 30.0 dB for a plain Lanczos resize). It removes softness and aliasing, which is what makes the file look expensive at 100% — polish, not resolution. If you need true native 1920, generate it at a provider that allows it.

**Never let any AI upscaler touch text.** Every super-resolution model invents glyph edges, so generated lettering comes out garbled. Generate the art only, then set names, prices and logos as vector over it — the web UI's "Full HD finish" plus an SVG overlay at exactly 1920×1080 is the right shape for a poster.

## Notes and limits

- The safety filter is real. Named real military units and gore get `CONTENT_FILTERED`; "armored futuristic soldier" passes. The tool says so instead of crashing.
- The free tier is 40 requests/min and 10,000/day. A batch of 100 prompts takes a few minutes per hundred and no money.
- `nimflux serve` binds to `127.0.0.1`. Only use `--host 0.0.0.0` on a network you trust — anyone who reaches it spends your daily quota.
- No local diffusion model, no VRAM needed to render: this works on a laptop with 4 GB of RAM. The upscaler is the only optional GPU part and it degrades to Lanczos without complaint.

## Licence — read this before you sell the output

The code is MIT. The **images** are governed by two layers, and they are stricter than most wrappers admit. This is what the primary sources say (checked 2026-12-05); it is not legal advice.

**1. NVIDIA's free API is a trial.** The [NVIDIA API Trial Terms of Service](https://assets.ngc.nvidia.com/products/api-catalog/legal/NVIDIA%20API%20Trial%20Terms%20of%20Service.pdf) (v. 2025-09-19) grant access "for limited trial purposes only and without use of the API Service or Generated Content in production" (§1.2, §1.4), and §4.2 says you may not "sell, rent, sublicense, transfer or distribute or make available to others any portion of the API Service or Generated Content" without a subscription. You own the output (§6.3), but producing client work, store art or a hosted service with the free tier is outside the grant. A paid NVIDIA subscription changes this.

**2. The model has its own licence, and it is not Apache-2.0.** `flux-3-image-klein` ships under the [FLUX Kommunity License v1.0](https://huggingface.co/black-forest-labs/flux-3-image-klein/blob/main/LICENSE.md): non-commercial, **plus** commercial use of outputs by a "Qualifying User" — you and your affiliates under **US$5M** gross annual revenue. Above that, a commercial licence from Black Forest Labs is required. By contrast FLUX.1 [schnell] and FLUX.2 klein 4B are Apache-2.0, and FLUX.2 klein 9B is under a non-commercial licence whose own clauses contradict each other on outputs — treat it as unresolved.

**3. Real-ESRGAN is BSD-3-Clause**, so the upscale step adds no restriction.

Practical reading: publishing this tool is fine — it is your code and it ships no images. Running a public service that hands NIM images to other people is not, and neither is putting free-tier output in a paid product. If the output is going into something you sell, either generate with an Apache-2.0 model (FLUX.1 schnell / FLUX.2 klein 4B) or hold the right licence.

## Tests

```bash
pip install -e ".[dev]" && pytest
```
