#!/usr/bin/env python3
"""Delete one or more Buffer posts by id (queued / scheduled).

Requires BUFFER_API_KEY.

Usage:
  python3 agents/delete_buffer_posts.py 6b1db140669944ad5ff5905f 6b1db3eb669944ad5ff629a3
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "agents"))

from push_to_buffer import graphql  # noqa: E402


def get_post(api_key: str, post_id: str) -> dict | None:
    """Return the post dict, or None if Buffer reports NOT_FOUND."""
    # Inline HTTP so a deleted post (NOT_FOUND) is not treated as a hard failure.
    from push_to_buffer import GRAPHQL_URL, http_json

    query = """
    query GetPost($input: PostInput!) {
      post(input: $input) {
        id
        text
        status
        dueAt
      }
    }
    """
    status, data = http_json(
        GRAPHQL_URL,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        payload={"query": query, "variables": {"input": {"id": post_id}}},
        timeout=60,
    )
    if status != 200 or not isinstance(data, dict):
        raise RuntimeError(f"Buffer post query failed HTTP {status}: {data}")
    errors = data.get("errors") or []
    if errors:
        codes = [str((e.get("extensions") or {}).get("code") or "") for e in errors]
        msgs = " ".join(str(e.get("message") or "") for e in errors)
        if any(c == "NOT_FOUND" for c in codes) or "not found" in msgs.lower():
            return None
        raise RuntimeError(f"Buffer GraphQL errors: {errors}")
    return (data.get("data") or {}).get("post")


def delete_post(api_key: str, post_id: str) -> dict:
    data = graphql(
        api_key,
        """
        mutation DeletePost($input: DeletePostInput!) {
          deletePost(input: $input) {
            __typename
            ... on DeletePostSuccess { id }
            ... on MutationError { message }
            ... on VoidMutationError { message }
          }
        }
        """,
        {"input": {"id": post_id}},
    )
    return data.get("deletePost") or {}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("post_ids", nargs="+", help="Buffer post id(s) to delete")
    args = parser.parse_args()

    api_key = os.environ.get("BUFFER_API_KEY", "").strip()
    if not api_key:
        print("BUFFER_API_KEY is not set", file=sys.stderr)
        sys.exit(2)

    failures = 0
    for post_id in args.post_ids:
        post_id = post_id.strip()
        print(f"=== {post_id} ===")
        before = get_post(api_key, post_id)
        if before:
            print(
                f"  before: status={before.get('status')} dueAt={before.get('dueAt')} "
                f"text={(before.get('text') or '')[:80]!r}"
            )
        else:
            print("  before: post not found (already gone?)")

        result = delete_post(api_key, post_id)
        typename = result.get("__typename")
        message = str(result.get("message") or "")
        if typename == "DeletePostSuccess":
            print(f"  deleted: {result.get('id')}")
        elif before is None and "not found" in message.lower():
            print(f"  already gone (delete returned {typename}: {message})")
        else:
            print(f"  delete failed: {typename} {message or result}")
            failures += 1
            continue

        after = get_post(api_key, post_id)
        if after:
            print(f"  AFTER CHECK FAILED — still present: {after}")
            failures += 1
        else:
            print("  confirmed gone (post query returned null)")

    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
