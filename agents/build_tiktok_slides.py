#!/usr/bin/env python3
"""Export PickWise buying-guide JSON to 1080x1920 TikTok carousel PNGs + caption.txt."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

W, H = 1080, 1920
ROOT = Path(__file__).resolve().parents[1]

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
    draw.rectangle([0, 0, W, 420], fill=COLORS["sage"])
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


def cover_slide(guide: dict) -> Image.Image:
    img = Image.new("RGB", (W, H), COLORS["linen"])
    draw = ImageDraw.Draw(img)
    draw_background(draw)
    brand = load_font(64, bold=True)
    title = load_font(72, bold=True)
    body = load_font(40)
    small = load_font(32)

    draw.text((80, 90), "PickWise", font=brand, fill=COLORS["white"])
    y = wrapped_text(draw, guide["title"], title, (80, 520), COLORS["charcoal"], W - 160, 12)
    y = wrapped_text(draw, guide.get("subtitle", ""), body, (80, y + 30), COLORS["charcoal_soft"], W - 160, 12)
    draw.rounded_rectangle([80, H - 280, W - 80, H - 160], radius=28, fill=COLORS["charcoal"])
    draw.text((120, H - 245), "Swipe for the comparison →", font=small, fill=COLORS["white"])
    draw.text((80, H - 120), f"{len(guide.get('products', []))} products · tier badges only", font=small, fill=COLORS["charcoal_soft"])
    return img


def product_slide(guide: dict, product: dict, index: int, total: int) -> Image.Image:
    img = Image.new("RGB", (W, H), COLORS["linen"])
    draw = ImageDraw.Draw(img)
    draw_background(draw)

    brand_f = load_font(42, bold=True)
    title_f = load_font(58, bold=True)
    body_f = load_font(34)
    small_f = load_font(30)

    draw.text((80, 80), "PickWise", font=brand_f, fill=COLORS["white"])
    draw.text((80, 150), f"{index}/{total}", font=small_f, fill=COLORS["white"])

    tier = product.get("price_tier", "mid")
    label = TIER_LABEL.get(tier, "MID")
    draw.rounded_rectangle([80, 470, 80 + 220, 470 + 64], radius=32, fill=tier_color(tier))
    draw.text((110, 482), label, font=small_f, fill=COLORS["white"])

    y = wrapped_text(draw, product["brand"], title_f, (80, 560), COLORS["charcoal"], W - 160, 8)
    y = wrapped_text(draw, product["name"], body_f, (80, y + 8), COLORS["charcoal_soft"], W - 160, 8)

    dims = product.get("dimensions", {})
    chip = f'{dims.get("width_in", "?")}\" W  ·  {dims.get("depth_in", "?")}\" D  ·  {dims.get("height_in", "?")}\" H'
    draw.rounded_rectangle([80, y + 30, W - 80, y + 120], radius=24, fill=COLORS["white"])
    draw.text((110, y + 55), chip, font=body_f, fill=COLORS["charcoal"])

    y = y + 160
    y = wrapped_text(draw, "Best for", brand_f, (80, y), COLORS["sage_deep"], W - 160, 6)
    y = wrapped_text(draw, product.get("best_for", ""), body_f, (80, y + 8), COLORS["charcoal"], W - 160, 8)

    y += 36
    y = wrapped_text(draw, "Pros", brand_f, (80, y), COLORS["sage_deep"], W - 160, 6)
    for pro in product.get("pros", [])[:3]:
        y = wrapped_text(draw, f"• {pro}", body_f, (80, y + 6), COLORS["charcoal"], W - 160, 6)

    y += 28
    y = wrapped_text(draw, "Cons", brand_f, (80, y), COLORS["sage_deep"], W - 160, 6)
    for con in product.get("cons", [])[:2]:
        y = wrapped_text(draw, f"• {con}", body_f, (80, y + 6), COLORS["charcoal"], W - 160, 6)

    draw.text((80, H - 100), guide["slug"], font=small_f, fill=COLORS["charcoal_soft"])
    return img


def verdict_slide(guide: dict) -> Image.Image:
    img = Image.new("RGB", (W, H), COLORS["linen"])
    draw = ImageDraw.Draw(img)
    draw_background(draw)
    brand = load_font(42, bold=True)
    title = load_font(64, bold=True)
    body = load_font(36)
    small = load_font(30)

    draw.text((80, 90), "PickWise", font=brand, fill=COLORS["white"])
    y = wrapped_text(draw, "Editorial verdict", title, (80, 500), COLORS["charcoal"], W - 160, 10)
    y = wrapped_text(draw, guide.get("verdict", ""), body, (80, y + 24), COLORS["charcoal_soft"], W - 160, 10)

    ranked = guide.get("products", [])
    if ranked:
        y += 40
        y = wrapped_text(draw, "At a glance", brand, (80, y), COLORS["sage_deep"], W - 160, 8)
        for i, product in enumerate(ranked[:4], start=1):
            line = f'{i}. {product["brand"]} — {TIER_LABEL.get(product.get("price_tier", "mid"), "MID")}'
            y = wrapped_text(draw, line, body, (80, y + 10), COLORS["charcoal"], W - 160, 6)

    draw.text((80, H - 100), "Follow @pickwise545", font=small, fill=COLORS["charcoal_soft"])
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
            "#PickWise #KitchenOrganization #SmallSpaceLiving #PantryOrganization #UnderSink #HomeOrganization",
            "",
            "Follow @pickwise545 for more fit-first buying guides.",
        ]
    )
    # Affiliate disclosure tags intentionally omitted until approved.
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
        return sorted(data_dir.glob("*.json"))
    files: list[Path] = []
    for path in paths:
        if path.is_dir():
            files.extend(sorted(path.glob("*.json")))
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
