#!/usr/bin/env python3
"""$0 TikTok avatar review cut: Agnes host + product-in-space. Never Buffer.

Tries Agnes Video 2.5 Flash reference mode (host still + speech audio) for a
talking presenter. If that fails or does not lip-sync, falls back to a still
host picture-in-picture with edge-tts. Review only.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "agents"))

from lifestyle_i2v import (  # noqa: E402
    AGNES_BASE,
    AGNES_IMAGE_MODEL,
    AGNES_VIDEO_MODEL,
    _download,
    _http_json,
    generate_edge_tts,
)

OUT = ROOT / "output" / "tiktok-avatar" / "fridge-freezer-bins"
HOST_PROMPT = (
    "Photorealistic head-and-shoulders portrait of a fictional adult kitchen "
    "editor, not a celebrity, looking at camera, mouth slightly open as if "
    "about to speak, natural skin texture, simple sage-green crewneck, soft "
    "daylight, warm kitchen softly blurred behind, no text, no logo, no watermark."
)
DISCLAIMER = "AI-generated visualization — not real footage of this product."
CTA = "Full comparison on PickWise"


def build_voiceover_script(guide: dict, product: dict) -> str:
    """Product-led speech; no spoken AI line."""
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


def _token() -> str:
    token = os.environ.get("AGNES_API_KEY", "").strip()
    if not token:
        raise SystemExit("AGNES_API_KEY is required")
    return token


def agnes_text_image(prompt: str, dest: Path) -> str:
    status, data = _http_json(
        f"{AGNES_BASE}/images/generations",
        headers={
            "Authorization": f"Bearer {_token()}",
            "Content-Type": "application/json",
        },
        payload={
            "model": AGNES_IMAGE_MODEL,
            "prompt": prompt,
            "size": "2K",
            "ratio": "1:1",
            "extra_body": {"response_format": "url"},
        },
        timeout=360,
    )
    if status not in (200, 201) or not isinstance(data, dict):
        raise RuntimeError(f"Agnes host image failed HTTP {status}: {data}")
    items = data.get("data") or []
    if not items:
        raise RuntimeError(f"Agnes host image empty: {data}")
    url = items[0].get("url") or ""
    if url:
        _download(url, dest)
        return url
    b64 = items[0].get("b64_json")
    if b64:
        import base64

        dest.write_bytes(base64.b64decode(b64))
        return ""
    raise RuntimeError(f"Agnes host image missing url: {items[0]}")


def agnes_talking_clip(*, image_url: str, audio_url: str, dest: Path) -> Path:
    prompt = (
        "Use the person in <Picture 1> as the exact identity. "
        "The host speaks the words in <Audio 1> to camera with natural lip sync, "
        "subtle head motion, same face, same clothing, no extra people, no text."
    )
    payload = {
        "model": AGNES_VIDEO_MODEL,
        "prompt": prompt,
        "seconds": "12",
        "mode": "reference",
        "size": "720P",
        "aspect_ratio": "1:1",
        "n": 1,
        "images": [image_url],
        "audios": [audio_url],
    }
    video_id = None
    last = None
    for attempt in range(1, 31):
        print(f"Agnes talking-head create attempt={attempt}")
        status, data = _http_json(
            f"{AGNES_BASE}/videos",
            headers={
                "Authorization": f"Bearer {_token()}",
                "Content-Type": "application/json",
            },
            payload=payload,
            timeout=120,
        )
        last = data
        if status in (200, 201) and isinstance(data, dict):
            video_id = data.get("video_id") or data.get("id")
            if video_id:
                break
        text = json.dumps(data) if not isinstance(data, str) else data
        if status == 503 or "queue" in text.lower():
            time.sleep(30 + min(30, attempt))
            continue
        raise RuntimeError(f"Agnes talking-head create failed HTTP {status}: {data}")
    if not video_id:
        raise RuntimeError(f"Agnes talking-head queue exhausted: {last}")
    print(f"  video_id={video_id}")
    poll = (
        "https://apihub.agnes-ai.com/agnesapi"
        f"?video_id={video_id}&model_name={AGNES_VIDEO_MODEL}"
    )
    for i in range(240):
        time.sleep(2 if i else 1)
        st, body = _http_json(
            poll,
            method="GET",
            headers={"Authorization": f"Bearer {_token()}"},
            timeout=60,
        )
        if st != 200 or not isinstance(body, dict):
            print(f"  poll HTTP {st}: {body}")
            continue
        status_s = str(body.get("status") or "").lower()
        print(f"  status={status_s} progress={body.get('progress')}")
        if status_s == "completed":
            url = body.get("url")
            if not url:
                raise RuntimeError(f"completed without url: {body}")
            _download(url, dest)
            return dest
        if status_s in {"failed", "error", "canceled", "cancelled"}:
            raise RuntimeError(f"Agnes talking-head failed: {body.get('error') or body}")
    raise RuntimeError("Timed out waiting for Agnes talking-head")


def probe_duration(path: Path) -> float:
    out = subprocess.check_output(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(path),
        ],
        text=True,
    ).strip()
    return max(1.0, float(out))


def composite(
    *,
    product: Path,
    host_video: Path | None,
    host_still: Path,
    voice: Path,
    dest: Path,
) -> Path:
    dur = probe_duration(voice) + 1.5
    font = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
    fontb = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
    host_is_video = bool(host_video and host_video.exists())
    filt = (
        "[0:v]scale=1080:1920:force_original_aspect_ratio=increase,"
        "crop=1080:1920,setsar=1[bg];"
        "[1:v]scale=340:340:force_original_aspect_ratio=increase,"
        "crop=340:340,setsar=1[host];"
        "[bg][host]overlay=W-w-40:220[tmp];"
        f"[tmp]drawtext=fontfile={fontb}:text='PICKWISE':x=48:y=56:"
        "fontsize=28:fontcolor=white:shadowcolor=black:shadowx=2:shadowy=2,"
        f"drawtext=fontfile={fontb}:text='OXO 8 x 14 fridge bin':x=48:y=100:"
        "fontsize=42:fontcolor=white:shadowcolor=black:shadowx=2:shadowy=2,"
        f"drawtext=fontfile={font}:text='Mid   W 8 in   D 14.8 in   H 3 in':"
        "x=48:y=160:fontsize=28:fontcolor=white:shadowcolor=black:shadowx=2:shadowy=2,"
        f"drawtext=fontfile={fontb}:text='{CTA}':x=48:y=1680:"
        "fontsize=34:fontcolor=white:shadowcolor=black:shadowx=2:shadowy=2,"
        f"drawtext=fontfile={font}:text='{DISCLAIMER}':x=48:y=1740:"
        "fontsize=22:fontcolor=white:shadowcolor=black:shadowx=2:shadowy=2,"
        f"drawtext=fontfile={font}:text='AI host':x=W-360:y=568:"
        "fontsize=22:fontcolor=white:shadowcolor=black:shadowx=1:shadowy=1[v]"
    )
    cmd = ["ffmpeg", "-y", "-stream_loop", "-1", "-i", str(product)]
    if host_is_video:
        cmd += ["-stream_loop", "-1", "-i", str(host_video)]
    else:
        cmd += ["-loop", "1", "-i", str(host_still)]
    cmd += [
        "-i",
        str(voice),
        "-t",
        f"{dur:.2f}",
        "-filter_complex",
        filt,
        "-map",
        "[v]",
        "-map",
        "2:a",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "128k",
        str(dest),
    ]
    subprocess.run(cmd, check=True)
    return dest


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    guide = json.loads((ROOT / "data" / "fridge-freezer-bins.json").read_text())
    product = next(
        p
        for p in guide["products"]
        if p.get("brand") == "OXO" and "8" in str(p.get("name")) and "4-Piece" not in str(p.get("name"))
    )
    script = (
        build_voiceover_script(guide, product)
        + f" {CTA}."
    )
    (OUT / "vo-script.txt").write_text(script + "\n", encoding="utf-8")
    print("SCRIPT:", script)

    host = OUT / "host.png"
    host_url_file = OUT / "host-url.txt"
    if host.exists() and host.stat().st_size > 1000 and host_url_file.exists():
        host_url = host_url_file.read_text(encoding="utf-8").strip()
        print(f"reusing host still {host}")
    else:
        host_url = agnes_text_image(HOST_PROMPT, host)
        host_url_file.write_text(host_url, encoding="utf-8")
    print(f"host still → {host} url={host_url[:80] if host_url else '(local)'}")

    voice = OUT / "voiceover.mp3"
    if not voice.exists() or voice.stat().st_size < 100:
        generate_edge_tts(script, voice)

    meta = {
        "cost": "$0",
        "agnes_flash_promo": True,
        "talking_head": False,
        "host_url": host_url,
        "script": script,
        "buffer": False,
    }
    talking = OUT / "host-talking.mp4"
    audio_url = os.environ.get("AVATAR_AUDIO_URL", "").strip()
    if host_url and audio_url:
        try:
            agnes_talking_clip(image_url=host_url, audio_url=audio_url, dest=talking)
            meta["talking_head"] = True
        except Exception as exc:  # noqa: BLE001
            print(f"Talking-head failed ({exc}); using still host PiP", file=sys.stderr)
            meta["talking_head_error"] = str(exc)
    else:
        print("No public audio URL; still-host PiP fallback")

    product_bed = ROOT / "output" / "tiktok-demos" / "fridge-freezer-bins" / "lifestyle-clip-1.mp4"
    if not product_bed.exists():
        product_bed = ROOT / "output" / "tiktok-demos" / "fridge-freezer-bins" / "demo.mp4"
    final = OUT / "demo.mp4"
    composite(
        product=product_bed,
        host_video=talking if meta["talking_head"] else None,
        host_still=host,
        voice=voice,
        dest=final,
    )
    frame = OUT / "frame.png"
    subprocess.run(
        ["ffmpeg", "-y", "-ss", "1.2", "-i", str(final), "-frames:v", "1", str(frame)],
        check=True,
        capture_output=True,
    )
    (OUT / "meta.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    print(f"Review cut → {final} talking_head={meta['talking_head']}")
    print("Do NOT queue to Buffer until Richard approves.")


if __name__ == "__main__":
    main()
