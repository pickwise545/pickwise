#!/usr/bin/env python3
"""Generate a short vertical demo video for a PickWise product.

Default backend: lifestyle AI image-to-video (person using the product in-space)
from the local manufacturer still, then Remotion composites 1080×1920 overlays
(captions, W×D×H, Budget/Mid/Premium badges, AI disclaimer).

Lifestyle providers: Agnes Video 2.5 Flash (AGNES_API_KEY) → HF Wan Space → HF LTX.

Other backends:
  remotion — Remotion still + Ken Burns only (no I2V)
  ffmpeg   — Pillow + ffmpeg Ken Burns fallback
  replicate — paid opt-in (avoid unless unavoidable)

Burns in: "AI-generated visualization — not real footage of this product."
Never queues Buffer — review first; use push_demo_to_buffer.py --approve later.

Usage:
  python3 agents/generate_demo_video.py --slug fridge-freezer-bins \\
    --product "OXO Good Grips Fridge Organization Bin"
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
AGENTS_DIR = Path(__file__).resolve().parent
if str(AGENTS_DIR) not in sys.path:
    sys.path.insert(0, str(AGENTS_DIR))
DATA_DIR = ROOT / "data"
PUBLIC_DIR = ROOT / "public"
OUT_ROOT = ROOT / "output" / "tiktok-demos"
DISCLAIMER = "AI-generated visualization — not real footage of this product."
W, H = 1080, 1920
DEFAULT_DURATION_SEC = 8
DEFAULT_FPS = 30

# Pinned Replicate model version (christophy/stable-video-diffusion) — opt-in only.
REPLICATE_SVD_VERSION = (
    "92a0c9a9cb1fd93ea0361d15e499dc879b35095077b2feed47315ccab4524036"
)


def require_ffmpeg() -> str:
    path = shutil.which("ffmpeg")
    if not path:
        print(
            "ffmpeg is required for the default local demo-video path.\n"
            "Install: sudo apt-get install -y ffmpeg\n"
            "GitHub Actions workflow already installs ffmpeg.",
            file=sys.stderr,
        )
        sys.exit(2)
    return path


def fail_missing_replicate() -> None:
    msg = """
--backend replicate was selected, but REPLICATE_API_TOKEN is not set.

Replicate is optional / paid. The default path needs no API key:

  npm run demo-video -- --slug fridge-freezer-bins --product "OXO Good Grips Fridge"

To use Replicate anyway:
  1. Token: https://replicate.com/account/api-tokens
  2. export REPLICATE_API_TOKEN=r8_...
  3. Or add GitHub Actions secret REPLICATE_API_TOKEN on pickwise545/pickwise
""".strip()
    print(msg, file=sys.stderr)
    sys.exit(2)


def load_guide(slug: str) -> dict:
    path = DATA_DIR / f"{slug}.json"
    if not path.exists():
        raise FileNotFoundError(f"No guide JSON at {path.relative_to(ROOT)}")
    return json.loads(path.read_text(encoding="utf-8"))


def pick_product(guide: dict, product_query: str | None) -> dict:
    products = list(guide.get("products") or [])
    if not products:
        raise RuntimeError(f"Guide {guide.get('slug')} has no products")
    if not product_query:
        for tier in ("mid", "premium", "budget"):
            for p in products:
                if p.get("price_tier") == tier and str(p.get("image") or "").strip():
                    return p
        for p in products:
            if str(p.get("image") or "").strip():
                return p
        return products[0]

    q = product_query.lower().strip()
    scored = []
    for p in products:
        blob = f"{p.get('brand', '')} {p.get('name', '')}".lower()
        score = sum(1 for token in q.split() if token and token in blob)
        if q in blob:
            score += 5
        scored.append((score, p))
    scored.sort(key=lambda x: x[0], reverse=True)
    if scored[0][0] <= 0:
        raise RuntimeError(
            f"No product matching {product_query!r} in {guide.get('slug')}. "
            f"Try one of: "
            + "; ".join(f"{p.get('brand')} {p.get('name')}" for p in products)
        )
    return scored[0][1]


def resolve_local_image(product: dict) -> Path:
    rel = str(product.get("image") or "").strip().lstrip("/")
    if not rel:
        raise RuntimeError(
            f"Product {product.get('brand')} {product.get('name')} has no local image. "
            "Run npm run fetch-images first (manufacturer stills only)."
        )
    path = PUBLIC_DIR / rel
    if not path.exists():
        raise FileNotFoundError(f"Missing local product image: {path}")
    return path


def load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    ]
    for path in candidates:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size=size)
            except OSError:
                continue
    return ImageFont.load_default()


def wrap_text(draw: ImageDraw.ImageDraw, text: str, font, max_width: int) -> list[str]:
    words = text.split()
    if not words:
        return []
    lines: list[str] = []
    current = words[0]
    for word in words[1:]:
        trial = f"{current} {word}"
        if draw.textlength(trial, font=font) <= max_width:
            current = trial
        else:
            lines.append(current)
            current = word
    lines.append(current)
    return lines


def prepare_vertical_still(src: Path, dest: Path, *, brand: str, name: str, fit_note: str) -> Path:
    """Compose a 1080×1920 branded still with product photo + caption blocks."""
    im = Image.open(src).convert("RGBA")
    # Soft linen → cool gray vertical wash (no purple / cream-AI defaults)
    canvas = Image.new("RGB", (W, H), (248, 250, 252))
    top = Image.new("RGB", (W, H // 2), (241, 245, 249))
    canvas.paste(top, (0, 0))

    max_w, max_h = int(W * 0.86), int(H * 0.48)
    ratio = min(max_w / im.width, max_h / im.height)
    nw, nh = max(1, int(im.width * ratio)), max(1, int(im.height * ratio))
    resized = im.resize((nw, nh), Image.Resampling.LANCZOS)
    x = (W - nw) // 2
    y = int(H * 0.16)
    canvas.paste(resized, (x, y), resized)

    draw = ImageDraw.Draw(canvas)
    title_font = load_font(52)
    body_font = load_font(34)
    small_font = load_font(26)

    # Brand / product title at top
    title = f"{brand} {name}".strip()
    title_lines = wrap_text(draw, title, title_font, W - 96)
    ty = 72
    for line in title_lines[:3]:
        tw = draw.textlength(line, font=title_font)
        draw.text(((W - tw) / 2, ty), line, fill=(15, 23, 42), font=title_font)
        ty += 60

    # Fit note under product
    note_y = y + nh + 48
    if fit_note:
        for line in wrap_text(draw, fit_note, body_font, W - 120)[:4]:
            tw = draw.textlength(line, font=body_font)
            draw.text(((W - tw) / 2, note_y), line, fill=(51, 65, 85), font=body_font)
            note_y += 42

    # Disclaimer strip near bottom
    disc_lines = wrap_text(draw, DISCLAIMER, small_font, W - 80)
    dy = H - 120 - (len(disc_lines) - 1) * 32
    # Dark translucent bar for readability
    bar_top = dy - 24
    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    od.rectangle((40, bar_top, W - 40, H - 48), fill=(15, 23, 42, 200))
    canvas = Image.alpha_composite(canvas.convert("RGBA"), overlay).convert("RGB")
    draw = ImageDraw.Draw(canvas)
    for line in disc_lines:
        tw = draw.textlength(line, font=small_font)
        draw.text(((W - tw) / 2, dy), line, fill=(248, 250, 252), font=small_font)
        dy += 32

    # PickWise wordmark
    mark = "PickWise"
    mw = draw.textlength(mark, font=body_font)
    draw.text(((W - mw) / 2, H - 48 - 36), mark, fill=(226, 232, 240), font=body_font)

    dest.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(dest, format="JPEG", quality=94, optimize=True)
    return dest


def build_local_ken_burns(
    still: Path,
    dest: Path,
    *,
    duration: float = DEFAULT_DURATION_SEC,
    fps: int = DEFAULT_FPS,
) -> Path:
    """ffmpeg zoompan Ken Burns → 1080×1920 H.264 MP4 (no API)."""
    require_ffmpeg()
    frames = max(1, int(duration * fps))
    # Slow zoom-in + slight upward drift; d=frames holds for the whole clip
    # z grows ~1.0 → ~1.18 over the clip
    z_expr = f"min(1.18,1+0.18*on/{frames})"
    x_expr = "iw/2-(iw/zoom/2)"
    y_expr = f"ih/2-(ih/zoom/2)-({frames}-on)*0.15"
    vf = (
        f"scale=1200:2133:force_original_aspect_ratio=increase,"
        f"crop=1200:2133,"
        f"zoompan=z='{z_expr}':x='{x_expr}':y='{y_expr}':"
        f"d={frames}:s=1080x1920:fps={fps},"
        f"format=yuv420p"
    )
    cmd = [
        "ffmpeg",
        "-y",
        "-loop",
        "1",
        "-i",
        str(still),
        "-vf",
        vf,
        "-t",
        str(duration),
        "-r",
        str(fps),
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        "-an",
        str(dest),
    ]
    print("+", " ".join(cmd))
    subprocess.run(cmd, check=True, cwd=ROOT)
    return dest


def burn_disclaimer_ffmpeg(src_mp4: Path, dest_mp4: Path) -> Path:
    """Re-encode with drawtext disclaimer (used when Remotion is unavailable)."""
    require_ffmpeg()
    text = DISCLAIMER.replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")
    # Cover-crop into 9:16 so landscape Agnes clips (post V25 transpose) fill
    # the frame instead of letterboxing into navy/cream bars.
    filter_complex = (
        f"scale=1080:1920:force_original_aspect_ratio=increase,"
        f"crop=1080:1920,"
        f"drawtext=text='{text}':fontsize=28:fontcolor=white:"
        f"borderw=3:bordercolor=black@0.65:x=(w-text_w)/2:y=h-140"
    )
    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        str(src_mp4),
        "-vf",
        filter_complex,
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        "-an",
        str(dest_mp4),
    ]
    print("+", " ".join(cmd))
    subprocess.run(cmd, check=True, cwd=ROOT)
    return dest_mp4


def replicate_headers(token: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "Prefer": "wait",
    }


def replicate_upload_file(token: str, path: Path) -> str:
    boundary = f"----PickWise{int(time.time())}"
    body = BytesIO()
    filename = path.name
    mime = "image/jpeg" if path.suffix.lower() in {".jpg", ".jpeg"} else "application/octet-stream"
    data = path.read_bytes()
    body.write(f"--{boundary}\r\n".encode())
    body.write(
        f'Content-Disposition: form-data; name="content"; filename="{filename}"\r\n'.encode()
    )
    body.write(f"Content-Type: {mime}\r\n\r\n".encode())
    body.write(data)
    body.write(f"\r\n--{boundary}--\r\n".encode())
    req = urllib.request.Request(
        "https://api.replicate.com/v1/files",
        data=body.getvalue(),
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": f"multipart/form-data; boundary={boundary}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Replicate file upload failed HTTP {exc.code}: {detail[:500]}") from exc

    urls = payload.get("urls") or {}
    for key in ("get", "url"):
        if urls.get(key):
            return str(urls[key])
    if payload.get("url"):
        return str(payload["url"])
    if payload.get("id"):
        return f"https://api.replicate.com/v1/files/{payload['id']}"
    raise RuntimeError(f"Unexpected Replicate file response: {json.dumps(payload)[:400]}")


def replicate_run_svd(token: str, image_url: str) -> str:
    payload = {
        "version": REPLICATE_SVD_VERSION,
        "input": {
            "input_image": image_url,
            "video_length": "14_frames_with_svd",
            "sizing_strategy": "maintain_aspect_ratio",
            "frames_per_second": 6,
            "motion_bucket_id": 40,
            "cond_aug": 0.02,
        },
    }
    req = urllib.request.Request(
        "https://api.replicate.com/v1/predictions",
        data=json.dumps(payload).encode("utf-8"),
        headers=replicate_headers(token),
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=180) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Replicate prediction failed HTTP {exc.code}: {detail[:600]}") from exc

    status = data.get("status")
    get_url = (data.get("urls") or {}).get("get") or f"https://api.replicate.com/v1/predictions/{data.get('id')}"
    for _ in range(60):
        if status == "succeeded":
            output = data.get("output")
            if isinstance(output, list) and output:
                return str(output[0])
            if isinstance(output, str) and output.startswith("http"):
                return output
            raise RuntimeError(f"SVD succeeded but no video URL in output: {output!r}")
        if status in {"failed", "canceled"}:
            raise RuntimeError(f"Replicate SVD {status}: {data.get('error')}")
        time.sleep(5)
        req = urllib.request.Request(
            get_url,
            headers={"Authorization": f"Bearer {token}"},
            method="GET",
        )
        with urllib.request.urlopen(req, timeout=60) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        status = data.get("status")
        print(f"  Replicate status: {status}")
    raise RuntimeError("Timed out waiting for Replicate SVD prediction")


def download_file(url: str, dest: Path) -> Path:
    req = urllib.request.Request(url, method="GET")
    with urllib.request.urlopen(req, timeout=180) as resp:
        dest.write_bytes(resp.read())
    return dest


def build_caption(guide: dict, product: dict) -> str:
    brand = product.get("brand", "")
    name = product.get("name", "")
    dims = product.get("dimensions") or {}
    fit = dims.get("notes") or guide.get("fit_notes") or ""
    lines = [
        f"{brand} {name} — PickWise AI demo",
        "",
        DISCLAIMER,
        "",
        guide.get("subtitle") or guide.get("title") or "",
        "",
        f"Fit note: {fit}" if fit else "",
        "",
        "#PickWise #BuyingGuides #ProductSpecs #EverydayGear #AIDemo #HomeOrganization",
        "",
        "Follow @pickwise545 for more spec-checked buying guides.",
        "",
        "# Affiliate / paid disclosures — omit from post until approved:",
        "# #ad",
        "# #affiliate",
        "# PickWise may earn a commission from qualifying retailer links.",
    ]
    cleaned: list[str] = []
    for line in lines:
        if line == "" and cleaned and cleaned[-1] == "":
            continue
        cleaned.append(line)
    return "\n".join(cleaned).strip() + "\n"


def build_voiceover_script(guide: dict, product: dict) -> str:
    """Product-led speech only — no spoken AI disclaimer (on-screen + caption keep it).

    Full product meaning (tier / dims / fit / best-for). Video is freeze-padded
    to the VO length in mux_voiceover — do not shorten this for clip timing.
    """
    brand = str(product.get("brand") or "").strip()
    name = str(product.get("name") or "").strip()
    short_name = name.split("(")[0].strip() or name
    dims = product.get("dimensions") or {}
    tier = str(product.get("price_tier") or "").strip().lower()
    tier_s = {"budget": "Budget", "mid": "Mid", "premium": "Premium"}.get(tier, "")
    fit = str(dims.get("notes") or guide.get("fit_notes") or "").strip()
    best = str(product.get("best_for") or "").strip()
    bits = [f"{brand} {short_name}".strip()]
    if tier_s:
        bits.append(f"{tier_s} tier")
    w, d, h = dims.get("width_in"), dims.get("depth_in"), dims.get("height_in")
    dim_parts = []
    if w is not None:
        dim_parts.append(f"{w} inches wide")
    if d is not None:
        dim_parts.append(f"{d} deep")
    if h is not None:
        dim_parts.append(f"{h} high")
    if dim_parts:
        bits.append(", ".join(dim_parts))
    if fit:
        bits.append(fit.rstrip("."))
    if best:
        bits.append(f"Best for {best.rstrip('.')}")
    return ". ".join(bits) + "."


def resolve_backend(cli_backend: str | None) -> str:
    raw = (
        cli_backend or os.environ.get("DEMO_VIDEO_BACKEND", "") or "lifestyle"
    ).strip().lower()
    if raw in {"lifestyle", "i2v", "agnes", "hf"}:
        return "lifestyle"
    if raw in {"remotion", "react"}:
        return "remotion"
    if raw in {"local", "ffmpeg", "kenburns", "ken-burns"}:
        return "ffmpeg"
    if raw in {"replicate", "svd"}:
        return "replicate"
    raise SystemExit(
        f"Unknown backend {raw!r}. Use 'lifestyle' (default), 'remotion', "
        "'ffmpeg', or 'replicate'."
    )


def remotion_dir() -> Path:
    return ROOT / "remotion"


def probe_duration_sec(path: Path) -> float:
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(path),
    ]
    out = subprocess.check_output(cmd, text=True).strip()
    try:
        return max(1.0, float(out))
    except ValueError:
        return 4.0


def stage_lifestyle_clip_for_remotion(lifestyle_clip: Path, *, slug: str) -> str:
    """Copy clip into site public/ so Remotion staticFile can serve it.

    remotion.config.ts sets publicDir to ../public. Absolute disk paths are
    requested as http://localhost:3000/absolute/path and 404.
    """
    public_clips = ROOT / "public" / "demo-clips"
    public_clips.mkdir(parents=True, exist_ok=True)
    safe = "".join(c if c.isalnum() or c in "-_" else "-" for c in slug).strip("-") or "demo"
    dest = public_clips / f"{safe}-lifestyle.mp4"
    if lifestyle_clip.resolve() != dest.resolve():
        shutil.copyfile(lifestyle_clip, dest)
    rel = f"demo-clips/{dest.name}"
    print(f"Staged lifestyle clip for Remotion staticFile → public/{rel}")
    return rel


def build_remotion_props(
    guide: dict,
    product: dict,
    image_rel: str,
    *,
    lifestyle_clip: Path | None = None,
    slug: str | None = None,
) -> dict:
    dims = product.get("dimensions") or {}
    tier = str(product.get("price_tier") or "mid").strip().lower()
    if tier not in {"budget", "mid", "premium"}:
        tier = "mid"
    fit = str(dims.get("notes") or guide.get("fit_notes") or "")
    duration_frames = 240
    clip_src = ""
    if lifestyle_clip and lifestyle_clip.exists():
        clip_src = stage_lifestyle_clip_for_remotion(
            lifestyle_clip, slug=slug or guide.get("slug") or "demo"
        )
        # Cap at 30s so Remotion chrome can cover a full product-led VO when
        # the lifestyle clip is short; mux_voiceover also freeze-pads as needed.
        duration_frames = max(60, min(900, int(round(probe_duration_sec(lifestyle_clip) * 30))))
    return {
        "brand": str(product.get("brand") or ""),
        "name": str(product.get("name") or ""),
        "priceTier": tier,
        "widthIn": dims.get("width_in"),
        "depthIn": dims.get("depth_in"),
        "heightIn": dims.get("height_in"),
        "fitNote": fit,
        "imageSrc": image_rel.lstrip("/"),
        "guideTitle": str(guide.get("title") or guide.get("subtitle") or ""),
        "disclaimer": DISCLAIMER,
        "lifestyleClipSrc": clip_src,
        "durationInFrames": duration_frames,
    }


def ensure_remotion_deps() -> None:
    pkg = remotion_dir() / "node_modules" / "remotion"
    if pkg.exists():
        return
    print("Installing Remotion dependencies in remotion/ …")
    subprocess.run(
        ["npm", "install", "--no-fund", "--no-audit"],
        check=True,
        cwd=remotion_dir(),
    )


def build_remotion_demo(props: dict, dest: Path) -> Path:
    """Headless Remotion render → 1080×1920 MP4. Raises on failure."""
    ensure_remotion_deps()
    require_ffmpeg()  # Remotion shells out to ffmpeg for encoding
    dest.parent.mkdir(parents=True, exist_ok=True)
    props_path = dest.parent / "remotion-props.json"
    props_path.write_text(json.dumps(props, indent=2), encoding="utf-8")
    cmd = [
        "npx",
        "--no-install",
        "remotion",
        "render",
        "src/index.ts",
        "ProductDemo",
        str(dest.resolve()),
        f"--props={props_path.resolve()}",
        "--log=info",
    ]
    print("+", " ".join(cmd))
    subprocess.run(cmd, check=True, cwd=remotion_dir())
    if not dest.exists() or dest.stat().st_size < 1000:
        raise RuntimeError(f"Remotion render produced no usable file at {dest}")
    return dest


def generate(slug: str, product_query: str | None, backend: str) -> Path:
    # Import lifestyle helpers lazily so remotion/ffmpeg paths stay light.
    from lifestyle_i2v import generate_lifestyle_clip

    guide = load_guide(slug)
    product = pick_product(guide, product_query)
    src_image = resolve_local_image(product)
    brand = str(product.get("brand") or "")
    name = str(product.get("name") or "")
    dims = product.get("dimensions") or {}
    fit = str(dims.get("notes") or guide.get("fit_notes") or "")
    image_rel = str(product.get("image") or "").strip().lstrip("/")

    print(f"Backend: {backend}")
    print(f"Product: {brand} {name}")
    print(f"Reference still: {src_image.relative_to(ROOT)}")

    out_dir = OUT_ROOT / slug
    out_dir.mkdir(parents=True, exist_ok=True)
    final = out_dir / "demo.mp4"
    meta_path = out_dir / "lifestyle-meta.json"

    if backend == "lifestyle":
        from lifestyle_i2v import generate_edge_tts, mux_voiceover

        raw = out_dir / "lifestyle-raw.mp4"
        # Prefer Agnes composite still for HF/I2V when present (better keyframe).
        lifestyle_still = out_dir / "lifestyle-still.jpg"
        i2v_image = (
            lifestyle_still
            if lifestyle_still.exists() and lifestyle_still.stat().st_size > 1000
            else src_image
        )
        prefer = (
            os.environ.get("DEMO_LIFESTYLE_PROVIDER", "").strip().lower() or "auto"
        )
        if prefer not in {"auto", "agnes", "hf"}:
            prefer = "auto"
        clip, provider, prompt = generate_lifestyle_clip(
            guide=guide,
            product=product,
            local_image=i2v_image,
            dest=raw,
            prefer=prefer,
        )
        # Agnes path already writes lifestyle-meta.json; refresh summary fields.
        existing = {}
        if meta_path.exists():
            try:
                existing = json.loads(meta_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                existing = {}
        existing.update(
            {
                "provider": provider,
                "prompt": prompt,
                "source_image": image_rel,
                "raw_clip": str(clip.relative_to(ROOT)),
            }
        )
        meta_path.write_text(json.dumps(existing, indent=2) + "\n", encoding="utf-8")
        print(f"Lifestyle provider: {provider}")
        props = build_remotion_props(
            guide, product, image_rel, lifestyle_clip=clip, slug=slug
        )
        silent = out_dir / "demo-silent.mp4"
        try:
            build_remotion_demo(props, silent)
        except Exception as exc:  # noqa: BLE001
            print(
                f"Remotion composite failed ({exc}); "
                "falling back to scaled lifestyle clip + ffmpeg disclaimer…",
                file=sys.stderr,
            )
            burn_disclaimer_ffmpeg(clip, silent)
        # Caption keeps AI disclosure for posting; VO is product-led only.
        caption_draft = build_caption(guide, product)
        (out_dir / "caption.txt").write_text(caption_draft, encoding="utf-8")
        voice = out_dir / "voiceover.mp3"
        try:
            generate_edge_tts(build_voiceover_script(guide, product), voice)
            mux_voiceover(silent, voice, final)
        except Exception as exc:  # noqa: BLE001
            print(f"edge-tts/mux failed ({exc}); shipping silent composite", file=sys.stderr)
            shutil.copyfile(silent, final)
    elif backend == "remotion":
        props = build_remotion_props(guide, product, image_rel)
        try:
            build_remotion_demo(props, final)
        except Exception as exc:  # noqa: BLE001
            print(f"Remotion render failed ({exc}); falling back to ffmpeg Ken Burns…", file=sys.stderr)
            still = out_dir / "reference-1080x1920.jpg"
            prepare_vertical_still(src_image, still, brand=brand, name=name, fit_note=fit)
            build_local_ken_burns(still, final)
    elif backend == "ffmpeg":
        still = out_dir / "reference-1080x1920.jpg"
        prepare_vertical_still(src_image, still, brand=brand, name=name, fit_note=fit)
        print(f"Prepared vertical still → {still.relative_to(ROOT)}")
        build_local_ken_burns(still, final)
    else:
        still = out_dir / "reference-1080x1920.jpg"
        prepare_vertical_still(src_image, still, brand=brand, name=name, fit_note=fit)
        token = os.environ.get("REPLICATE_API_TOKEN", "").strip() or os.environ.get(
            "REPLICATE_API_KEY", ""
        ).strip()
        if not token:
            fail_missing_replicate()
        print("Uploading still to Replicate…")
        image_url = replicate_upload_file(token, still)
        print(f"  file URL: {image_url[:120]}")
        print("Running Stable Video Diffusion…")
        video_url = replicate_run_svd(token, image_url)
        print(f"  video URL: {video_url[:120]}")
        raw = out_dir / "demo-raw.mp4"
        download_file(video_url, raw)
        burn_disclaimer_ffmpeg(raw, final)

    caption_path = out_dir / "caption.txt"
    caption_path.write_text(build_caption(guide, product), encoding="utf-8")
    print(f"Wrote {final.relative_to(ROOT)} ({final.stat().st_size} bytes)")
    print(f"Wrote {caption_path.relative_to(ROOT)}")
    print("Review only — do not Buffer until Richard approves.")
    return final


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--slug", required=True, help="Guide slug under data/<slug>.json")
    parser.add_argument(
        "--product",
        default="",
        help="Optional brand/name substring to select a product",
    )
    parser.add_argument(
        "--backend",
        default="",
        help="lifestyle (default), remotion, ffmpeg, or replicate (paid)",
    )
    args = parser.parse_args()
    backend = resolve_backend(args.backend or None)
    try:
        generate(args.slug.strip(), args.product.strip() or None, backend)
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001
        print(f"Demo video generation failed: {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
