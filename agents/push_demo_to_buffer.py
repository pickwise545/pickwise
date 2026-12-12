#!/usr/bin/env python3
"""Upload a PickWise AI demo MP4 to Buffer's TikTok channel.

Reads output/tiktok-demos/<slug>/demo.mp4 + caption.txt, uploads the video via
Buffer tus, and createPost(mode=addToQueue) with schedulingType=automatic
(notification fallback).

Requires BUFFER_API_KEY and an explicit --approve flag (Richard must have
reviewed the clip). Channel id is auto-resolved when missing/malformed.

Usage:
  python3 agents/push_demo_to_buffer.py --slug fridge-freezer-bins --approve
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "agents"))

from push_to_buffer import (  # noqa: E402
    create_post,
    fetch_account_organizations,
    photo_title,
    resolve_organization_id,
    resolve_tiktok_channel_id,
    upload_local_file,
    wait_for_asset,
)

DEMO_ROOT = ROOT / "output" / "tiktok-demos"
DISCLAIMER = "AI-generated visualization — not real footage of this product."


def load_caption(deck_dir: Path) -> str:
    path = deck_dir / "caption.txt"
    if not path.exists():
        raise FileNotFoundError(f"Missing {path}")
    lines = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        if raw.strip().startswith("# Affiliate"):
            break
        lines.append(raw)
    text = "\n".join(lines).strip()
    if DISCLAIMER.lower() not in text.lower():
        text = f"{DISCLAIMER}\n\n{text}".strip()
    return text


def push_demo(slug: str) -> int:
    api_key = os.environ.get("BUFFER_API_KEY", "").strip()
    if not api_key:
        print(
            "BUFFER_API_KEY is not set.\n"
            "Add it as a GitHub Actions secret on pickwise545/pickwise, or export it locally.",
            file=sys.stderr,
        )
        return 2

    deck_dir = DEMO_ROOT / slug
    video = deck_dir / "demo.mp4"
    if not video.exists():
        print(
            f"Missing {video.relative_to(ROOT)}. Run generate_demo_video.py first.",
            file=sys.stderr,
        )
        return 2

    caption = load_caption(deck_dir)
    title = photo_title(caption, slug)[:90]

    orgs = fetch_account_organizations(api_key)
    org_id = resolve_organization_id(api_key, orgs)
    channel_id = resolve_tiktok_channel_id(api_key, orgs)
    print(f"Uploading demo video for slug={slug} → channel {channel_id}")
    print(f"  file: {video.relative_to(ROOT)} ({video.stat().st_size} bytes)")

    asset = upload_local_file(api_key, org_id, video)
    print(f"  uploaded → asset {asset.get('id')} ({asset.get('status')})")
    asset_id = wait_for_asset(api_key, org_id, asset["id"], asset.get("status", "ready"))

    preferred = os.environ.get("BUFFER_SCHEDULING_TYPE", "automatic").strip() or "automatic"
    attempts = [preferred]
    if preferred != "notification":
        attempts.append("notification")

    last_error = "unknown error"
    for scheduling_type in attempts:
        print(f"createPost schedulingType={scheduling_type} mode=addToQueue asset=video")
        result = create_post(
            api_key,
            channel_id=channel_id,
            text=caption,
            asset_ids=[asset_id],
            title=title,
            scheduling_type=scheduling_type,
            asset_kind="video",
        )
        typename = result.get("__typename")
        if typename == "PostActionSuccess":
            post = result.get("post") or {}
            print(f"Buffered demo post {post.get('id')} dueAt={post.get('dueAt')}")
            return 0
        last_error = str(result.get("message") or result)
        print(f"createPost returned {typename}: {last_error}")
        if scheduling_type == "automatic":
            print("Retrying with schedulingType=notification…")

    raise RuntimeError(f"Buffer createPost failed: {last_error}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--slug", required=True, help="Demo slug under output/tiktok-demos/")
    parser.add_argument(
        "--approve",
        action="store_true",
        help="Required. Confirms Richard reviewed and approved this clip for Buffer.",
    )
    args = parser.parse_args()
    if not args.approve:
        print(
            "Refusing Buffer queue: pass --approve only after Richard has reviewed "
            "output/tiktok-demos/<slug>/demo.mp4.\n"
            "Render for review with: npm run demo-video -- --slug <slug> …",
            file=sys.stderr,
        )
        sys.exit(2)
    try:
        code = push_demo(args.slug.strip())
    except Exception as exc:  # noqa: BLE001
        print(f"Buffer demo push failed: {exc}", file=sys.stderr)
        sys.exit(1)
    sys.exit(code)


if __name__ == "__main__":
    main()
