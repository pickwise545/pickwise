#!/usr/bin/env python3
"""Pop the next PickWise topic and publish a full guide + TikTok deck.

Covers everyday gear across home, tech, garage, auto, pet, outdoor, and kitchen.
LLM order: GEMINI_API_KEY (gemini-3.5-flash-lite) → optional Venice
(VENICE_API_KEY, else PICKWISE545_API_KEY, else PICKWISE_API_KEY) → optional
OpenAI (OPENAI_API_KEY, else OPENAI_API). Standard names win when both a
standard name and an alias are set. Venice defaults to zai-org-glm-5-2 at
https://api.venice.ai/api/v1 and does not send response_format; guide JSON is
parsed from the model text. When the topic queue is empty, the LLM invents a
diverse high-intent topic. Seeded blueprints cover early kitchen topics when
no key is set. If data/<slug>.json already exists, generation is skipped and
the pipeline still refreshes manufacturer photos and TikTok slides.
New Amazon retailer links get tag=pickwise545-20.
Guide retailer buttons keep Amazon and brand-site links. Walmart and Target
buttons stay off until those stores approve PickWise.

Usage:
  python3 agents/auto_publish_next.py
  python3 agents/auto_publish_next.py --count 4
  python3 agents/auto_publish_next.py --dry-run
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import parse_qsl, quote_plus, urlencode, urlparse, urlunparse

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
QUEUE_PATH = DATA_DIR / "topic-queue.txt"
SUBCATEGORY_CATALOG_PATH = DATA_DIR / "subcategories.json"
NON_GUIDE_JSON = {"verified-product-photos.json", "subcategories.json"}
PLACEHOLDER_DIR = ROOT / "public" / "images" / "placeholders"
UPDATED = "2026-12-11"
DEFAULT_VENICE_BASE_URL = "https://api.venice.ai/api/v1"
DEFAULT_VENICE_MODEL = "zai-org-glm-5-2"
AMAZON_ASSOCIATE_TAG = (
    os.environ.get("AMAZON_ASSOCIATE_TAG", "pickwise545-20").strip() or "pickwise545-20"
)
DOLLAR_AMOUNT = re.compile(r"\$\s*\d")
GUIDE_SECTIONS = (
    "Kitchen",
    "Garage",
    "Car",
    "Office",
    "Storage",
    "Bathroom",
    "Pet",
    "Outdoor",
    "Shed",
)

sys.path.insert(0, str(ROOT / "agents"))


def _first_env(*names: str) -> str:
    """Return the first non-empty env value. Earlier names win."""
    for name in names:
        value = os.environ.get(name, "").strip()
        if value:
            return value
    return ""


def venice_api_key() -> str:
    """Venice key: standard name first, then Richard's PickWise aliases."""
    return _first_env("VENICE_API_KEY", "PICKWISE545_API_KEY", "PICKWISE_API_KEY")


def openai_api_key() -> str:
    """OpenAI key: standard name first, then OPENAI_API."""
    return _first_env("OPENAI_API_KEY", "OPENAI_API")


def venice_base_url() -> str:
    return os.environ.get("VENICE_BASE_URL", DEFAULT_VENICE_BASE_URL).strip() or DEFAULT_VENICE_BASE_URL


def venice_model() -> str:
    """Venice model. VENICE_MODEL wins when set; otherwise GLM 5.2."""
    return os.environ.get("VENICE_MODEL", DEFAULT_VENICE_MODEL).strip() or DEFAULT_VENICE_MODEL


def amazon_search_url(query: str) -> str:
    encoded = quote_plus((query or "").strip()) or "pickwise"
    return f"https://www.amazon.com/s?k={encoded}&tag={AMAZON_ASSOCIATE_TAG}"


def tag_amazon_url(url: str) -> str:
    raw = (url or "").strip()
    if not raw:
        return raw
    parsed = urlparse(raw)
    host = (parsed.netloc or "").lower()
    if host.endswith("amzn.to") or host.endswith("amzn.com"):
        return raw
    if "amazon." not in host:
        return raw
    pairs = [
        (key, value)
        for key, value in parse_qsl(parsed.query, keep_blank_values=True)
        if key.lower() != "tag"
    ]
    pairs.append(("tag", AMAZON_ASSOCIATE_TAG))
    return urlunparse(
        (
            parsed.scheme or "https",
            parsed.netloc or "www.amazon.com",
            parsed.path or "/",
            parsed.params,
            urlencode(pairs),
            parsed.fragment,
        )
    )


UNAPPROVED_RETAILER_NAMES = {"walmart", "target"}
UNAPPROVED_RETAILER_HOSTS = ("walmart.com", "target.com")


def _retailer_host(url: str) -> str:
    try:
        return (urlparse(url).hostname or "").lower()
    except ValueError:
        return ""


def is_unapproved_retailer(row: dict) -> bool:
    """Walmart and Target stay off guides until those stores approve PickWise."""
    name = str(row.get("name") or "").strip().lower()
    if name in UNAPPROVED_RETAILER_NAMES:
        return True
    host = _retailer_host(str(row.get("url") or ""))
    return any(host == blocked or host.endswith("." + blocked) for blocked in UNAPPROVED_RETAILER_HOSTS)


def omit_unapproved_retailers(guide: dict) -> None:
    """Keep Amazon and brand-site retailer rows; drop Walmart and Target."""
    for product in guide.get("products") or []:
        product["retailers"] = [
            row
            for row in (product.get("retailers") or [])
            if isinstance(row, dict) and not is_unapproved_retailer(row)
        ]


def apply_amazon_affiliate_links(guide: dict) -> None:
    """Give new-guide Amazon buttons the approved Associates search/tag pattern."""
    omit_unapproved_retailers(guide)
    for product in guide.get("products") or []:
        retailers = list(product.get("retailers") or [])
        query = " ".join(
            part
            for part in (
                str(product.get("brand") or "").strip(),
                str(product.get("name") or "").strip(),
            )
            if part
        )
        amazon_rows = [
            row for row in retailers if str(row.get("name", "")).lower() == "amazon"
        ]
        if not amazon_rows:
            retailers.append(
                {
                    "name": "Amazon",
                    "url": amazon_search_url(query),
                    "rel": "sponsored noopener",
                }
            )
        else:
            for row in amazon_rows:
                current = str(row.get("url") or "").strip()
                row["url"] = tag_amazon_url(current) if current else amazon_search_url(query)
                row.setdefault("rel", "sponsored noopener")
        product["retailers"] = retailers


def _is_walmart_creator_url(url: str) -> bool:
    lowered = (url or "").lower()
    return any(
        marker in lowered
        for marker in (
            "creator.walmart.com",
            "walmart.com/creator",
            "goto.walmart.com",
        )
    )


def slugify_topic(topic: str) -> str:
    text = topic.lower()
    text = re.sub(r"&", " and ", text)
    text = re.sub(r"[^a-z0-9]+", "-", text)
    return text.strip("-")[:72] or "guide"


def read_queue() -> list[str]:
    if not QUEUE_PATH.exists():
        return []
    lines = []
    for raw in QUEUE_PATH.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line and not line.startswith("#"):
            lines.append(line)
    return lines


def write_queue(topics: list[str]) -> None:
    QUEUE_PATH.parent.mkdir(parents=True, exist_ok=True)
    body = "\n".join(topics)
    QUEUE_PATH.write_text((body + "\n") if body else "", encoding="utf-8")


def ensure_placeholder(slug: str, label: str) -> str:
    PLACEHOLDER_DIR.mkdir(parents=True, exist_ok=True)
    rel = f"images/placeholders/{slug}.svg"
    path = ROOT / "public" / rel
    if path.exists():
        return rel
    # Prefer shared catalog art when present
    aliases = {
        "clear-fridge-and-freezer-organizer-bins": "fridge-bins.svg",
        "fridge-freezer-bins": "fridge-bins.svg",
        "tiered-and-angled-spice-drawer-organizers": "spice-drawers.svg",
        "spice-drawer-inserts": "spice-drawers.svg",
        "over-the-door-pantry-and-cabinet-racks": "over-door.svg",
        "over-the-door-racks": "over-door.svg",
        "slim-rolling-utility-carts-for-tight-gaps": "rolling-carts.svg",
        "narrow-rolling-carts": "rolling-carts.svg",
    }
    alias = aliases.get(slug)
    if alias and (PLACEHOLDER_DIR / alias).exists():
        return f"images/placeholders/{alias}"

    svg = f'''<svg xmlns="http://www.w3.org/2000/svg" width="640" height="480" viewBox="0 0 640 480" role="img" aria-label="{label}">
  <defs>
    <linearGradient id="g" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="#ece7df"/>
      <stop offset="100%" stop-color="#5f7d5f" stop-opacity="0.45"/>
    </linearGradient>
  </defs>
  <rect width="640" height="480" rx="28" fill="url(#g)"/>
  <rect x="70" y="70" width="500" height="340" rx="24" fill="#fffcf8" stroke="#5f7d5f" stroke-width="6"/>
  <rect x="140" y="140" width="360" height="40" rx="10" fill="#5f7d5f" opacity="0.25"/>
  <rect x="160" y="210" width="320" height="40" rx="10" fill="#5f7d5f" opacity="0.18"/>
  <rect x="180" y="280" width="280" height="40" rx="10" fill="#5f7d5f" opacity="0.12"/>
  <text x="320" y="390" text-anchor="middle" font-family="Georgia, serif" font-size="26" fill="#2f3430">{label}</text>
</svg>
'''
    path.write_text(svg, encoding="utf-8")
    return rel


# Canonical slug overrides so queue titles map to existing guide files.
SLUG_OVERRIDES = {
    "clear-fridge-and-freezer-organizer-bins": "fridge-freezer-bins",
    "tiered-and-angled-spice-drawer-organizers": "spice-drawer-inserts",
    "over-the-door-pantry-and-cabinet-racks": "over-the-door-racks",
    "slim-rolling-utility-carts-for-tight-gaps": "narrow-rolling-carts",
    "pot-and-pan-lid-organizers-for-deep-cabinets": "pot-lid-organizers",
    "under-cabinet-mug-and-stemware-racks": "under-cabinet-racks",
    "stackable-produce-and-potato-onion-bins": "produce-bins",
    "sink-caddy-and-sponge-holders-for-narrow-counters": "sink-caddies",
    "lazy-susan-turntables-for-corner-cabinets": "lazy-susans",
}


def resolve_slug(topic: str) -> str:
    base = slugify_topic(topic)
    return SLUG_OVERRIDES.get(base, base)


def infer_section(topic: str, title: str = "", category: str = "") -> str:
    """Pick a top-level browse label from the topic, title, and catalog kicker."""
    text = f"{topic} {title} {category}".lower()
    rules = (
        ("Pet", ("pet carrier", "pet carriers", "under-seat pet", "dog crate", "cat carrier")),
        ("Bathroom", ("bathroom", "toilet", "vanity")),
        ("Shed", ("shed",)),
        ("Outdoor", ("patio", "outdoor", "deck furniture")),
        (
            "Car",
            (
                "jump starter",
                "tire inflator",
                "for cars",
                "car vacuum",
                "vehicle",
                "automotive",
            ),
        ),
        ("Garage", ("garage", "wall track", "pegboard")),
        (
            "Office",
            (
                "under-desk",
                "under desk",
                "cable management",
                "monitor arm",
                "desk ",
                "office",
                "power strip",
                "surge protector",
            ),
        ),
        ("Storage", ("rolling cart", "utility cart", "storage cart", "rolling storage")),
        (
            "Kitchen",
            (
                "pantry",
                "fridge",
                "freezer",
                "drawer",
                "cabinet",
                "sink",
                "spice",
                "lid",
                "mug",
                "produce",
                "canister",
                "lazy susan",
                "kitchen",
                "tumbler",
                "coffee mug",
            ),
        ),
    )
    for section, needles in rules:
        if any(needle in text for needle in needles):
            return section
    return "Storage"


def ensure_section(guide: dict, topic: str = "") -> None:
    current = str(guide.get("section") or "").strip()
    titled = {item.lower(): item for item in GUIDE_SECTIONS}
    if current.lower() in titled:
        guide["section"] = titled[current.lower()]
        return
    guide["section"] = infer_section(
        topic,
        str(guide.get("title") or ""),
        str(guide.get("category") or ""),
    )


def load_subcategory_catalog() -> dict:
    if not SUBCATEGORY_CATALOG_PATH.exists():
        return {}
    try:
        data = json.loads(SUBCATEGORY_CATALOG_PATH.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def _guide_search_text(guide: dict, topic: str = "") -> str:
    return " ".join(
        part
        for part in (
            topic,
            str(guide.get("title") or ""),
            str(guide.get("category") or ""),
            str(guide.get("subtitle") or ""),
            str(guide.get("catalog_blurb") or ""),
            str(guide.get("subcategory") or ""),
        )
        if str(part).strip()
    ).lower()


def infer_subcategory(guide: dict, topic: str = "") -> str:
    """Pick a product-type label from the catalog, then the catalog kicker."""
    section = str(guide.get("section") or "").strip()
    catalog = load_subcategory_catalog()
    text = _guide_search_text(guide, topic)
    explicit = str(guide.get("subcategory") or "").strip()
    entries = catalog.get(section) if isinstance(catalog.get(section), list) else []
    for entry in entries:
        name = str(entry.get("name") or "").strip()
        if not name:
            continue
        needles = [str(item).lower() for item in (entry.get("needles") or []) if str(item).strip()]
        if explicit and explicit.lower() == name.lower():
            return name
        if any(needle in text for needle in needles):
            return name
    if explicit:
        return explicit
    kicker = str(guide.get("category") or "").strip()
    return kicker or str(guide.get("title") or topic or "Guides").strip() or "Guides"


def _iter_guide_files() -> list[Path]:
    paths = []
    for path in sorted(DATA_DIR.glob("*.json")):
        if path.name in NON_GUIDE_JSON:
            continue
        paths.append(path)
    return paths


def load_published_guides() -> list[tuple[Path, dict]]:
    rows: list[tuple[Path, dict]] = []
    for path in _iter_guide_files():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict) and data.get("slug") and isinstance(data.get("products"), list):
            rows.append((path, data))
    return rows


def _canonical_subcategory(name: str, existing_names: list[str]) -> str | None:
    wanted = name.strip().lower()
    if not wanted:
        return None
    for current in existing_names:
        if current.strip().lower() == wanted:
            return current
    return None


def _section_is_split(peers: list[tuple[Path, dict]]) -> bool:
    names = {
        str(peer.get("subcategory") or "").strip().lower()
        for _, peer in peers
        if str(peer.get("subcategory") or "").strip()
    }
    return len(names) >= 2


def place_guide_in_browse_tree(
    guide: dict,
    topic: str = "",
    *,
    persist_peers: bool = True,
) -> None:
    """Keep a simple category list until a new guide does not fit it.

    A matching guide stays on the category page, or joins an existing
    subcategory after a split. A new subcategory page is created only when
    the new guide does not fit the current guides.
    """
    section = str(guide.get("section") or "").strip()
    slug = str(guide.get("slug") or "").strip()
    inferred = infer_subcategory(guide, topic)
    peers: list[tuple[Path, dict]] = []
    for path, peer in load_published_guides():
        if str(peer.get("slug") or "") == slug:
            continue
        if str(peer.get("section") or "").strip() == section:
            peers.append((path, peer))

    existing_names = []
    seen = set()
    for _, peer in peers:
        name = str(peer.get("subcategory") or "").strip()
        if name and name.lower() not in seen:
            existing_names.append(name)
            seen.add(name.lower())

    if _section_is_split(peers):
        matched = _canonical_subcategory(inferred, existing_names)
        if matched is None:
            for name in existing_names:
                probe = {"section": section, "title": name, "category": name, "subcategory": name}
                if infer_subcategory(probe) == inferred or infer_subcategory(
                    {"section": section, "title": inferred, "category": inferred}
                ) == infer_subcategory({"section": section, "title": name, "category": name}):
                    matched = name
                    break
        guide["subcategory"] = matched or inferred
        print(
            f"Browse placement: {section} / {guide['subcategory']}"
            + (" (existing subcategory)" if matched else " (new subcategory)")
        )
        return

    if not peers:
        guide.pop("subcategory", None)
        print(f"Browse placement: {section} category list (first guide in this section)")
        return

    peer_families = {infer_subcategory(peer) for _, peer in peers}
    if inferred in peer_families:
        guide.pop("subcategory", None)
        print(f"Browse placement: {section} category list (fits the current guides)")
        return

    # The new guide does not fit the simple category list, so split the section.
    for path, peer in peers:
        peer_name = infer_subcategory(peer)
        peer["subcategory"] = peer_name
        if persist_peers:
            path.write_text(json.dumps(peer, indent=2) + "\n", encoding="utf-8")
            print(f"Split {section}: set {peer.get('slug')} subcategory to {peer_name}")
    guide["subcategory"] = inferred
    print(f"Browse placement: split {section}; new subcategory {inferred}")


def validate_guide(guide: dict) -> None:
    required = [
        "slug",
        "title",
        "subtitle",
        "updated",
        "category",
        "section",
        "hero_kicker",
        "intro",
        "verdict",
        "methodology",
        "fit_notes",
        "catalog_blurb",
        "catalog_image",
        "products",
    ]
    missing = [k for k in required if k not in guide]
    if missing:
        raise ValueError(f"Guide missing fields: {missing}")
    section = str(guide.get("section") or "").strip()
    if section not in GUIDE_SECTIONS:
        raise ValueError(
            "Guide section must be one of: " + ", ".join(GUIDE_SECTIONS)
        )
    guide["section"] = section
    if guide.get("updated") != UPDATED:
        guide["updated"] = UPDATED
    products = guide["products"]
    if not isinstance(products, list) or len(products) < 3:
        raise ValueError("Guide needs at least 3 products")
    tiers = {p.get("price_tier") for p in products}
    if not tiers.intersection({"budget", "mid", "premium"}):
        raise ValueError("Products must use budget/mid/premium price_tier")
    for p in products:
        dims = p.get("dimensions") or {}
        for key in ("width_in", "depth_in", "height_in"):
            if key not in dims:
                raise ValueError(f"Product {p.get('name')} missing {key}")
        omit_unapproved_retailers({"products": [p]})
        retailers = p.get("retailers") or []
        amazon = [r for r in retailers if str(r.get("name", "")).lower() == "amazon"]
        if not amazon:
            raise ValueError(f"Product {p.get('name')} needs an Amazon retailer link")
        url = str(amazon[0].get("url") or "")
        if "amazon." not in url:
            raise ValueError(f"Invalid Amazon URL for {p.get('name')}")
        for row in retailers:
            if is_unapproved_retailer(row):
                raise ValueError(
                    f"Product {p.get('name')} still lists Walmart or Target; "
                    "those buttons stay off until the stores approve PickWise"
                )
        p.setdefault("image", "")
        image = str(p.get("image") or "").strip()
        if image.startswith(("http://", "https://", "//")):
            raise ValueError(
                f"Product {p.get('name')} image must be a local manufacturer photo "
                f"path or empty, not a remote URL ({image})"
            )
        p["image"] = image
        p.setdefault("manufacturer_url", "")
        mfr = str(p.get("manufacturer_url") or "").strip()
        if mfr and any(
            host in mfr.lower()
            for host in ("walmart.com", "amazon.com", "target.com", "ebay.com")
        ):
            raise ValueError(
                f"Product {p.get('name')} manufacturer_url must be an official brand "
                f".com page, not a retailer URL ({mfr})"
            )
        for r in retailers:
            retailer_url = str(r.get("url") or "")
            if _is_walmart_creator_url(retailer_url):
                raise ValueError(
                    f"Product {p.get('name')} retailer {r.get('name')} uses a "
                    "Walmart Creator link"
                )
            r.setdefault("rel", "sponsored noopener")
    blob = json.dumps(guide, ensure_ascii=False)
    if DOLLAR_AMOUNT.search(blob):
        raise ValueError("Guide JSON must not include dollar amounts; use price_tier only")


def find_existing_guide(slug: str, topic: str) -> Path | None:
    direct = DATA_DIR / f"{slug}.json"
    if direct.exists():
        return direct
    # Match by title when slug aliases differ
    for path in DATA_DIR.glob("*.json"):
        if path.name in NON_GUIDE_JSON:
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        if data.get("title", "").strip().lower() == topic.strip().lower():
            return path
        if data.get("slug") == slug:
            return path
    return None


EDITORIAL_SYSTEM = f"""You are the PickWise editorial generator.
Write measured, spec-checked buying guides for everyday consumer gear across
home & bath, desk & electronics, garage & tools, car/motorcycle accessories,
pet gear, outdoor/travel, and kitchen/pantry.
Follow these hard rules:
- updated must be "{UPDATED}"
- Never include dollar amounts; use price_tier only: budget, mid, or premium
- Each product needs exact width_in, depth_in, height_in (inches) plus notes
  (use the real L×W×H / capacity / clamp range / Wh / PSI / gallon notes in
  dimensions.notes when W×D×H alone is not the primary fit constraint)
- Every product needs an Amazon retailer object with tag=pickwise545-20
- Include a brand-site retailer button when an official brand page is available and it is not Walmart or Target
- Do not include Walmart or Target retailer buttons until those stores approve PickWise
- Retailer links use rel "sponsored noopener"
- Every product needs manufacturer_url: the product page on the brand's official .com domain (never walmart.com, amazon.com, target.com, or ebay.com)
- image must be "" (empty string); photos are fetched later from manufacturer_url
- Tone: editor, not salesperson; concrete fit notes; no hype superlatives
- section must be one of: Kitchen, Garage, Car, Office, Storage, Bathroom, Pet, Outdoor, Shed
- subcategory is optional. Reuse an existing subcategory name when the guide fits one. Leave it empty when the category still lists guides on one page.
- Return ONLY valid JSON matching the PickWise guide schema
"""

TOPIC_INVENT_SYSTEM = """You invent high-intent PickWise buying-guide topics.
Return ONLY a single plain-text topic title on one line (no quotes, no JSON).
Cover diverse everyday categories: home & bath, desk & electronics, garage & tools,
car/motorcycle accessories, pet gear, outdoor/travel, or kitchen.
Prefer concrete fit constraints (exact dimensions, capacity, desk thickness, airline
limits, stud spacing, clamp range) over vague "best of" titles.
Do not repeat topics from the avoid list."""


def existing_guide_titles() -> list[str]:
    titles: list[str] = []
    for path in DATA_DIR.glob("*.json"):
        if path.name in NON_GUIDE_JSON:
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        title = str(data.get("title") or "").strip()
        if title:
            titles.append(title)
    return titles


def llm_invent_topic(avoid: list[str] | None = None) -> str:
    """Invent a diverse everyday-gear topic when the queue is empty."""
    avoid = avoid or []
    avoid_block = "\n".join(f"- {t}" for t in avoid[:40]) or "- (none yet)"
    user_prompt = (
        "Invent one new PickWise comparison topic title.\n"
        "Avoid these existing or queued topics:\n"
        f"{avoid_block}\n"
    )
    gemini_key = os.environ.get("GEMINI_API_KEY", "").strip()
    venice_key = venice_api_key()
    openai_key = openai_api_key()

    def _clean(text: str) -> str:
        line = _strip_json_fences(text).splitlines()[0].strip().strip('"').strip("'")
        line = re.sub(r"^[\-\*\d\.\)\s]+", "", line).strip()
        if len(line) < 8 or len(line) > 120:
            raise RuntimeError(f"Invented topic looks invalid: {line!r}")
        return line

    if gemini_key:
        # Reuse Gemini JSON helper shape but ask for plain text
        import urllib.error
        import urllib.request

        model = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite").strip() or "gemini-3.5-flash-lite"
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{model}:generateContent?key={gemini_key}"
        )
        payload = {
            "systemInstruction": {"parts": [{"text": TOPIC_INVENT_SYSTEM}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": {"temperature": 0.8},
        }
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=60) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        parts = ((((data.get("candidates") or [{}])[0].get("content") or {}).get("parts")) or [])
        text = "".join(str(part.get("text", "")) for part in parts)
        return _clean(text)

    if venice_key or openai_key:
        key = venice_key or openai_key
        base = (
            venice_base_url()
            if venice_key
            else os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1").strip()
        )
        model = (
            venice_model()
            if venice_key
            else (os.environ.get("OPENAI_MODEL", "gpt-4.1-mini").strip() or "gpt-4.1-mini")
        )
        import urllib.request

        payload = {
            "model": model,
            "temperature": 0.8,
            "messages": [
                {"role": "system", "content": TOPIC_INVENT_SYSTEM},
                {"role": "user", "content": user_prompt},
            ],
        }
        if venice_key:
            payload.update(_venice_chat_options())
        req = urllib.request.Request(
            base.rstrip("/") + "/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=60) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return _clean(_message_text(data["choices"][0]["message"]))

    raise RuntimeError(
        "Queue empty and no LLM key available to invent the next topic "
        "(set GEMINI_API_KEY, or Venice/OpenAI keys including "
        "PICKWISE545_API_KEY / PICKWISE_API_KEY / OPENAI_API aliases)."
    )


def _strip_json_fences(content: str) -> str:
    content = content.strip()
    if content.startswith("```"):
        content = re.sub(r"^```(?:json)?\s*", "", content)
        content = re.sub(r"\s*```$", "", content)
    return content.strip()


def llm_generate_guide(topic: str, slug: str) -> dict:
    gemini_key = os.environ.get("GEMINI_API_KEY", "").strip()
    venice_key = venice_api_key()
    openai_key = openai_api_key()
    catalog_image = ensure_placeholder(slug, topic.split()[0] if topic else slug)
    user_prompt = f"""Create a PickWise guide JSON for this topic:

Topic: {topic}
Slug: {slug}
catalog_image: {catalog_image}

Schema reminder:
{{
  "slug": "{slug}",
  "title": "...",
  "subtitle": "...",
  "updated": "{UPDATED}",
  "category": "...",
  "section": "Kitchen|Garage|Car|Office|Storage|Bathroom|Pet|Outdoor|Shed",
  "subcategory": "",
  "hero_kicker": "...",
  "intro": "...",
  "verdict": "...",
  "methodology": "...",
  "fit_notes": "...",
  "catalog_blurb": "...",
  "catalog_image": "{catalog_image}",
  "products": [
    {{
      "brand": "...",
      "name": "...",
      "sku_hint": "...",
      "price_tier": "budget|mid|premium",
      "dimensions": {{"width_in": 0, "depth_in": 0, "height_in": 0, "notes": "..."}},
      "specs": ["..."],
      "pros": ["..."],
      "cons": ["..."],
      "best_for": "...",
      "image": "",
      "manufacturer_url": "https://www.brand.com/products/official-product-page",
      "retailers": [
        {{"name": "Amazon", "url": "https://www.amazon.com/s?k=...&tag=pickwise545-20", "rel": "sponsored noopener"}},
        {{"name": "Brand", "url": "https://www.brand.com/products/official-product-page", "rel": "sponsored noopener"}}
      ]
    }}
  ]
}}

Include exactly 4 products spanning budget, mid, and premium.
Set "section" to one top-level browse label: Kitchen, Garage, Car, Office,
Storage, Bathroom, Pet, Outdoor, or Shed. Use the room, vehicle, or storage
fit: kitchen organizers → Kitchen; garage wall/tools → Garage; car/vehicle
gear → Car; desk/office gear → Office; mixed-room rolling carts and general
storage → Storage; bathroom fixtures → Bathroom; pet gear → Pet; patio/outdoor
→ Outdoor; shed storage → Shed.
Leave "subcategory" empty unless this guide clearly belongs with an existing
named subcategory already used in that section. The publisher places the guide
on a matching subcategory page, or creates a new subcategory page only when the
guide does not fit the current category list.
Prefer currently sold national / specialty brands appropriate to the category
(home, tech, garage, auto, pet, outdoor, kitchen). Examples by lane: OXO /
Rubbermaid / Sterilite / iDesign / simplehuman; Anker / Belkin / Amazon Basics
for desk power; Rubbermaid FastTrack / Gladiator for garage; NOCO / DeWalt for
auto jump packs; Sherpa / Petsfit for pet carriers — only when they fit the topic.
Every product MUST include manufacturer_url on the brand's official .com product page (not Walmart/Amazon/Target/eBay).
"""

    errors: list[str] = []
    if gemini_key:
        try:
            print("LLM: Gemini gemini-3.5-flash-lite")
            return _gemini_json(gemini_key, user_prompt)
        except Exception as exc:  # noqa: BLE001 — try next provider
            errors.append(f"Gemini failed: {exc}")
            print(errors[-1])
    if venice_key:
        try:
            print(f"LLM: Venice {venice_model()}")
            return _venice_json(venice_key, user_prompt)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"Venice failed: {exc}")
            print(errors[-1])
    if openai_key:
        try:
            print("LLM: OpenAI fallback")
            return _openai_json(openai_key, user_prompt)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"OpenAI failed: {exc}")
            print(errors[-1])

    detail = (" | ".join(errors)) if errors else "no API keys set"
    raise RuntimeError(
        "No usable LLM provider for this topic "
        "(need GEMINI_API_KEY, optional Venice/OpenAI keys including "
        f"PICKWISE545_API_KEY / PICKWISE_API_KEY / OPENAI_API aliases). ({detail})"
    )


def _gemini_json(api_key: str, user_prompt: str) -> dict:
    import urllib.error
    import urllib.request

    model = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite").strip() or "gemini-3.5-flash-lite"
    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{model}:generateContent?key={api_key}"
    )
    payload = {
        "systemInstruction": {"parts": [{"text": EDITORIAL_SYSTEM}]},
        "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
        "generationConfig": {
            "temperature": 0.3,
            "responseMimeType": "application/json",
        },
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {exc.code}: {body[:400]}") from exc

    candidates = data.get("candidates") or []
    if not candidates:
        raise RuntimeError(f"Gemini returned no candidates: {json.dumps(data)[:400]}")
    parts = (((candidates[0] or {}).get("content") or {}).get("parts")) or []
    text = "".join(str(part.get("text", "")) for part in parts)
    return json.loads(_strip_json_fences(text))


def _venice_chat_options() -> dict:
    """Venice-only chat options. Never send response_format."""
    return {
        "venice_parameters": {
            "include_venice_system_prompt": False,
            "disable_thinking": True,
            "strip_thinking_response": True,
        }
    }


def _message_text(message: dict) -> str:
    content = (message or {}).get("content")
    if isinstance(content, list):
        parts: list[str] = []
        for part in content:
            if isinstance(part, str):
                parts.append(part)
            elif isinstance(part, dict):
                parts.append(str(part.get("text") or part.get("content") or ""))
        text = "".join(parts).strip()
    else:
        text = str(content or "").strip()
    if text:
        return text
    return str((message or {}).get("reasoning_content") or "").strip()


def _parse_guide_json(text: str, *, provider: str) -> dict:
    """Parse guide JSON from model text. Venice does not get response_format."""
    cleaned = _strip_json_fences(text or "")
    candidates = [cleaned]
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start >= 0 and end > start:
        extracted = cleaned[start : end + 1]
        if extracted != cleaned:
            candidates.append(extracted)
    last_error = "empty response"
    for candidate in candidates:
        if not candidate:
            continue
        try:
            parsed = json.loads(candidate)
        except json.JSONDecodeError as exc:
            last_error = str(exc)
            continue
        if not isinstance(parsed, dict):
            last_error = f"JSON value was {type(parsed).__name__}, not an object"
            continue
        missing = [key for key in ("slug", "title", "products") if key not in parsed]
        if missing:
            last_error = f"guide JSON missing fields: {missing}"
            continue
        if not isinstance(parsed.get("products"), list):
            last_error = "guide JSON products field was not a list"
            continue
        return parsed
    preview = re.sub(r"\s+", " ", cleaned)[:240]
    raise RuntimeError(
        f"{provider} response was not the expected guide JSON ({last_error}). "
        f"Text started: {preview!r}"
    )


def _chat_completions_json(
    *,
    api_key: str,
    base_url: str,
    payload: dict,
    provider: str,
    timeout: int = 120,
) -> dict:
    import urllib.error
    import urllib.request

    req = urllib.request.Request(
        base_url.rstrip("/") + "/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {exc.code}: {body[:400]}") from exc
    choices = data.get("choices") or []
    if not choices:
        raise RuntimeError(f"{provider} returned no choices: {json.dumps(data)[:400]}")
    message = (choices[0] or {}).get("message") or {}
    return _parse_guide_json(_message_text(message), provider=provider)


def _openai_compatible_json(
    *,
    api_key: str,
    base_url: str,
    model: str,
    user_prompt: str,
) -> dict:
    payload = {
        "model": model,
        "temperature": 0.3,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": EDITORIAL_SYSTEM},
            {"role": "user", "content": user_prompt},
        ],
    }
    return _chat_completions_json(
        api_key=api_key,
        base_url=base_url,
        payload=payload,
        provider="OpenAI",
    )


def _venice_json(api_key: str, user_prompt: str) -> dict:
    payload = {
        "model": venice_model(),
        "temperature": 0.3,
        "messages": [
            {"role": "system", "content": EDITORIAL_SYSTEM},
            {"role": "user", "content": user_prompt},
        ],
    }
    payload.update(_venice_chat_options())
    if "response_format" in payload:
        raise RuntimeError("Venice payload must not include response_format")
    return _chat_completions_json(
        api_key=api_key,
        base_url=venice_base_url(),
        payload=payload,
        provider="Venice",
        timeout=180,
    )


def _openai_json(api_key: str, user_prompt: str) -> dict:
    model = os.environ.get("OPENAI_MODEL", "gpt-4.1-mini").strip() or "gpt-4.1-mini"
    return _openai_compatible_json(
        api_key=api_key,
        base_url=os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1").strip(),
        model=model,
        user_prompt=user_prompt,
    )


def blueprint_guide(topic: str, slug: str) -> dict | None:
    """Deterministic fallback guides for the seeded queue when no API key is present."""
    catalog_image = ensure_placeholder(slug, topic.split()[0] if topic else slug)
    blueprints = {
        "pot-lid-organizers": _blueprint_pot_lids,
        "under-cabinet-racks": _blueprint_under_cabinet,
        "produce-bins": _blueprint_produce,
        "sink-caddies": _blueprint_sink_caddy,
        "lazy-susans": _blueprint_lazy_susan,
    }
    fn = blueprints.get(slug)
    if not fn:
        return None
    guide = fn(topic, slug, catalog_image)
    guide["updated"] = UPDATED
    guide["catalog_image"] = catalog_image
    return guide


def _product(
    brand: str,
    name: str,
    sku: str,
    tier: str,
    w: float,
    d: float,
    h: float,
    notes: str,
    specs: list[str],
    pros: list[str],
    cons: list[str],
    best_for: str,
    walmart: str,
    amazon_q: str,
    third: tuple[str, str],
    manufacturer_url: str = "",
) -> dict:
    # Keep the Walmart argument so seeded blueprint call sites stay unchanged.
    # Walmart and Target buttons stay off until those stores approve PickWise.
    _ = walmart
    retailers = [
        {
            "name": "Amazon",
            "url": amazon_search_url(amazon_q),
            "rel": "sponsored noopener",
        },
    ]
    if third and not is_unapproved_retailer({"name": third[0], "url": third[1]}):
        retailers.append({"name": third[0], "url": third[1], "rel": "sponsored noopener"})
    return {
        "brand": brand,
        "name": name,
        "sku_hint": sku,
        "price_tier": tier,
        "dimensions": {
            "width_in": w,
            "depth_in": d,
            "height_in": h,
            "notes": notes,
        },
        "specs": specs,
        "pros": pros,
        "cons": cons,
        "best_for": best_for,
        "image": "",
        "manufacturer_url": manufacturer_url,
        "retailers": retailers,
    }


def _blueprint_pot_lids(topic: str, slug: str, catalog_image: str) -> dict:
    return {
        "slug": slug,
        "title": "Pot & Pan Lid Organizers for Deep Cabinets",
        "subtitle": "Vertical and expandable racks that keep lids upright in deep base cabinets.",
        "updated": UPDATED,
        "category": "Cabinet organization",
        "section": "Kitchen",
        "hero_kicker": "Deep cabinet depth",
        "intro": "Lids slide into chaos in deep cabinets. We compared upright and expandable lid racks that use cabinet depth instead of stacking pans on top of lids.",
        "verdict": "YouCopia’s adjustable lid rack is the best everyday fit for mixed lid sizes. Expandable wire racks cover budget cabinets, while heavier bamboo and steel frames earn mid-to-premium slots when you load large stockpot lids.",
        "methodology": "We compared published footprints, adjustable slot ranges, and whether racks sit freely or need mounting in deep base cabinets.",
        "fit_notes": "Measure clear depth behind the door and the tallest lid diameter before choosing a vertical rack.",
        "catalog_blurb": "Upright lid racks sized for deep base cabinets.",
        "catalog_image": catalog_image,
        "products": [
            _product(
                "Housolution",
                "Expandable Pot Lid Organizer Rack",
                "Housolution expandable lid rack",
                "budget",
                22.83,
                7.09,
                7.09,
                "Expands about 12–23 in; adjustable dividers for lids and pans",
                ["Expandable width", "Adjustable dividers", "No mounting required", "Fits deep base cabinets"],
                ["Cheap enough for a second cabinet", "Adjustable for odd lid counts", "Open wire stays visible"],
                ["Can tip if overloaded with heavy cast lids", "Not as finished as bamboo trays"],
                "Budget deep cabinets that need an expandable lid rack",
                "https://www.walmart.com/ip/Expandable-Pot-Lid-Organizer-Cabinet-12-23-Adjustable-Pots-Pans-Lid-Rack-8-Dividers-Cabinet-Storage-Bakeware-Cutting-Boards-Lids-Black/20089660398",
                "expandable pot lid organizer rack",
                ("Target", "https://www.target.com/s?searchTerm=lid+organizer+cabinet"),
            ),
            _product(
                "YouCopia",
                "StoreMore Adjustable Lid Organizer",
                "YouCopia StoreMore lids",
                "mid",
                11.5,
                7.5,
                5.0,
                "Adjustable coated-steel dividers; non-slip feet",
                ["Adjustable dividers", "Coated steel wires", "Non-slip feet", "Holds lids upright"],
                ["Dividers adapt to mixed lid sizes", "Stable on cabinet floors", "Also useful for cutting boards"],
                ["Shallower than some wire expanders", "Premium vs basic wire racks"],
                "Mixed lid collections in mid-depth cabinets",
                "https://www.walmart.com/ip/Youcopia-Storemore-Adjustable-Lid-Holder/45589320",
                "YouCopia StoreMore lid organizer",
                ("YouCopia", "https://www.youcopia.com/"),
            ),
            _product(
                "YouCopia",
                "StoreMore Pan & Lid Rack Premium Edition",
                "YouCopia StoreMore premium pan lid",
                "mid",
                14.0,
                10.0,
                6.3,
                "Expandable base with adjustable dividers for pans and lids",
                ["Expandable base", "Adjustable dividers", "Non-tip base", "Coated steel wires"],
                ["Handles pans and lids together", "Sturdy non-tip design", "No tools to set up"],
                ["Larger footprint than slim lid-only racks", "Hand wash only"],
                "Deep cabinets that store pans and lids upright together",
                "https://www.walmart.com/ip/YouCopia-StoreMore-Pan-Lid-Rack-Premium-Edition/17886974390",
                "YouCopia StoreMore pan lid rack",
                ("YouCopia", "https://www.youcopia.com/"),
            ),
            _product(
                "KitchenEdge",
                "Bamboo Lid and Bakeware Organizer",
                "KitchenEdge bamboo lid tray",
                "premium",
                13.0,
                17.4,
                2.7,
                "Bamboo expandable tray adapted for lids/bakeware in deep drawers or cabinets",
                ["Bamboo construction", "Expandable width", "Anti-slip pads", "Deep compartments"],
                ["Looks finished in open cabinets", "Wide expansion range", "Sturdy under heavy lids"],
                ["Needs careful measuring", "Premium cost"],
                "Deep drawers or pull-outs that want a premium bamboo lid tray",
                "https://www.walmart.com/ip/KitchenEdge-Bamboo-Kitchen-Drawer-Organizer-for-Silverware-and-Utensils-Expandable-to-28-inches-Wide-10-Compartments/260268379",
                "bamboo lid organizer kitchen",
                ("KitchenEdge", "https://kitchenedge.com/"),
            ),
        ],
    }


def _blueprint_under_cabinet(topic: str, slug: str, catalog_image: str) -> dict:
    return {
        "slug": slug,
        "title": "Under-Cabinet Mug & Stemware Racks",
        "subtitle": "Hang mugs and stems under wall cabinets without eating counter depth.",
        "updated": UPDATED,
        "category": "Under-cabinet storage",
        "section": "Kitchen",
        "hero_kicker": "Underside clearance",
        "intro": "Wall cabinets waste the underside. We compared mug hooks and stemware racks that mount under cabinets so cups hang clear of the backsplash and coffee maker.",
        "verdict": "Simple under-cabinet mug hooks win for renters who can use adhesive or light screws. Metal stemware racks earn mid tiers for wine glasses, while longer multi-hook rails suit premium kitchens that hang both mugs and tools.",
        "methodology": "We compared published rail lengths, hook counts, and mounting styles (screw vs adhesive) against typical wall-cabinet underside clearance.",
        "fit_notes": "Measure the underside depth and leave clearance for the tallest mug plus your faucet or coffee maker.",
        "catalog_blurb": "Under-cabinet racks for mugs and stemware.",
        "catalog_image": catalog_image,
        "products": [
            _product(
                "Mainstays",
                "Under Cabinet Mug Hooks Rail",
                "Mainstays mug hook rail",
                "budget",
                15.0,
                2.5,
                3.5,
                "Screw-mount rail with hanging hooks",
                ["Multiple hooks", "Metal or coated finish by SKU", "Under-cabinet mount", "Compact depth"],
                ["Inexpensive", "Frees shelf space", "Simple install"],
                ["Needs screw holes", "Not for heavy cast mugs on weak cabinets"],
                "Budget kitchens that can accept light screw mounts",
                "https://www.walmart.com/ip/Mainstays-Powder-Coated-Metal-Over-the-Door-Rack-Organizer-6-Tier-Adjustable-Shelves-White-Made-for-Kitchen-Organization-and-Accessibility/220101449",
                "under cabinet mug hooks",
                ("Target", "https://www.target.com/s?searchTerm=under+cabinet+mug+hooks"),
            ),
            _product(
                "Honey-Can-Do",
                "Under Cabinet Stemware Rack",
                "Honey-Can-Do stemware",
                "mid",
                11.0,
                9.0,
                2.0,
                "Chrome stemware hangers for wine glasses",
                ["Stem slots for wine glasses", "Screw mount", "Chrome finish", "Compact under-cabinet profile"],
                ["Keeps stems dust-safer than open shelves", "Slim height", "Familiar kitchen chrome look"],
                ["Dedicated to stemware — not mugs", "Needs solid cabinet underside"],
                "Wine glasses under wall cabinets",
                "https://www.walmart.com/ip/Honey-Can-Do-Steel-2-Tier-Wall-Mount-or-Over-the-Door-Hanging-Spice-Rack-White/461549004",
                "Honey-Can-Do stemware rack under cabinet",
                ("Honey-Can-Do", "https://www.honeycando.com/"),
            ),
            _product(
                "simplehuman",
                "Under Cabinet Shelf + Hook Rail",
                "simplehuman under cabinet",
                "premium",
                18.0,
                8.0,
                4.0,
                "Premium steel under-cabinet organization rail",
                ["Steel construction", "Integrated hooks", "Soft edges", "Designed for daily grab items"],
                ["Solid feel", "Clean aesthetic", "Handles frequent use"],
                ["Premium cost", "Requires careful mounting"],
                "Daily mug and tool hanging in finished kitchens",
                "https://www.walmart.com/ip/simplehuman-9-inch-Pull-Out-Kitchen-Cabinet-Organizer-Heavy-Gauge-Steel-Frame/192364967",
                "simplehuman under cabinet rack",
                ("simplehuman", "https://www.simplehuman.com/"),
            ),
            _product(
                "mDesign",
                "Under Shelf Basket with Hooks",
                "mDesign under shelf mug basket",
                "mid",
                12.0,
                10.0,
                5.5,
                "Hang basket plus hooks for mugs and wraps",
                ["Under-shelf hang basket", "Side hooks", "No formal cabinet underside screws on some SKUs", "Plastic/metal options"],
                ["Adds a basket channel", "Good for wraps and foil too", "Flexible placement"],
                ["Check weight limits", "May need shelf lip to clip"],
                "Mixed mug and wrap storage under shelves",
                "https://www.walmart.com/ip/mDesign-Expandable-Plastic-Spice-Rack-Kitchen-Drawer-Organizer-3-Tiers-Black/431485571",
                "mDesign under shelf basket hooks",
                ("Target", "https://www.target.com/s?searchTerm=under+shelf+basket"),
            ),
        ],
    }


def _blueprint_produce(topic: str, slug: str, catalog_image: str) -> dict:
    return {
        "slug": slug,
        "title": "Stackable Produce & Potato/Onion Bins",
        "subtitle": "Ventilated bins that stack without trapping moisture in small pantries.",
        "updated": UPDATED,
        "category": "Pantry storage",
        "section": "Kitchen",
        "hero_kicker": "Ventilation & stack height",
        "intro": "Potatoes and onions need airflow more than airtight lids. We compared stackable ventilated bins that keep produce visible without wasting pantry floor space.",
        "verdict": "Sterilite’s ventilated stackers are the budget default. Bamboo and wire potato/onion towers cover mid aesthetics, while deeper modular produce bins earn premium when you stage a full produce column.",
        "methodology": "We compared exterior footprints, stack interlocking claims, and ventilation style against typical pantry floor clearances.",
        "fit_notes": "Measure pantry floor width and the clear height under the lowest shelf before stacking three bins.",
        "catalog_blurb": "Ventilated stackable bins for potatoes, onions, and produce.",
        "catalog_image": catalog_image,
        "products": [
            _product(
                "Sterilite",
                "Stacking Produce Bin",
                "Sterilite ventilated stack bin",
                "budget",
                12.5,
                16.0,
                7.0,
                "Ventilated plastic; interlocking stack",
                ["Ventilation slots", "Stackable rim", "Clear or translucent body", "Lightweight"],
                ["Affordable multi-bin stacks", "Easy to wipe", "See contents through walls"],
                ["Plastic can stain with onion skins", "Not as breathable as open wire"],
                "Budget pantry floors that need a stackable produce column",
                "https://www.walmart.com/ip/Sterilite-Wide-Shelf-Bin-Clear-Plastic-Open-Storage-Containers-Multi-purpose-Organizers-6-Count/16237050364",
                "Sterilite stacking produce bin",
                ("Target", "https://www.target.com/s?searchTerm=sterilite+produce+bin"),
            ),
            _product(
                "Whitmor",
                "Stackable Potato and Onion Bin",
                "Whitmor wire produce tower",
                "mid",
                11.5,
                15.0,
                28.0,
                "Multi-tier wire tower for potatoes/onions",
                ["Open wire ventilation", "Stacked baskets", "Rolling or stationary by SKU", "Metal frame"],
                ["Excellent airflow", "Tall footprint uses vertical space", "Easy to grab from open baskets"],
                ["Wire can mark soft produce", "Needs floor clearance to roll if casters included"],
                "Pantries that want a vertical wire produce tower",
                "https://www.walmart.com/ip/Whitmor-Stackable-Storage-Bin/21762389",
                "Whitmor potato onion bin",
                ("Target", "https://www.target.com/s?searchTerm=potato+onion+bin"),
            ),
            _product(
                "iDesign",
                "Linus Stackable Produce Bin",
                "iDesign Linus produce",
                "mid",
                8.0,
                12.0,
                7.75,
                "Clear stackable bin with handles",
                ["Clear BPA-free plastic", "Handles", "Stackable feet", "Open top"],
                ["Visible inventory", "Handles for fridge-to-pantry moves", "Modular with Linus system"],
                ["Less ventilation than wire towers", "Measure height before triple stacks"],
                "Mixed produce that moves between fridge and pantry",
                "https://www.walmart.com/ip/iDesign-Plastic-Kitchen-Cabinet-Organizing-Bin-12-L-X-8-W-Clear/346475836",
                "iDesign Linus produce bin",
                ("Target", "https://www.target.com/s?searchTerm=idesign+linus+bin"),
            ),
            _product(
                "Bambusi",
                "Bamboo Potato Onion Storage Bin",
                "Bambusi bamboo produce bin",
                "premium",
                11.0,
                15.0,
                9.0,
                "Breathable bamboo with ventilation cutouts",
                ["Bamboo construction", "Ventilation holes", "Lid or open by SKU", "Counter or pantry use"],
                ["Looks finished on open shelves", "Natural airflow", "Sturdier walls than thin plastic"],
                ["Premium cost", "Keep dry — bamboo dislikes standing moisture"],
                "Open pantry shelves that want a premium bamboo produce bin",
                "https://www.walmart.com/ip/Expandable-Bamboo-Utensil-Drawer-Organizer-17-Long-Adjustable-13-22-2-Wide-2-Deep-Up-to-8-Compartments-for-Cutlery-Flatware-Kitchen-Tools/269509305",
                "bamboo potato onion storage bin",
                ("Target", "https://www.target.com/s?searchTerm=bamboo+potato+onion+bin"),
            ),
        ],
    }


def _blueprint_sink_caddy(topic: str, slug: str, catalog_image: str) -> dict:
    return {
        "slug": slug,
        "title": "Sink Caddy & Sponge Holders for Narrow Counters",
        "subtitle": "Suction and rail caddies that keep sponges draining without stealing prep space.",
        "updated": UPDATED,
        "category": "Sink organization",
        "section": "Kitchen",
        "hero_kicker": "Counter depth & faucet clearance",
        "intro": "Narrow sink decks fill up fast. We compared sponge caddies and sink organizers that drain well, stay put, and leave room for drying racks.",
        "verdict": "OXO’s suction sink caddy remains the measured mid default. Simple sponge trays cover budget, while stainless rail systems earn premium when you hang brushes and scrubbers off the deck entirely.",
        "methodology": "We compared footprints, drainage style, and mounting (suction vs deck-standing) against narrow sink ledges.",
        "fit_notes": "Measure the flat sink deck behind the faucet and the clear height under the faucet neck.",
        "catalog_blurb": "Compact sink caddies for narrow counter decks.",
        "catalog_image": catalog_image,
        "products": [
            _product(
                "Sterilite",
                "Sink Sponge Holder Tray",
                "Sterilite sponge tray",
                "budget",
                5.0,
                4.0,
                2.0,
                "Small plastic drip tray for sponges",
                ["Lightweight plastic", "Drain ridges", "Deck-standing", "Easy to rinse"],
                ["Cheap", "Tiny footprint", "Simple to clean"],
                ["Can slide on wet decks", "No suction"],
                "Budget sponge parking on narrow decks",
                "https://www.walmart.com/ip/Sterilite-Open-Storage-Bin-Carry-Handles-16-Pack-9-5-x-6-5-x-4-in/397671378",
                "sponge holder sink tray",
                ("Target", "https://www.target.com/s?searchTerm=sponge+holder"),
            ),
            _product(
                "OXO",
                "StrongHold Suction Sink Caddy",
                "OXO sink caddy",
                "mid",
                5.3,
                3.4,
                6.0,
                "Suction-mounted caddy for sponge and brush",
                ["StrongHold suction", "Drainage holes", "Holds sponge and brush", "Removable for cleaning"],
                ["Stays put on smooth sinks", "Frees deck space", "Easy to pop off and wash"],
                ["Needs a smooth non-porous surface", "Not for heavily textured farmhouse fronts"],
                "Stainless and porcelain sinks with a smooth mounting patch",
                "https://www.walmart.com/ip/OXO-Softworks-Stronghold-Suction-Sink-Caddy/6010874982",
                "OXO StrongHold suction sink caddy",
                ("OXO", "https://www.oxo.com/"),
            ),
            _product(
                "simplehuman",
                "Sink Caddy with Drain Tray",
                "simplehuman sink caddy",
                "premium",
                8.0,
                5.0,
                5.5,
                "Steel caddy with removable drip tray",
                ["Steel body", "Removable tray", "Holds bottles and sponge", "Weighted/stable base variants"],
                ["Looks finished", "Tray cleans separately", "Handles daily brush sets"],
                ["Larger footprint than suction caddies", "Premium cost"],
                "Narrow counters that still need a premium bottle + sponge station",
                "https://www.walmart.com/ip/simplehuman-9-inch-Pull-Out-Kitchen-Cabinet-Organizer-Heavy-Gauge-Steel-Frame/192364967",
                "simplehuman sink caddy",
                ("simplehuman", "https://www.simplehuman.com/"),
            ),
            _product(
                "mDesign",
                "Sponge and Brush Holder with Drip Tray",
                "mDesign sink organizer",
                "mid",
                6.5,
                4.5,
                5.0,
                "Plastic holder with separate drip tray",
                ["Drip tray", "Compartments for sponge/brush", "Deck standing", "Easy rinse"],
                ["Tray contains mess", "Light to move", "Good for renters"],
                ["No suction — can migrate", "Plastic wears with scrubbing cleaners"],
                "Renter-friendly sink decks without suction mounts",
                "https://www.walmart.com/ip/mDesign-Expandable-Plastic-Spice-Rack-Kitchen-Drawer-Organizer-3-Tiers-Black/431485571",
                "mDesign sponge brush holder",
                ("Target", "https://www.target.com/s?searchTerm=mdesign+sponge+holder"),
            ),
        ],
    }


def _blueprint_lazy_susan(topic: str, slug: str, catalog_image: str) -> dict:
    return {
        "slug": slug,
        "title": "Lazy Susan Turntables for Corner Cabinets",
        "subtitle": "Turntables that reclaim blind corners without a full retrofit.",
        "updated": UPDATED,
        "category": "Cabinet organization",
        "section": "Kitchen",
        "hero_kicker": "Corner diameter",
        "intro": "Blind corners waste bottles in the dark. We compared lazy Susans that spin oils and condiments into reach without installing a full kidney-swing retrofit.",
        "verdict": "iDesign’s clear turntables are the flexible mid pick for fridge and corner cabinets. Budget plastic Susans cover renters, while heavier bamboo and two-tier steel units earn premium for pantry corners.",
        "methodology": "We compared published diameters, rim heights, and claimed weight capacity for corner-cabinet use.",
        "fit_notes": "Measure the clear diameter at mid-shelf height — hinges and face frames shrink usable spin radius.",
        "catalog_blurb": "Turntables that make corner cabinets usable.",
        "catalog_image": catalog_image,
        "products": [
            _product(
                "Mainstays",
                "Plastic Lazy Susan Turntable",
                "Mainstays turntable",
                "budget",
                11.0,
                11.0,
                1.5,
                "Single-level plastic turntable",
                ["Rotating base", "Raised rim", "Lightweight", "Fridge or cabinet use"],
                ["Cheap", "Easy to clean", "Small diameter for tight corners"],
                ["Can warp under heavy cans", "Single tier only"],
                "Budget corner cabinets and fridge shelves",
                "https://www.walmart.com/ip/Mainstays-Plastic-Turntable/16495545",
                "Mainstays lazy susan turntable",
                ("Target", "https://www.target.com/s?searchTerm=lazy+susan+turntable"),
            ),
            _product(
                "iDesign",
                "Linus Turntable",
                "iDesign Linus lazy susan",
                "mid",
                11.0,
                11.0,
                2.0,
                "Clear turntable with grippy surface",
                ["Clear BPA-free plastic", "Non-slip surface", "Raised rim", "Smooth spin"],
                ["See labels through the tray", "Stable spin", "Works in fridge or cabinet"],
                ["Single level", "Measure diameter carefully"],
                "Corner cabinets that need a clear mid-size turntable",
                "https://www.walmart.com/ip/IDesign-Linus-Lazy-Susan-Turntable-Spice-Organizer-Rack-for-Kitchen-Pantry-Cabinet-Countertops-11-Clear/17445506",
                "iDesign Linus turntable",
                ("Target", "https://www.target.com/s?searchTerm=idesign+linus+turntable"),
            ),
            _product(
                "iDesign",
                "Linus 9-Inch Lazy Susan Turntable",
                "iDesign Linus 9 inch",
                "mid",
                9.0,
                9.0,
                1.5,
                "Compact clear turntable for tight corner shelves",
                ["Clear BPA-free plastic", "Raised rim", "Smooth spin", "Compact 9 in diameter"],
                ["Fits tighter corners", "Visible contents", "Light to move"],
                ["Smaller capacity than 11 in models", "Single level"],
                "Tight corner shelves that cannot fit an 11 in turntable",
                "https://www.walmart.com/ip/iDesign-Linus-Lazy-Susan-Turntable-Spice-Organizer-Rack-for-Kitchen-9-Clear/17445507",
                "iDesign Linus 9 inch turntable",
                ("Target", "https://www.target.com/s?searchTerm=idesign+lazy+susan"),
            ),
            _product(
                "Bambusi",
                "Bamboo 2-Tier Lazy Susan",
                "Bambusi bamboo turntable",
                "premium",
                12.0,
                12.0,
                8.0,
                "Two-tier bamboo rotating tray",
                ["Bamboo construction", "Two tiers", "Raised rims", "Counter or cabinet"],
                ["Doubles capacity vertically", "Premium look", "Useful on counters too"],
                ["Needs more vertical clearance", "Premium cost"],
                "Open corner cabinets with height for two tiers",
                "https://www.walmart.com/ip/Expandable-Bamboo-Utensil-Drawer-Organizer-17-Long-Adjustable-13-22-2-Wide-2-Deep-Up-to-8-Compartments-for-Cutlery-Flatware-Kitchen-Tools/269509305",
                "bamboo 2 tier lazy susan",
                ("Target", "https://www.target.com/s?searchTerm=bamboo+lazy+susan"),
            ),
        ],
    }


def run_cmd(args: list[str]) -> None:
    print("+", " ".join(args))
    subprocess.run(args, cwd=ROOT, check=True)


def publish_one(dry_run: bool = False) -> str | None:
    queue = read_queue()
    invented = False
    if not queue:
        print("Queue empty — inventing a diverse everyday-gear topic…")
        avoid = existing_guide_titles() + read_queue()
        try:
            topic = llm_invent_topic(avoid)
        except Exception as exc:  # noqa: BLE001
            print(f"Could not invent a topic: {exc}")
            print("Queue empty — nothing to publish.")
            return None
        invented = True
        print(f"Invented topic: {topic}")
    else:
        topic = queue[0]

    slug = resolve_slug(topic)
    print(f"Next topic: {topic} → slug={slug}")

    existing = find_existing_guide(slug, topic)
    if existing:
        print(f"Existing guide found: {existing.relative_to(ROOT)} — skipping generation")
        guide_path = existing
        guide = json.loads(guide_path.read_text(encoding="utf-8"))
        ensure_section(guide, topic)
        place_guide_in_browse_tree(guide, topic, persist_peers=not dry_run)
        validate_guide(guide)
        if not dry_run:
            guide_path.write_text(json.dumps(guide, indent=2) + "\n", encoding="utf-8")
    else:
        print("Generating new guide…")
        try:
            guide = llm_generate_guide(topic, slug)
        except RuntimeError:
            guide = blueprint_guide(topic, slug)
            if guide is None:
                raise
            print("Used built-in blueprint (no API key).")
        guide["slug"] = slug
        ensure_section(guide, topic)
        place_guide_in_browse_tree(guide, topic, persist_peers=not dry_run)
        apply_amazon_affiliate_links(guide)
        validate_guide(guide)
        for product in guide.get("products") or []:
            amazon_urls = [
                str(row.get("url") or "")
                for row in (product.get("retailers") or [])
                if str(row.get("name", "")).lower() == "amazon"
            ]
            if not amazon_urls or any(
                f"tag={AMAZON_ASSOCIATE_TAG}" not in url for url in amazon_urls
            ):
                raise ValueError(
                    f"Product {product.get('name')} Amazon links must include "
                    f"tag={AMAZON_ASSOCIATE_TAG}"
                )
        ensure_placeholder(slug, guide.get("title", topic))
        guide_path = DATA_DIR / f"{slug}.json"
        if dry_run:
            print(json.dumps(guide, indent=2)[:500], "...")
        else:
            guide_path.write_text(json.dumps(guide, indent=2) + "\n", encoding="utf-8")
            print(f"Wrote {guide_path.relative_to(ROOT)}")

    remaining = [] if invented else queue[1:]
    if dry_run:
        print(f"Dry run — would leave {len(remaining)} topics in queue")
        return slug

    write_queue(remaining)
    print(f"Queue now has {len(remaining)} topics")

    # Fetch photos for any empty image fields site-wide (new products included).
    run_cmd([sys.executable, str(ROOT / "agents" / "fetch_product_assets.py")])
    run_cmd([sys.executable, str(ROOT / "agents" / "build_tiktok_slides.py"), str(guide_path)])

    marker = DATA_DIR / ".last-published-slug"
    marker.write_text(slug + "\n", encoding="utf-8")

    # Queue the carousel in Buffer when credentials are present (no-op otherwise).
    if os.environ.get("SKIP_BUFFER", "").strip() in {"1", "true", "yes"}:
        print("SKIP_BUFFER set — deferring Buffer queue to the workflow step.")
    else:
        run_cmd([sys.executable, str(ROOT / "agents" / "push_to_buffer.py"), "--slug", slug])
    return slug


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=1, help="How many queue topics to process")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    processed = []
    for i in range(max(1, args.count)):
        print(f"\n=== Publish pass {i + 1}/{args.count} ===")
        slug = publish_one(dry_run=args.dry_run)
        if not slug:
            break
        processed.append(slug)

    print("\nDone:", ", ".join(processed) if processed else "(none)")


if __name__ == "__main__":
    main()
