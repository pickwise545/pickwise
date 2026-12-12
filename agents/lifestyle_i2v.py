#!/usr/bin/env python3
"""Generate a short lifestyle in-use clip from a manufacturer still.

Providers (in order for backend=lifestyle):
  1. Agnes AI Video 2.5 Flash (free-tier promo) — needs AGNES_API_KEY
  2. Hugging Face Spaces Wan 2.2 I2V (gradio_client) — optional HF_TOKEN
  3. Hugging Face Spaces LTX-Video distilled — optional HF_TOKEN

No Venice / Replicate here.
"""

from __future__ import annotations

import base64
import json
import os
import shutil
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PAGES_BASE = os.environ.get(
    "BUFFER_PAGES_BASE", "https://pickwise545.github.io/pickwise"
).rstrip("/")
AGNES_BASE = os.environ.get("AGNES_BASE_URL", "https://apihub.agnes-ai.com/v1").rstrip("/")
AGNES_MODEL = os.environ.get("AGNES_VIDEO_MODEL", "agnes-video-2.5-flash")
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


def build_scene_prompt(guide: dict, product: dict) -> str:
    brand = str(product.get("brand") or "").strip()
    name = str(product.get("name") or "").strip()
    dims = product.get("dimensions") or {}
    notes = str(dims.get("notes") or "").strip()
    space = infer_space(guide, product)
    w = dims.get("width_in")
    d = dims.get("depth_in")
    h = dims.get("height_in")
    size_bits = []
    if w is not None:
        size_bits.append(f"about {w} in wide")
    if d is not None:
        size_bits.append(f"{d} in deep")
    if h is not None:
        size_bits.append(f"{h} in tall")
    size = ", ".join(size_bits) if size_bits else "matching the reference proportions"

    return (
        f"Photorealistic vertical lifestyle clip. A real person's hands use the "
        f"{brand} {name} {space}. Keep the product shape, proportions, clear/plastic "
        f"material, color, and handle details faithful to the reference product photo "
        f"({size}). Natural motion: loading or arranging everyday items into or with "
        f"the product. Soft realistic home lighting, shallow depth of field, phone "
        f"camera framing, no text overlays, no logos added, no watermark, no brand "
        f"packaging text invented. {notes}".strip()
    )


def pages_image_url(image_rel: str) -> str:
    rel = image_rel.lstrip("/")
    if rel.startswith("images/"):
        return f"{PAGES_BASE}/{rel}"
    return f"{PAGES_BASE}/images/{rel}"


def agnes_missing_key_message() -> str:
    return """
AGNES_API_KEY is not set — Agnes AI lifestyle generation is unavailable.

Exact steps for Richard:
  1. Sign up / log in at https://agnes-ai.com (international platform)
  2. Open the developer console → API Key section
  3. Create an API key and copy it (shown once)
  4. Add GitHub Actions secret on pickwise545/pickwise:
       Name:  AGNES_API_KEY
       Value: <the key>
     Optional local: export AGNES_API_KEY=...
  5. Docs: https://www.agnes-ai.com/en/docs/agnes-video-25-flash
     Model: agnes-video-2.5-flash (720P, 4–12s; free promo / Angel trial at $0/sec)
  6. Terms require disclosing AI-generated content to end users (PickWise already burns this in)

Commercial use: Agnes ToS allows using Output when lawful; you must disclose AI generation;
you remain responsible for distribution. Free core models / Flash promo are RPM-limited.

Falling back to Hugging Face Spaces image-to-video when backend=lifestyle.
""".strip()


def _http_json(
    url: str,
    *,
    method: str = "POST",
    headers: dict[str, str] | None = None,
    payload: dict | None = None,
    timeout: int = 120,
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


def generate_agnes(
    *,
    image_url: str,
    prompt: str,
    dest: Path,
    seconds: str = "5",
    aspect_ratio: str = "9:16",
) -> Path:
    token = os.environ.get("AGNES_API_KEY", "").strip()
    if not token:
        raise RuntimeError("AGNES_API_KEY missing")

    # reference mode: keep product appearance; prompt describes lifestyle motion
    payload = {
        "model": AGNES_MODEL,
        "prompt": (
            "Use the product appearance in <Picture 1> as the exact visual reference. "
            + prompt
        ),
        "seconds": str(seconds),
        "mode": "reference",
        "size": "720P",
        "aspect_ratio": aspect_ratio,
        "n": 1,
        "images": [image_url],
    }
    print(f"Agnes create task model={AGNES_MODEL} mode=reference seconds={seconds}")
    status, data = _http_json(
        f"{AGNES_BASE}/videos",
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
        payload=payload,
        timeout=120,
    )
    if status not in (200, 201) or not isinstance(data, dict):
        raise RuntimeError(f"Agnes create failed HTTP {status}: {data}")

    video_id = data.get("video_id") or data.get("id")
    if not video_id:
        raise RuntimeError(f"Agnes create missing video_id: {data}")
    print(f"  Agnes video_id={video_id}")

    poll_url = (
        f"https://apihub.agnes-ai.com/agnesapi"
        f"?video_id={video_id}&model_name={AGNES_MODEL}"
    )
    for i in range(120):
        time.sleep(2 if i else 1)
        st, body = _http_json(
            poll_url,
            method="GET",
            headers={"Authorization": f"Bearer {token}"},
            timeout=60,
        )
        if st != 200 or not isinstance(body, dict):
            print(f"  Agnes poll HTTP {st}: {body}")
            continue
        status_s = str(body.get("status") or "").lower()
        progress = body.get("progress")
        print(f"  Agnes status={status_s} progress={progress}")
        if status_s == "completed":
            url = body.get("url")
            if not url:
                raise RuntimeError(f"Agnes completed without url: {body}")
            req = urllib.request.Request(url, method="GET")
            with urllib.request.urlopen(req, timeout=180) as resp:
                dest.write_bytes(resp.read())
            return dest
        if status_s in {"failed", "error", "canceled", "cancelled"}:
            raise RuntimeError(f"Agnes generation failed: {body.get('error') or body}")
    raise RuntimeError("Timed out waiting for Agnes video")


def _extract_video_path(result: object) -> Path:
    """Normalize Gradio return shapes to a local Path."""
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
    # Prefer submit+poll so queue/GPU errors surface with detail.
    job = client.submit(
        handle_file(str(image_path)),
        prompt,
        6,
        (
            "blurry, low quality, watermark, text overlay, logo, deformed hands, "
            "extra fingers, static frame, cartoon, illustration"
        ),
        3.5,
        1,
        1,
        42,
        False,
        api_name="/generate_video",
    )
    while not job.done():
        st = job.status()
        code = getattr(getattr(st, "code", None), "name", None) or str(st)
        print(f"  Wan job status: {code}")
        time.sleep(2)
    if job.exception():
        raise RuntimeError(f"HF Wan job failed: {job.exception()}")
    result = job.result()
    video_path = _extract_video_path(result)
    shutil.copyfile(video_path, dest)
    return dest


def generate_hf_ltx(*, image_path: Path, prompt: str, dest: Path) -> Path:
    from gradio_client import Client, handle_file

    token = os.environ.get("HF_TOKEN", "").strip() or None
    print(f"HF LTX Space: {LTX_SPACE}")
    client = Client(LTX_SPACE, token=token, verbose=False)
    result = client.predict(
        prompt=prompt,
        negative_prompt="blurry, watermark, text, logo, deformed hands, worst quality",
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
    """Return (clip_path, provider_used, scene_prompt)."""
    prompt = build_scene_prompt(guide, product)
    dest.parent.mkdir(parents=True, exist_ok=True)
    image_rel = str(product.get("image") or "").lstrip("/")
    public_url = pages_image_url(image_rel)

    print("Lifestyle scene prompt:")
    print(f"  {prompt[:280]}{'…' if len(prompt) > 280 else ''}")

    errors: list[str] = []
    order: list[str]
    if prefer == "agnes":
        order = ["agnes", "hf_wan", "hf_ltx"]
    elif prefer == "hf":
        order = ["hf_wan", "hf_ltx"]
    else:
        order = ["agnes", "hf_wan", "hf_ltx"]

    for name in order:
        try:
            if name == "agnes":
                if not os.environ.get("AGNES_API_KEY", "").strip():
                    print(agnes_missing_key_message())
                    errors.append("agnes: AGNES_API_KEY missing")
                    continue
                generate_agnes(image_url=public_url, prompt=prompt, dest=dest)
                return dest, "agnes", prompt
            if name == "hf_wan":
                generate_hf_wan(image_path=local_image, prompt=prompt, dest=dest)
                return dest, "hf_wan", prompt
            if name == "hf_ltx":
                generate_hf_ltx(image_path=local_image, prompt=prompt, dest=dest)
                return dest, "hf_ltx", prompt
        except Exception as exc:  # noqa: BLE001
            msg = f"{name}: {exc}"
            print(f"  provider failed — {msg}")
            errors.append(msg)
            continue

    raise RuntimeError(
        "All lifestyle I2V providers failed:\n- " + "\n- ".join(errors)
    )
