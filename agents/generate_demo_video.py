#!/usr/bin/env python3
"""Generate a short vertical AI demo video for a PickWise product.

Primary video API: Replicate Stable Video Diffusion
  env: REPLICATE_API_TOKEN
  model: christophy/stable-video-diffusion (image → short MP4)

Optional future keys (documented; not required for the SVD path):
  RUNWAY_API_KEY — reserved for Runway image-to-video if we add a second backend

Uses the local manufacturer still under public/images/products/ (never retailer CDNs).
Burns in: "AI-generated visualization — not real footage of this product."

Usage:
  python3 agents/generate_demo_video.py --slug fridge-freezer-bins \\
    --product "OXO Good Grips Fridge Organization Bin"
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from io import BytesIO
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
PUBLIC_DIR = ROOT / "public"
OUT_ROOT = ROOT / "output" / "tiktok-demos"
DISCLAIMER = "AI-generated visualization — not real footage of this product."
W, H = 1080, 1920

# Pinned Replicate model version (christophy/stable-video-diffusion).
REPLICATE_SVD_VERSION = (
    "92a0c9a9cb1fd93ea0361d15e499dc879b35095077b2feed47315ccab4524036"
)


def fail_missing_video_api() -> None:
    msg = """
Missing video-generation API credentials.

PickWise demo videos use Replicate Stable Video Diffusion (image → short MP4).

Setup:
  1. Create a token at https://replicate.com/account/api-tokens
  2. Export locally:
       export REPLICATE_API_TOKEN=r8_...
  3. For GitHub Actions / scheduled Mon–Fri demos, add repository secret:
       Name:  REPLICATE_API_TOKEN
       Repo:  pickwise545/pickwise
       (Settings → Secrets and variables → Actions → New repository secret)

Optional (not used by the default path yet):
  RUNWAY_API_KEY — reserved if we add a Runway backend later

Then re-run:
  npm run demo-video -- --slug fridge-freezer-bins --product "OXO Good Grips Fridge"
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
        # Prefer mid-tier with a local image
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


def prepare_vertical_still(src: Path, dest: Path) -> Path:
    """Pad the manufacturer still into a 1080×1920 linen frame for SVD + TikTok."""
    im = Image.open(src).convert("RGBA")
    canvas = Image.new("RGB", (W, H), (255, 252, 248))
    # Keep product dominant in the upper-mid safe zone
    max_w, max_h = int(W * 0.86), int(H * 0.55)
    ratio = min(max_w / im.width, max_h / im.height)
    nw, nh = max(1, int(im.width * ratio)), max(1, int(im.height * ratio))
    resized = im.resize((nw, nh), Image.Resampling.LANCZOS)
    x = (W - nw) // 2
    y = int(H * 0.18)
    canvas.paste(resized, (x, y), resized)
    dest.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(dest, format="JPEG", quality=92, optimize=True)
    return dest


def replicate_headers(token: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "Prefer": "wait",
    }


def replicate_upload_file(token: str, path: Path) -> str:
    """Upload a local file to Replicate Files API; return a usable URL/URI."""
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

    # Prefer urls.get; fall back to common fields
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
    """Start SVD prediction and return the output video URL."""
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

    # Prefer wait response; otherwise poll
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


def burn_disclaimer(src_mp4: Path, dest_mp4: Path) -> Path:
    """Scale/pad to 1080×1920 and burn the AI disclaimer with ffmpeg."""
    # Escape for drawtext
    text = DISCLAIMER.replace(":", "\\:").replace("'", "\\'")
    filter_complex = (
        f"scale=1080:1920:force_original_aspect_ratio=decrease,"
        f"pad=1080:1920:(ow-iw)/2:(oh-ih)/2:color=0xfffcf8,"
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
    # Drop empty lines created by optional fit note
    cleaned: list[str] = []
    for line in lines:
        if line == "" and cleaned and cleaned[-1] == "":
            continue
        cleaned.append(line)
    return "\n".join(cleaned).strip() + "\n"


def generate(slug: str, product_query: str | None) -> Path:
    token = os.environ.get("REPLICATE_API_TOKEN", "").strip() or os.environ.get(
        "REPLICATE_API_KEY", ""
    ).strip()
    if not token:
        fail_missing_video_api()

    guide = load_guide(slug)
    product = pick_product(guide, product_query)
    src_image = resolve_local_image(product)
    print(f"Product: {product.get('brand')} {product.get('name')}")
    print(f"Reference still: {src_image.relative_to(ROOT)}")

    out_dir = OUT_ROOT / slug
    out_dir.mkdir(parents=True, exist_ok=True)
    still = out_dir / "reference-1080x1920.jpg"
    prepare_vertical_still(src_image, still)
    print(f"Prepared vertical still → {still.relative_to(ROOT)}")

    print("Uploading still to Replicate…")
    image_url = replicate_upload_file(token, still)
    print(f"  file URL: {image_url[:120]}")
    print("Running Stable Video Diffusion…")
    video_url = replicate_run_svd(token, image_url)
    print(f"  video URL: {video_url[:120]}")

    raw = out_dir / "demo-raw.mp4"
    download_file(video_url, raw)
    final = out_dir / "demo.mp4"
    burn_disclaimer(raw, final)
    caption_path = out_dir / "caption.txt"
    caption_path.write_text(build_caption(guide, product), encoding="utf-8")
    print(f"Wrote {final.relative_to(ROOT)}")
    print(f"Wrote {caption_path.relative_to(ROOT)}")
    return final


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--slug", required=True, help="Guide slug under data/<slug>.json")
    parser.add_argument(
        "--product",
        default="",
        help="Optional brand/name substring to select a product",
    )
    args = parser.parse_args()
    try:
        generate(args.slug.strip(), args.product.strip() or None)
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001
        print(f"Demo video generation failed: {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
