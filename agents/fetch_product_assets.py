#!/usr/bin/env python3
"""Fetch official manufacturer studio photos for PickWise products.

Brand-agnostic: never depends on a hardcoded brand list. For each product:
  1. Prefer product["manufacturer_url"] (official .com product page).
  2. Otherwise resolve the brand's official .com product page for brand + name.
  3. Extract the best studio image from JSON-LD Product.image, og:image, or
     Shopify / product-gallery <img> tags.
  4. Validate ≥400×400 (reject logos/icons/placeholders) and save under
     public/images/products/.

Never downloads from Walmart, Amazon, Target, eBay, or marketplace CDNs.

Usage:
  python3 agents/fetch_product_assets.py
  python3 agents/fetch_product_assets.py --force
"""

from __future__ import annotations

import argparse
import base64
import json
import re
import time
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from typing import Iterable
from urllib.parse import parse_qs, unquote, urljoin, urlparse

import requests
from bs4 import BeautifulSoup
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
OUT_DIR = ROOT / "public" / "images" / "products"
MIN_SIZE = 400
TIMEOUT = 22

SESSION = requests.Session()
SESSION.headers.update(
    {
        "User-Agent": (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        ),
        "Accept": (
            "text/html,application/xhtml+xml,application/xml;q=0.9,"
            "image/avif,image/webp,*/*;q=0.8"
        ),
        "Accept-Language": "en-US,en;q=0.9",
    }
)

MARKETPLACE_HOSTS = {
    "walmart.com",
    "www.walmart.com",
    "amazon.com",
    "www.amazon.com",
    "target.com",
    "www.target.com",
    "ebay.com",
    "www.ebay.com",
    "homedepot.com",
    "www.homedepot.com",
    "lowes.com",
    "www.lowes.com",
    "wayfair.com",
    "www.wayfair.com",
}

LOGO_HINTS = (
    "logo",
    "brand-logo",
    "favicon",
    "sprite",
    "icon",
    "placeholder",
    "swatch",
    "hqdefault",
    "avatar",
    "badge",
    "payment",
    "social-",
)


@dataclass
class ProductRef:
    guide_path: Path
    guide: dict
    product: dict
    index: int


def slugify(*parts: str) -> str:
    text = "-".join(p for p in parts if p)
    text = text.lower()
    text = re.sub(r"[^a-z0-9]+", "-", text)
    return text.strip("-")[:80] or "product"


def host_of(url: str) -> str:
    return urlparse(url).netloc.lower().split(":")[0]


def is_marketplace_host(host: str) -> bool:
    host = host.lower().lstrip("www.")
    if host in {h.lstrip("www.") for h in MARKETPLACE_HOSTS}:
        return True
    return any(
        host == b or host.endswith("." + b)
        for b in (
            "walmart.com",
            "amazon.com",
            "amazon.co.uk",
            "target.com",
            "ebay.com",
            "homedepot.com",
            "lowes.com",
            "wayfair.com",
            "overstock.com",
            "aliexpress.com",
            "alibaba.com",
        )
    )


PARKING_HOST_SNIPPETS = (
    "perfectname.com",
    "godaddy.com",
    "sedo.com",
    "dan.com",
    "afternic.com",
    "hugedomains.com",
    "domainmarket.com",
    "parked.com",
)


def is_blocked_url(url: str) -> bool:
    try:
        parsed = urlparse(url)
    except Exception:
        return True
    host = parsed.netloc.lower()
    path = parsed.path.lower()
    hay = f"{host}{path}"
    if is_marketplace_host(host):
        return True
    if any(p in host for p in PARKING_HOST_SNIPPETS):
        return True
    blocked = (
        "walmartimages",
        "ssl-images-amazon",
        "media-amazon",
        "images-amazon",
        "ebayimg",
        "ebaystatic",
        "scene7.com/is/image/walmart",
    )
    return any(b in hay for b in blocked)


def looks_like_logo(url: str) -> bool:
    low = unquote(url).lower()
    return any(h in low for h in LOGO_HINTS)


ALLOWED_CDN_HOST_SNIPPETS = (
    "cdn.shopify.com",
    "shopify.com/s/files",
    "scene7.com",
    "cloudinary.com",
    "imgix.net",
    "akamaihd.net",
    "cloudfront.net",
    "googleusercontent.com",
)


def image_host_allowed(url: str, brand_domains: list[str], page_host: str | None = None) -> bool:
    """Accept images from the brand domain, the page host, or known product CDNs."""
    host = host_of(url).lstrip("www.")
    if is_marketplace_host(host) or any(p in host for p in PARKING_HOST_SNIPPETS):
        return False
    # Hard reject unrelated content sites that Bing often surfaces.
    reject = (
        "medicinenet.com",
        "webmd.com",
        "wikipedia.org",
        "wikimedia.org",
        "facebook.com",
        "instagram.com",
        "pinterest.com",
        "youtube.com",
        "reddit.com",
        "etsy.com",
    )
    if any(host == r or host.endswith("." + r) for r in reject):
        return False
    if brand_domains:
        if any(host == d or host.endswith("." + d) for d in brand_domains):
            return True
        if any(s in host for s in ALLOWED_CDN_HOST_SNIPPETS):
            return True
        if page_host:
            ph = page_host.lstrip("www.")
            if host == ph or host.endswith("." + ph):
                return True
            # Same registrable brand shop domain as the page
            if any(ph.endswith(d) for d in brand_domains):
                return host.endswith(ph.split(".")[-2] + "." + ph.split(".")[-1]) if "." in ph else False
        return False
    # Unknown brand: still reject marketplaces; allow .com product CDNs / page host
    if any(s in host for s in ALLOWED_CDN_HOST_SNIPPETS):
        return True
    if page_host and (host == page_host.lstrip("www.") or host.endswith("." + page_host.lstrip("www."))):
        return True
    return host.endswith(".com") or host.endswith(".shop")


def looks_like_non_product_image(url: str) -> bool:
    low = unquote(url).lower()
    bad = (
        "about-us",
        "about_us",
        "about-us",
        "why-choose",
        "locationlisting",
        "store-locator",
        "generated-image",
        "banner",
        "hero-banner",
        "lifestyle-wide",
        "team-",
        "blog/",
        "/news/",
        "testimonial",
        "press-kit",
    )
    return any(b in low for b in bad)


def brand_domain_guess(brand: str) -> list[str]:
    """Guess official .com hosts from a brand name (no retailer domains)."""
    raw = re.sub(r"[^a-z0-9]+", "", brand.lower())
    if not raw:
        return []
    # Common brand → official domain aliases (still generic pattern, not image seeds).
    aliases = {
        "oxo": ["oxo.com"],
        "rubbermaid": ["rubbermaid.com"],
        "sterilite": ["sterilite.com"],
        "simplehuman": ["simplehuman.com"],
        "idesign": ["idesignlivesimply.com", "idesignhome.com"],
        "mdesign": ["mdesignhomedecor.com", "mdesign.com"],
        "youcopia": ["youcopia.com", "myyoucopia.shop", "youcopiashop.com"],
        "revashelf": ["rev-a-shelf.com"],
        "revashelfinc": ["rev-a-shelf.com"],
        "mainstays": ["mainstaysusa.com"],  # Walmart house brand microsite
        "honeycando": ["honeycando.com"],
        "kitchenedge": ["kitchenedge.com"],
        "vtopmart": ["vtopmart.com"],
        "delamu": ["delamu.com"],
        "housolution": ["housolution.com"],
        "bambusi": ["bambusi.com"],
    }
    # Normalize keys without hyphens
    key = re.sub(r"[^a-z0-9]+", "", brand.lower())
    domains = list(aliases.get(key, []))
    # Always try brand.com / brandname.com style guesses
    for candidate in (f"{raw}.com",):
        if candidate not in domains and not is_marketplace_host(candidate):
            domains.append(candidate)
    # Hyphenated brands (Rev-A-Shelf)
    hyphen = re.sub(r"[^a-z0-9]+", "-", brand.lower()).strip("-")
    if hyphen and hyphen != raw:
        domains.append(f"{hyphen}.com")
    return domains


def get(url: str, **kwargs) -> requests.Response:
    kwargs.setdefault("timeout", TIMEOUT)
    kwargs.setdefault("allow_redirects", True)
    headers = dict(SESSION.headers)
    headers.update(kwargs.pop("headers", {}) or {})
    # Send a same-site referer when possible — helps Magento / Shopify CDNs.
    host = host_of(url)
    if host and "web.archive.org" not in host:
        headers.setdefault("Referer", f"https://{host}/")
    return SESSION.get(url, headers=headers, **kwargs)


def absolute_url(base: str, src: str | None) -> str | None:
    if not src:
        return None
    src = src.strip()
    if not src or src.startswith("data:"):
        return None
    if src.startswith("//"):
        return "https:" + src
    return urljoin(base, src)


def upgrade_image_url(url: str) -> list[str]:
    """Return higher-res variants when URL patterns are known."""
    out = [url]
    # Magento cache → bare catalog path
    m = re.search(
        r"(https?://[^/]+/media/catalog/product/)(?:cache/[^/]+/)?(.+)",
        url,
        re.I,
    )
    if m:
        bare = m.group(1) + m.group(2)
        if bare not in out:
            out.insert(0, bare)
    # Scene7 sizing
    if "scene7.com/is/image/" in url:
        u = url.replace("&amp;", "&")
        if "wid=" not in u:
            u += ("&" if "?" in u else "?") + "wid=1200&hei=1200&fmt=jpeg"
        else:
            u = re.sub(r"wid=\d+", "wid=1200", u)
            u = re.sub(r"hei=\d+", "hei=1200", u)
            if "fmt=" not in u:
                u += "&fmt=jpeg"
        if u not in out:
            out.insert(0, u)
    # Shopify width params
    if "cdn.shopify.com" in url or "/cdn/shop/" in url:
        u = re.sub(r"([?&])width=\d+", r"\1width=1200", url)
        if "width=" not in u:
            u += ("&" if "?" in u else "?") + "width=1200"
        if u not in out:
            out.insert(0, u)
        # Strip size suffixes like _300x300
        stripped = re.sub(r"_\d+x\d+(?=\.(?:jpg|jpeg|png|webp))", "", url, flags=re.I)
        if stripped not in out:
            out.insert(0, stripped)
    return out


def wayback_snapshot(url: str) -> str | None:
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


def fetch_html(url: str, *, use_wayback: bool = False) -> tuple[str, str] | None:
    if is_blocked_url(url):
        return None
    status = None
    try:
        r = get(url)
        status = r.status_code
        final = r.url
        if is_blocked_url(final):
            return None
        if r.status_code == 200 and len(r.content) > 800 and "Just a moment" not in r.text:
            return final, r.text
        # Soft-block → optional Wayback (slow; only when explicitly requested)
        if r.status_code in {401, 403, 429, 503}:
            pass
    except requests.RequestException:
        status = None
    if not use_wayback:
        return None
    wb = wayback_snapshot(url)
    if not wb:
        return None
    try:
        r = get(wb, timeout=25)
        if r.status_code == 200 and len(r.content) > 800:
            return r.url, r.text
    except requests.RequestException:
        return None
    return None


def decode_bing_redirect(href: str) -> str | None:
    if not href:
        return None
    if href.startswith("http") and "bing.com/ck/" not in href:
        return href
    qs = parse_qs(urlparse(href).query)
    raw = (qs.get("u") or [None])[0]
    if not raw:
        return None
    # Bing encodes as a1 + base64url
    if raw.startswith("a1"):
        raw = raw[2:]
    pad = "=" * (-len(raw) % 4)
    try:
        decoded = base64.urlsafe_b64decode(raw + pad).decode("utf-8", errors="replace")
    except Exception:
        return None
    return decoded if decoded.startswith("http") else None


def _walk_jsonld(node, out: list) -> None:
    if isinstance(node, list):
        for item in node:
            _walk_jsonld(item, out)
        return
    if not isinstance(node, dict):
        return
    types = node.get("@type") or node.get("type")
    type_list = types if isinstance(types, list) else [types]
    type_list = [str(t).lower() for t in type_list if t]
    if any(t.endswith("product") or t == "product" for t in type_list):
        out.append(node)
    for key in ("@graph", "mainEntity", "mainEntityOfPage", "itemListElement", "hasVariant"):
        if key in node:
            _walk_jsonld(node[key], out)


def images_from_jsonld(page_url: str, html: str) -> list[str]:
    soup = BeautifulSoup(html, "html.parser")
    found: list[str] = []
    products: list[dict] = []
    for tag in soup.find_all("script", attrs={"type": re.compile(r"ld\+json", re.I)}):
        raw = tag.string or tag.get_text() or ""
        raw = raw.strip()
        if not raw:
            continue
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            continue
        _walk_jsonld(data, products)

    def add_image_value(value) -> None:
        if isinstance(value, str):
            abs_u = absolute_url(page_url, value)
            if abs_u and not is_blocked_url(abs_u) and not looks_like_logo(abs_u):
                found.extend(upgrade_image_url(abs_u))
        elif isinstance(value, list):
            for item in value:
                add_image_value(item)
        elif isinstance(value, dict):
            add_image_value(value.get("url") or value.get("contentUrl") or value.get("@id"))

    for product in products:
        add_image_value(product.get("image"))
        add_image_value(product.get("images"))
    return list(dict.fromkeys(found))


def images_from_meta_and_gallery(page_url: str, html: str) -> list[str]:
    soup = BeautifulSoup(html, "html.parser")
    found: list[str] = []

    def add(u: str | None) -> None:
        abs_u = absolute_url(page_url, u)
        if not abs_u or is_blocked_url(abs_u) or looks_like_logo(abs_u):
            return
        for variant in upgrade_image_url(abs_u):
            if variant not in found:
                found.append(variant)

    for prop in ("og:image", "og:image:secure_url", "twitter:image", "twitter:image:src"):
        tag = soup.find("meta", property=prop) or soup.find("meta", attrs={"name": prop})
        if tag:
            add(tag.get("content"))

    # Shopify / common product galleries
    selectors = (
        "img.product__media-item",
        "img.product-single__photo",
        "img.product__image",
        "img.ProductItem__Image",
        "media-gallery img",
        ".product-gallery img",
        ".product__media img",
        ".product-media img",
        "[data-product-image]",
        "img[itemprop=image]",
        "picture source",
        "img",
    )
    for sel in selectors:
        for el in soup.select(sel):
            for attr in (
                "data-zoom-image",
                "data-large",
                "data-src",
                "data-srcset",
                "srcset",
                "data-original",
                "content",
                "src",
            ):
                val = el.get(attr)
                if not val:
                    continue
                # srcset: take largest candidate
                if " " in val and ("," in val or "w" in val):
                    parts = [p.strip().split(" ")[0] for p in val.split(",") if p.strip()]
                    for part in parts:
                        add(part)
                else:
                    add(val)

    # Inline JSON product images (Shopify product JSON)
    for m in re.findall(
        r"https?://[^\"'\\s<>]+/(?:cdn/shop|media/catalog/product|wp-content/uploads)[^\"'\\s<>]+",
        html,
        flags=re.I,
    ):
        add(m.replace("\\/", "/").replace("&amp;", "&"))

    return found


def extract_images_from_html(
    page_url: str,
    html: str,
    *,
    brand_domains: list[str] | None = None,
) -> list[str]:
    # Prefer structured data, then OG / gallery.
    ordered = images_from_jsonld(page_url, html) + images_from_meta_and_gallery(page_url, html)
    page_host = host_of(page_url)
    brand_domains = brand_domains or []
    filtered = []
    for u in ordered:
        if looks_like_non_product_image(u):
            continue
        if not image_host_allowed(u, brand_domains, page_host):
            continue
        filtered.append(u)
    return list(dict.fromkeys(filtered))


def product_query_terms(product: dict) -> list[str]:
    bits = [
        product.get("brand", ""),
        product.get("name", ""),
        product.get("sku_hint", ""),
    ]
    words: list[str] = []
    for b in bits:
        words.extend(re.findall(r"[A-Za-z0-9]+", str(b)))
    stop = {"set", "with", "and", "the", "for", "series", "piece", "inch", "inches"}
    return [w for w in words if w.lower() not in stop and len(w) > 2]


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


def search_official_product_pages(product: dict, *, max_queries: int = 2) -> list[str]:
    """Resolve official .com product pages via Bing/DDG HTML (no marketplace)."""
    brand = str(product.get("brand") or "").strip()
    name = str(product.get("name") or "").strip()
    if not brand or not name:
        return []

    domains = brand_domain_guess(brand)
    queries: list[str] = []
    if domains:
        queries.append(f'{brand} {name} site:{domains[0]}')
    queries.append(f'"{brand}" "{name}" product')
    queries = queries[:max_queries]

    hits: list[str] = []

    def consider(href: str | None) -> None:
        if not href:
            return
        if not href.startswith("http"):
            return
        if is_blocked_url(href):
            return
        host = host_of(href).lstrip("www.")
        if domains and not any(host == d or host.endswith("." + d) for d in domains):
            # Allow alternate official shop domains (e.g. mybrand.shop) if not marketplace
            if not (host.endswith(".com") or host.endswith(".shop")):
                return
        if any(
            bad in href.lower()
            for bad in ("/search?", "/cart", "/account", "/login", "/collections/all")
        ):
            return
        if href not in hits:
            hits.append(href)

    for query in queries:
        # Bing first — more reliable from this environment than DDG.
        try:
            r = get(
                "https://www.bing.com/search",
                params={"q": query},
                timeout=18,
            )
            if r.ok:
                soup = BeautifulSoup(r.text, "html.parser")
                for a in soup.select("li.b_algo h2 a, h2 a"):
                    consider(decode_bing_redirect(a.get("href") or ""))
        except requests.RequestException:
            pass

        try:
            r = get(
                "https://html.duckduckgo.com/html/",
                params={"q": query},
                timeout=15,
            )
            if r.ok or r.status_code == 202:
                soup = BeautifulSoup(r.text, "html.parser")
                for a in soup.select("a.result__a, a.result__url"):
                    href = a.get("href") or ""
                    if "uddg=" in href:
                        qs = parse_qs(urlparse(href).query)
                        href = unquote(qs.get("uddg", [""])[0])
                    consider(href)
        except requests.RequestException:
            pass
        time.sleep(0.15)

    terms = product_query_terms(product)
    for domain in domains[:1]:
        slug = slugify(name)
        for path in (
            f"https://www.{domain}/products/{slug}",
            f"https://{domain}/products/{slug}",
            f"https://www.{domain}/product/{slug}/",
        ):
            consider(path)

    ranked = []
    for url in hits:
        score = score_text_match(terms, url)
        host = host_of(url).lstrip("www.")
        if any(host == d or host.endswith("." + d) for d in domains):
            score += 8
        if "/product" in url.lower() or "/products/" in url.lower():
            score += 5
        ranked.append((score, url))
    ranked.sort(reverse=True)
    return [u for score, u in ranked if score > 0][:8] or [u for _, u in ranked[:5]]


def candidate_pages(product: dict, *, allow_search: bool = True) -> list[str]:
    pages: list[str] = []
    mfr = str(product.get("manufacturer_url") or "").strip()
    if mfr:
        if is_blocked_url(mfr):
            print(f"  ignoring blocked manufacturer_url: {mfr}")
            product["manufacturer_url"] = ""
        else:
            pages.append(mfr)
    if allow_search and not pages:
        for url in search_official_product_pages(product):
            if url not in pages and not is_blocked_url(url):
                pages.append(url)
    return pages


def is_placeholder_image(im: Image.Image, raw_size: int) -> bool:
    w, h = im.size
    if w < MIN_SIZE or h < MIN_SIZE:
        return True
    if raw_size < 8000:
        return True
    if w <= 320 and h <= 320 and raw_size < 5000:
        return True
    sample = im.convert("RGB").resize((48, 48))
    pixels = [sample.getpixel((x, y)) for y in range(48) for x in range(48)]
    uniq = len(set(pixels))
    white = sum(1 for p in pixels if p[0] > 245 and p[1] > 245 and p[2] > 245) / len(pixels)
    if white > 0.90 and uniq < 80:
        return True
    if uniq < 40:
        return True
    return False


def download_valid_image(image_url: str, *, use_wayback: bool = False) -> tuple[bytes, str] | None:
    urls: list[str] = []
    for u in upgrade_image_url(image_url):
        urls.append(u)
        if use_wayback and "web.archive.org" not in u and not is_blocked_url(u):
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
        # Final host check after redirects
        if is_blocked_url(r.url):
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
        # Prefer keeping PNG when source has transparency and is already large
        ext = ".jpg"
        ctype = (r.headers.get("Content-Type") or "").lower()
        if "png" in ctype or url.lower().endswith(".png"):
            if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
                buf = BytesIO()
                im.convert("RGBA").save(buf, format="PNG", optimize=True)
                return buf.getvalue(), ".png"
        if im.mode in ("RGBA", "P"):
            background = Image.new("RGB", im.size, (255, 252, 248))
            rgba = im.convert("RGBA")
            background.paste(rgba, mask=rgba.split()[-1])
            im = background
        else:
            im = im.convert("RGB")
        buf = BytesIO()
        im.save(buf, format="JPEG", quality=90, optimize=True)
        return buf.getvalue(), ext
    return None


def rank_image_url(url: str) -> tuple[int, int]:
    score = 0
    low = url.lower()
    if any(x in low for x in ("main", "hero", "product", "ecomm", "primary", "featured")):
        score += 3
    if any(x in low for x in ("og", "cdn/shop", "media/catalog/product", "wp-content/uploads")):
        score += 3
    if "scene7.com" in low:
        score += 2
    if looks_like_logo(url):
        score -= 10
    if is_blocked_url(url):
        score -= 100
    return (score, -len(url))


def pick_image_for_product(product: dict) -> str | None:
    image_candidates: list[str] = []
    had_mfr = bool(str(product.get("manufacturer_url") or "").strip())
    pages = candidate_pages(product, allow_search=not had_mfr)
    brand_domains = brand_domain_guess(str(product.get("brand") or ""))

    def try_pages(page_list: list[str]) -> str | None:
        nonlocal image_candidates
        for page in page_list:
            # When we know the brand domain, skip obvious off-brand search noise.
            page_host = host_of(page).lstrip("www.")
            brand_token = re.sub(r"[^a-z0-9]+", "", str(product.get("brand") or "").lower())
            host_token = re.sub(r"[^a-z0-9]+", "", page_host)
            host_ok = (
                not brand_domains
                or any(page_host == d or page_host.endswith("." + d) for d in brand_domains)
                or (brand_token and brand_token in host_token)
                or page_host.endswith(".shop")
            )
            if not host_ok:
                print(f"  skip off-brand page {page[:110]}")
                continue
            print(f"  page {page[:110]}")
            # Wayback only for known manufacturer_url soft-blocks (403), not every guess.
            use_wb = bool(str(product.get("manufacturer_url") or "").strip()) and page.startswith(
                str(product.get("manufacturer_url") or "").split("?")[0]
            )
            fetched = fetch_html(page, use_wayback=use_wb)
            if not fetched:
                continue
            final_url, html = fetched
            clean_final = final_url.split("?")[0]
            m_wb = re.search(
                r"https?://web\.archive\.org/web/\d+(?:id_)?/(https?://.+)",
                clean_final,
            )
            if m_wb:
                clean_final = m_wb.group(1)
            if is_blocked_url(clean_final):
                continue
            if "/product" in clean_final.lower() or score_text_match(
                product_query_terms(product), clean_final
            ) >= 6:
                if not str(product.get("manufacturer_url") or "").strip() or is_blocked_url(
                    str(product.get("manufacturer_url") or "")
                ):
                    product["manufacturer_url"] = clean_final
                    print(f"  set manufacturer_url → {product['manufacturer_url'][:110]}")
            extracted = extract_images_from_html(
                final_url, html, brand_domains=brand_domains
            )
            print(f"  found {len(extracted)} image candidate(s)")
            image_candidates.extend(extracted)
            ordered = sorted(
                [u for u in dict.fromkeys(extracted) if not is_blocked_url(u)],
                key=rank_image_url,
                reverse=True,
            )
            for url in ordered[:12]:
                got = download_valid_image(url)
                if not got:
                    continue
                data, ext = got
                filename = f"{slugify(product.get('brand', ''), product.get('name', ''))}{ext}"
                OUT_DIR.mkdir(parents=True, exist_ok=True)
                (OUT_DIR / filename).write_bytes(data)
                rel = f"images/products/{filename}"
                print(f"  saved {rel} from {url[:110]}")
                return rel
            time.sleep(0.15)
        return None

    attempts = list(pages[:8])
    if not attempts:
        print("  searching for official manufacturer page…")
        attempts = search_official_product_pages(product)[:6]

    print(f"  trying {len(attempts)} manufacturer page(s)")
    hit = try_pages(attempts)
    if hit:
        return hit

    # manufacturer_url failed — one search pass for recovery
    if had_mfr:
        extras = [
            u
            for u in search_official_product_pages(product)
            if u not in attempts and not is_blocked_url(u)
        ]
        if extras:
            print(f"  recovery search produced {len(extras)} page(s)")
            hit = try_pages(extras[:5])
            if hit:
                return hit

    image_candidates = [
        u
        for u in dict.fromkeys(image_candidates)
        if not is_blocked_url(u)
        and image_host_allowed(u, brand_domains)
        and not looks_like_non_product_image(u)
    ]
    image_candidates.sort(key=rank_image_url, reverse=True)
    for url in image_candidates[:16]:
        got = download_valid_image(url)
        if not got:
            continue
        data, ext = got
        filename = f"{slugify(product.get('brand', ''), product.get('name', ''))}{ext}"
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        (OUT_DIR / filename).write_bytes(data)
        rel = f"images/products/{filename}"
        print(f"  saved {rel} from {url[:110]}")
        return rel
    return None


def load_products() -> list[ProductRef]:
    refs: list[ProductRef] = []
    for path in sorted(DATA_DIR.glob("*.json")):
        guide = json.loads(path.read_text(encoding="utf-8"))
        for i, product in enumerate(guide.get("products", [])):
            product.setdefault("manufacturer_url", "")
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
        label = (
            f'{ref.guide.get("slug")} / '
            f'{ref.product.get("brand")} {ref.product.get("name")}'
        )
        print(f"\n→ {label}")
        try:
            rel = pick_image_for_product(ref.product)
        except Exception as exc:  # noqa: BLE001
            print(f"  error: {exc}")
            failed.append(label)
            continue
        # Keep any manufacturer_url discovered during resolution
        guides_by_path[ref.guide_path]["products"][ref.index]["manufacturer_url"] = (
            ref.product.get("manufacturer_url") or ""
        )
        if not rel:
            print("  no valid manufacturer image found")
            failed.append(label)
            if args.force:
                guides_by_path[ref.guide_path]["products"][ref.index]["image"] = ""
            continue
        guides_by_path[ref.guide_path]["products"][ref.index]["image"] = rel
        updated += 1
        time.sleep(0.2)

    for path, guide in guides_by_path.items():
        for product in guide.get("products", []):
            product.setdefault("manufacturer_url", "")
            product.setdefault("image", "")
        path.write_text(json.dumps(guide, indent=2) + "\n", encoding="utf-8")

    print(f"\nUpdated {updated} products. Failures: {len(failed)}")
    for f in failed:
        print(f"  - {f}")


if __name__ == "__main__":
    main()
