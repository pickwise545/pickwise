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
  - Orientation: prompts include orientation_contract (gravity + product use);
    after download, ensure_clip_orientation scores still-MAD across identity /
    transpose=1/2 and rotates only when the upright still clearly wins
  - Wait AGNES_CLIP_GAP_SECONDS (default 65) between clip creates
  - Poll slowly (AGNES_POLL_INTERVAL_START/MAX) with 429 Retry-After backoff
  - Persist resume state (still_url + video_ids) in lifestyle-state.json
  - Never touch Buffer from this module
"""

from __future__ import annotations

import json
import os
import re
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
# Poll slowly: failed run hit HTTP 429 "too many video status queries" at ~2s cadence.
POLL_TIMEOUT_MINUTES = int(os.environ.get("AGNES_POLL_TIMEOUT_MINUTES", "60"))
POLL_INTERVAL_START = float(os.environ.get("AGNES_POLL_INTERVAL_START", "15"))
POLL_INTERVAL_MAX = float(os.environ.get("AGNES_POLL_INTERVAL_MAX", "90"))
STATE_FILENAME = "lifestyle-state.json"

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


def orientation_contract(guide: dict, product: dict) -> str:
    """Tell the image/video model how gravity and framing must look for this SKU."""
    space = infer_space(guide, product)
    dims = product.get("dimensions") or {}
    best = str(product.get("best_for") or "").strip()
    fit = str(dims.get("notes") or guide.get("fit_notes") or "").strip()
    w = dims.get("width_in")
    d = dims.get("depth_in")
    h = dims.get("height_in")
    dim_bits = []
    if w is not None:
        dim_bits.append(f"W {w} in")
    if d is not None:
        dim_bits.append(f"D {d} in")
    if h is not None:
        dim_bits.append(f"H {h} in")
    dim_s = ", ".join(dim_bits) if dim_bits else "manufacturer proportions"
    use = best or fit or space
    return (
        "ORIENTATION (mandatory): vertical 9:16 frame, camera upright, gravity down. "
        "Shelves, floors, and countertops must read horizontal; walls vertical. "
        f"Show the product in normal use ({use}) with its designed attitude "
        f"({dim_s}) — never sideways, never rotated 90°, never mirrored onto its side. "
        "Hands and packaging labels should be readable with upright gravity."
    )


def product_accuracy_contract() -> str:
    """Match manufacturer studio photo: clear shallow bin + white short-end handle."""
    return (
        "PRODUCT ACCURACY (mandatory, match the reference photo): shallow "
        "rectangular clear PET-like bin with rounded corners and a thickened "
        "top rim; low walls (about one-third as tall as the short side). "
        "On the short pull-out end only: one opaque white Good Grips finger-"
        "cup handle — wide horizontal oval, recessed under the rim as a real "
        "molded part (not a sticker, not grey, not on the long side). Bin "
        "stays empty or holds rigid sealed packs that never deform. No logos "
        "or text invented on the plastic."
    )


def motion_quality_contract() -> str:
    """Anti-morph / rigid-product rules for Agnes video (and still hands)."""
    return (
        "MOTION QUALITY (mandatory): keep the bin a rigid solid object with "
        "fixed proportions for the whole clip. Hands stay anatomically "
        "stable with distinct fingers that never melt into the bin or into "
        "packaging. Prefer one slow continuous slide of the EMPTY bin by the "
        "white handle — do not toss items, do not morph, do not clip through "
        "walls, do not teleport. Camera locked; no whip pans."
    )


def build_composite_prompt(guide: dict, product: dict) -> str:
    brand = str(product.get("brand") or "").strip()
    name = str(product.get("name") or "").strip()
    space = infer_space(guide, product)
    orient = orientation_contract(guide, product)
    accuracy = product_accuracy_contract()
    quality = motion_quality_contract()
    return (
        f"Photorealistic vertical 9:16 product-in-context still. Place the "
        f"{brand} {name} from the reference photo {space}. Match the "
        f"reference product exactly. One or two hands steady the bin by the "
        f"white short-end handle as if about to slide it on the shelf — "
        f"bin empty. Soft home lighting, no text, no logos, no watermark, "
        f"no price tags. {orient} {accuracy} {quality}"
    )


def build_clip_prompts(guide: dict, product: dict) -> list[str]:
    brand = str(product.get("brand") or "").strip()
    name = str(product.get("name") or "").strip()
    space = infer_space(guide, product)
    orient = orientation_contract(guide, product)
    accuracy = product_accuracy_contract()
    quality = motion_quality_contract()
    base = (
        f"Photorealistic vertical lifestyle clip of a person using the "
        f"{brand} {name} {space}. Keep product shape, clear plastic, and "
        f"white short-end handle faithful to the first-frame still and the "
        f"manufacturer reference. Soft lighting, no text, no watermark. "
        f"{orient} {accuracy} {quality}"
    )
    return [
        base
        + " Clip 1: single slow action only — two hands grip the white "
        "front handle and slide the EMPTY clear bin straight forward a few "
        "inches on the glass shelf; stop. No grocery packs, no loading.",
        base
        + " Clip 2: single slow action only — same empty bin, hands push "
        "it straight back on the shelf by the white handle until it seats; "
        "stop. No grocery packs, no loading.",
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


def _header_map(headers_obj: object) -> dict[str, str]:
    if headers_obj is None:
        return {}
    try:
        return {str(k).lower(): str(v) for k, v in headers_obj.items()}
    except Exception:  # noqa: BLE001
        return {}


def _http_json(
    url: str,
    *,
    method: str = "POST",
    headers: dict[str, str] | None = None,
    payload: dict | None = None,
    timeout: int = 180,
) -> tuple[int, dict | str, dict[str, str]]:
    """Return (status, body, response_headers). Headers are lower-cased keys."""
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, method=method)
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8", errors="replace")
            status = resp.getcode()
            resp_headers = _header_map(resp.headers)
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        status = exc.code
        resp_headers = _header_map(exc.headers)
        try:
            return status, json.loads(body), resp_headers
        except json.JSONDecodeError:
            return status, body, resp_headers
    try:
        parsed: dict | str = json.loads(body) if body else {}
    except json.JSONDecodeError:
        parsed = body
    return status, parsed, resp_headers


def _retry_after_seconds(
    headers: dict[str, str],
    body: object,
    *,
    fallback: float,
) -> float:
    """Honor Retry-After (seconds or HTTP-date) and common JSON hint fields."""
    raw = (headers.get("retry-after") or "").strip()
    if raw:
        try:
            return max(1.0, float(raw))
        except ValueError:
            pass
    if isinstance(body, dict):
        for key in ("retry_after", "retryAfter", "retry_after_seconds"):
            val = body.get(key)
            if val is None and isinstance(body.get("error"), dict):
                val = body["error"].get(key)
            if val is None:
                continue
            try:
                return max(1.0, float(val))
            except (TypeError, ValueError):
                continue
        # Nested message sometimes embeds "retry in Ns"
        text = json.dumps(body).lower()
    else:
        text = str(body).lower()
    m = re.search(r"retry(?:\s+after)?\s+in\s+(\d+(?:\.\d+)?)\s*s", text)
    if m:
        return max(1.0, float(m.group(1)))
    return max(1.0, fallback)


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


def load_lifestyle_state(out_dir: Path) -> dict:
    path = out_dir / STATE_FILENAME
    if not path.exists():
        return {
            "version": 1,
            "still_path": None,
            "still_url": None,
            "clips": [],
        }
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        print(f"  warning: corrupt {path.name}; starting fresh resume state")
        data = {}
    data.setdefault("version", 1)
    data.setdefault("clips", [])
    return data


def save_lifestyle_state(out_dir: Path, state: dict) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / STATE_FILENAME
    state = dict(state)
    state["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    path.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
    print(f"  resume state → {path.relative_to(ROOT)}")
    return path


def _clip_state(state: dict, index: int) -> dict | None:
    for item in state.get("clips") or []:
        if int(item.get("index", -1)) == index:
            return item
    return None


def _upsert_clip_state(state: dict, index: int, **fields: object) -> None:
    clips = list(state.get("clips") or [])
    found = False
    for item in clips:
        if int(item.get("index", -1)) == index:
            item.update(fields)
            item["index"] = index
            found = True
            break
    if not found:
        row = {"index": index}
        row.update(fields)
        clips.append(row)
    clips.sort(key=lambda c: int(c.get("index", 0)))
    state["clips"] = clips


def _download(url: str, dest: Path) -> Path:
    req = urllib.request.Request(url, method="GET")
    with urllib.request.urlopen(req, timeout=180) as resp:
        dest.write_bytes(resp.read())
    return dest


def _probe_wh(path: Path) -> tuple[int, int]:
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
            str(path),
        ],
        text=True,
    ).strip()
    w_s, h_s = probe.split("x", 1)
    return int(w_s), int(h_s)


def _extract_frame(src: Path, dest: Path, *, vf: str | None = None, ss: float = 1.0) -> Path:
    cmd = ["ffmpeg", "-y", "-ss", str(ss), "-i", str(src)]
    if vf:
        cmd += ["-vf", vf]
    cmd += ["-frames:v", "1", str(dest)]
    subprocess.run(cmd, check=True, capture_output=True)
    return dest


def _frame_still_mad(frame: Path, still: Path) -> float:
    """Mean absolute difference after cover-fit (lower = closer to upright still)."""
    from PIL import Image, ImageChops, ImageOps

    ia = ImageOps.autocontrast(Image.open(frame).convert("L"))
    ib = ImageOps.autocontrast(Image.open(still).convert("L"))
    box = (120, 214)
    ia = ImageOps.fit(ia, box, method=Image.Resampling.BILINEAR)
    ib = ImageOps.fit(ib, box, method=Image.Resampling.BILINEAR)
    data = list(ImageChops.difference(ia, ib).getdata())
    return sum(data) / max(1, len(data))


def _apply_vf(clip: Path, vf: str) -> Path:
    fixed = clip.with_name(clip.stem + "-rotated.mp4")
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(clip),
            "-vf",
            vf,
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-an",
            str(fixed),
        ],
        check=True,
        capture_output=True,
    )
    shutil.move(fixed, clip)
    return clip


def ensure_clip_orientation(
    clip: Path,
    *,
    still_path: Path | None = None,
    guide: dict | None = None,
    product: dict | None = None,
) -> Path:
    """Post-download orientation check against product use + upright still.

    1) Prompt contract already asked Agnes for upright gravity.
    2) Compare mid-frame vs composed still across identity / transpose=1 / 2.
    3) Apply the winning rotate when it clearly matches the still better, or
       when the file is landscape and must become portrait for TikTok.
    """
    if not FIX_PORTRAIT:
        print("Orientation check disabled (AGNES_FIX_V25_PORTRAIT_ROTATION=0)")
        return clip

    forced = os.environ.get("AGNES_V25_TRANSPOSE", "").strip()
    try:
        width, height = _probe_wh(clip)
    except Exception as exc:  # noqa: BLE001
        print(f"  orientation probe failed ({exc}); leaving clip unchanged")
        return clip
    print(f"  orientation check: clip {width}x{height}")

    if forced in {"0", "off", "false", "no"}:
        print(f"  AGNES_V25_TRANSPOSE={forced} — skip auto-rotate")
        return clip
    if forced in {"1", "2"}:
        print(f"  forcing transpose={forced} (AGNES_V25_TRANSPOSE)")
        return _apply_vf(clip, f"transpose={forced}")

    use = ""
    if product or guide:
        use = orientation_contract(guide or {}, product or {})
        print(f"  product orientation brief: {use[:140]}…")

    # Prefer matching the upright composite still when we have one.
    min_improve = float(os.environ.get("AGNES_ORIENT_MIN_IMPROVE", "3.0"))
    if still_path and still_path.exists() and still_path.stat().st_size > 1000:
        tmp = clip.parent / f".orient-{clip.stem}"
        tmp.mkdir(exist_ok=True)
        try:
            candidates: list[tuple[str, str | None]] = [
                ("identity", None),
                ("transpose=1", "transpose=1"),
                ("transpose=2", "transpose=2"),
            ]
            scores: dict[str, float] = {}
            for name, vf in candidates:
                frame = tmp / f"{name}.png"
                _extract_frame(clip, frame, vf=vf)
                scores[name] = _frame_still_mad(frame, still_path)
                print(f"    candidate {name}: still-MAD={scores[name]:.1f}")
            best_name = min(scores, key=scores.get)
            identity = scores["identity"]
            best = scores[best_name]
            improvement = identity - best
            if best_name == "identity":
                print("  orientation OK — matches upright still (no rotate)")
            elif improvement >= min_improve or width > height:
                print(
                    f"  orientation fix → {best_name} "
                    f"(MAD {identity:.1f} → {best:.1f}, Δ={improvement:.1f})"
                )
                assert best_name.startswith("transpose=")
                _apply_vf(clip, best_name)
            else:
                print(
                    f"  keeping identity — best was {best_name} but Δ={improvement:.1f} "
                    f"< {min_improve}"
                )
        except Exception as exc:  # noqa: BLE001
            print(f"  still-match orientation check failed ({exc}); using aspect fallback")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        try:
            width, height = _probe_wh(clip)
        except Exception:  # noqa: BLE001
            return clip

    if width > height:
        print("  landscape after check → transpose=2 for TikTok portrait delivery")
        _apply_vf(clip, "transpose=2")
    else:
        print(f"  final clip portrait {width}x{height}")
    return clip


def fix_v25_portrait_rotation(
    clip: Path,
    *,
    still_path: Path | None = None,
    guide: dict | None = None,
    product: dict | None = None,
) -> Path:
    """Back-compat wrapper → ensure_clip_orientation."""
    return ensure_clip_orientation(
        clip, still_path=still_path, guide=guide, product=product
    )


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
    status, data, _headers = _http_json(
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
        print(f"  still saved → {dest.name} (public URL retained for keyframe/resume)")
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
    backoff = 30.0
    while True:
        attempts += 1
        print(
            f"Agnes video create model={AGNES_VIDEO_MODEL} "
            f"seconds={seconds} attempt={attempts}"
        )
        status, data, headers = _http_json(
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
        if status == 429:
            if attempts >= BUSY_RETRY_ATTEMPTS or time.time() > deadline:
                raise RuntimeError(
                    f"Agnes video create rate-limited after {attempts} attempts: {data}"
                )
            wait = _retry_after_seconds(headers, data, fallback=min(backoff, 120.0))
            print(f"  create HTTP 429; honoring retry in {wait:.0f}s…")
            time.sleep(wait)
            backoff = min(backoff * 1.5, 120.0)
            continue
        if _is_busy_queue(status, data):
            if attempts >= BUSY_RETRY_ATTEMPTS or time.time() > deadline:
                raise RuntimeError(
                    f"Agnes video queue still full after {attempts} attempts / "
                    f"long-task budget: {data}"
                )
            wait = _retry_after_seconds(
                headers, data, fallback=30 + min(30, attempts)
            )
            print(f"  busy queue (HTTP {status}); long-task retry in {wait:.0f}s…")
            time.sleep(wait)
            continue
        raise RuntimeError(f"Agnes video create failed HTTP {status}: {data}")


def agnes_poll_video(
    video_id: str,
    dest: Path,
    *,
    still_path: Path | None = None,
    guide: dict | None = None,
    product: dict | None = None,
) -> Path:
    """Poll until completed. Slow cadence + 429 backoff; long per-clip timeout."""
    token = os.environ["AGNES_API_KEY"].strip()
    poll_url = (
        f"https://apihub.agnes-ai.com/agnesapi"
        f"?video_id={video_id}&model_name={AGNES_VIDEO_MODEL}"
    )
    deadline = time.time() + POLL_TIMEOUT_MINUTES * 60
    interval = POLL_INTERVAL_START
    # First check after a short pause so we don't stampede the status API.
    next_sleep = min(5.0, interval)
    poll_n = 0
    print(
        f"  polling video_id={video_id} "
        f"(start={POLL_INTERVAL_START:.0f}s, max={POLL_INTERVAL_MAX:.0f}s, "
        f"timeout={POLL_TIMEOUT_MINUTES}m)"
    )
    while time.time() < deadline:
        time.sleep(next_sleep)
        poll_n += 1
        st, body, headers = _http_json(
            poll_url,
            method="GET",
            headers={"Authorization": f"Bearer {token}"},
            timeout=60,
        )
        if st == 429:
            wait = _retry_after_seconds(
                headers, body, fallback=min(max(interval * 2, 30.0), POLL_INTERVAL_MAX)
            )
            wait = min(max(wait, 30.0), max(POLL_INTERVAL_MAX, 120.0))
            print(f"  poll HTTP 429; backing off {wait:.0f}s (poll #{poll_n})")
            interval = min(wait, POLL_INTERVAL_MAX)
            next_sleep = wait
            continue
        if st != 200 or not isinstance(body, dict):
            print(f"  poll HTTP {st}: {body}")
            interval = min(interval * 1.5, POLL_INTERVAL_MAX)
            next_sleep = interval
            continue
        status_s = str(body.get("status") or "").lower()
        progress = body.get("progress")
        print(f"  status={status_s} progress={progress} (poll #{poll_n}, next~{interval:.0f}s)")
        if status_s == "completed":
            url = body.get("url")
            if not url:
                raise RuntimeError(f"Agnes completed without url: {body}")
            _download(url, dest)
            return ensure_clip_orientation(
                dest,
                still_path=still_path,
                guide=guide,
                product=product,
            )
        if status_s in {"failed", "error", "canceled", "cancelled"}:
            raise RuntimeError(f"Agnes generation failed: {body.get('error') or body}")
        # Soft exponential growth while pending; ease slightly once in_progress.
        if status_s in {"pending", "queued", "created", ""}:
            interval = min(interval * 1.25, POLL_INTERVAL_MAX)
        else:
            interval = min(max(POLL_INTERVAL_START, interval * 0.95), POLL_INTERVAL_MAX)
        next_sleep = interval
    raise RuntimeError(
        f"Timed out waiting for Agnes video after {POLL_TIMEOUT_MINUTES}m "
        f"(video_id={video_id}, polls={poll_n})"
    )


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
    """Fit into 1080×1920 with cover-crop (fills frame; no letterbox bars)."""
    vf = (
        "scale=1080:1920:force_original_aspect_ratio=increase,"
        "crop=1080:1920"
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
    # Strip hashtags / affiliate comments / AI disclaimer for speech.
    # On-screen burn-in + caption still carry the AI disclosure; TikTok label at post.
    spoken_lines = []
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        if s.startswith("Follow @"):
            continue
        low = s.lower()
        if "ai-generated" in low or "not real footage" in low:
            continue
        if low.startswith("ai-generated visualization"):
            continue
        spoken_lines.append(s)
    spoken = ". ".join(spoken_lines[:6])
    if not spoken:
        spoken = "PickWise product demo."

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


def _probe_duration_sec(path: Path) -> float:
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
    try:
        return max(0.1, float(out))
    except ValueError:
        return 1.0


def mux_voiceover(video: Path, audio: Path, dest: Path) -> Path:
    """Mux VO onto video. Never truncate speech — trail silence + freeze-hold past last word.

    Some players stop at the shorter of A/V. We apad ~2s after TTS and freeze-pad
    the video past that so 'best for …' is fully audible with a clear end hold.
    """
    trail = float(os.environ.get("DEMO_VO_TRAIL_SEC", "2.0"))
    vdur = _probe_duration_sec(video)
    adur = _probe_duration_sec(audio)
    tmp_audio = dest.with_name(dest.stem + "-vo-apad.mp3")
    tmp_video = dest.with_name(dest.stem + "-vo-pad.mp4")
    # Append silence after TTS so the last syllable is not against EOF / AAC priming.
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(audio),
            "-af",
            f"apad=pad_dur={trail:.3f}",
            "-c:a",
            "libmp3lame",
            "-q:a",
            "4",
            str(tmp_audio),
        ],
        check=True,
        capture_output=True,
    )
    adur_pad = _probe_duration_sec(tmp_audio)
    # Video must outlast padded audio (extra 1s margin for frame rounding / AAC).
    target = adur_pad + 1.0
    src_video = video
    if target > vdur + 0.05:
        pad = target - vdur
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-i",
                str(video),
                "-vf",
                f"tpad=stop_mode=clone:stop_duration={pad:.3f}",
                "-an",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                str(tmp_video),
            ],
            check=True,
            capture_output=True,
        )
        src_video = tmp_video
        print(
            f"  VO trail={trail:.1f}s; freeze-padded video {vdur:.2f}s → {target:.2f}s"
        )
    try:
        # Do not use -shortest: video is longer; let audio end inside the hold.
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-i",
                str(src_video),
                "-i",
                str(tmp_audio),
                "-map",
                "0:v:0",
                "-map",
                "1:a:0",
                "-c:v",
                "copy",
                "-c:a",
                "aac",
                "-b:a",
                "128k",
                str(dest),
            ],
            check=True,
            capture_output=True,
        )
    finally:
        tmp_audio.unlink(missing_ok=True)
        tmp_video.unlink(missing_ok=True)

    def _stream_dur(path: Path, sel: str) -> float:
        out = subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-select_streams",
                sel,
                "-show_entries",
                "stream=duration",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                str(path),
            ],
            text=True,
        ).strip()
        try:
            return float(out)
        except ValueError:
            return 0.0

    v_stream = _stream_dur(dest, "v:0")
    a_stream = _stream_dur(dest, "a:0")
    if a_stream > v_stream + 0.05:
        raise RuntimeError(
            f"mux left audio ({a_stream:.2f}s) longer than video ({v_stream:.2f}s); "
            "speech would truncate on playback"
        )
    print(
        f"  muxed VO ok: v={v_stream:.2f}s a={a_stream:.2f}s "
        f"(trail {trail:.1f}s, hold after speech)"
    )
    return dest


def _ensure_composite_still(
    *,
    out_dir: Path,
    state: dict,
    product_url: str,
    composite_prompt: str,
) -> tuple[Path, str, dict]:
    """Reuse saved still when possible; otherwise compose once and persist."""
    still_path = out_dir / "lifestyle-still.jpg"
    force = os.environ.get("AGNES_FORCE_RECOMPOSE", "").strip() in {
        "1",
        "true",
        "True",
        "yes",
    }
    env_url = os.environ.get("AGNES_STILL_URL", "").strip()
    state_url = str(state.get("still_url") or "").strip()
    still_url = env_url or state_url

    if not force and still_path.exists() and still_path.stat().st_size > 1000:
        print(f"Reusing composited still on disk → {still_path.relative_to(ROOT)}")
        if still_url:
            state["still_path"] = str(still_path.relative_to(ROOT))
            state["still_url"] = still_url
            save_lifestyle_state(out_dir, state)
            return still_path, still_url, state
        print(
            "  local still present but no public still_url in resume state; "
            "will recompose to obtain a keyframe URL"
        )

    if not force and still_url and not still_path.exists():
        try:
            print(f"Re-downloading composited still from resume URL…")
            _download(still_url, still_path)
            state["still_path"] = str(still_path.relative_to(ROOT))
            state["still_url"] = still_url
            save_lifestyle_state(out_dir, state)
            return still_path, still_url, state
        except Exception as exc:  # noqa: BLE001
            print(f"  resume still download failed ({exc}); composing fresh")

    still_path, still_url = agnes_compose_scene(
        product_image_url=product_url,
        prompt=composite_prompt,
        dest=still_path,
    )
    state["still_path"] = str(still_path.relative_to(ROOT))
    state["still_url"] = still_url or ""
    save_lifestyle_state(out_dir, state)
    return still_path, still_url or "", state


def generate_agnes_lifestyle(
    *,
    guide: dict,
    product: dict,
    out_dir: Path,
) -> tuple[Path, dict]:
    """Full Agnes pipeline: compose still → 2 video clips → concat → 1080×1920.

    Resumable via output/.../lifestyle-state.json (still_url + per-clip video_ids).
    """
    if not os.environ.get("AGNES_API_KEY", "").strip():
        raise RuntimeError(agnes_missing_key_message())

    out_dir.mkdir(parents=True, exist_ok=True)
    image_rel = str(product.get("image") or "").lstrip("/")
    product_url = pages_image_url(image_rel)
    composite_prompt = build_composite_prompt(guide, product)
    state = load_lifestyle_state(out_dir)
    force_new_clips = os.environ.get("AGNES_FORCE_NEW_CLIPS", "").strip() in {
        "1",
        "true",
        "True",
        "yes",
    }
    # Recompose at most once per generate call even if FORCE_RECOMPOSE stays set.
    need_recompose = os.environ.get("AGNES_FORCE_RECOMPOSE", "").strip() in {
        "1",
        "true",
        "True",
        "yes",
    }
    if force_new_clips:
        print(
            "AGNES_FORCE_NEW_CLIPS=1 — discarding saved video_ids and "
            "local lifestyle-clip-*.mp4 so Agnes creates fresh motion"
        )
        for old in out_dir.glob("lifestyle-clip-*.mp4"):
            old.unlink(missing_ok=True)
        for raw in (out_dir / "lifestyle-raw.mp4",):
            raw.unlink(missing_ok=True)
        state["clips"] = []
        state["single_clip_fallback"] = False
        state["force_new_clips"] = True
        state["note"] = "Fresh clip create requested (AGNES_FORCE_NEW_CLIPS)"
        save_lifestyle_state(out_dir, state)
    if state.get("source_run") or state.get("clips"):
        print(
            f"Loaded resume state ({STATE_FILENAME}): "
            f"clips={len(state.get('clips') or [])} "
            f"still_url={'yes' if state.get('still_url') else 'no'}"
        )

    clip_prompts = build_clip_prompts(guide, product)[:CLIP_COUNT]
    clips: list[Path] = []
    still_path: Path | None = None
    still_url = str(state.get("still_url") or "").strip()
    local_still = out_dir / "lifestyle-still.jpg"
    if (
        not force_new_clips
        and local_still.exists()
        and local_still.stat().st_size > 1000
        and still_url
    ):
        still_path = local_still
        print(f"Resume still ready → {local_still.relative_to(ROOT)}")
    first_frame = still_url or product_url

    single_clip_fallback = False
    for idx, prompt in enumerate(clip_prompts):
        clip_path = out_dir / f"lifestyle-clip-{idx + 1}.mp4"
        if (
            not force_new_clips
            and clip_path.exists()
            and clip_path.stat().st_size > 1000
        ):
            if clip_path not in clips:
                clips.append(clip_path)
            _upsert_clip_state(
                state,
                idx,
                status="completed",
                path=str(clip_path.relative_to(ROOT)),
            )
            save_lifestyle_state(out_dir, state)
            continue

        row = _clip_state(state, idx) or {}
        video_id = "" if force_new_clips else str(row.get("video_id") or "").strip()
        resumed = bool(video_id)
        if resumed:
            print(
                f"Resuming clip {idx + 1} via saved video_id={video_id}"
                + (" (re-download)" if row.get("status") == "completed" else "")
            )
        else:
            if idx > 0:
                print(f"Waiting {CLIP_GAP_SECONDS}s between clip creates…")
                time.sleep(CLIP_GAP_SECONDS)
            # Prefer saved still_url unless we still owe a forced recompose.
            if still_url and not need_recompose:
                print("Reusing saved still_url for keyframe (no recompose)")
                first_frame = still_url
                if not (local_still.exists() and local_still.stat().st_size > 1000):
                    try:
                        _download(still_url, local_still)
                        still_path = local_still
                        state["still_path"] = str(local_still.relative_to(ROOT))
                        save_lifestyle_state(out_dir, state)
                    except Exception as exc:  # noqa: BLE001
                        print(f"  warn: could not cache still_url locally: {exc}")
            else:
                if need_recompose:
                    print("AGNES_FORCE_RECOMPOSE=1 — composing a fresh still")
                    # Ensure _ensure_composite_still does not reuse disk/url.
                    os.environ["AGNES_FORCE_RECOMPOSE"] = "1"
                still_path, still_url, state = _ensure_composite_still(
                    out_dir=out_dir,
                    state=state,
                    product_url=product_url,
                    composite_prompt=composite_prompt,
                )
                need_recompose = False
                first_frame = still_url or product_url
                if not still_url:
                    print(
                        "  warning: composed still has no public URL; "
                        "video keyframe falls back to manufacturer Pages URL"
                    )
            try:
                video_id = agnes_create_video(
                    prompt=prompt,
                    first_frame_url=first_frame,
                    seconds=CLIP_SECONDS,
                )
            except RuntimeError as exc:
                err = str(exc).lower()
                # After retries, if we already have clip(s), ship a single-clip cut.
                if clips and (
                    "queue" in err
                    or "video_queue_full" in err
                    or "busy" in err
                ):
                    print(
                        f"  clip {idx + 1} create still rejected after retries "
                        f"({exc}); falling back to single-clip cut from "
                        f"{len(clips)} finished clip(s) — no further creates"
                    )
                    _upsert_clip_state(
                        state,
                        idx,
                        status="skipped_queue_full",
                        error=str(exc),
                    )
                    state["single_clip_fallback"] = True
                    save_lifestyle_state(out_dir, state)
                    single_clip_fallback = True
                    break
                raise
            _upsert_clip_state(
                state,
                idx,
                video_id=video_id,
                status="submitted",
                prompt=prompt,
            )
            # Persist immediately so a killed job can reuse this task_id.
            save_lifestyle_state(out_dir, state)

        orient_still = (
            still_path
            if still_path and still_path.exists()
            else (local_still if local_still.exists() else None)
        )
        poll_kw = {
            "still_path": orient_still,
            "guide": guide,
            "product": product,
        }
        try:
            agnes_poll_video(video_id, clip_path, **poll_kw)
        except RuntimeError as exc:
            msg = str(exc).lower()
            # Stale resume id: clear and recreate once inside this same run.
            if resumed and (
                "failed" in msg
                or "not found" in msg
                or "404" in msg
                or "invalid" in msg
                or "timed out" in msg
            ):
                # Timed-out completed tasks are rare; only recreate when id is dead.
                if "timed out" in msg:
                    _upsert_clip_state(
                        state,
                        idx,
                        video_id=video_id,
                        status="error",
                        error=str(exc),
                    )
                    save_lifestyle_state(out_dir, state)
                    raise
                print(
                    f"  resume video_id unusable ({exc}); "
                    "clearing id and creating a fresh task once"
                )
                _upsert_clip_state(state, idx, video_id="", status="retry_create")
                save_lifestyle_state(out_dir, state)
                if still_url:
                    first_frame = still_url
                else:
                    still_path, still_url, state = _ensure_composite_still(
                        out_dir=out_dir,
                        state=state,
                        product_url=product_url,
                        composite_prompt=composite_prompt,
                    )
                    first_frame = still_url or product_url
                    orient_still = still_path
                    poll_kw["still_path"] = orient_still
                try:
                    video_id = agnes_create_video(
                        prompt=prompt,
                        first_frame_url=first_frame,
                        seconds=CLIP_SECONDS,
                    )
                except RuntimeError as create_exc:
                    cerr = str(create_exc).lower()
                    if clips and (
                        "queue" in cerr
                        or "video_queue_full" in cerr
                        or "busy" in cerr
                    ):
                        print(
                            f"  recreate blocked by full queue; "
                            f"falling back to single-clip cut from {len(clips)} clip(s)"
                        )
                        _upsert_clip_state(
                            state,
                            idx,
                            status="skipped_queue_full",
                            error=str(create_exc),
                        )
                        state["single_clip_fallback"] = True
                        save_lifestyle_state(out_dir, state)
                        single_clip_fallback = True
                        break
                    raise
                _upsert_clip_state(
                    state,
                    idx,
                    video_id=video_id,
                    status="submitted",
                    prompt=prompt,
                )
                save_lifestyle_state(out_dir, state)
                agnes_poll_video(video_id, clip_path, **poll_kw)
            else:
                _upsert_clip_state(
                    state,
                    idx,
                    video_id=video_id,
                    status="error",
                    error=str(exc),
                )
                save_lifestyle_state(out_dir, state)
                raise

        _upsert_clip_state(
            state,
            idx,
            video_id=video_id,
            status="completed",
            path=str(clip_path.relative_to(ROOT)),
        )
        save_lifestyle_state(out_dir, state)
        clips.append(clip_path)

    if not clips:
        raise RuntimeError("Agnes lifestyle produced no clips to assemble")

    if single_clip_fallback or len(clips) == 1:
        print(
            f"Assembling {'single-clip fallback' if single_clip_fallback else 'single clip'} "
            f"from {clips[0].name} (Remotion/voiceover still applied downstream)"
        )

    joined = out_dir / "lifestyle-joined.mp4"
    if len(clips) == 1:
        shutil.copyfile(clips[0], joined)
    else:
        concat_clips(clips, joined)
    padded = out_dir / "lifestyle-raw.mp4"
    scale_pad_1080x1920(joined, padded)

    if still_path is None:
        candidate = out_dir / "lifestyle-still.jpg"
        still_path = candidate if candidate.exists() else None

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
        "poll_timeout_minutes": POLL_TIMEOUT_MINUTES,
        "poll_interval_start": POLL_INTERVAL_START,
        "poll_interval_max": POLL_INTERVAL_MAX,
        "single_clip_fallback": bool(state.get("single_clip_fallback") or single_clip_fallback),
        "composite_prompt": composite_prompt,
        "clip_prompts": clip_prompts,
        "source_image": image_rel,
        "still": str(still_path.relative_to(ROOT)) if still_path and still_path.exists() else None,
        "still_url": still_url or state.get("still_url") or None,
        "resume_state": STATE_FILENAME,
        "video_ids": [
            (_clip_state(state, i) or {}).get("video_id")
            for i in range(max(len(clips), len(state.get("clips") or [])))
        ],
        "raw_clip": str(padded.relative_to(ROOT)),
    }
    save_lifestyle_state(out_dir, state)
    return padded, meta


# ── HF fallbacks (unchanged intent; used only if Agnes unavailable) ─────────


def _extract_video_path(result: object) -> Path:
    if isinstance(result, (list, tuple)):
        result = result[0]
    if isinstance(result, dict):
        result = (
            result.get("video")
            or result.get("path")
            or result.get("name")
            or result.get("value")
        )
        if isinstance(result, dict):
            result = result.get("video") or result.get("path") or result.get("name")
    if not result:
        raise RuntimeError(f"HF returned empty video path: {result!r}")
    path = Path(str(result))
    if not path.exists():
        raise RuntimeError(f"HF video path missing on disk: {path}")
    return path


def _hf_keyframe_jpeg(image_path: Path, *, max_side: int = 768) -> Path:
    """Downscale portrait still for ZeroGPU Spaces (big JPGs often 500)."""
    from PIL import Image

    img = Image.open(image_path).convert("RGB")
    w, h = img.size
    scale = min(1.0, max_side / max(w, h))
    if scale < 1.0:
        img = img.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.Resampling.LANCZOS)
    out = image_path.with_name(image_path.stem + f"-hf{max_side}.jpg")
    img.save(out, format="JPEG", quality=90)
    return out


def generate_hf_wan(*, image_path: Path, prompt: str, dest: Path) -> Path:
    from gradio_client import Client, handle_file

    token = os.environ.get("HF_TOKEN", "").strip() or None
    key = _hf_keyframe_jpeg(image_path)
    print(f"HF Wan Space: {WAN_SPACE} keyframe={key.name}")
    client = Client(WAN_SPACE, token=token, verbose=False)
    # Current Space signature (Dec 2026): image, prompt, steps, neg, duration,
    # guidance, guidance_2, seed, randomize_seed → (video, seed)
    result = client.predict(
        handle_file(str(key)),
        prompt,
        6.0,
        "blurry, watermark, text, logo, deformed hands, cartoon, morphing",
        3.5,
        1.0,
        1.0,
        42.0,
        False,
        api_name="/generate_video",
    )
    video_path = _extract_video_path(result)
    shutil.copyfile(video_path, dest)
    return dest


def generate_hf_ltx(*, image_path: Path, prompt: str, dest: Path) -> Path:
    from gradio_client import Client, handle_file

    token = os.environ.get("HF_TOKEN", "").strip() or None
    key = _hf_keyframe_jpeg(image_path, max_side=704)
    print(f"HF LTX Space: {LTX_SPACE} keyframe={key.name}")
    client = Client(LTX_SPACE, token=token, verbose=False)
    # Portrait-ish frame; Space defaults are landscape 512×704.
    result = client.predict(
        prompt=prompt,
        negative_prompt="blurry, watermark, text, logo, deformed hands, morphing",
        input_image_filepath=handle_file(str(key)),
        input_video_filepath=None,
        height_ui=704.0,
        width_ui=512.0,
        mode="image-to-video",
        duration_ui=2.0,
        ui_frames_to_use=9.0,
        seed_ui=42,
        randomize_seed=False,
        ui_guidance_scale=1.0,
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
            allow_hf = os.environ.get("AGNES_ALLOW_HF_FALLBACK", "").strip() in {
                "1",
                "true",
                "True",
                "yes",
            }
            # Default: don't burn HF after Agnes errors while the key is set.
            # Opt-in AGNES_ALLOW_HF_FALLBACK=1 → try free HF Wan/LTX motion.
            if prefer == "agnes":
                raise RuntimeError(
                    f"Agnes lifestyle failed (prefer=agnes):\n{exc}"
                ) from exc
            if os.environ.get("AGNES_API_KEY", "").strip() and not allow_hf:
                raise RuntimeError(
                    "Agnes lifestyle failed (not falling back to HF while "
                    "AGNES_API_KEY is set; set AGNES_ALLOW_HF_FALLBACK=1 to "
                    f"try free HF motion):\n{exc}"
                ) from exc
            print("  AGNES_ALLOW_HF_FALLBACK=1 — continuing to HF Wan/LTX")

    # HF single-clip path (prefer=hf, or fallback when Agnes key absent / allowed)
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
