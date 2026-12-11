#!/usr/bin/env python3
"""Queue a PickWise TikTok carousel in Buffer via the GraphQL API.

Requires BUFFER_API_KEY and BUFFER_TIKTOK_CHANNEL_ID. Optional:
  BUFFER_ORGANIZATION_ID — skip the account lookup
  BUFFER_PAGES_BASE — default https://pickwise545.github.io/pickwise
  BUFFER_SCHEDULING_TYPE — automatic (default) or notification
  BUFFER_GRAPHQL_URL — default https://api.buffer.com

Usage:
  python3 agents/push_to_buffer.py --slug fridge-freezer-bins
  python3 agents/push_to_buffer.py output/tiktok/fridge-freezer-bins
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TIKTOK_ROOT = ROOT / "output" / "tiktok"
PAGES_BASE = os.environ.get(
    "BUFFER_PAGES_BASE", "https://pickwise545.github.io/pickwise"
).rstrip("/")
GRAPHQL_URL = os.environ.get("BUFFER_GRAPHQL_URL", "https://api.buffer.com").rstrip("/")
UPLOADS_URL = os.environ.get("BUFFER_UPLOADS_URL", "https://uploads.buffer.com").rstrip("/")
MAX_SLIDES = 10


def b64(value: str) -> str:
    return base64.b64encode(value.encode("utf-8")).decode("ascii")


def http_json(
    url: str,
    *,
    method: str = "POST",
    headers: dict[str, str] | None = None,
    payload: dict | None = None,
    raw_body: bytes | None = None,
    timeout: int = 120,
) -> tuple[int, dict | str]:
    data = raw_body
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, method=method)
    for key, value in (headers or {}).items():
        req.add_header(key, value)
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


def graphql(api_key: str, query: str, variables: dict | None = None) -> dict:
    status, data = http_json(
        GRAPHQL_URL,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        payload={"query": query, "variables": variables or {}},
    )
    if status >= 400:
        raise RuntimeError(f"Buffer GraphQL HTTP {status}: {data}")
    if not isinstance(data, dict):
        raise RuntimeError(f"Buffer GraphQL returned non-JSON: {data!r}")
    if data.get("errors"):
        raise RuntimeError(f"Buffer GraphQL errors: {json.dumps(data['errors'])[:600]}")
    return data.get("data") or {}


def resolve_organization_id(api_key: str) -> str:
    env_id = os.environ.get("BUFFER_ORGANIZATION_ID", "").strip()
    if env_id:
        return env_id
    data = graphql(
        api_key,
        """
        query GetOrganizations {
          account {
            organizations { id name }
          }
        }
        """,
    )
    orgs = (((data.get("account") or {}).get("organizations")) or [])
    if not orgs:
        raise RuntimeError("No Buffer organizations found for this API key")
    org_id = orgs[0]["id"]
    print(f"Using Buffer organization {org_id}" + (f" ({orgs[0].get('name')})" if orgs[0].get("name") else ""))
    return org_id


def list_slides(deck_dir: Path) -> list[Path]:
    slides = sorted(
        p
        for p in deck_dir.iterdir()
        if p.is_file() and re.match(r"^\d{2}-.+\.png$", p.name, re.I)
    )
    return slides[:MAX_SLIDES]


def public_url(slug: str, filename: str) -> str:
    return f"{PAGES_BASE}/tiktok/{slug}/{filename}"


def caption_text(deck_dir: Path) -> str:
    path = deck_dir / "caption.txt"
    if not path.exists():
        raise FileNotFoundError(f"Missing caption.txt in {deck_dir}")
    lines = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        if raw.strip().startswith("# Affiliate") or raw.strip().startswith("# #ad"):
            break
        if raw.strip().startswith("# Affiliate / paid"):
            break
        lines.append(raw)
    text = "\n".join(lines).strip()
    # Drop trailing disclosure comment block if present mid-file
    cleaned = []
    for line in text.splitlines():
        if line.strip().startswith("# Affiliate"):
            break
        cleaned.append(line)
    return "\n".join(cleaned).strip()


def photo_title(caption: str, slug: str) -> str:
    first = next((ln.strip() for ln in caption.splitlines() if ln.strip()), "")
    title = first or slug.replace("-", " ").title()
    return title[:90]


def url_reachable(url: str) -> bool:
    req = urllib.request.Request(url, method="HEAD")
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return 200 <= resp.getcode() < 400
    except Exception:  # noqa: BLE001
        try:
            req = urllib.request.Request(url, method="GET")
            with urllib.request.urlopen(req, timeout=15) as resp:
                return 200 <= resp.getcode() < 400
        except Exception:  # noqa: BLE001
            return False


def upload_from_url(api_key: str, org_id: str, url: str, filename: str) -> dict:
    status, data = http_json(
        f"{UPLOADS_URL}/uploads/url",
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "Prefer": "wait=30",
        },
        payload={
            "url": url,
            "metadata": {"name": filename, "organizationId": org_id},
        },
        timeout=90,
    )
    if status not in (200, 202) or not isinstance(data, dict) or not data.get("id"):
        raise RuntimeError(f"URL upload failed HTTP {status}: {data}")
    return data


def upload_local_file(api_key: str, org_id: str, path: Path) -> dict:
    body = path.read_bytes()
    metadata = (
        f"filename {b64(path.name)},"
        f"organizationId {b64(org_id)}"
    )
    status, data = http_json(
        f"{UPLOADS_URL}/uploads",
        headers={
            "Authorization": f"Bearer {api_key}",
            "Tus-Resumable": "1.0.0",
            "Content-Type": "application/offset+octet-stream",
            "Upload-Length": str(len(body)),
            "Upload-Metadata": metadata,
        },
        raw_body=body,
        timeout=120,
    )
    if status not in (200, 201) or not isinstance(data, dict) or not data.get("id"):
        raise RuntimeError(f"File upload failed HTTP {status}: {data}")
    return data


def wait_for_asset(api_key: str, org_id: str, asset_id: str, status: str) -> str:
    if status == "ready":
        return asset_id
    delay = 5.0
    for _ in range(8):
        time.sleep(delay)
        data = graphql(
            api_key,
            """
            query GetAssets($organizationId: OrganizationId!, $ids: [AssetId!]!) {
              assets(input: { organizationId: $organizationId, ids: $ids }) {
                edges { node { id status } }
              }
            }
            """,
            {"organizationId": org_id, "ids": [asset_id]},
        )
        edges = (((data.get("assets") or {}).get("edges")) or [])
        if not edges:
            raise RuntimeError(f"Asset {asset_id} not found while polling")
        node = edges[0]["node"]
        st = node.get("status")
        if st == "ready":
            return asset_id
        if st == "failed":
            raise RuntimeError(f"Asset {asset_id} failed processing")
        delay = min(delay * 2, 60)
    raise RuntimeError(f"Timed out waiting for asset {asset_id}")


def upload_slide(api_key: str, org_id: str, slug: str, slide: Path) -> str:
    pages_url = public_url(slug, slide.name)
    print(f"  slide {slide.name} → {pages_url}")
    asset: dict | None = None
    if url_reachable(pages_url):
        try:
            asset = upload_from_url(api_key, org_id, pages_url, slide.name)
            print(f"    uploaded from Pages URL → asset {asset.get('id')} ({asset.get('status')})")
        except Exception as exc:  # noqa: BLE001
            print(f"    Pages URL upload failed ({exc}); falling back to local file")
    if asset is None:
        asset = upload_local_file(api_key, org_id, slide)
        print(f"    uploaded local file → asset {asset.get('id')} ({asset.get('status')})")
    return wait_for_asset(api_key, org_id, asset["id"], asset.get("status", "ready"))


def create_post(
    api_key: str,
    *,
    channel_id: str,
    text: str,
    asset_ids: list[str],
    title: str,
    scheduling_type: str,
) -> dict:
    mutation = """
    mutation CreatePost($input: CreatePostInput!) {
      createPost(input: $input) {
        __typename
        ... on PostActionSuccess {
          post { id dueAt text }
        }
        ... on MutationError {
          message
        }
      }
    }
    """
    variables = {
        "input": {
            "text": text,
            "channelId": channel_id,
            "schedulingType": scheduling_type,
            "mode": "addToQueue",
            "assets": [{"image": {"id": asset_id}} for asset_id in asset_ids],
            "metadata": {"tiktok": {"title": title}},
        }
    }
    data = graphql(api_key, mutation, variables)
    result = data.get("createPost") or {}
    return result


def push_slug(slug: str) -> int:
    api_key = os.environ.get("BUFFER_API_KEY", "").strip()
    channel_id = os.environ.get("BUFFER_TIKTOK_CHANNEL_ID", "").strip()
    if not api_key or not channel_id:
        print(
            "Buffer credentials not set "
            "(BUFFER_API_KEY / BUFFER_TIKTOK_CHANNEL_ID) — skipping Buffer queue."
        )
        return 0

    deck_dir = TIKTOK_ROOT / slug
    if not deck_dir.is_dir():
        print(f"No TikTok deck at {deck_dir.relative_to(ROOT)} — skipping Buffer.", file=sys.stderr)
        return 0

    slides = list_slides(deck_dir)
    if not slides:
        print(f"No numbered PNG slides in {deck_dir} — skipping Buffer.", file=sys.stderr)
        return 0

    caption = caption_text(deck_dir)
    title = photo_title(caption, slug)
    print(f"Queueing {len(slides)} slides for @{slug} to Buffer TikTok channel {channel_id}")

    org_id = resolve_organization_id(api_key)
    asset_ids = [upload_slide(api_key, org_id, slug, slide) for slide in slides]

    preferred = os.environ.get("BUFFER_SCHEDULING_TYPE", "automatic").strip() or "automatic"
    attempts = [preferred]
    if preferred != "notification":
        attempts.append("notification")

    last_error = "unknown error"
    for scheduling_type in attempts:
        print(f"createPost schedulingType={scheduling_type} mode=addToQueue")
        result = create_post(
            api_key,
            channel_id=channel_id,
            text=caption,
            asset_ids=asset_ids,
            title=title,
            scheduling_type=scheduling_type,
        )
        typename = result.get("__typename")
        if typename == "PostActionSuccess":
            post = result.get("post") or {}
            print(f"Buffered post {post.get('id')} dueAt={post.get('dueAt')}")
            return 0
        last_error = str(result.get("message") or result)
        print(f"createPost returned {typename}: {last_error}")
        if scheduling_type == "automatic":
            print("Retrying with schedulingType=notification…")

    raise RuntimeError(f"Buffer createPost failed: {last_error}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--slug", help="Guide slug under output/tiktok/<slug>/")
    parser.add_argument(
        "path",
        nargs="?",
        help="Optional path to a deck directory or a slug",
    )
    args = parser.parse_args()

    slug = args.slug
    if not slug and args.path:
        path = Path(args.path)
        slug = path.name if path.name != "tiktok" else None
        if path.is_dir() and (path / "caption.txt").exists():
            slug = path.name
    if not slug:
        # Fall back to last published marker from auto_publish_next
        marker = ROOT / "data" / ".last-published-slug"
        if marker.exists():
            slug = marker.read_text(encoding="utf-8").strip()
    if not slug:
        print("Usage: push_to_buffer.py --slug <guide-slug>", file=sys.stderr)
        sys.exit(2)

    try:
        code = push_slug(slug)
    except Exception as exc:  # noqa: BLE001
        print(f"Buffer push failed: {exc}", file=sys.stderr)
        sys.exit(1)
    sys.exit(code)


if __name__ == "__main__":
    main()
