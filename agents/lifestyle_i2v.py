#!/usr/bin/env python3
"""Lifestyle in-use clips via Agnes (image composite → video), with HF fallback.

Verified against Agnes official docs + lcy362/agnes-video-generator:

  EXISTS (official Agnes API):
    - agnes-image-2.5-flash  → POST /v1/images/generations
    - agnes-video-2.5-flash  → POST /v1/videos + poll /agnesapi
    - AGNES_API_KEY

  THIRD-PARTY APP ONLY (lcy362/agnes-video-generator — not Agnes API params):
    - AGNES_FIX_V25_PORTRAIT_ROTATION=1  → we mirror with ffmpeg transpose=2
    - Long-task / busy-queue retry       → we mirror with local retry budget
      (AGNES_LONG_TASK_ENABLED / AGNES_LONG_TASK_MINUTES /
       AGNES_VIDEO_BUSY_RETRY_ATTEMPTS)

Defaults for PickWise lifestyle demos:
  - Compose product still into target room at 9:16 via image model
  - Animate 2 clips × ~8–10s (default 9s) via video Flash
  - Wait AGNES_CLIP_GAP_SECONDS (default 65) between clip creates
  - Never touch Buffer from this module
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PAGES_BASE = os.environ.get(
    "BUFFER_PAGES_BASE", "https://pickwise545.github.io/pickwise"
).rstrip("/")
AGNES_BASE = os.environ.get("AGNES_BASE_URL", "https://apihub.agnes-ai.com/v1").rstrip("/")
AGNES_IMAGE_MODEL = os.environ.get("AGNES_IMAGE_MODEL", "agnes-image-2.5-flash")
AGNES_VIDEO_MODEL = os.environ.get("AGNES_VIDEO_MODEL", "agnes-video-2.5-flash")
CLIP_SECONDS = os.environ.get("AGNES_CLIP_SECONDS", "9")  # 4–12; Richard: 8–10
CLIP_COUNT = int(os.environ.get("AGNES_CLIP_COUNT", "2"))
CLIP_GAP_SECONDS = float(os.environ.get("AGNES_CLIP_GAP_SECONDS", "65"))
FIX_PORTRAIT = os.environ.get("AGNES_FIX_V25_PORTRAIT_ROTATION", "1").strip() not in {
    "0",
    "false",
    "False",
    "no",
}
LONG_TASK = os.environ.get("AGNES_LONG_TASK_ENABLED", "1").strip() not in {
    "0",
    "false",
    "False",
    "no",
}
LONG_TASK_MINUTES = int(os.environ.get("AGNES_LONG_TASK_MINUTES", "60"))
BUSY_RETRY_ATTEMPTS = int(os.environ.get("AGNES_VIDEO_BUSY_RETRY_ATTEMPTS", "30"))

WAN_SPACE = os.environ.get(
    "HF_WAN_SPACE", "zerogpu-aoti/wan2-2-fp8da-aoti-faster"
)
LTX_SPACE = os.environ.get("HF_LTX_SPACE", "Lightricks/ltx-video-distilled")

SPACE_HINTS = {
    "fridge": "inside an open modern refrigerator on a glass shelf",
    "freezer": "inside a freezer drawer",
    "sink": "under a kitchen sink cabinet",
    "cabinet": "inside a kitchen cabinet",
    "drawer": "in an open kitchen drawer",
    "pantry": "on a pantry shelf",
    "counter": "on a kitchen countertop",
    "garage": "in a garage storage area",
    "desk": "on a desk or workstation",
    "car": "in a car cabin or trunk organizer context",
    "pet": "in a home entryway near pet supplies",
    "outdoor": "outdoors near gear storage",
}


def infer_space(guide: dict, product: dict) -> str:
    blob = " ".join(
        [
            str(guide.get("category") or ""),
            str(guide.get("slug") or ""),
            str(guide.get("title") or ""),
            str(product.get("best_for") or ""),
            str(product.get("name") or ""),
        ]
    ).lower()
    for key, phrase in SPACE_HINTS.items():
        if key in blob:
            return phrase
    return "in the everyday home space this product is designed for"


def pages_image_url(image_rel: str) -> str:
    rel = image_rel.lstrip("/")
    if rel.startswith("images/"):
        return f"{PAGES_BASE}/{rel}"
    return f"{PAGES_BASE}/images/{rel}"


def build_composite_prompt(guide: dict, product: dict) -> str:
    brand = str(product.get("brand") or "").strip()
    name = str(product.get("name") or "").strip()
    space = infer_space(guide, product)
    return (
        f"Photorealistic vertical 9:16 product-in-context still. Place the "
        f"{brand} {name} from the reference photo {space}. Keep the product "
        f"shape, proportions, clear plastic material, color, and handle "
        f"faithful to the reference. A real person's hands are interacting "
        f"with it naturally (loading or arranging items). Soft home lighting, "
        f"no text, no logos, no watermark, no price tags."
    )


def build_clip_prompts(guide: dict, product: dict) -> list[str]:
    brand = str(product.get("brand") or "").strip()
    name = str(product.get("name") or "").strip()
    space = infer_space(guide, product)
    base = (
        f"Photorealistic vertical lifestyle clip of a person using the "
        f"{brand} {name} {space}. Keep product shape and clear plastic "
        f"appearance faithful to the first-frame still. Natural hand motion, "
        f"soft lighting, no text, no watermark."
    )
    return [
        base
        + " Clip 1: hands slide the bin onto the shelf and begin loading "
        "packaged groceries into it.",
        base
        + " Clip 2: hands finish arranging items in the bin and gently push "
        "it back on the glass shelf.",
    ]


def agnes_missing_key_message() -> str:
    return """
AGNES_API_KEY is not set.

Exact steps for Richard:
  1. Sign up / log in at https://agnes-ai.com (or https://platform.agnes-ai.com)
  2. Developer console → API Key → create key (copy once)
  3. GitHub → pickwise545/pickwise → Settings → Secrets → Actions
       Name:  AGNES_API_KEY
       Value: <the key>
  4. Re-run the review-only demo workflow (backend=lifestyle)
""".strip()


def _http_json(
    url: str,
    *,
    method: str = "POST",
    headers: dict[str, str] | None = None,
    payload: dict | None = None,
    timeout: int = 180,
) -> tuple[int, dict | str]:
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, method=method)
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8", errors="replace")
            status = resp.getcode()
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        status = exc.code
        try:
            return status, json.loads(body)
        except json.JSONDecodeError:
            return status, body
    try:
        return status, json.loads(body) if body else {}
    except json.JSONDecodeError:
        return status, body


def _is_busy_queue(status: int, body: object) -> bool:
    if status != 503:
        return False
    text = json.dumps(body) if not isinstance(body, str) else body
    lower = text.lower()
    return (
        "video_queue_full" in lower
        or "queue is full" in lower
        or "fail_to_fetch_task" in lower
        or status == 503
    )


def _download(url: str, dest: Path) -> Path:
    req = urllib.request.Request(url, method="GET")
    with urllib.request.urlopen(req, timeout=180) as resp:
        dest.write_bytes(resp.read())
    return dest


def fix_v25_portrait_rotation(clip: Path) -> Path:
    """Mirror AGNES_FIX_V25_PORTRAIT_ROTATION from agnes-video-generator.

    Upstream Flash 9:16 can return a portrait container with sideways pixels.
    Opt-in transpose=2; disable with AGNES_FIX_V25_PORTRAIT_ROTATION=0.
    """
    if not FIX_PORTRAIT:
        print("Portrait rotation fix disabled (AGNES_FIX_V25_PORTRAIT_ROTATION=0)")
        return clip
    probe = subprocess.check_output(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=width,height",
            "-of",
            "csv=p=0:s=x",
            str(clip),
        ],
        text=True,
    ).strip()
    print(f"  clip size {probe}; applying transpose=2 (V25 portrait fix)")
    fixed = clip.with_name(clip.stem + "-rotated.mp4")
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(clip),
            "-vf",
            "transpose=2",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-an",
            str(fixed),
        ],
        check=True,
    )
    shutil.move(fixed, clip)
    return clip


def agnes_compose_scene(
    *,
    product_image_url: str,
    prompt: str,
    dest: Path,
) -> tuple[Path, str]:
    """Image-to-image composite via agnes-image-2.5-flash. Returns (path, url)."""
    token = os.environ["AGNES_API_KEY"].strip()
    payload = {
        "model": AGNES_IMAGE_MODEL,
        "prompt": prompt,
        "size": "2K",
        "ratio": "9:16",
        "extra_body": {
            "image": [product_image_url],
            "response_format": "url",
        },
    }
    print(f"Agnes image compose model={AGNES_IMAGE_MODEL} ratio=9:16 size=2K")
    status, data = _http_json(
        f"{AGNES_BASE}/images/generations",
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
        payload=payload,
        timeout=360,
    )
    if status not in (200, 201) or not isinstance(data, dict):
        raise RuntimeError(f"Agnes image failed HTTP {status}: {data}")
    items = data.get("data") or []
    if not items:
        raise RuntimeError(f"Agnes image empty data: {data}")
    url = items[0].get("url")
    b64 = items[0].get("b64_json")
    if url:
        _download(url, dest)
        return dest, url
    if b64:
        import base64

        dest.write_bytes(base64.b64decode(b64))
        return dest, ""
    raise RuntimeError(f"Agnes image missing url/b64: {items[0]}")


def agnes_create_video(
    *,
    prompt: str,
    first_frame_url: str,
    seconds: str,
) -> str:
    """Create one video task; returns video_id. Retries busy queue (long-task)."""
    token = os.environ["AGNES_API_KEY"].strip()
    # Official rule: keyframe mode must NOT send aspect_ratio — output follows
    # the first_frame image (our composite is already 9:16).
    payload = {
        "model": AGNES_VIDEO_MODEL,
        "prompt": prompt,
        "seconds": str(seconds),
        "mode": "keyframe",
        "size": "720P",
        "n": 1,
        "first_frame": first_frame_url,
    }
    deadline = time.time() + (LONG_TASK_MINUTES * 60 if LONG_TASK else 900)
    attempts = 0
    while True:
        attempts += 1
        print(
            f"Agnes video create model={AGNES_VIDEO_MODEL} "
            f"seconds={seconds} attempt={attempts}"
        )
        status, data = _http_json(
            f"{AGNES_BASE}/videos",
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
            },
            payload=payload,
            timeout=120,
        )
        if status in (200, 201) and isinstance(data, dict):
            video_id = data.get("video_id") or data.get("id")
            if not video_id:
                raise RuntimeError(f"Agnes video missing video_id: {data}")
            print(f"  video_id={video_id}")
            return str(video_id)
        if _is_busy_queue(status, data):
            if attempts >= BUSY_RETRY_ATTEMPTS or time.time() > deadline:
                raise RuntimeError(
                    f"Agnes video queue still full after {attempts} attempts / "
                    f"long-task budget: {data}"
                )
            wait = 30 + min(30, attempts)
            print(f"  busy queue (HTTP {status}); long-task retry in {wait}s…")
            time.sleep(wait)
            continue
        raise RuntimeError(f"Agnes video create failed HTTP {status}: {data}")


def agnes_poll_video(video_id: str, dest: Path) -> Path:
    token = os.environ["AGNES_API_KEY"].strip()
    poll_url = (
        f"https://apihub.agnes-ai.com/agnesapi"
        f"?video_id={video_id}&model_name={AGNES_VIDEO_MODEL}"
    )
    for i in range(180):
        time.sleep(2 if i else 1)
        st, body = _http_json(
            poll_url,
            method="GET",
            headers={"Authorization": f"Bearer {token}"},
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
                raise RuntimeError(f"Agnes completed without url: {body}")
            _download(url, dest)
            return fix_v25_portrait_rotation(dest)
        if status_s in {"failed", "error", "canceled", "cancelled"}:
            raise RuntimeError(f"Agnes generation failed: {body.get('error') or body}")
    raise RuntimeError("Timed out waiting for Agnes video")


def concat_clips(clips: list[Path], dest: Path) -> Path:
    listing = dest.parent / "concat-list.txt"
    lines = [f"file '{c.resolve()}'" for c in clips]
    listing.write_text("\n".join(lines) + "\n", encoding="utf-8")
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(listing),
            "-c",
            "copy",
            str(dest),
        ],
        check=True,
    )
    return dest


def scale_pad_1080x1920(src: Path, dest: Path) -> Path:
    vf = (
        "scale=1080:1920:force_original_aspect_ratio=decrease,"
        "pad=1080:1920:(ow-iw)/2:(oh-ih)/2:color=0x0f172a"
    )
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(src),
            "-vf",
            vf,
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-an",
            str(dest),
        ],
        check=True,
    )
    return dest


def generate_edge_tts(text: str, dest: Path) -> Path:
    """Generate voiceover with edge-tts (free Microsoft Edge neural voices)."""
    try:
        import edge_tts  # noqa: F401
    except ImportError as exc:
        raise RuntimeError(
            "edge-tts is required. pip install edge-tts"
        ) from exc

    voice = os.environ.get("EDGE_TTS_VOICE", "en-US-JennyNeural")
    # Strip hashtags / affiliate comments for speech
    spoken_lines = []
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        if s.startswith("Follow @"):
            continue
        spoken_lines.append(s)
    spoken = ". ".join(spoken_lines[:6])
    if not spoken:
        spoken = "PickWise AI product demo. AI-generated visualization."

    async def _run() -> None:
        import edge_tts

        communicate = edge_tts.Communicate(spoken, voice)
        await communicate.save(str(dest))

    import asyncio

    asyncio.run(_run())
    if not dest.exists() or dest.stat().st_size < 100:
        raise RuntimeError("edge-tts produced empty audio")
    print(f"  edge-tts voice={voice} → {dest.name}")
    return dest


def mux_voiceover(video: Path, audio: Path, dest: Path) -> Path:
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(video),
            "-i",
            str(audio),
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            "-shortest",
            str(dest),
        ],
        check=True,
    )
    return dest


def generate_agnes_lifestyle(
    *,
    guide: dict,
    product: dict,
    out_dir: Path,
) -> tuple[Path, dict]:
    """Full Agnes pipeline: compose still → 2 video clips → concat → 1080×1920."""
    if not os.environ.get("AGNES_API_KEY", "").strip():
        raise RuntimeError(agnes_missing_key_message())

    out_dir.mkdir(parents=True, exist_ok=True)
    image_rel = str(product.get("image") or "").lstrip("/")
    product_url = pages_image_url(image_rel)
    composite_prompt = build_composite_prompt(guide, product)
    still_path = out_dir / "lifestyle-still.jpg"

    still_path, still_url = agnes_compose_scene(
        product_image_url=product_url,
        prompt=composite_prompt,
        dest=still_path,
    )
    # Prefer Agnes-hosted URL for keyframe; else fall back to Pages product URL
    # (composed still may not be public). Upload via data is not in video API —
    # if still_url empty, use Pages product URL as first_frame (weaker fidelity).
    first_frame = still_url or product_url
    if not still_url:
        print(
            "  warning: composed still has no public URL; "
            "video keyframe falls back to manufacturer Pages URL"
        )

    clip_prompts = build_clip_prompts(guide, product)[:CLIP_COUNT]
    clips: list[Path] = []
    for idx, prompt in enumerate(clip_prompts):
        if idx > 0:
            print(f"Waiting {CLIP_GAP_SECONDS}s between clip calls…")
            time.sleep(CLIP_GAP_SECONDS)
        video_id = agnes_create_video(
            prompt=prompt,
            first_frame_url=first_frame,
            seconds=CLIP_SECONDS,
        )
        clip_path = out_dir / f"lifestyle-clip-{idx + 1}.mp4"
        agnes_poll_video(video_id, clip_path)
        clips.append(clip_path)

    joined = out_dir / "lifestyle-joined.mp4"
    concat_clips(clips, joined)
    padded = out_dir / "lifestyle-raw.mp4"
    scale_pad_1080x1920(joined, padded)

    meta = {
        "provider": "agnes",
        "image_model": AGNES_IMAGE_MODEL,
        "video_model": AGNES_VIDEO_MODEL,
        "clip_seconds": CLIP_SECONDS,
        "clip_count": len(clips),
        "clip_gap_seconds": CLIP_GAP_SECONDS,
        "fix_portrait_rotation": FIX_PORTRAIT,
        "long_task": LONG_TASK,
        "long_task_minutes": LONG_TASK_MINUTES,
        "composite_prompt": composite_prompt,
        "clip_prompts": clip_prompts,
        "source_image": image_rel,
        "still": str(still_path.relative_to(ROOT)) if still_path.exists() else None,
        "raw_clip": str(padded.relative_to(ROOT)),
    }
    return padded, meta


# ── HF fallbacks (unchanged intent; used only if Agnes unavailable) ─────────


def _extract_video_path(result: object) -> Path:
    if isinstance(result, (list, tuple)):
        result = result[0]
    if isinstance(result, dict):
        result = result.get("video") or result.get("path") or result.get("name")
    if not result:
        raise RuntimeError(f"HF returned empty video path: {result!r}")
    path = Path(str(result))
    if not path.exists():
        raise RuntimeError(f"HF video path missing on disk: {path}")
    return path


def generate_hf_wan(*, image_path: Path, prompt: str, dest: Path) -> Path:
    from gradio_client import Client, handle_file

    token = os.environ.get("HF_TOKEN", "").strip() or None
    print(f"HF Wan Space: {WAN_SPACE}")
    client = Client(WAN_SPACE, token=token, verbose=False)
    job = client.submit(
        handle_file(str(image_path)),
        prompt,
        6,
        "blurry, watermark, text, logo, deformed hands, cartoon",
        3.5,
        1,
        1,
        42,
        False,
        api_name="/generate_video",
    )
    while not job.done():
        time.sleep(2)
    if job.exception():
        raise RuntimeError(f"HF Wan job failed: {job.exception()}")
    video_path = _extract_video_path(job.result())
    shutil.copyfile(video_path, dest)
    return dest


def generate_hf_ltx(*, image_path: Path, prompt: str, dest: Path) -> Path:
    from gradio_client import Client, handle_file

    token = os.environ.get("HF_TOKEN", "").strip() or None
    print(f"HF LTX Space: {LTX_SPACE}")
    client = Client(LTX_SPACE, token=token, verbose=False)
    result = client.predict(
        prompt=prompt,
        negative_prompt="blurry, watermark, text, logo, deformed hands",
        input_image_filepath=handle_file(str(image_path)),
        input_video_filepath=None,
        height_ui=704,
        width_ui=512,
        mode="image-to-video",
        duration_ui=3.0,
        ui_frames_to_use=9,
        seed_ui=42,
        randomize_seed=False,
        ui_guidance_scale=3.0,
        improve_texture_flag=True,
        api_name="/image_to_video",
    )
    video_path = _extract_video_path(result)
    shutil.copyfile(video_path, dest)
    return dest


def generate_lifestyle_clip(
    *,
    guide: dict,
    product: dict,
    local_image: Path,
    dest: Path,
    prefer: str = "auto",
) -> tuple[Path, str, str]:
    """Return (clip_path, provider_used, primary_prompt)."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    composite_prompt = build_composite_prompt(guide, product)
    errors: list[str] = []

    if prefer in {"auto", "agnes"}:
        try:
            clip, meta = generate_agnes_lifestyle(
                guide=guide, product=product, out_dir=dest.parent
            )
            meta_path = dest.parent / "lifestyle-meta.json"
            meta_path.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
            if clip.resolve() != dest.resolve():
                shutil.copyfile(clip, dest)
            return dest, "agnes", composite_prompt
        except Exception as exc:  # noqa: BLE001
            print(f"  Agnes pipeline failed — {exc}")
            errors.append(f"agnes: {exc}")
            # Do not burn HF quota after an Agnes hard failure (invalid request, etc.).
            if prefer == "agnes" or os.environ.get("AGNES_API_KEY", "").strip():
                raise RuntimeError(
                    "Agnes lifestyle failed (not falling back to HF while AGNES_API_KEY "
                    f"is set):\n{exc}"
                ) from exc

    # HF single-clip fallback (only when Agnes key is absent)
    prompt = build_clip_prompts(guide, product)[0]
    for name, fn in (
        ("hf_wan", generate_hf_wan),
        ("hf_ltx", generate_hf_ltx),
    ):
        try:
            tmp = dest.with_name(dest.stem + "-hf-tmp.mp4")
            fn(image_path=local_image, prompt=prompt, dest=tmp)
            scale_pad_1080x1920(tmp, dest)
            tmp.unlink(missing_ok=True)
            return dest, name, prompt
        except Exception as exc:  # noqa: BLE001
            print(f"  provider failed — {name}: {exc}")
            errors.append(f"{name}: {exc}")

    raise RuntimeError(
        "All lifestyle I2V providers failed:\n- " + "\n- ".join(errors)
    )
