# ProofLab

**Offline, privacy-first batch image watermarking, format conversion, and EXIF metadata cleaning — built with Python, Pillow, and CustomTkinter.**

ProofLab gives developers, designers, and digital creators a clean local desktop toolkit without forcing uncompressed originals onto third-party websites, throttling batch sizes, or burying settings inside bloated interfaces. Everything runs directly on your machine with zero cloud uploads.

---

## Why ProofLab?

Most browser-based image utilities require uploading files to external servers, strip or degrade image quality unpredictably, or limit how many files you can process at once. ProofLab focuses on:

- **100% Local Processing:** Read, process, and export directly on your laptop—safe to run completely offline after setup.
- **Modular 3-Tool Architecture:** Each task lives in its own dedicated tab so you only interact with the controls you need.
- **Non-Destructive Workflow:** Original files are never overwritten; exports always write fresh copies to your chosen destination.
- **Readable, Reusable Code:** All Pillow image logic is decoupled in `engine.py`, making it easy to inspect, learn from, or import into your own scripts.

---

## Key Features

ProofLab separates its utilities into three focused workspaces with a unified minimal UI (**Vanilla Cream `#FAF6EE`**, **Royal Plum `#593C8F`**, and **Mint Mist `#A8D5BA`**):

### 1. Watermark (3-Layer Visual Protection)
- **Layer 1 — Base Image Effects:** Adjustable whole-image Gaussian blur (`0–100%`) and brightness (`50–130%`), scaled proportionally to image resolution so presets look consistent across small and high-resolution files.
- **Layer 2 — Frosted Anti-Copy Bars:** Configurable horizontal bars (`1–10` in the GUI, toggleable ON/OFF) combining two distinct controls:
  - **Bar Veil Opacity:** Controls how milky/tinted each strip appears.
  - **Bar Frosted Blur:** Applies extra localized Gaussian blur strictly *inside* the bar masks to help deter tracing or contrast-recovery edits.
- **Layer 3 — Sharp Watermark Overlay:** Choose from **5 modes**:
  - `Diagonal + Corner`
  - `Center Diagonal`
  - `9-Grid Position`
  - `Tiled Diagonal Grid` (brick-offset pattern that resists corner cropping)
  - `PNG Logo` (scaled transparent logo overlay)
- **Auto-Adaptive Contrast:** Measures post-bar perceived brightness (ITU-R 601 luminance) and automatically switches watermark text between dark and light with a soft contrasting halo.
- **Smart Skip Guard:** Embeds a non-personal ProofLab marker (`ProtectedBy:ProofLab` / PNG `ProofLab` text chunk) and skips already-stamped images on future runs to avoid double-watermarking. Includes a **Force Re-stamp** override toggle.
- **1-Click Native Preview:** **Preview 1st Image** renders a full-resolution preview and opens it straight in your system's default photo viewer before committing to a full batch.

### 2. Format Converter
- Converts **1–100 images** (default cap, configurable in `config.json`) cleanly between **PNG**, **JPG**, and **WebP** with zero watermarks or blur.
- Inspects real file headers via Pillow rather than trusting file extensions alone, displaying a clean file queue with resolution and detected format.
- Safely flattens transparent PNG/RGBA images onto a solid white background when converting to **JPG**.

### 3. EXIF Cleaner
- Scans imported photos for hidden **EXIF tags**, **GPS coordinates** (tag `34853` / `0x8825`), and embedded comment/XMP/PNG text metadata chunks.
- Displays a color-coded audit list highlighting clean files vs. files containing metadata or location data.
- Auto-orients smartphone photos *before* stripping metadata so images stay upright while preserving original format and pixel dimensions.

### Workflow & Polish
- **Smart Export & Rename:** Single-image exports open the native **Save As** dialog for direct renaming; multi-file exports open an **Export & Rename** modal for creating a named subfolder and adding optional filename prefixes/suffixes with live preview.
- **Built-in Feature Guide:** Click the **`i`** icon beside the privacy badge for plain-English explanations of every control while using the app.
- **Responsive Low-RAM Pipeline:** Runs batches on a background thread with a progress bar, **Cancel** button, and one-image-at-a-time temporary staging so memory stays low even on large batches.
- **Developer-Friendly Terminal Logs:** Prints live `[DONE]`, `[SKIP]`, `[CONVERTED]`, `[CLEANED]`, and `[FAIL]` statuses plus an elapsed-time summary directly inside the VS Code terminal.
- **Resilient Image Loading:** Handles truncated exports, large PNG metadata chunks (up to 10 MB), 16-bit PNGs, and malformed EXIF orientation data gracefully.

---

## Tech Stack

- **Python 3.10+**
- **[Pillow](https://python-pillow.org/)** (`>=10.0.0`) — Image compositing, Gaussian blur masks, luminance analysis, EXIF inspection/stripping, and format conversion
- **[CustomTkinter](https://github.com/TomSchimansky/CustomTkinter)** (`>=5.2.0`) — Modern desktop GUI framework
- **Standard Library:** `pathlib`, `threading`, `tempfile`, `shutil`, `json`, `re`, `math`, `time`

---

## Project Structure

```text
prooflab/
├── main.py              # Entry point — prints startup banner and launches the GUI
├── gui.py               # 3-tab CustomTkinter interface, dialogs, export & threading
├── engine.py            # Standalone Pillow engine (all 3 processing pipelines)
├── config.json          # Auto-created on first run to persist user preferences
├── requirements.txt     # Python dependencies (pillow, customtkinter)
├── .gitignore           # Excludes caches, virtual environments & local config
└── README.md            # Project documentation
```

---

## Quick Start

### 1. Clone the repository
```bash
git clone [https://github.com/ankurdeepkonch/prooflab.git](https://github.com/ankurdeepkonch/prooflab.git)
cd prooflab
```

### 2. Install dependencies
*(Optional but recommended: create and activate a virtual environment first with `python -m venv .venv`.)*
```bash
pip install -r requirements.txt
```

### 3. Launch ProofLab
```bash
python main.py
```
Keep the terminal open while using the app to view live batch logs, skip notices, and timing summaries.

---

## Configuration (`config.json`)

ProofLab automatically saves your GUI preferences to `config.json` when processing or closing the app. Power users can also edit advanced parameters directly in `config.json`:

| Key | Default | Description |
|---|---|---|
| `max_batch_size` | `100` | Maximum images loaded per batch (raise for larger local runs) |
| `watermark_text` | `"Protected Preview"` | Default watermark text string |
| `watermark_mode` | `"Diagonal + Corner"` | Active overlay mode |
| `grid_position` | `"Bottom-Right"` | Anchor used in `9-Grid Position` and `PNG Logo` modes |
| `logo_scale_percent` | `22` | Logo width as a percentage of base image width |
| `bar_count` | `5` | Number of frosted horizontal anti-copy bars (`1–10` in GUI) |
| `bar_thickness_percent` | `40` | Ratio of bar height to gap height |
| `bar_opacity_percent` | `50` | Frosted veil opacity (`0–100`) |
| `bar_frosted_blur_percent` | `35` | Localized blur intensity strictly inside bars (`0–100`) |
| `bar_color` | `[255, 255, 255]` | RGB color of the frosted veil |
| `bar_side_margin_percent` | `3` | Horizontal bar inset margin (%) |
| `bar_vertical_margin_percent` | `8` | Top/bottom bar inset margin (%) |
| `bar_corner_radius` | `8` | Rounded corner radius of each bar (px) |
| `auto_contrast` | `true` | Auto-switch dark/light text based on perceived luminance |
| `manual_text_theme` | `"Dark"` | Fallback theme (`"Dark"` or `"Light"`) when `auto_contrast` is `false` |
| `halo_opacity_percent` | `25` | Contrasting soft glow behind text (`0` disables halo) |
| `diagonal_angle` | `28` | Rotation angle (degrees) for diagonal modes |
| `embed_protection_tag` | `true` | Writes ProofLab's non-personal tag for smart-skip detection |
| `force_reprocess` | `false` | Re-stamps files even if a ProofLab marker is detected |
| `convert_target_format` | `"PNG"` | Default target format in Tab 2 (`"PNG"`, `"JPG"`, or `"WebP"`) |

---

## Using `engine.py` Standalone (Headless)

Because `engine.py` has zero GUI imports, developers can reuse the core processing pipeline inside automation scripts:

```python
from pathlib import Path
from PIL import Image
from engine import DEFAULT_CONFIG, apply_protection_pipeline, save_image_clean

cfg = DEFAULT_CONFIG.copy()
cfg["watermark_text"] = "© ProofLab Demo"
cfg["bar_count"] = 5

with Image.open("sample.png") as img:
    protected, tone_used = apply_protection_pipeline(img, cfg)

save_image_clean(
    protected,
    Path("sample_protected.png"),
    pil_format="PNG",
    strip_metadata=True,
    embed_tag=True,
)
print(f"Done — contrast tone used: {tone_used}")
```

---

## Supported Formats & Limitations

- **Supported Formats:** `.png`, `.jpg`, `.jpeg`, `.webp` (animated GIFs, RAW, and HEIC are not currently supported).
- **Fonts:** Automatically loads system bold fonts on Windows (`Segoe UI Bold`, `Arial Bold`, `Calibri Bold`), macOS, and Linux, falling back to Pillow's default font if unavailable.
- **Smart Skip Scope:** Detects ProofLab's own embedded marker (`ProtectedBy:ProofLab` / `ProofLab` PNG chunk) rather than third-party watermarks.
- **Metadata Scope:** The EXIF Cleaner removes embedded EXIF, GPS, comments, XMP, and PNG text metadata chunks; it does not alter invisible pixel-level steganography.

---

## Author

**Ankur Deep Konch**
- Portfolio: [ankurdeepkonch.vercel.app](https://ankurdeepkonch.vercel.app)
- GitHub: [github.com/ankurdeepkonch](https://github.com/ankurdeepkonch)
- LinkedIn: [linkedin.com/in/ankurdeepkonch](https://linkedin.com/in/ankurdeepkonch)