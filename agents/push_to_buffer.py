#!/usr/bin/env python3
"""Queue a PickWise TikTok carousel in Buffer via the GraphQL API.

Requires BUFFER_API_KEY. Optional:
  BUFFER_TIKTOK_CHANNEL_ID — 24-char TikTok channel id (auto-resolved when missing,
    malformed, or accidentally set to an organization id)
  BUFFER_ORGANIZATION_ID — prefer this org when resolving channels / uploads
  BUFFER_PAGES_BASE — default https://pickwise545.github.io/pickwise
  BUFFER_SCHEDULING_TYPE — automatic (default) or notification
  BUFFER_GRAPHQL_URL — default https://api.buffer.com

Usage:
  python3 agents/push_to_buffer.py --slug fridge-freezer-bins
  python3 agents/push_to_buffer.py --slug spice-drawer-inserts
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
SKIP_MARKER = ROOT / ".auto-publish-skipped"
PAGES_BASE = os.environ.get(
    "BUFFER_PAGES_BASE", "https://pickwise545.github.io/pickwise"
).rstrip("/")
GRAPHQL_URL = os.environ.get("BUFFER_GRAPHQL_URL", "https://api.buffer.com").rstrip("/")
UPLOADS_URL = os.environ.get("BUFFER_UPLOADS_URL", "https://uploads.buffer.com").rstrip("/")
MAX_SLIDES = 10
# Buffer Mongo-style ids are 24 lowercase hex chars.
CHANNEL_ID_RE = re.compile(r"^[a-f0-9]{24}$", re.I)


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


def fetch_account_organizations(api_key: str) -> list[dict]:
    # Nested organizations.channels is often forbidden for API keys; fetch orgs only,
    # then use the top-level channels(input: { organizationId }) query.
    data = graphql(
        api_key,
        """
        query GetOrganizations {
          account {
            organizations {
              id
              name
            }
          }
        }
        """,
    )
    orgs = (((data.get("account") or {}).get("organizations")) or [])
    if not orgs:
        raise RuntimeError("No Buffer organizations found for this API key")
    return orgs


def fetch_organization_channels(api_key: str, organization_id: str) -> list[dict]:
    data = graphql(
        api_key,
        """
        query GetChannels($organizationId: OrganizationId!) {
          channels(input: { organizationId: $organizationId }) {
            id
            name
            displayName
            service
          }
        }
        """,
        {"organizationId": organization_id},
    )
    return list(data.get("channels") or [])


def lookup_channel(api_key: str, channel_id: str) -> dict | None:
    try:
        data = graphql(
            api_key,
            """
            query GetChannel($id: ChannelId!) {
              channel(input: { id: $id }) {
                id
                name
                displayName
                service
              }
            }
            """,
            {"id": channel_id},
        )
    except RuntimeError:
        return None
    return data.get("channel")


def is_channel_id_shape(value: str) -> bool:
    return bool(value and CHANNEL_ID_RE.fullmatch(value.strip()))


def resolve_organization_id(api_key: str, orgs: list[dict] | None = None) -> str:
    env_id = os.environ.get("BUFFER_ORGANIZATION_ID", "").strip()
    if env_id:
        return env_id
    orgs = orgs if orgs is not None else fetch_account_organizations(api_key)
    org_id = orgs[0]["id"]
    label = orgs[0].get("name") or ""
    print(f"Using Buffer organization {org_id}" + (f" ({label})" if label else ""))
    return org_id


def list_tiktok_channels(api_key: str, orgs: list[dict]) -> list[dict]:
    preferred_org = os.environ.get("BUFFER_ORGANIZATION_ID", "").strip()
    ordered_orgs = list(orgs)
    if preferred_org:
        ordered_orgs = sorted(
            orgs,
            key=lambda org: 0 if str(org.get("id", "")).strip() == preferred_org else 1,
        )

    tiktok_channels: list[dict] = []
    for org in ordered_orgs:
        org_id = str(org.get("id") or "").strip()
        if not org_id:
            continue
        for channel in fetch_organization_channels(api_key, org_id):
            service = str(channel.get("service") or "").strip().lower()
            channel_id = str(channel.get("id") or "").strip()
            if service == "tiktok" and channel_id:
                tiktok_channels.append(
                    {
                        "id": channel_id,
                        "name": channel.get("displayName")
                        or channel.get("name")
                        or "(unnamed)",
                        "org_id": org_id,
                        "org_name": org.get("name") or "",
                    }
                )
    return tiktok_channels


def resolve_tiktok_channel_id(api_key: str, orgs: list[dict] | None = None) -> str:
    """Return a real 24-char TikTok channel id, resolving via GraphQL when needed."""
    env_channel = os.environ.get("BUFFER_TIKTOK_CHANNEL_ID", "").strip()
    orgs = orgs if orgs is not None else fetch_account_organizations(api_key)
    org_ids = {str(org.get("id", "")).strip() for org in orgs if org.get("id")}

    needs_resolve = False
    reason = ""
    if not env_channel:
        needs_resolve = True
        reason = "BUFFER_TIKTOK_CHANNEL_ID is not set"
    elif not is_channel_id_shape(env_channel):
        needs_resolve = True
        reason = (
            f"BUFFER_TIKTOK_CHANNEL_ID={env_channel!r} is malformed "
            "(expected a 24-character hex channel id)"
        )
    elif env_channel in org_ids:
        needs_resolve = True
        reason = (
            f"BUFFER_TIKTOK_CHANNEL_ID={env_channel} matches an organization id, "
            "not a TikTok channel id"
        )
    else:
        # Validate via channel(id) when possible; otherwise accept the shaped id.
        looked_up = lookup_channel(api_key, env_channel)
        if looked_up:
            service = str(looked_up.get("service") or "").strip().lower()
            if service and service != "tiktok":
                needs_resolve = True
                reason = (
                    f"BUFFER_TIKTOK_CHANNEL_ID={env_channel} is a {service} channel, "
                    "not TikTok"
                )
            else:
                name = looked_up.get("displayName") or looked_up.get("name") or "(unnamed)"
                print(f"Buffer TikTok channel: {name} ({env_channel})")
                return env_channel
        else:
            print(f"Buffer TikTok channel: (id {env_channel})")
            return env_channel

    tiktok_channels = list_tiktok_channels(api_key, orgs)
    if not tiktok_channels:
        raise RuntimeError(
            "No TikTok channels found via channels(input: { organizationId }) "
            "for this Buffer account"
        )

    chosen = tiktok_channels[0]
    print(f"Resolving TikTok channelId via GraphQL ({reason})")
    print(f"Buffer TikTok channel: {chosen['name']} ({chosen['id']})")
    if len(tiktok_channels) > 1:
        extras = ", ".join(f"{ch['name']} ({ch['id']})" for ch in tiktok_channels[1:])
        print(f"Other TikTok channels available: {extras}")
    return chosen["id"]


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


def guess_mime(path: Path) -> str:
    ext = path.suffix.lower()
    return {
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".webp": "image/webp",
        ".gif": "image/gif",
        ".mp4": "video/mp4",
        ".mov": "video/quicktime",
        ".webm": "video/webm",
    }.get(ext, "application/octet-stream")


def upload_local_file(api_key: str, org_id: str, path: Path) -> dict:
    """Upload a local image or video via Buffer tus (single-shot body)."""
    body = path.read_bytes()
    mime = guess_mime(path)
    metadata = (
        f"filename {b64(path.name)},"
        f"filetype {b64(mime)},"
        f"organizationId {b64(org_id)}"
    )
    # Videos can be larger; give tus more time than PNGs.
    timeout = 300 if mime.startswith("video/") else 120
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
        timeout=timeout,
    )
    if status not in (200, 201) or not isinstance(data, dict) or not data.get("id"):
        raise RuntimeError(f"File upload failed HTTP {status}: {data}")
    return data


def wait_for_asset(api_key: str, org_id: str, asset_id: str, status: str) -> str:
    if status == "ready":
        return asset_id
    delay = 5.0
    # Videos often need longer processing than PNGs.
    for _ in range(16):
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
    asset_kind: str = "image",
) -> dict:
    """Create a Buffer post. asset_kind is 'image' or 'video'."""
    kind = (asset_kind or "image").strip().lower()
    if kind not in {"image", "video"}:
        raise ValueError(f"Unsupported asset_kind: {asset_kind}")
    assets = [{kind: {"id": asset_id}} for asset_id in asset_ids]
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
            "assets": assets,
            "metadata": {"tiktok": {"title": title}},
        }
    }
    data = graphql(api_key, mutation, variables)
    result = data.get("createPost") or {}
    return result


def push_slug(slug: str) -> int:
    api_key = os.environ.get("BUFFER_API_KEY", "").strip()
    if not api_key:
        print("BUFFER_API_KEY is not set — skipping Buffer queue.")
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

    orgs = fetch_account_organizations(api_key)
    org_id = resolve_organization_id(api_key, orgs)
    channel_id = resolve_tiktok_channel_id(api_key, orgs)
    print(f"Queueing {len(slides)} slides for slug={slug} → channel {channel_id}")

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


def resolve_slug_arg(raw: str | None) -> str | None:
    if not raw:
        return None
    text = raw.strip().strip("/")
    if not text:
        return None
    path = Path(text)
    # Accept absolute/relative deck dirs, or a bare slug string.
    if path.is_dir() and (path / "caption.txt").exists():
        return path.name
    if path.name and path.name != "tiktok" and "/" not in text and "\\" not in text:
        return path.name
    # output/tiktok/<slug> style paths that may not exist yet on this machine
    parts = path.parts
    if "tiktok" in parts:
        idx = parts.index("tiktok")
        if idx + 1 < len(parts):
            return parts[idx + 1]
    return path.name if path.name not in {"", "tiktok"} else None


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--slug",
        help="Guide slug under output/tiktok/<slug>/ (any published guide)",
    )
    parser.add_argument(
        "path",
        nargs="?",
        help="Optional path to a deck directory or a slug",
    )
    args = parser.parse_args()

    slug = resolve_slug_arg(args.slug) or resolve_slug_arg(args.path)
    if not slug and SKIP_MARKER.exists():
        print("Auto-publish skipped — not queueing Buffer.")
        sys.exit(0)
    if not slug:
        marker = ROOT / "data" / ".last-published-slug"
        if marker.exists():
            slug = marker.read_text(encoding="utf-8").strip() or None
    if not slug:
        available = sorted(
            p.name for p in TIKTOK_ROOT.iterdir() if p.is_dir()
        ) if TIKTOK_ROOT.is_dir() else []
        hint = f" Available slugs: {', '.join(available)}" if available else ""
        print(f"Usage: push_to_buffer.py --slug <guide-slug>{hint}", file=sys.stderr)
        sys.exit(2)

    try:
        code = push_slug(slug)
    except Exception as exc:  # noqa: BLE001
        print(f"Buffer push failed: {exc}", file=sys.stderr)
        sys.exit(1)
    sys.exit(code)


if __name__ == "__main__":
    main()
