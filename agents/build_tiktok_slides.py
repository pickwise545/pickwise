#!/usr/bin/env python3
"""Export PickWise buying-guide JSON to 1080x1920 TikTok carousel PNGs + caption.txt."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

W, H = 1080, 1920
ROOT = Path(__file__).resolve().parents[1]

# TikTok UI safe zones (content must stay inside these margins).
SAFE_TOP = 180
SAFE_BOTTOM = 360
SAFE_RIGHT = 140
SAFE_LEFT = 80
CONTENT_RIGHT = W - SAFE_RIGHT
CONTENT_BOTTOM = H - SAFE_BOTTOM
CONTENT_WIDTH = CONTENT_RIGHT - SAFE_LEFT

COLORS = {
    "linen": (236, 231, 223),
    "cream": (247, 244, 239),
    "sage": (122, 154, 122),
    "sage_deep": (95, 125, 95),
    "charcoal": (47, 52, 48),
    "charcoal_soft": (74, 82, 76),
    "white": (255, 252, 248),
    "budget": (107, 143, 113),
    "mid": (138, 122, 92),
    "premium": (92, 107, 122),
}

TIER_LABEL = {"budget": "BUDGET", "mid": "MID", "premium": "PREMIUM"}


def load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/System/Library/Fonts/Supplemental/Georgia.ttf",
        "/Library/Fonts/Arial.ttf",
    ]
    for path in candidates:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size=size)
            except OSError:
                continue
    return ImageFont.load_default()


def draw_background(draw: ImageDraw.ImageDraw) -> None:
    draw.rectangle([0, 0, W, H], fill=COLORS["linen"])
    # Decorative header stays in the top chrome; text begins at SAFE_TOP.
    draw.rectangle([0, 0, W, SAFE_TOP + 120], fill=COLORS["sage"])
    draw.ellipse([-120, 1500, 420, 2100], fill=(201, 214, 196))
    draw.ellipse([700, -80, 1300, 420], fill=(216, 210, 200))


def wrapped_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.ImageFont,
    xy: tuple[int, int],
    fill,
    max_width: int,
    line_gap: int = 10,
    max_y: int | None = None,
) -> int:
    x, y = xy
    words = text.split()
    lines: list[str] = []
    current = ""
    for word in words:
        trial = f"{current} {word}".strip()
        if draw.textlength(trial, font=font) <= max_width:
            current = trial
        else:
            if current:
                lines.append(current)
            current = word
    if current:
        lines.append(current)
    for line in lines:
        if max_y is not None and y > max_y:
            break
        draw.text((x, y), line, font=font, fill=fill)
        bbox = draw.textbbox((x, y), line, font=font)
        y = bbox[3] + line_gap
    return y


def tier_color(tier: str) -> tuple[int, int, int]:
    return COLORS.get(tier, COLORS["mid"])


def save_slide(img: Image.Image, out_dir: Path, name: str) -> None:
    path = out_dir / name
    img.save(path, "PNG")
    print(f"wrote {path}")


def resolve_product_photo(product: dict) -> Path | None:
    """Return a local manufacturer press photo under public/images/products/ when set."""
    raw = str(product.get("image") or "").strip().lstrip("/")
    if not raw:
        return None
    # Accept either images/products/... or products/...
    if raw.startswith("images/"):
        candidate = ROOT / "public" / raw
    else:
        candidate = ROOT / "public" / "images" / "products" / Path(raw).name
        if not candidate.exists():
            candidate = ROOT / "public" / raw
    try:
        candidate = candidate.resolve()
        products_root = (ROOT / "public" / "images" / "products").resolve()
        if products_root not in candidate.parents and candidate.parent != products_root:
            return None
    except OSError:
        return None
    if candidate.is_file():
        return candidate
    return None


def paste_product_photo(base: Image.Image, photo_path: Path, box: tuple[int, int, int, int]) -> None:
    """Fit a local press photo into box (left, top, right, bottom) inside safe zones."""
    left, top, right, bottom = box
    max_w = max(1, right - left)
    max_h = max(1, bottom - top)
    with Image.open(photo_path) as src:
        photo = src.convert("RGBA")
    photo.thumbnail((max_w, max_h), Image.Resampling.LANCZOS)
    pw, ph = photo.size
    x = left + (max_w - pw) // 2
    y = top + (max_h - ph) // 2
    # Soft linen panel behind the photo
    panel = Image.new("RGBA", (max_w, max_h), (*COLORS["white"], 235))
    base.paste(panel, (left, top), panel)
    base.paste(photo, (x, y), photo if photo.mode == "RGBA" else None)


def cover_slide(guide: dict) -> Image.Image:
    img = Image.new("RGB", (W, H), COLORS["linen"])
    draw = ImageDraw.Draw(img)
    draw_background(draw)
    brand = load_font(56, bold=True)
    title = load_font(64, bold=True)
    body = load_font(36)
    small = load_font(30)

    draw.text((SAFE_LEFT, SAFE_TOP + 20), "PickWise", font=brand, fill=COLORS["white"])
    y = wrapped_text(
        draw,
        guide["title"],
        title,
        (SAFE_LEFT, SAFE_TOP + 280),
        COLORS["charcoal"],
        CONTENT_WIDTH,
        12,
        max_y=CONTENT_BOTTOM - 280,
    )
    y = wrapped_text(
        draw,
        guide.get("subtitle", ""),
        body,
        (SAFE_LEFT, y + 24),
        COLORS["charcoal_soft"],
        CONTENT_WIDTH,
        12,
        max_y=CONTENT_BOTTOM - 220,
    )

    cta_top = CONTENT_BOTTOM - 180
    draw.rounded_rectangle(
        [SAFE_LEFT, cta_top, CONTENT_RIGHT, cta_top + 100],
        radius=24,
        fill=COLORS["charcoal"],
    )
    draw.text((SAFE_LEFT + 36, cta_top + 30), "Swipe for the comparison →", font=small, fill=COLORS["white"])
    draw.text(
        (SAFE_LEFT, CONTENT_BOTTOM - 50),
        f"{len(guide.get('products', []))} products · tier badges only",
        font=small,
        fill=COLORS["charcoal_soft"],
    )
    return img


def product_slide(guide: dict, product: dict, index: int, total: int) -> Image.Image:
    img = Image.new("RGB", (W, H), COLORS["linen"])
    draw = ImageDraw.Draw(img)
    draw_background(draw)

    brand_f = load_font(40, bold=True)
    title_f = load_font(52, bold=True)
    body_f = load_font(32)
    small_f = load_font(28)

    draw.text((SAFE_LEFT, SAFE_TOP + 16), "PickWise", font=brand_f, fill=COLORS["white"])
    draw.text((SAFE_LEFT, SAFE_TOP + 78), f"{index}/{total}", font=small_f, fill=COLORS["white"])

    photo_path = resolve_product_photo(product)
    content_top = SAFE_TOP + 220
    if photo_path:
        photo_bottom = SAFE_TOP + 620
        paste_product_photo(img, photo_path, (SAFE_LEFT, SAFE_TOP + 200, CONTENT_RIGHT, photo_bottom))
        draw = ImageDraw.Draw(img)
        content_top = photo_bottom + 28

    tier = product.get("price_tier", "mid")
    label = TIER_LABEL.get(tier, "MID")
    badge_top = content_top
    draw.rounded_rectangle(
        [SAFE_LEFT, badge_top, SAFE_LEFT + 210, badge_top + 58],
        radius=16,
        fill=tier_color(tier),
    )
    draw.text((SAFE_LEFT + 28, badge_top + 12), label, font=small_f, fill=COLORS["white"])

    y = wrapped_text(
        draw,
        product["brand"],
        title_f,
        (SAFE_LEFT, badge_top + 80),
        COLORS["charcoal"],
        CONTENT_WIDTH,
        8,
        max_y=CONTENT_BOTTOM - 520,
    )
    y = wrapped_text(
        draw,
        product["name"],
        body_f,
        (SAFE_LEFT, y + 8),
        COLORS["charcoal_soft"],
        CONTENT_WIDTH,
        8,
        max_y=CONTENT_BOTTOM - 460,
    )

    dims = product.get("dimensions", {})
    chip = (
        f'{dims.get("width_in", "?")}\" W  ·  '
        f'{dims.get("depth_in", "?")}\" D  ·  '
        f'{dims.get("height_in", "?")}\" H'
    )
    draw.rounded_rectangle([SAFE_LEFT, y + 24, CONTENT_RIGHT, y + 104], radius=20, fill=COLORS["white"])
    draw.text((SAFE_LEFT + 28, y + 48), chip, font=body_f, fill=COLORS["charcoal"])

    y = y + 130
    y = wrapped_text(draw, "Best for", brand_f, (SAFE_LEFT, y), COLORS["sage_deep"], CONTENT_WIDTH, 6, max_y=CONTENT_BOTTOM - 360)
    y = wrapped_text(
        draw,
        product.get("best_for", ""),
        body_f,
        (SAFE_LEFT, y + 8),
        COLORS["charcoal"],
        CONTENT_WIDTH,
        8,
        max_y=CONTENT_BOTTOM - 280,
    )

    y += 28
    y = wrapped_text(draw, "Pros", brand_f, (SAFE_LEFT, y), COLORS["sage_deep"], CONTENT_WIDTH, 6, max_y=CONTENT_BOTTOM - 200)
    for pro in product.get("pros", [])[:3]:
        y = wrapped_text(
            draw,
            f"• {pro}",
            body_f,
            (SAFE_LEFT, y + 6),
            COLORS["charcoal"],
            CONTENT_WIDTH,
            6,
            max_y=CONTENT_BOTTOM - 120,
        )

    y += 20
    y = wrapped_text(draw, "Cons", brand_f, (SAFE_LEFT, y), COLORS["sage_deep"], CONTENT_WIDTH, 6, max_y=CONTENT_BOTTOM - 80)
    for con in product.get("cons", [])[:2]:
        y = wrapped_text(
            draw,
            f"• {con}",
            body_f,
            (SAFE_LEFT, y + 6),
            COLORS["charcoal"],
            CONTENT_WIDTH,
            6,
            max_y=CONTENT_BOTTOM - 20,
        )

    draw.text((SAFE_LEFT, CONTENT_BOTTOM - 40), guide["slug"], font=small_f, fill=COLORS["charcoal_soft"])
    return img


def verdict_slide(guide: dict) -> Image.Image:
    img = Image.new("RGB", (W, H), COLORS["linen"])
    draw = ImageDraw.Draw(img)
    draw_background(draw)
    brand = load_font(40, bold=True)
    title = load_font(56, bold=True)
    body = load_font(34)
    small = load_font(28)

    draw.text((SAFE_LEFT, SAFE_TOP + 20), "PickWise", font=brand, fill=COLORS["white"])
    y = wrapped_text(
        draw,
        "Editorial verdict",
        title,
        (SAFE_LEFT, SAFE_TOP + 260),
        COLORS["charcoal"],
        CONTENT_WIDTH,
        10,
        max_y=CONTENT_BOTTOM - 500,
    )
    y = wrapped_text(
        draw,
        guide.get("verdict", ""),
        body,
        (SAFE_LEFT, y + 20),
        COLORS["charcoal_soft"],
        CONTENT_WIDTH,
        10,
        max_y=CONTENT_BOTTOM - 280,
    )

    ranked = guide.get("products", [])
    if ranked:
        y += 32
        y = wrapped_text(draw, "At a glance", brand, (SAFE_LEFT, y), COLORS["sage_deep"], CONTENT_WIDTH, 8, max_y=CONTENT_BOTTOM - 200)
        for i, product in enumerate(ranked[:4], start=1):
            line = f'{i}. {product["brand"]} — {TIER_LABEL.get(product.get("price_tier", "mid"), "MID")}'
            y = wrapped_text(
                draw,
                line,
                body,
                (SAFE_LEFT, y + 10),
                COLORS["charcoal"],
                CONTENT_WIDTH,
                6,
                max_y=CONTENT_BOTTOM - 60,
            )

    draw.text((SAFE_LEFT, CONTENT_BOTTOM - 40), "Follow @pickwise545", font=small, fill=COLORS["charcoal_soft"])
    return img


def build_caption(guide: dict) -> str:
    products = guide.get("products", [])
    lines = [
        f'{guide["title"]} — PickWise picks',
        "",
        guide.get("subtitle", ""),
        "",
    ]
    for i, product in enumerate(products, start=1):
        tier = TIER_LABEL.get(product.get("price_tier", "mid"), "MID").title()
        lines.append(f'{i}. {product["brand"]} {product["name"]} ({tier})')
    lines.extend(
        [
            "",
            guide.get("verdict", ""),
            "",
            "#PickWise #BuyingGuides #ProductSpecs #EverydayGear #HomeOrganization #TechGadgets",
            "",
            "Follow @pickwise545 for more spec-checked buying guides.",
            "",
            "# Affiliate / paid disclosures — omit from post until approved:",
            "# #ad",
            "# #affiliate",
            "# PickWise may earn a commission from qualifying retailer links.",
        ]
    )
    return "\n".join(lines).strip() + "\n"


def export_guide(json_path: Path, output_root: Path) -> Path:
    guide = json.loads(json_path.read_text(encoding="utf-8"))
    slug = guide["slug"]
    out_dir = output_root / slug
    out_dir.mkdir(parents=True, exist_ok=True)

    save_slide(cover_slide(guide), out_dir, "01-cover.png")
    products = guide.get("products", [])
    for i, product in enumerate(products, start=1):
        name = f"{i + 1:02d}-{product['brand'].lower()}.png"
        save_slide(product_slide(guide, product, i, len(products)), out_dir, name)
    save_slide(verdict_slide(guide), out_dir, f"{len(products) + 2:02d}-verdict.png")

    caption_path = out_dir / "caption.txt"
    caption_path.write_text(build_caption(guide), encoding="utf-8")
    print(f"wrote {caption_path}")
    return out_dir


def resolve_inputs(paths: list[Path]) -> list[Path]:
    if not paths:
        data_dir = ROOT / "data"
        return sorted(p for p in data_dir.glob("*.json") if p.name != "verified-product-photos.json")
    files: list[Path] = []
    for path in paths:
        if path.is_dir():
            files.extend(sorted(p for p in path.glob("*.json") if p.name != "verified-product-photos.json"))
        elif path.is_file():
            files.append(path)
        else:
            raise SystemExit(f"JSON file not found: {path}")
    return files


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Build PickWise TikTok carousel slides from buying-guide JSON."
    )
    parser.add_argument(
        "json_files",
        nargs="*",
        type=Path,
        help="One or more data/*.json files (default: all files in data/)",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=ROOT / "output" / "tiktok",
        help="Output root directory (default: output/tiktok)",
    )
    args = parser.parse_args()
    files = resolve_inputs(args.json_files)
    if not files:
        raise SystemExit("No guide JSON files found.")
    for path in files:
        export_guide(path, args.out)


if __name__ == "__main__":
    main()
