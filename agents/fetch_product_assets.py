#!/usr/bin/env python3
"""Fetch approved manufacturer press photos for PickWise products.

Reads data/*.json, finds products with empty \"image\", looks up the product on
the official manufacturer website (never Walmart/Amazon CDNs), downloads a clean
studio image into public/images/products/, validates it, and updates JSON.

Usage:
  python3 agents/fetch_product_assets.py
  python3 agents/fetch_product_assets.py --force   # re-fetch even if image is set
"""

from __future__ import annotations

import argparse
import json
import re
import time
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from typing import Iterable
from urllib.parse import urljoin, urlparse, unquote

import requests
from bs4 import BeautifulSoup
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
OUT_DIR = ROOT / "public" / "images" / "products"
MIN_SIZE = 400
TIMEOUT = 35

SESSION = requests.Session()
SESSION.headers.update(
    {
        "User-Agent": (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        ),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
    }
)

BLOCKED_HOST_SNIPPETS = (
    "walmart",
    "walmartimages",
    "amazon.",
    "ssl-images-amazon",
    "media-amazon",
    "target.",
    "homedepot.",
    "scene7.com/is/image/Walmart",
)

LOGO_HINTS = (
    "logo",
    "brand-logo",
    "favicon",
    "sprite",
    "icon",
    "placeholder",
    "swatch",
    "hqdefault",
)

# Curated official manufacturer CDN URLs for the sample catalog (never retailer CDNs).
DIRECT_IMAGE_SEEDS: dict[str, list[str]] = {
    "oxo|good grips expandable utensil organizer": [
        "https://www.oxo.com/media/catalog/product/g/g/gg_13321900_8.jpg",
        "https://www.oxo.com/media/catalog/product/t/_/t_51__1.jpg",
    ],
    "oxo|pop container 5-piece set": [
        "https://www.oxo.com/media/catalog/product/g/g/gg_11236200_3b.jpg",
        "https://www.oxo.com/media/catalog/product/g/g/gg_1165700_1.jpg",
    ],
    "oxo|good grips under-sink expandable organizer": [
        "https://www.oxo.com/media/catalog/product/g/g/gg_13308800_1_w_1_.jpg",
        "https://www.oxo.com/media/catalog/product/g/g/gg_13308800_2a_p_1_.jpg",
    ],
    "rubbermaid|drawer organizer set (modular)": [
        "https://s7d1.scene7.com/is/image/Newellsync/152977?wid=1200&hei=1200&fmt=jpeg",
    ],
    "rubbermaid|brilliance pantry canister set": [
        "https://s7d1.scene7.com/is/image/NewellRubbermaid/Rubbermaid_Brilliance_Group-scoop-empty_3?wid=1200&hei=1200&fmt=jpeg",
        "https://s7d1.scene7.com/is/image/Newellsync/175449?wid=1200&hei=1200&fmt=jpeg",
    ],
    "rubbermaid|fasttrack under-sink pull-out": [
        "https://s7d1.scene7.com/is/image/Newellsync/161402?wid=1200&hei=1200&fmt=jpeg",
        "https://s7d1.scene7.com/is/image/Newellsync/161400?wid=1200&hei=1200&fmt=jpeg",
        "https://s7d1.scene7.com/is/image/Newellsync/139297?wid=1200&hei=1200&fmt=jpeg",
    ],
    "sterilite|expandable drawer organizer": [
        "https://www.sterilite.com/wp-content/uploads/products/6-qt-stacking-drawer-white/xss5tm6zxp07tw7ephsf.webp",
    ],
    "sterilite|ultra-seal canister set": [
        "https://www.sterilite.com/wp-content/uploads/products/ultraseal-12-0-cup-rectangle-tangerine/zf4zdugpftijg8e863lf.webp",
    ],
    "sterilite|ultra dual under-sink baskets": [
        "https://www.sterilite.com/wp-content/uploads/products/large-ultra-basket-white/sxwsesugpa0jx0q49jxe.webp",
        "https://www.sterilite.com/wp-content/uploads/products/deep-ultra-basket-white/uvqteexak6wbhv0k3doq.webp",
    ],
    "simplehuman|plastic canister set with scoop": [
        "https://cdn.shopify.com/s/files/1/2804/6630/products/CW1887_1_kitchen-M_pet.jpg",
        "https://cdn.shopify.com/s/files/1/2804/6630/products/CW1886_1_kitchen-L_pet.jpg",
    ],
    "simplehuman|under-sink pull-out drawer": [
        "https://cdn.shopify.com/s/files/1/2804/6630/products/KT1119-main.jpg",
        "https://www.simplehuman.com/cdn/shop/products/KT1119-main.jpg",
    ],
    "kitchenedge|bamboo expandable drawer organizer": [
        "https://kitchenedge.com/cdn/shop/files/KS-1001.png?v=1701739715",
        "https://cdn.shopify.com/s/files/1/0578/2918/4139/files/KS-1001.png",
    ],
    "oxo|good grips fridge organization bin (8 × 14)": [
        "https://www.oxo.com/media/catalog/product/g/g/gg_13346300_8x14infridgeorgbin_apdp_00_main.jpg",
        "https://www.oxo.com/media/catalog/product/g/g/gg_13346100_8x10infridgeorgbin_apdp_00_main.jpg",
    ],
    "oxo|good grips 4-piece refrigerator storage bin starter set": [
        "https://www.oxo.com/media/catalog/product/g/g/gg_13346300_8x14infridgeorgbin_apdp_00_main.jpg",
        "https://www.oxo.com/media/catalog/product/g/g/gg_13346000_5x10infridgeorgbin_apdp_00_main_1.jpg",
        "https://www.oxo.com/media/catalog/product/g/g/gg_13346200_5x14infridgeorgbin_97.png",
    ],
    "oxo|good grips compact spice drawer organizer": [
        "https://www.oxo.com/media/catalog/product/g/g/gg_13322500_8main.jpg",
    ],
    "sterilite|open storage bin with handles (low profile)": [
        "https://www.sterilite.com/wp-content/uploads/products/wide-shelf-bin-clear/wdi5kpexecq4ipmddb0s.webp",
        "https://www.sterilite.com/wp-content/uploads/products/set-2-small-open-bins-clear/placeholder.webp",
    ],
    "idesign|linus deep kitchen bin with handles": [
        "http://idesignhome.com/cdn/shop/files/70009-Outline.jpg?v=1791905494",
        "https://idesignhome.com/cdn/shop/files/70057-Outline_8137ad63-db78-4915-a497-c8e35c042903.jpg?v=1796300800",
    ],
    "rev-a-shelf|trimmable universal spice drawer insert": [
        "https://rev-a-shelf.com/media/catalog/product/8/d/8decc8bd2c46ce5ba4fff0199763867bd201fe75206f8f1c9f299c2330f855e3.jpg",
    ],
}


@dataclass
class ProductRef:
    guide_path: Path
    guide: dict
    product: dict
    index: int


def product_key(product: dict) -> str:
    brand = str(product.get("brand", "")).strip().lower()
    name = str(product.get("name", "")).strip().lower()
    return f"{brand}|{name}"


def slugify(*parts: str) -> str:
    text = "-".join(p for p in parts if p)
    text = text.lower()
    text = re.sub(r"[^a-z0-9]+", "-", text)
    return text.strip("-")[:80] or "product"


def is_blocked_url(url: str) -> bool:
    host = urlparse(url).netloc.lower()
    path = urlparse(url).path.lower()
    hay = f"{host}{path}"
    return any(b in hay for b in BLOCKED_HOST_SNIPPETS)


def looks_like_logo(url: str) -> bool:
    low = unquote(url).lower()
    return any(h in low for h in LOGO_HINTS)


def get(url: str, **kwargs) -> requests.Response:
    kwargs.setdefault("timeout", TIMEOUT)
    kwargs.setdefault("allow_redirects", True)
    headers = dict(SESSION.headers)
    headers.update(kwargs.pop("headers", {}) or {})
    # Magento media often requires a manufacturer referer.
    host = urlparse(url).netloc.lower()
    if "oxo.com" in host:
        headers.setdefault("Referer", "https://www.oxo.com/")
    elif "rubbermaid.com" in host or "scene7.com" in host:
        headers.setdefault("Referer", "https://www.rubbermaid.com/")
    elif "sterilite.com" in host:
        headers.setdefault("Referer", "https://www.sterilite.com/")
    elif "simplehuman.com" in host:
        headers.setdefault("Referer", "https://www.simplehuman.com/")
    elif "kitchenedge.com" in host:
        headers.setdefault("Referer", "https://kitchenedge.com/")
    elif "idesign" in host:
        headers.setdefault("Referer", "https://www.idesignlivesimply.com/")
    elif "shopify.com" in host or "cdn.shopify" in host:
        headers.setdefault("Referer", "https://www.simplehuman.com/")
    return SESSION.get(url, headers=headers, **kwargs)


def absolute_url(base: str, src: str | None) -> str | None:
    if not src:
        return None
    src = src.strip()
    if src.startswith("//"):
        return "https:" + src
    return urljoin(base, src)


def wayback_snapshot(url: str) -> str | None:
    """Return an id_ Wayback URL for the latest 200 snapshot of a manufacturer page."""
    try:
        r = get(
            "https://web.archive.org/cdx/search/cdx",
            params={
                "url": url.replace("https://", "").replace("http://", ""),
                "output": "json",
                "filter": "statuscode:200",
                "limit": 1,
                "fl": "timestamp,original",
                "from": "2019",
            },
            timeout=45,
        )
        data = r.json()
        if len(data) < 2:
            return None
        ts, original = data[1][0], data[1][1]
        return f"https://web.archive.org/web/{ts}id_/{original}"
    except Exception:
        return None


def wayback_image(url: str) -> str:
    if "web.archive.org" in url:
        return url
    return f"https://web.archive.org/web/2im_/{url}"


def normalize_oxo_media(url: str) -> list[str]:
    """Prefer uncached Magento media paths — cache URLs often 300×300 placeholders."""
    out = [url]
    m = re.search(r"(https://www\.oxo\.com/media/catalog/product/)(?:cache/[^/]+/)?(.+)", url)
    if m:
        bare = m.group(1) + m.group(2)
        if bare not in out:
            out.insert(0, bare)
    return out


def upgrade_scene7(url: str) -> str:
    if "scene7.com/is/image/" not in url:
        return url
    u = url.replace("&amp;", "&")
    if "wid=" not in u:
        u += ("&" if "?" in u else "?") + "wid=1200&hei=1200&fmt=jpeg"
    else:
        u = re.sub(r"wid=\d+", "wid=1200", u)
        u = re.sub(r"hei=\d+", "hei=1200", u)
        if "fmt=" not in u:
            u += "&fmt=jpeg"
    return u


def extract_images_from_html(page_url: str, html: str) -> list[str]:
    soup = BeautifulSoup(html, "html.parser")
    found: list[str] = []

    def add(u: str | None) -> None:
        abs_u = absolute_url(page_url, u)
        if not abs_u or is_blocked_url(abs_u) or looks_like_logo(abs_u):
            return
        if "scene7.com" in abs_u:
            abs_u = upgrade_scene7(abs_u)
        for variant in normalize_oxo_media(abs_u) if "oxo.com" in abs_u else [abs_u]:
            if variant not in found:
                found.append(variant)

    og = soup.find("meta", property="og:image")
    if og:
        add(og.get("content"))
    tw = soup.find("meta", attrs={"name": "twitter:image"})
    if tw:
        add(tw.get("content"))

    for img in soup.select("img"):
        for attr in ("data-zoom-image", "data-large", "data-src", "src"):
            add(img.get(attr))

    for m in re.findall(r"https://www\.oxo\.com/media/catalog/product[^\"'\\s<>]+", html):
        add(m)
    for m in re.findall(
        r"https://s7d[0-9]\.scene7\.com/is/image/(?:NewellRubbermaid|Newellsync)/[^\"'\\s<>]+",
        html,
    ):
        add(m.replace("&amp;", "&"))
    for m in re.findall(r"Newellsync/(\d+)", html):
        add(f"https://s7d1.scene7.com/is/image/Newellsync/{m}?wid=1200&hei=1200&fmt=jpeg")

    return found


def score_text_match(query_terms: Iterable[str], text: str) -> int:
    low = text.lower()
    score = 0
    for term in query_terms:
        t = term.lower()
        if not t:
            continue
        if t in low:
            score += 3 if len(t) > 3 else 1
    return score


def product_query_terms(product: dict) -> list[str]:
    bits = [
        product.get("brand", ""),
        product.get("name", ""),
        product.get("sku_hint", ""),
    ]
    words: list[str] = []
    for b in bits:
        words.extend(re.findall(r"[A-Za-z0-9]+", str(b)))
    stop = {"set", "with", "and", "the", "for", "series", "piece"}
    return [w for w in words if w.lower() not in stop and len(w) > 2]


def seed_urls(product: dict) -> list[str]:
    brand = product.get("brand", "").lower()
    name = product.get("name", "").lower()
    seeds: list[str] = []
    if brand == "oxo":
        if "pop" in name:
            seeds += [
                "https://www.oxo.com/oxo-pop-container-5-piece-set.html",
                "https://www.oxo.com/10-piece-pop-container-set-white.html",
            ]
        if "utensil" in name:
            seeds += [
                "https://www.oxo.com/large-expandable-utensil-organizer.html",
                "https://www.oxo.com/oxo-good-grips-expandable-utensil-drawer-organizer.html",
            ]
        if "sink" in name or "under" in name:
            seeds += [
                "https://www.oxo.com/2-piece-slim-adjustable-drawer-bin-set.html",
            ]
        if "spice" in name:
            seeds += [
                "https://www.oxo.com/compact-spice-drawer-organizer.html",
            ]
        if "fridge" in name or "refrigerator" in name:
            seeds += [
                "https://www.oxo.com/refrigerator-storage-bin-8-14.html",
            ]
    elif brand == "rubbermaid":
        if "brilliance" in name or "canister" in name or "pantry" in name:
            seeds += [
                "https://www.rubbermaid.com/food-storage/everyday-use-containers/brilliance/brilliance-pantry-food-storage-container-set-assorted-sizes/SP_2551553.html",
            ]
        if "drawer" in name:
            seeds += [
                "https://www.rubbermaid.com/kitchen-organization/drawer-organization/rubbermaid-interlocking-drawer-organizer-15-by-6-by-2-inches-black/SP_2749576.html",
            ]
        if "fasttrack" in name or ("under" in name and "pull" in name):
            seeds += [
                "https://www.rubbermaid.com/home-organization/garage-organization/fasttrack-rail-garage-rail-access-storage-bin/SP_2551479.html",
                "https://www.rubbermaid.com/home-organization/garage-organization/fasttrack-garage-utility-storage-bin/SP_2551496.html",
            ]
    elif brand == "sterilite":
        if "seal" in name or "canister" in name:
            seeds += [
                "https://www.sterilite.com/product/ultraseal-12-0-cup-rectangle/",
                "https://www.sterilite.com/product/ultraseal-16-0-cup-rectangle/",
            ]
        if "basket" in name or ("under" in name and "sink" in name):
            seeds += [
                "https://www.sterilite.com/product/large-ultra-basket/",
                "https://www.sterilite.com/product/deep-ultra-basket/",
            ]
        if "drawer" in name:
            seeds += [
                "https://www.sterilite.com/product/6-qt-stacking-drawer/",
                "https://www.sterilite.com/product/16-qt-stacking-drawer/",
            ]
        if "open storage" in name or "bin" in name:
            seeds += [
                "https://www.sterilite.com/product/set-2-small-open-bins/",
                "https://www.sterilite.com/product/narrow-storage-bin/",
                "https://www.sterilite.com/product/set-2-small-easy-access-bins/",
            ]
    elif brand == "simplehuman":
        if "pull" in name or ("under" in name and "sink" in name):
            seeds += [
                "https://www.simplehuman.com/products/pull-out-cabinet-organizer-14-inch",
                "https://www.simplehuman.com/products/pull-out-cabinet-organizer-9-inch",
            ]
        if "canister" in name or "scoop" in name:
            seeds += [
                "https://www.simplehuman.com/products/pet-food-can-medium",
                "https://www.simplehuman.com/products/pet-food-can-large",
            ]
    elif brand == "kitchenedge":
        seeds += [
            "https://kitchenedge.com/products/kitchenedge-bamboo-kitchen-drawer-organizer-for-silverware-and-utensils-expands-to-28-inches-wide-10-compartments",
        ]
    elif brand == "idesign":
        seeds += [
            "https://www.idesignlivesimply.com/products/idesign-stackable-storage-bin-organizer-bin-for-kitchen-and-pantry-clear-made-in-usa",
            "https://www.idesignlivesimply.com/products/idesign-pantry-storage-bin-with-handles-for-kitchen-cabinets-or-fridge-set-of-2-clear-made-in-usa-28169m2",
            "https://www.idesignlivesimply.com/products/71230-fridge-pantry-binz-8-x-8-x-6-clear",
        ]
    return seeds


def fetch_html(url: str) -> tuple[str, str] | None:
    try:
        r = get(url)
        if r.status_code == 200 and len(r.content) > 2000 and "Just a moment" not in r.text:
            return r.url, r.text
    except requests.RequestException:
        pass
    wb = wayback_snapshot(url)
    if not wb:
        return None
    try:
        r = get(wb, timeout=50)
        if r.status_code == 200 and len(r.content) > 2000:
            return r.url, r.text
    except requests.RequestException:
        return None
    return None


def discover_simplehuman(product: dict) -> list[str]:
    name = product.get("name", "").lower()
    # Avoid matching liner-pocket trash cans for organizer/canister queries.
    try:
        r = get("https://www.simplehuman.com/collections/all/products.json", params={"limit": 250})
        products = r.json().get("products", [])
    except Exception:
        return []
    terms = product_query_terms(product)
    ranked = []
    for p in products:
        title = p.get("title", "")
        handle = p.get("handle", "")
        blob = f"{title} {handle}".lower()
        if "liner" in name and "organizer" in name:
            continue  # no drawer-organizer SKU in catalog
        if any(bad in blob for bad in ("liner-pocket", "step-can", "custom-fit-liners", "liner-rim")):
            if "canister" in name or "organizer" in name or "pull" in name:
                continue
        score = score_text_match(terms, blob)
        if "pull" in name and "pull-out" in blob:
            score += 8
        if ("canister" in name or "scoop" in name) and "pet-food" in blob:
            score += 8
        if score >= 6:
            ranked.append((score, f"https://www.simplehuman.com/products/{handle}"))
    ranked.sort(reverse=True)
    return [u for _, u in ranked[:5]]


def discover_sterilite(product: dict) -> list[str]:
    try:
        r = get("https://www.sterilite.com/wp-sitemap-posts-product-1.xml", timeout=45)
        urls = re.findall(r"<loc>(.*?)</loc>", r.text)
    except Exception:
        return []
    name = product.get("name", "").lower()
    ranked = []
    for u in urls:
        low = u.lower()
        score = 0
        if "seal" in name or "canister" in name:
            if "ultraseal" in low:
                score += 10
        if "basket" in name or "sink" in name:
            if "ultra-basket" in low or "ultra-caddy" in low:
                score += 10
        if "drawer" in name:
            if "stacking-drawer" in low or "drawer" in low:
                score += 8
        # Penalize unrelated lifestyle products
        if any(x in low for x in ("dustpan", "broom", "shelf-bin", "wastebasket")):
            score -= 20
        if score > 0:
            ranked.append((score, u))
    ranked.sort(reverse=True)
    return [u for _, u in ranked[:6]]


def candidate_pages(product: dict) -> list[str]:
    brand = product.get("brand", "").lower()
    pages = list(seed_urls(product))
    if brand == "simplehuman":
        pages.extend(discover_simplehuman(product))
    elif brand == "sterilite":
        pages.extend(discover_sterilite(product))
    out: list[str] = []
    for p in pages:
        if p not in out:
            out.append(p)
    return out


def is_placeholder_image(im: Image.Image, raw_size: int) -> bool:
    """Reject Scene7 MEDIA NOT FOUND plates and Magento 300×300 white stubs."""
    w, h = im.size
    if w < MIN_SIZE or h < MIN_SIZE:
        return True
    if raw_size < 8000:
        return True
    # Tiny Magento stub
    if w <= 320 and h <= 320 and raw_size < 5000:
        return True
    sample = im.convert("RGB").resize((48, 48))
    pixels = [sample.getpixel((x, y)) for y in range(48) for x in range(48)]
    uniq = len(set(pixels))
    white = sum(1 for p in pixels if p[0] > 245 and p[1] > 245 and p[2] > 245) / len(pixels)
    # MEDIA NOT FOUND is nearly white with little structure
    if white > 0.90 and uniq < 80:
        return True
    if uniq < 40:
        return True
    return False


def download_valid_image(image_url: str) -> tuple[bytes, str] | None:
    """Download and validate image; returns (bytes, ext)."""
    urls: list[str] = []
    for u in normalize_oxo_media(image_url):
        urls.append(u)
        if "web.archive.org" not in u and not is_blocked_url(u):
            urls.append(wayback_image(u))

    for url in urls:
        if is_blocked_url(url):
            continue
        try:
            r = get(
                url,
                headers={"Accept": "image/avif,image/webp,image/*,*/*;q=0.8"},
                timeout=45,
            )
        except requests.RequestException:
            continue
        if not r.ok or len(r.content) < 5000:
            continue
        try:
            im = Image.open(BytesIO(r.content))
            im.load()
        except Exception:
            continue
        if is_placeholder_image(im, len(r.content)):
            continue
        w, h = im.size
        ratio = max(w, h) / max(1, min(w, h))
        if ratio > 2.6:
            continue
        if im.mode in ("RGBA", "P"):
            background = Image.new("RGB", im.size, (255, 252, 248))
            rgba = im.convert("RGBA")
            background.paste(rgba, mask=rgba.split()[-1])
            im = background
        else:
            im = im.convert("RGB")
        buf = BytesIO()
        im.save(buf, format="JPEG", quality=90, optimize=True)
        return buf.getvalue(), ".jpg"
    return None


def pick_image_for_product(product: dict) -> str | None:
    image_candidates: list[str] = []

    # 1) Curated manufacturer CDN seeds first
    for u in DIRECT_IMAGE_SEEDS.get(product_key(product), []):
        image_candidates.append(u)

    # 2) Official product pages (live or Wayback)
    for page in candidate_pages(product):
        fetched = fetch_html(page)
        if not fetched:
            continue
        final_url, html = fetched
        image_candidates.extend(extract_images_from_html(final_url, html))
        time.sleep(0.35)

    def rank(u: str) -> tuple[int, int]:
        score = 0
        low = u.lower()
        if any(x in low for x in ("main", "hero", "product", "ecomm", "straight", "group", "og")):
            score += 2
        if "scene7.com" in low or "shopify" in low or "/products/" in low or "wp-content/uploads/products" in low:
            score += 3
        if "oxo.com/media/catalog/product/" in low and "/cache/" not in low:
            score += 4
        if looks_like_logo(u):
            score -= 10
        if is_blocked_url(u):
            score -= 100
        return (score, -len(u))

    image_candidates = [u for u in dict.fromkeys(image_candidates) if not is_blocked_url(u)]
    # Keep curated seeds at the front; rank the rest
    seeded = DIRECT_IMAGE_SEEDS.get(product_key(product), [])
    rest = [u for u in image_candidates if u not in seeded]
    rest.sort(key=rank, reverse=True)
    ordered = list(seeded) + rest

    for url in ordered[:24]:
        got = download_valid_image(url)
        if not got:
            continue
        data, ext = got
        slug = slugify(product.get("brand", ""), product.get("name", ""))
        filename = f"{slug}{ext}"
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        dest = OUT_DIR / filename
        dest.write_bytes(data)
        rel = f"images/products/{filename}"
        print(f"  saved {rel} from {url[:110]}")
        return rel
    return None


def load_products() -> list[ProductRef]:
    refs: list[ProductRef] = []
    for path in sorted(DATA_DIR.glob("*.json")):
        guide = json.loads(path.read_text(encoding="utf-8"))
        for i, product in enumerate(guide.get("products", [])):
            refs.append(ProductRef(path, guide, product, i))
    return refs


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--force",
        action="store_true",
        help="Re-download and overwrite images even when image is already set",
    )
    args = parser.parse_args()

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    refs = load_products()
    targets = [
        r
        for r in refs
        if args.force or not str(r.product.get("image") or "").strip()
    ]
    print(
        f"Found {len(targets)} products to fetch "
        f"across {len(list(DATA_DIR.glob('*.json')))} guides"
        f"{' (force)' if args.force else ''}."
    )

    guides_by_path: dict[Path, dict] = {}
    for ref in refs:
        guides_by_path[ref.guide_path] = ref.guide

    updated = 0
    failed: list[str] = []
    for ref in targets:
        label = f'{ref.guide.get("slug")} / {ref.product.get("brand")} {ref.product.get("name")}'
        print(f"\n→ {label}")
        try:
            rel = pick_image_for_product(ref.product)
        except Exception as exc:
            print(f"  error: {exc}")
            failed.append(label)
            continue
        if not rel:
            print("  no valid manufacturer image found")
            failed.append(label)
            if args.force:
                guides_by_path[ref.guide_path]["products"][ref.index]["image"] = ""
            continue
        guides_by_path[ref.guide_path]["products"][ref.index]["image"] = rel
        updated += 1

    for path, guide in guides_by_path.items():
        path.write_text(json.dumps(guide, indent=2) + "\n", encoding="utf-8")

    print(f"\nUpdated {updated} products. Failures: {len(failed)}")
    for f in failed:
        print(f"  - {f}")


if __name__ == "__main__":
    main()
