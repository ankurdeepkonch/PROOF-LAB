"""
engine.py — Modular Local Image Engine for ProofLab
====================================================
Completely decoupled from the GUI so developers can also import these
functions in standalone Python scripts or CLI automations.

Three Independent Pipelines:
    1. Watermark & Protect  -> Base blur/brightness + frosted anti-copy bars
                               + sharp watermark (5 modes) + smart skip
    2. Format Converter     -> Pure PNG / JPG / WebP conversion with safe
                               transparency flattening for JPG
    3. EXIF Privacy Cleaner -> Scans and strips GPS, camera, software &
                               timestamp metadata while preserving orientation
"""

from __future__ import annotations

import json
import math
import os
import threading
import time
from collections import Counter
from pathlib import Path
from typing import Callable, Optional

from PIL import (
    Image,
    ImageDraw,
    ImageEnhance,
    ImageFile,
    ImageFilter,
    ImageFont,
    ImageOps,
    ImageStat,
    PngImagePlugin,
)

# Prevent crashes on real-world PNGs/JPGs exported by mobile apps, browsers,
# or design software that have slightly truncated endings or large metadata chunks.
ImageFile.LOAD_TRUNCATED_IMAGES = True
PngImagePlugin.MAX_TEXT_CHUNK = 10 * (1024 ** 2)  # 10 MB safety ceiling

# ---------------------------------------------------------------------------
# Constants & Defaults
# ---------------------------------------------------------------------------
APP_NAME = "ProofLab"
PROTECTION_SIGNATURE = "ProtectedBy:ProofLab"

SUPPORTED_EXTS = {".png", ".jpg", ".jpeg", ".webp"}

WATERMARK_MODES = [
    "Diagonal + Corner",
    "Center Diagonal",
    "9-Grid Position",
    "Tiled Diagonal Grid",
    "PNG Logo",
]

GRID_POSITIONS = [
    "Top-Left",
    "Top-Center",
    "Top-Right",
    "Middle-Left",
    "Center",
    "Middle-Right",
    "Bottom-Left",
    "Bottom-Center",
    "Bottom-Right",
]

CONVERT_TARGET_FORMATS = ["PNG", "JPG", "WebP"]

# Default settings auto-saved to config.json on first run.
DEFAULT_CONFIG: dict = {
    "watermark_text": "Protected Preview",
    "watermark_mode": "Diagonal + Corner",
    "grid_position": "Bottom-Right",
    "logo_path": "",
    "logo_scale_percent": 22,
    "convert_target_format": "PNG",
    "max_batch_size": 100,

    # Privacy & Smart Skip
    "strip_metadata_on_watermark": True,  # Optional EXIF scrub when saving Tool 1 exports
    "embed_protection_tag": True,         # Non-personal signature to block double-watermarking
    "force_reprocess": False,             # If True, ignores existing ProofLab signatures

    # Layer 1: Base Image Effects
    "image_blur_percent": 15,             # 0 = sharp | 10-25 = subtle blur | 100 = heavy blur
    "image_brightness_percent": 100,      # 100 = original brightness

    # Layer 2: Frosted Anti-Copy Horizontal Bars
    "enable_protection_bars": True,
    "bar_count": 5,                       # User-configurable (1 to 10 in GUI)
    "bar_thickness_percent": 40,          # Ratio of bar height vs. gap height
    "bar_opacity_percent": 50,            # Milky white veil opacity (0-100)
    "bar_frosted_blur_percent": 35,       # Extra localized blur strictly inside each bar
    "bar_color": [255, 255, 255],         # Clean white frost
    "bar_side_margin_percent": 3,
    "bar_vertical_margin_percent": 8,
    "bar_corner_radius": 8,

    # Layer 3: Sharp Watermark Overlay
    "auto_contrast": True,                # Switches dark/light text automatically per image
    "manual_text_theme": "Dark",          # Used only when auto_contrast is False
    "watermark_opacity_percent": 60,      # Main diagonal / grid / tiled / logo opacity
    "corner_opacity_percent": 55,         # Corner text opacity in "Diagonal + Corner" mode
    "halo_opacity_percent": 25,           # Soft contrasting glow behind text (0 = OFF)
    "diagonal_angle": 28,                 # Tilt angle in degrees for diagonal modes
    "soft_text_blur": 0.0,                # Keep 0.0 for razor-sharp text on top
}


# ---------------------------------------------------------------------------
# Configuration Helpers
# ---------------------------------------------------------------------------
def load_config(config_path: Path) -> dict:
    """Loads config.json and safely merges any missing keys from DEFAULT_CONFIG."""
    config = DEFAULT_CONFIG.copy()
    if config_path.exists():
        try:
            with config_path.open("r", encoding="utf-8") as fh:
                saved = json.load(fh)
            if isinstance(saved, dict):
                config.update(saved)
        except (OSError, json.JSONDecodeError) as exc:
            print(f"[WARN] Could not read {config_path.name} ({exc}). Using defaults.")
    else:
        save_config(config_path, config)
    return config


def save_config(config_path: Path, config: dict) -> None:
    """Persists user preferences to config.json across sessions."""
    try:
        with config_path.open("w", encoding="utf-8") as fh:
            json.dump(config, fh, indent=4)
    except OSError as exc:
        print(f"[WARN] Could not save settings to {config_path.name}: {exc}")


# ---------------------------------------------------------------------------
# Safe Image Loading, Format Detection & Metadata Inspection
# ---------------------------------------------------------------------------
def normalize_format_label(pil_format: Optional[str], suffix: str) -> str:
    """Maps Pillow format identifiers to clean labels (PNG, JPG, WebP)."""
    raw = (pil_format or suffix.lstrip(".")).upper()
    if raw in {"JPEG", "JPG"}:
        return "JPG"
    if raw == "WEBP":
        return "WebP"
    return "PNG" if raw == "PNG" else raw


def safe_transpose(raw: Image.Image) -> Image.Image:
    """Applies EXIF orientation safely; falls back cleanly if EXIF is malformed."""
    try:
        return ImageOps.exif_transpose(raw)
    except Exception:
        return raw.copy()


def to_safe_rgba(img: Image.Image) -> Image.Image:
    """
    Converts any Pillow image mode (including 16-bit PNGs, palette PNGs with
    transparency, or float/grayscale images) into clean 8-bit RGBA.
    """
    try:
        if img.mode.startswith("I;16"):
            img = img.convert("I").point(lambda p: p * (1.0 / 256.0)).convert("L")
        elif img.mode == "I":
            img = img.point(lambda p: max(0, min(255, p // 256))).convert("L")
        elif img.mode == "F":
            img = img.convert("L")
        return img.convert("RGBA")
    except Exception:
        return img.convert("RGBA")


def inspect_image_batch(file_paths: list[Path]) -> tuple[Counter, list[dict]]:
    """
    Inspects real image headers (not just extensions) via Pillow.

    Returns:
        format_counts: Counter of detected formats (e.g., {"PNG": 6, "JPG": 4})
        file_records:  List of dicts containing path, format, and pixel dimensions
    """
    format_counts: Counter = Counter()
    file_records: list[dict] = []

    for path in file_paths:
        if not path.is_file() or path.suffix.lower() not in SUPPORTED_EXTS:
            continue
        try:
            with Image.open(path) as im:
                detected = normalize_format_label(im.format, path.suffix)
                w, h = im.size
            format_counts[detected] += 1
            file_records.append({"path": path, "format": detected, "width": w, "height": h})
        except Exception:
            continue

    return format_counts, file_records


def inspect_metadata_batch(file_paths: list[Path]) -> list[dict]:
    """
    Scans each image for EXIF tags, GPS location coordinates, and embedded
    text/software metadata chunks for the dedicated EXIF & Privacy Cleaner tool.
    """
    records: list[dict] = []

    for path in file_paths:
        if not path.is_file() or path.suffix.lower() not in SUPPORTED_EXTS:
            continue
        try:
            with Image.open(path) as im:
                detected = normalize_format_label(im.format, path.suffix)
                w, h = im.size

                exif_count = 0
                has_gps = False
                try:
                    exif = im.getexif()
                    if exif:
                        exif_count = len(exif)
                        # Tag 34853 (0x8825) is the standard EXIF GPSInfo IFD pointer
                        if 34853 in exif:
                            has_gps = True
                        else:
                            gps_ifd = exif.get_ifd(0x8825)
                            has_gps = bool(gps_ifd)
                except Exception:
                    pass

                # Check non-rendering metadata chunks (comments, XMP, PNG text chunks)
                ignored_keys = {"dpi", "gamma", "transparency", "icc_profile", "jfif", "jfif_version", "jfif_unit", "jfif_density", "progression"}
                extra_meta_keys = [
                    k for k in (im.info or {}).keys()
                    if k.lower() not in ignored_keys and k.lower() != "exif"
                ]
                extra_count = len(extra_meta_keys)

                if has_gps:
                    status = f"GPS + {exif_count} EXIF tag{'s' if exif_count != 1 else ''}"
                    risk = "high"
                elif exif_count > 0:
                    status = f"{exif_count} EXIF tag{'s' if exif_count != 1 else ''} found"
                    risk = "medium"
                elif extra_count > 0:
                    status = f"{extra_count} metadata chunk{'s' if extra_count != 1 else ''} found"
                    risk = "medium"
                else:
                    status = "Clean (No EXIF)"
                    risk = "clean"

                records.append(
                    {
                        "path": path,
                        "format": detected,
                        "width": w,
                        "height": h,
                        "exif_count": exif_count,
                        "has_gps": has_gps,
                        "extra_count": extra_count,
                        "status": status,
                        "risk": risk,
                    }
                )
        except Exception:
            continue

    return records


def is_already_protected(path: Path) -> bool:
    """Checks for ProofLab's non-personal tag so already-watermarked files are skipped."""
    try:
        with Image.open(path) as im:
            info = im.info or {}

            if str(info.get("ProofLab", "")).strip().lower() == "protected":
                return True

            comment = info.get("comment", b"")
            if isinstance(comment, bytes) and PROTECTION_SIGNATURE.encode("utf-8") in comment:
                return True
            if isinstance(comment, str) and PROTECTION_SIGNATURE in comment:
                return True

            xmp = info.get("xmp", b"")
            if isinstance(xmp, bytes) and PROTECTION_SIGNATURE.encode("utf-8") in xmp:
                return True
            if isinstance(xmp, str) and PROTECTION_SIGNATURE in xmp:
                return True
    except Exception:
        return False

    return False


# ---------------------------------------------------------------------------
# Font & Geometry Utilities (Tool 1)
# ---------------------------------------------------------------------------
def percent_to_alpha(percent: float) -> int:
    """Converts a 0-100 percentage into Pillow's 0-255 alpha value."""
    clamped = max(0.0, min(100.0, float(percent)))
    return int(round(clamped * 2.55))


def load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    """Loads a bold system font with cross-platform fallbacks."""
    font_candidates = [
        "C:/Windows/Fonts/segoeuib.ttf",
        "C:/Windows/Fonts/arialbd.ttf",
        "C:/Windows/Fonts/calibrib.ttf",
        "C:/Windows/Fonts/segoeui.ttf",
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "arial.ttf",
    ]
    for candidate in font_candidates:
        try:
            return ImageFont.truetype(candidate, size)
        except OSError:
            continue
    return ImageFont.load_default()


def fit_font(
    draw: ImageDraw.ImageDraw,
    text: str,
    max_width: float,
    start_size: int,
    min_size: int = 11,
) -> tuple[ImageFont.FreeTypeFont | ImageFont.ImageFont, tuple[int, int, int, int]]:
    """Shrinks font size automatically so watermark text never clips off narrow images."""
    size = max(min_size, start_size)
    while size > min_size:
        font = load_font(size)
        bbox = draw.textbbox((0, 0), text, font=font)
        if (bbox[2] - bbox[0]) <= max_width:
            return font, bbox
        size -= 1
    font = load_font(min_size)
    return font, draw.textbbox((0, 0), text, font=font)


def resolve_text_palette(base_rgba: Image.Image, config: dict) -> tuple[tuple[int, int, int], tuple[int, int, int], str]:
    """Selects dark or light watermark text based on perceived image luminance."""
    if config.get("auto_contrast", True):
        luminance = ImageStat.Stat(base_rgba.convert("L")).mean[0]
        if luminance < 128.0:
            return (255, 255, 255), (0, 0, 0), "Auto-Light"
        return (0, 0, 0), (255, 255, 255), "Auto-Dark"

    if config.get("manual_text_theme", "Dark") == "Light":
        return (255, 255, 255), (0, 0, 0), "Light"
    return (0, 0, 0), (255, 255, 255), "Dark"


def compute_grid_anchor(
    canvas_w: int,
    canvas_h: int,
    item_w: int,
    item_h: int,
    position: str,
    pad_x: int,
    pad_y: int,
) -> tuple[int, int]:
    """Calculates (x, y) top-left anchor for any of the 9-grid positions."""
    if "Left" in position:
        x = pad_x
    elif "Right" in position:
        x = canvas_w - item_w - pad_x
    else:
        x = (canvas_w - item_w) // 2

    if "Top" in position:
        y = pad_y
    elif "Bottom" in position:
        y = canvas_h - item_h - pad_y
    else:
        y = (canvas_h - item_h) // 2

    return int(x), int(y)


# ---------------------------------------------------------------------------
# Tool 1: 3-Layer Visual Protection Pipeline
# ---------------------------------------------------------------------------
def apply_image_effects(base: Image.Image, config: dict) -> Image.Image:
    """LAYER 1: Applies whole-image Gaussian blur and brightness adjustments."""
    w, h = base.size

    blur_pct = max(0.0, min(100.0, float(config.get("image_blur_percent", 0))))
    if blur_pct > 0:
        max_blur_radius = max(8.0, max(w, h) * 0.01)
        blur_radius = (blur_pct / 100.0) * max_blur_radius
        base = base.filter(ImageFilter.GaussianBlur(radius=blur_radius))

    brightness_pct = max(10.0, float(config.get("image_brightness_percent", 100)))
    if brightness_pct != 100.0:
        r, g, b, a = base.split()
        rgb = ImageEnhance.Brightness(Image.merge("RGB", (r, g, b))).enhance(brightness_pct / 100.0)
        base = rgb.convert("RGBA")
        base.putalpha(a)

    return base


def apply_protection_bars(base: Image.Image, config: dict) -> Image.Image:
    """LAYER 2: Adds frosted-glass horizontal anti-copy bars across the image."""
    if not config.get("enable_protection_bars", True):
        return base

    count = int(config.get("bar_count", 5))
    if count <= 0:
        return base

    w, h = base.size
    side_margin = int(round(w * (max(0.0, float(config.get("bar_side_margin_percent", 3))) / 100.0)))
    vert_margin = int(round(h * (max(0.0, float(config.get("bar_vertical_margin_percent", 8))) / 100.0)))
    usable_h = max(1, h - (2 * vert_margin))

    thickness_ratio = max(0.05, min(0.90, float(config.get("bar_thickness_percent", 40)) / 100.0))

    if count == 1:
        bar_h = usable_h * thickness_ratio
        gap_h = 0.0
        start_y = (h - bar_h) / 2.0
    else:
        weighted_units = (count * thickness_ratio) + ((count - 1) * (1.0 - thickness_ratio))
        bar_h = usable_h * (thickness_ratio / weighted_units)
        gap_h = usable_h * ((1.0 - thickness_ratio) / weighted_units)
        start_y = float(vert_margin)

    x0 = side_margin
    x1 = max(x0 + 1, w - side_margin)
    radius = max(0, min(int(config.get("bar_corner_radius", 8)), int(bar_h // 2)))

    bar_rects = []
    for i in range(count):
        y0 = int(round(start_y + i * (bar_h + gap_h)))
        y1 = int(round(y0 + bar_h))
        bar_rects.append((x0, y0, x1, max(y0 + 1, y1)))

    # Step 2A: Localized Gaussian blur strictly inside the bar masks
    frost_pct = max(0.0, min(100.0, float(config.get("bar_frosted_blur_percent", 35))))
    if frost_pct > 0:
        mask = Image.new("L", (w, h), 0)
        mask_draw = ImageDraw.Draw(mask)
        for rect in bar_rects:
            mask_draw.rounded_rectangle(rect, radius=radius, fill=255)

        max_frost_radius = max(6.0, max(w, h) * 0.015)
        frost_radius = (frost_pct / 100.0) * max_frost_radius
        frosted_img = base.filter(ImageFilter.GaussianBlur(radius=frost_radius))
        base = Image.composite(frosted_img, base, mask)

    # Step 2B: Semi-transparent frosted white veil layered over the blurred bars
    bar_alpha = percent_to_alpha(config.get("bar_opacity_percent", 50))
    if bar_alpha > 0:
        br, bg, bb = tuple(config.get("bar_color", [255, 255, 255]))[:3]
        veil_layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        veil_draw = ImageDraw.Draw(veil_layer)
        for rect in bar_rects:
            veil_draw.rounded_rectangle(rect, radius=radius, fill=(br, bg, bb, bar_alpha))
        base = Image.alpha_composite(base, veil_layer)

    return base


def draw_watermark_text(
    size_wh: tuple[int, int],
    pos_xy: tuple[int, int],
    text: str,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    text_rgb: tuple[int, int, int],
    halo_rgb: tuple[int, int, int],
    text_alpha: int,
    halo_alpha: int,
    blur_radius: float,
    soft_blur: float,
) -> Image.Image:
    """Renders sharp semi-transparent text paired with an optional contrasting halo."""
    tr, tg, tb = text_rgb
    hr, hg, hb = halo_rgb

    halo_layer = Image.new("RGBA", size_wh, (0, 0, 0, 0))
    if halo_alpha > 0:
        halo_draw = ImageDraw.Draw(halo_layer)
        halo_draw.text(pos_xy, text, font=font, fill=(hr, hg, hb, halo_alpha))
        halo_layer = halo_layer.filter(ImageFilter.GaussianBlur(radius=blur_radius))

    text_layer = Image.new("RGBA", size_wh, (0, 0, 0, 0))
    text_draw = ImageDraw.Draw(text_layer)
    text_draw.text(pos_xy, text, font=font, fill=(tr, tg, tb, text_alpha))
    if soft_blur > 0:
        text_layer = text_layer.filter(ImageFilter.GaussianBlur(radius=soft_blur))

    return Image.alpha_composite(halo_layer, text_layer)


def _overlay_center_diagonal(base, text, text_rgb, halo_rgb, config) -> Image.Image:
    """Places a centered rotated diagonal watermark across the image."""
    w, h = base.size
    angle = float(config.get("diagonal_angle", 28))
    rad = math.radians(abs(angle))
    measure_draw = ImageDraw.Draw(Image.new("RGBA", (1, 1)))

    max_diag_w = min(
        w * 0.76,
        (w * 0.85) / max(0.1, math.cos(rad)),
        (h * 0.85) / max(0.1, math.sin(rad)),
    )
    start_size = max(16, int(w * 0.052))
    font, bbox = fit_font(measure_draw, text, max_diag_w, start_size)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    font_px = getattr(font, "size", start_size)

    diag_size = int(math.hypot(w, h)) + 40
    tx = (diag_size - tw) // 2 - bbox[0]
    ty = (diag_size - th) // 2 - bbox[1]

    diag_layer = draw_watermark_text(
        (diag_size, diag_size),
        (tx, ty),
        text,
        font,
        text_rgb,
        halo_rgb,
        percent_to_alpha(config.get("watermark_opacity_percent", 60)),
        percent_to_alpha(config.get("halo_opacity_percent", 25)),
        max(1.8, font_px * 0.08),
        float(config.get("soft_text_blur", 0.0)),
    )
    rotated = diag_layer.rotate(angle, resample=Image.BICUBIC, expand=False)
    left = (diag_size - w) // 2
    top = (diag_size - h) // 2
    return Image.alpha_composite(base, rotated.crop((left, top, left + w, top + h)))


def _overlay_grid_text(base, text, position, opacity_percent, text_rgb, halo_rgb, config, scale_factor=0.032) -> Image.Image:
    """Places crisp horizontal text at any of the 9-grid anchor positions."""
    w, h = base.size
    pad_x = max(14, int(w * 0.025))
    pad_y = max(10, int(h * 0.020))
    measure_draw = ImageDraw.Draw(Image.new("RGBA", (1, 1)))

    max_text_w = max(40, w - (pad_x * 2))
    start_size = max(13, int(w * scale_factor))
    font, bbox = fit_font(measure_draw, text, max_text_w, start_size)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    font_px = getattr(font, "size", start_size)

    anchor_x, anchor_y = compute_grid_anchor(w, h, tw, th, position, pad_x, pad_y)
    layer = draw_watermark_text(
        (w, h),
        (anchor_x - bbox[0], anchor_y - bbox[1]),
        text,
        font,
        text_rgb,
        halo_rgb,
        percent_to_alpha(opacity_percent),
        percent_to_alpha(config.get("halo_opacity_percent", 25)),
        max(1.4, font_px * 0.1),
        float(config.get("soft_text_blur", 0.0)) * 0.5,
    )
    return Image.alpha_composite(base, layer)


def _overlay_tiled_diagonal(base, text, text_rgb, halo_rgb, config) -> Image.Image:
    """Tiles repeating diagonal watermarks across the entire image (crop-proof)."""
    w, h = base.size
    angle = float(config.get("diagonal_angle", 28))
    measure_draw = ImageDraw.Draw(Image.new("RGBA", (1, 1)))

    font_size = max(14, int(min(w, h) * 0.036))
    font, bbox = fit_font(measure_draw, text, w * 0.45, font_size)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    font_px = getattr(font, "size", font_size)

    pad = max(10, int(font_px * 0.4))
    stamp_w = max(1, tw + pad * 2)
    stamp_h = max(1, th + pad * 2)
    stamp = draw_watermark_text(
        (stamp_w, stamp_h),
        (pad - bbox[0], pad - bbox[1]),
        text,
        font,
        text_rgb,
        halo_rgb,
        percent_to_alpha(config.get("watermark_opacity_percent", 60)),
        percent_to_alpha(config.get("halo_opacity_percent", 25)),
        max(1.4, font_px * 0.08),
        float(config.get("soft_text_blur", 0.0)),
    )

    diag_size = int(math.hypot(w, h)) + 80
    grid_canvas = Image.new("RGBA", (diag_size, diag_size), (0, 0, 0, 0))
    step_x = max(1, int(stamp_w * 1.45))
    step_y = max(1, int(max(stamp_h * 3.0, min(w, h) * 0.16)))

    row_index = 0
    for y in range(0, diag_size, step_y):
        x_offset = (step_x // 2) if (row_index % 2 == 1) else 0
        for x in range(-step_x, diag_size + step_x, step_x):
            grid_canvas.alpha_composite(stamp, (x + x_offset, y))
        row_index += 1

    rotated = grid_canvas.rotate(angle, resample=Image.BICUBIC, expand=False)
    left = (diag_size - w) // 2
    top = (diag_size - h) // 2
    return Image.alpha_composite(base, rotated.crop((left, top, left + w, top + h)))


def _overlay_png_logo(base: Image.Image, config: dict) -> Image.Image:
    """Places a scaled transparent PNG logo at the selected 9-grid position."""
    logo_path_str = str(config.get("logo_path", "")).strip()
    if not logo_path_str or not Path(logo_path_str).is_file():
        return base

    w, h = base.size
    with Image.open(logo_path_str) as logo_raw:
        logo = to_safe_rgba(logo_raw)

    scale_pct = max(5.0, min(80.0, float(config.get("logo_scale_percent", 22))))
    target_w = max(24, int(w * (scale_pct / 100.0)))
    ratio = target_w / max(1, logo.width)
    target_h = max(1, int(logo.height * ratio))

    if target_h > int(h * 0.75):
        target_h = int(h * 0.75)
        target_w = max(1, int(logo.width * (target_h / max(1, logo.height))))

    logo = logo.resize((target_w, target_h), Image.Resampling.LANCZOS)

    opacity_ratio = max(0.0, min(1.0, float(config.get("watermark_opacity_percent", 60)) / 100.0))
    if opacity_ratio < 1.0:
        r, g, b, a = logo.split()
        a = a.point(lambda px: int(round(px * opacity_ratio)))
        logo = Image.merge("RGBA", (r, g, b, a))

    pad_x = max(14, int(w * 0.03))
    pad_y = max(14, int(h * 0.03))
    pos_x, pos_y = compute_grid_anchor(
        w, h, logo.width, logo.height, config.get("grid_position", "Bottom-Right"), pad_x, pad_y
    )

    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    overlay.alpha_composite(logo, (pos_x, pos_y))
    return Image.alpha_composite(base, overlay)


def apply_protection_pipeline(img: Image.Image, config: dict) -> tuple[Image.Image, str]:
    """Runs Layer 1 (blur/brightness), Layer 2 (frosted bars), and Layer 3 (watermark)."""
    base = apply_image_effects(to_safe_rgba(img), config)
    base = apply_protection_bars(base, config)

    text = str(config.get("watermark_text", "")).strip()
    mode = config.get("watermark_mode", "Diagonal + Corner")
    text_rgb, halo_rgb, contrast_label = resolve_text_palette(base, config)

    if mode == "PNG Logo":
        return _overlay_png_logo(base, config), "Logo"

    if not text:
        return base, contrast_label

    if mode == "Diagonal + Corner":
        base = _overlay_center_diagonal(base, text, text_rgb, halo_rgb, config)
        base = _overlay_grid_text(
            base, text, "Bottom-Right", float(config.get("corner_opacity_percent", 55)),
            text_rgb, halo_rgb, config, scale_factor=0.028,
        )
    elif mode == "Center Diagonal":
        base = _overlay_center_diagonal(base, text, text_rgb, halo_rgb, config)
    elif mode == "9-Grid Position":
        base = _overlay_grid_text(
            base, text, config.get("grid_position", "Bottom-Right"),
            float(config.get("watermark_opacity_percent", 60)),
            text_rgb, halo_rgb, config, scale_factor=0.036,
        )
    elif mode == "Tiled Diagonal Grid":
        base = _overlay_tiled_diagonal(base, text, text_rgb, halo_rgb, config)

    return base, contrast_label


def render_preview_image(src_path: Path, config: dict, max_preview_dim: int = 850) -> tuple[Image.Image, str]:
    """
    Fast single-image preview renderer used exclusively by Tool 1 (Watermark & Protect).
    Downscales large files before applying effects so preview updates feel snappy.
    """
    with Image.open(src_path) as raw:
        orig_fmt = normalize_format_label(raw.format, src_path.suffix)
        orig_w, orig_h = raw.size
        oriented = safe_transpose(raw)
        preview_copy = to_safe_rgba(oriented)

    if max(preview_copy.size) > max_preview_dim:
        preview_copy.thumbnail((max_preview_dim, max_preview_dim), Image.Resampling.LANCZOS)

    protected, contrast_label = apply_protection_pipeline(preview_copy, config)
    meta_summary = f"Original: {orig_fmt}  •  {orig_w}×{orig_h} px  •  Tone: {contrast_label}"
    return protected, meta_summary


# ---------------------------------------------------------------------------
# Safe Saving & Shared Filename Deduplication
# ---------------------------------------------------------------------------
def resolve_output_format(requested: str, original_format: str) -> tuple[str, str]:
    """Returns (pillow_save_format, file_extension)."""
    choice = original_format if requested == "Keep Original" else requested
    choice = choice.upper()
    if choice in {"JPG", "JPEG"}:
        return "JPEG", ".jpg"
    if choice == "WEBP":
        return "WEBP", ".webp"
    return "PNG", ".png"


def flatten_alpha_for_jpeg(img: Image.Image) -> Image.Image:
    """Flattens transparent PNG/RGBA images onto a clean white background for JPEG export."""
    if img.mode in {"RGBA", "LA"} or (img.mode == "P" and "transparency" in img.info):
        rgba = to_safe_rgba(img)
        white_bg = Image.new("RGB", rgba.size, (255, 255, 255))
        white_bg.paste(rgba, mask=rgba.split()[3])
        return white_bg
    return img.convert("RGB")


def unique_filename(stem: str, ext: str, used_names: dict[str, int]) -> str:
    """Prevents filename collisions when importing identically named files from different folders."""
    candidate = f"{stem}{ext}"
    key = candidate.lower()
    if key in used_names:
        used_names[key] += 1
        return f"{stem}_{used_names[key]}{ext}"
    used_names[key] = 1
    return candidate


def extract_safe_exif(raw: Image.Image) -> Optional[bytes]:
    """Reads EXIF bytes and resets Orientation (tag 274) to 1 after pixel auto-orientation."""
    try:
        exif_obj = raw.getexif()
        if exif_obj:
            if 274 in exif_obj:
                exif_obj[274] = 1
            return exif_obj.tobytes()
    except Exception:
        return None
    return None


def save_image_clean(
    img: Image.Image,
    dest_path: Path,
    pil_format: str,
    strip_metadata: bool,
    embed_tag: bool = False,
    preserved_exif: Optional[bytes] = None,
) -> None:
    """Saves an image in PNG, JPEG, or WebP format with explicit metadata & tag control."""
    save_kwargs: dict = {}

    if not strip_metadata and preserved_exif:
        save_kwargs["exif"] = preserved_exif

    if pil_format == "JPEG":
        rgb_img = flatten_alpha_for_jpeg(img)
        save_kwargs.update({"quality": 95, "optimize": True})
        if embed_tag:
            save_kwargs["comment"] = PROTECTION_SIGNATURE.encode("utf-8")
        rgb_img.save(dest_path, format="JPEG", **save_kwargs)

    elif pil_format == "WEBP":
        save_kwargs.update({"quality": 92, "method": 4})
        if embed_tag:
            xmp_bytes = f'<x:xmpmeta xmlns:x="adobe:ns:meta/">{PROTECTION_SIGNATURE}</x:xmpmeta>'.encode("utf-8")
            try:
                img.save(dest_path, format="WEBP", xmp=xmp_bytes, **save_kwargs)
                return
            except TypeError:
                pass
        img.save(dest_path, format="WEBP", **save_kwargs)

    else:
        save_kwargs["optimize"] = True
        if embed_tag:
            pnginfo = PngImagePlugin.PngInfo()
            pnginfo.add_text("ProofLab", "protected")
            save_kwargs["pnginfo"] = pnginfo
        img.save(dest_path, format="PNG", **save_kwargs)


# ---------------------------------------------------------------------------
# Batch Pipeline 1: Watermark & Anti-Copy Protection
# ---------------------------------------------------------------------------
def process_watermark_batch(
    file_paths: list[Path],
    staging_dir: Path,
    config: dict,
    cancel_event: threading.Event,
    progress_callback: Optional[Callable[[int, int, str, str], None]] = None,
) -> dict:
    """Applies the 3-layer watermark protection pipeline one image at a time."""
    staging_dir.mkdir(parents=True, exist_ok=True)
    start_time = time.perf_counter()

    total = len(file_paths)
    processed = skipped = failed = 0
    cancelled = False
    staged_files: list[Path] = []
    used_names: dict[str, int] = {}



    strip_meta = False  # EXIF scrubbing is handled exclusively by Tab 3 (EXIF Cleaner)
    embed_tag = bool(config.get("embed_protection_tag", True))
    force_reprocess = bool(config.get("force_reprocess", False))

    print("\n" + "=" * 62)
    print(f"  {APP_NAME} [Watermark] — {total} file{'s' if total != 1 else ''}")
    print(f"  Mode: {config.get('watermark_mode')} | Bars: {config.get('bar_count') if config.get('enable_protection_bars') else 'OFF'}")
    print("=" * 62)

    for idx, src_path in enumerate(file_paths, start=1):
        if cancel_event.is_set():
            cancelled = True
            print(f"[CANCELLED] Stopped by user at file {idx}/{total}.")
            break

        if not force_reprocess and is_already_protected(src_path):
            skipped += 1
            print(f"[SKIP] ({idx}/{total}) {src_path.name} — Already protected by {APP_NAME}! Skipped to avoid double-watermarking.")
            if progress_callback:
                progress_callback(idx, total, src_path.name, "skipped")
            continue

        try:
            with Image.open(src_path) as raw:
                orig_fmt = normalize_format_label(raw.format, src_path.suffix)
                preserved_exif = None if strip_meta else extract_safe_exif(raw)
                oriented = safe_transpose(raw)
                protected_img, contrast_used = apply_protection_pipeline(oriented, config)

            pil_fmt, new_ext = resolve_output_format("Keep Original", orig_fmt)
            out_name = unique_filename(src_path.stem, new_ext, used_names)
            dest_path = staging_dir / out_name

            save_image_clean(
                protected_img, dest_path, pil_fmt,
                strip_metadata=strip_meta, embed_tag=embed_tag, preserved_exif=preserved_exif,
            )
            staged_files.append(dest_path)
            processed += 1
            print(f"[DONE] ({idx}/{total}) {src_path.name} -> {out_name} [{pil_fmt} | {contrast_used}]")

            if progress_callback:
                progress_callback(idx, total, src_path.name, "done")
        except Exception as exc:
            failed += 1
            print(f"[FAIL] ({idx}/{total}) {src_path.name} — {exc}")
            if progress_callback:
                progress_callback(idx, total, src_path.name, "failed")

    elapsed = time.perf_counter() - start_time
    print("-" * 62)
    print(f"  Summary: Protected: {processed} | Skipped: {skipped} | Failed: {failed} | Time: {elapsed:.2f}s")
    print("=" * 62 + "\n")

    return {
        "processed": processed,
        "skipped": skipped,
        "failed": failed,
        "cancelled": cancelled,
        "elapsed": elapsed,
        "staged_files": staged_files,
    }


# ---------------------------------------------------------------------------
# Batch Pipeline 2: Standalone Format Converter (PNG / JPG / WebP)
# ---------------------------------------------------------------------------
def process_format_conversion_batch(
    file_paths: list[Path],
    staging_dir: Path,
    target_format: str,
    cancel_event: threading.Event,
    progress_callback: Optional[Callable[[int, int, str, str], None]] = None,
) -> dict:
    """Converts images cleanly to PNG, JPG, or WebP without adding watermarks or blur."""
    staging_dir.mkdir(parents=True, exist_ok=True)
    start_time = time.perf_counter()

    total = len(file_paths)
    processed = failed = 0
    cancelled = False
    staged_files: list[Path] = []
    used_names: dict[str, int] = {}

    print("\n" + "=" * 62)
    print(f"  {APP_NAME} [Format Converter] — Converting {total} file{'s' if total != 1 else ''} -> {target_format}")
    print("=" * 62)

    for idx, src_path in enumerate(file_paths, start=1):
        if cancel_event.is_set():
            cancelled = True
            print(f"[CANCELLED] Conversion stopped by user at file {idx}/{total}.")
            break

        try:
            with Image.open(src_path) as raw:
                orig_fmt = normalize_format_label(raw.format, src_path.suffix)
                preserved_exif = extract_safe_exif(raw)
                oriented = safe_transpose(raw)
                # Ensure safe pixel mode before saving in the new container
                ready_img = to_safe_rgba(oriented) if target_format.upper() != "JPG" else flatten_alpha_for_jpeg(oriented)

            pil_fmt, new_ext = resolve_output_format(target_format, orig_fmt)
            out_name = unique_filename(src_path.stem, new_ext, used_names)
            dest_path = staging_dir / out_name

            save_image_clean(
                ready_img, dest_path, pil_fmt,
                strip_metadata=False, embed_tag=False, preserved_exif=preserved_exif,
            )
            staged_files.append(dest_path)
            processed += 1
            print(f"[CONVERTED] ({idx}/{total}) {src_path.name} ({orig_fmt}) -> {out_name} ({pil_fmt})")

            if progress_callback:
                progress_callback(idx, total, src_path.name, "converted")
        except Exception as exc:
            failed += 1
            print(f"[FAIL] ({idx}/{total}) {src_path.name} — {exc}")
            if progress_callback:
                progress_callback(idx, total, src_path.name, "failed")

    elapsed = time.perf_counter() - start_time
    print("-" * 62)
    print(f"  Summary: Converted: {processed} | Failed: {failed} | Time: {elapsed:.2f}s")
    print("=" * 62 + "\n")

    return {
        "processed": processed,
        "skipped": 0,
        "failed": failed,
        "cancelled": cancelled,
        "elapsed": elapsed,
        "staged_files": staged_files,
    }


# ---------------------------------------------------------------------------
# Batch Pipeline 3: Standalone EXIF & Privacy Cleaner
# ---------------------------------------------------------------------------
def process_exif_strip_batch(
    file_paths: list[Path],
    staging_dir: Path,
    cancel_event: threading.Event,
    progress_callback: Optional[Callable[[int, int, str, str], None]] = None,
) -> dict:
    """
    Strips all EXIF, GPS, camera, software & timestamp metadata while keeping
    each image's original format, resolution, and visual pixels untouched.
    """
    staging_dir.mkdir(parents=True, exist_ok=True)
    start_time = time.perf_counter()

    total = len(file_paths)
    processed = failed = 0
    cancelled = False
    staged_files: list[Path] = []
    used_names: dict[str, int] = {}

    print("\n" + "=" * 62)
    print(f"  {APP_NAME} [EXIF & Privacy Cleaner] — Scrubbing {total} file{'s' if total != 1 else ''}")
    print("=" * 62)

    for idx, src_path in enumerate(file_paths, start=1):
        if cancel_event.is_set():
            cancelled = True
            print(f"[CANCELLED] Privacy scrub stopped by user at file {idx}/{total}.")
            break

        try:
            with Image.open(src_path) as raw:
                orig_fmt = normalize_format_label(raw.format, src_path.suffix)
                # Auto-orient pixels BEFORE stripping EXIF so rotated phone photos stay upright
                oriented = safe_transpose(raw)
                clean_pixels = oriented.copy()

            pil_fmt, new_ext = resolve_output_format("Keep Original", orig_fmt)
            out_name = unique_filename(src_path.stem, new_ext, used_names)
            dest_path = staging_dir / out_name

            # Re-saving without exif / pnginfo / comment / xmp produces a 100% metadata-free file
            save_image_clean(
                clean_pixels, dest_path, pil_fmt,
                strip_metadata=True, embed_tag=False, preserved_exif=None,
            )
            staged_files.append(dest_path)
            processed += 1
            print(f"[CLEANED] ({idx}/{total}) {src_path.name} -> {out_name} [All EXIF/GPS/Metadata Stripped]")

            if progress_callback:
                progress_callback(idx, total, src_path.name, "cleaned")
        except Exception as exc:
            failed += 1
            print(f"[FAIL] ({idx}/{total}) {src_path.name} — {exc}")
            if progress_callback:
                progress_callback(idx, total, src_path.name, "failed")

    elapsed = time.perf_counter() - start_time
    print("-" * 62)
    print(f"  Summary: Cleaned: {processed} | Failed: {failed} | Time: {elapsed:.2f}s")
    print("=" * 62 + "\n")

    return {
        "processed": processed,
        "skipped": 0,
        "failed": failed,
        "cancelled": cancelled,
        "elapsed": elapsed,
        "staged_files": staged_files,
    }


def open_folder_in_explorer(folder_path: Path) -> None:
    """Opens the exported folder in the operating system's native file manager."""
    import platform
    import subprocess

    system = platform.system()
    try:
        if system == "Windows":
            os.startfile(str(folder_path))  # type: ignore[attr-defined]
        elif system == "Darwin":
            subprocess.Popen(["open", str(folder_path)])
        else:
            subprocess.Popen(["xdg-open", str(folder_path)])
    except Exception as exc:
        print(f"[WARN] Could not open folder automatically: {exc}")