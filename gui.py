"""
gui.py — Minimal 3-Tool Desktop GUI for ProofLab (CustomTkinter)
=================================================================
All three utilities share a clean, centered card layout with zero
embedded-preview glitches or feature overlap:

    Tab 1: Watermark        -> Watermark (5 modes), blur/brightness, frosted bars
                               + 1-click native Photo Viewer preview
    Tab 2: Format Converter -> Pure PNG / JPG / WebP batch converter
    Tab 3: EXIF Cleaner     -> Metadata & GPS scanner and scrubber

Visual Palette:
    Vanilla Cream (#FAF6EE) | Royal Plum (#593C8F) | Mint Mist (#A8D5BA)
"""

from __future__ import annotations

import atexit
import shutil
import tempfile
import threading
from pathlib import Path
from tkinter import filedialog, messagebox

import customtkinter as ctk
from PIL import Image

from engine import (
    APP_NAME,
    CONVERT_TARGET_FORMATS,
    GRID_POSITIONS,
    SUPPORTED_EXTS,
    WATERMARK_MODES,
    apply_protection_pipeline,
    inspect_image_batch,
    inspect_metadata_batch,
    load_config,
    open_folder_in_explorer,
    process_exif_strip_batch,
    process_format_conversion_batch,
    process_watermark_batch,
    safe_transpose,
    save_config,
    save_image_clean,
)

# ---------------------------------------------------------------------------
# Theme Palette (Vanilla Cream, Royal Plum & Mint Mist)
# ---------------------------------------------------------------------------
THEME = {
    "bg": "#FAF6EE",            # Vanilla Cream canvas
    "card": "#FFFFFF",          # Crisp card surface
    "surface": "#F3EEE4",       # Warm inset surface
    "border": "#DCD5C9",        # Hairline border
    "primary": "#593C8F",       # Royal Plum primary accent
    "primary_hover": "#462D73", # Deep Plum hover
    "mint": "#A8D5BA",          # Mint Mist status badges & export CTA
    "mint_hover": "#8EC5A4",    # Deeper Mint hover
    "text": "#111111",          # Primary charcoal text
    "muted": "#444444",         # Secondary helper text
    "disabled_bg": "#E7E1D6",   # Clean neutral fill for disabled buttons
    "disabled_fg": "#7C756A",   # Legible muted text for disabled buttons
    "danger": "#B83B3B",        # Cancel button & GPS warning badge
    "danger_hover": "#922B2B",
    "warn_bg": "#FBEAE8",       # Soft tint for GPS/EXIF alert pills
}


class ProofLabApp(ctk.CTk):
    """Main desktop application housing 3 cleanly separated local image tools."""

    def __init__(self, config_path: Path):
        super().__init__()
        ctk.set_appearance_mode("light")

        self.config_path = config_path
        self.config_data = load_config(config_path)

        # Shared app state
        self.active_tab: str = "watermark"
        self.is_processing: bool = False
        self.cancel_event = threading.Event()
        self._help_window: ctk.CTkToplevel | None = None

        # Dedicated temporary staging root (each tool gets its own subfolder)
        self.staging_root = Path(tempfile.mkdtemp(prefix="prooflab_stage_"))
        atexit.register(self._cleanup_staging)

        # Independent state per tool
        self.wm_records: list[dict] = []
        self.wm_staged: list[Path] = []
        self.wm_last_export: Path | None = None

        self.conv_records: list[dict] = []
        self.conv_staged: list[Path] = []
        self.conv_last_export: Path | None = None
        self.conv_fmt_buttons: dict[str, ctk.CTkButton] = {}

        self.exif_records: list[dict] = []
        self.exif_staged: list[Path] = []
        self.exif_last_export: Path | None = None

        # Balanced window size for a unified centered card UI
        self.title(f"{APP_NAME} — Local Image Toolkit")
        self.geometry("860x690")
        self.minsize(760, 580)
        self.configure(fg_color=THEME["bg"])
        self.protocol("WM_DELETE_WINDOW", self._on_close)

        # Build header, top pill switcher & workspace host
        self._build_header()
        self._build_tab_bar()

        self.workspace_host = ctk.CTkFrame(self, fg_color="transparent")
        self.workspace_host.pack(fill="both", expand=True, padx=24, pady=(4, 18))

        self.tab_frames: dict[str, ctk.CTkFrame] = {}
        self._build_watermark_tab()
        self._build_converter_tab()
        self._build_exif_tab()

        self._switch_tab("watermark")
        self._sync_wm_mode_controls()

    # -----------------------------------------------------------------------
    # Header & Top Pill Tool Switcher
    # -----------------------------------------------------------------------
    def _build_header(self) -> None:
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", padx=24, pady=(16, 6))

        title_col = ctk.CTkFrame(header, fg_color="transparent")
        title_col.pack(side="left")

        ctk.CTkLabel(
            title_col,
            text=APP_NAME.upper(),
            font=ctk.CTkFont(family="Segoe UI", size=22, weight="bold"),
            text_color=THEME["primary"],
        ).pack(anchor="w")

        ctk.CTkLabel(
            title_col,
            text="Offline Watermarking, Format Conversion & EXIF Privacy — Modular Local Toolkit",
            font=ctk.CTkFont(family="Segoe UI", size=12),
            text_color=THEME["muted"],
        ).pack(anchor="w")

        right_group = ctk.CTkFrame(header, fg_color="transparent")
        right_group.pack(side="right", pady=4)

        ctk.CTkLabel(
            right_group,
            text="  100% Local  •  Zero Uploads  ",
            fg_color=THEME["mint"],
            text_color=THEME["text"],
            corner_radius=20,
            height=28,
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
        ).pack(side="left")

        ctk.CTkButton(
            right_group,
            text="i",
            width=28,
            height=28,
            corner_radius=14,
            fg_color=THEME["primary"],
            hover_color=THEME["primary_hover"],
            text_color="#FFFFFF",
            font=ctk.CTkFont(family="Georgia", size=13, weight="bold"),
            command=self._on_open_feature_guide,
        ).pack(side="left", padx=(8, 0))

    def _build_tab_bar(self) -> None:
        """Minimal pill-style navigation bar separating the 3 standalone tools."""
        bar_wrap = ctk.CTkFrame(self, fg_color="transparent")
        bar_wrap.pack(fill="x", padx=24, pady=(2, 6))

        pill_nav = ctk.CTkFrame(
            bar_wrap,
            fg_color=THEME["card"],
            border_color=THEME["border"],
            border_width=1,
            corner_radius=24,
        )
        pill_nav.pack(anchor="w")

        self.tab_buttons: dict[str, ctk.CTkButton] = {}
        tab_defs = [
            ("watermark", "1. Watermark"),
            ("converter", "2. Format Converter"),
            ("exif", "3. EXIF Cleaner"),
        ]

        for key, label in tab_defs:
            btn = ctk.CTkButton(
                pill_nav,
                text=label,
                height=32,
                corner_radius=20,
                font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
                command=lambda k=key: self._switch_tab(k),
            )
            btn.pack(side="left", padx=4, pady=4)
            self.tab_buttons[key] = btn

    def _switch_tab(self, tab_key: str) -> None:
        if self.is_processing and tab_key != self.active_tab:
            messagebox.showinfo(
                APP_NAME,
                "Please wait for the current batch to finish (or click Cancel) before switching tools.",
            )
            return

        self.active_tab = tab_key
        for key, frame in self.tab_frames.items():
            frame.pack_forget()
            btn = self.tab_buttons[key]
            if key == tab_key:
                btn.configure(fg_color=THEME["primary"], hover_color=THEME["primary_hover"], text_color="#FFFFFF")
            else:
                btn.configure(fg_color="transparent", hover_color=THEME["surface"], text_color=THEME["muted"])

        self.tab_frames[tab_key].pack(fill="both", expand=True)

    # -----------------------------------------------------------------------
    # Shared UI & Button State Helpers
    # -----------------------------------------------------------------------
    def _set_btn_state(self, btn: ctk.CTkButton, enabled: bool, style: str = "primary") -> None:
        """
        Ensures purple buttons ALWAYS display crisp white text, mint buttons
        display charcoal text, and disabled buttons stay cleanly readable.
        """
        if not enabled:
            btn.configure(
                state="disabled",
                fg_color=THEME["disabled_bg"],
                text_color=THEME["disabled_fg"],
                text_color_disabled=THEME["disabled_fg"],
            )
            return

        if style == "primary":
            btn.configure(
                state="normal",
                fg_color=THEME["primary"],
                hover_color=THEME["primary_hover"],
                text_color="#FFFFFF",
            )
        elif style == "mint":
            btn.configure(
                state="normal",
                fg_color=THEME["mint"],
                hover_color=THEME["mint_hover"],
                text_color=THEME["text"],
            )
        else:
            btn.configure(
                state="normal",
                fg_color=THEME["surface"],
                hover_color=THEME["border"],
                text_color=THEME["primary"],
            )

    def _section_label(self, parent, text: str) -> None:
        ctk.CTkLabel(
            parent,
            text=text,
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            text_color=THEME["primary"],
        ).pack(anchor="w", padx=20, pady=(12, 5))

    def _add_slider(self, parent, label: str, min_val: int, max_val: int, initial: int, unit: str) -> ctk.IntVar:
        row = ctk.CTkFrame(parent, fg_color="transparent")
        row.pack(fill="x", padx=20, pady=(4, 0))

        ctk.CTkLabel(row, text=label, font=ctk.CTkFont(size=12), text_color=THEME["text"]).pack(side="left")
        val_lbl = ctk.CTkLabel(
            row, text=f"{initial}{unit}", font=ctk.CTkFont(size=12, weight="bold"), text_color=THEME["primary"]
        )
        val_lbl.pack(side="right")

        var = ctk.IntVar(value=initial)
        ctk.CTkSlider(
            parent,
            from_=min_val,
            to=max_val,
            number_of_steps=max_val - min_val,
            variable=var,
            progress_color=THEME["primary"],
            button_color=THEME["primary"],
            button_hover_color=THEME["primary_hover"],
            fg_color=THEME["border"],
            command=lambda v: val_lbl.configure(text=f"{int(round(v))}{unit}"),
        ).pack(fill="x", padx=20, pady=(0, 3))
        return var

    def _reset_sub_staging(self, name: str) -> Path:
        sub = self.staging_root / name
        if sub.exists():
            shutil.rmtree(sub, ignore_errors=True)
        sub.mkdir(parents=True, exist_ok=True)
        return sub

    # =======================================================================
    # TAB 1: WATERMARK (CLEAN CENTERED CARD + OPTIONAL PHOTO VIEWER PREVIEW)
    # =======================================================================
    def _build_watermark_tab(self) -> None:
        tab = ctk.CTkFrame(self.workspace_host, fg_color="transparent")
        self.tab_frames["watermark"] = tab

        card = ctk.CTkScrollableFrame(
            tab,
            fg_color=THEME["card"],
            border_color=THEME["border"],
            border_width=1,
            corner_radius=16,
            scrollbar_button_color=THEME["border"],
            scrollbar_button_hover_color=THEME["primary"],
        )
        card.pack(fill="both", expand=True, padx=24, pady=2)

        # Header intro
        head = ctk.CTkFrame(card, fg_color="transparent")
        head.pack(fill="x", padx=20, pady=(14, 4))
        ctk.CTkLabel(
            head, text="BATCH WATERMARK & VISUAL LAYERS",
            font=ctk.CTkFont(size=15, weight="bold"), text_color=THEME["primary"],
        ).pack(anchor="w")
        ctk.CTkLabel(
            head,
            text="Apply customizable text or PNG logo watermarks, base blur/brightness, and frosted anti-copy bars offline.",
            font=ctk.CTkFont(size=12), text_color=THEME["muted"],
        ).pack(anchor="w", pady=(2, 0))

        # Step 1: Import + Compact Queue
        self._section_label(card, "STEP 1 — IMPORT IMAGES")
        btn_row = ctk.CTkFrame(card, fg_color="transparent")
        btn_row.pack(fill="x", padx=20, pady=(0, 8))

        self.wm_import_files_btn = ctk.CTkButton(
            btn_row, text="Import Images", height=36, corner_radius=10,
            fg_color=THEME["primary"], hover_color=THEME["primary_hover"], text_color="#FFFFFF",
            font=ctk.CTkFont(size=13, weight="bold"), command=self._wm_import_files,
        )
        self.wm_import_files_btn.pack(side="left", expand=True, fill="x", padx=(0, 8))

        self.wm_import_folder_btn = ctk.CTkButton(
            btn_row, text="Import Folder", height=36, corner_radius=10,
            fg_color=THEME["surface"], hover_color=THEME["border"], text_color=THEME["primary"],
            border_color=THEME["primary"], border_width=1,
            font=ctk.CTkFont(size=13, weight="bold"), command=self._wm_import_folder,
        )
        self.wm_import_folder_btn.pack(side="left", expand=True, fill="x", padx=(0, 8))

        self.wm_clear_btn = ctk.CTkButton(
            btn_row, text="Clear", width=72, height=36, corner_radius=10,
            fg_color=THEME["surface"], hover_color=THEME["border"], text_color=THEME["muted"],
            command=self._wm_clear,
        )
        self.wm_clear_btn.pack(side="left")

        max_cap = int(self.config_data.get("max_batch_size", 100))
        self.wm_status_pill = ctk.CTkLabel(
            card, text=f"No images imported yet  •  Max {max_cap} per batch",
            fg_color=THEME["surface"], text_color=THEME["muted"], corner_radius=10, height=30,
            font=ctk.CTkFont(size=12),
        )
        self.wm_status_pill.pack(fill="x", padx=20, pady=(0, 6))

        self.wm_queue_box = ctk.CTkScrollableFrame(
            card, fg_color=THEME["surface"], border_color=THEME["border"], border_width=1, corner_radius=12, height=95
        )
        self.wm_queue_box.pack(fill="x", padx=20, pady=(0, 6))
        self._render_empty_queue_note(self.wm_queue_box, "Imported images will be listed here (original files stay untouched).")

        # Watermark, Blur & Bars settings
        self._section_label(card, "WATERMARK & VISUAL LAYERS")

        # Side-by-side Watermark Text & Mode
        top_inputs = ctk.CTkFrame(card, fg_color="transparent")
        top_inputs.pack(fill="x", padx=20, pady=(0, 6))
        top_inputs.grid_columnconfigure(0, weight=3)
        top_inputs.grid_columnconfigure(1, weight=2)

        ctk.CTkLabel(top_inputs, text="Watermark Text", font=ctk.CTkFont(size=12, weight="bold"), text_color=THEME["text"]).grid(row=0, column=0, sticky="w", padx=(0, 8))
        ctk.CTkLabel(top_inputs, text="Watermark Mode", font=ctk.CTkFont(size=12, weight="bold"), text_color=THEME["text"]).grid(row=0, column=1, sticky="w", padx=(8, 0))

        self.wm_text_var = ctk.StringVar(value=str(self.config_data.get("watermark_text", "")))
        ctk.CTkEntry(
            top_inputs, textvariable=self.wm_text_var, placeholder_text="e.g. © Your Studio / Preview Only",
            fg_color=THEME["surface"], border_color=THEME["border"], text_color=THEME["text"],
            corner_radius=8, height=34,
        ).grid(row=1, column=0, sticky="ew", padx=(0, 8), pady=(2, 0))

        self.wm_mode_var = ctk.StringVar(value=self.config_data.get("watermark_mode", WATERMARK_MODES[0]))
        self.wm_mode_menu = ctk.CTkOptionMenu(
            top_inputs, values=WATERMARK_MODES, variable=self.wm_mode_var,
            fg_color=THEME["surface"], button_color=THEME["primary"], button_hover_color=THEME["primary_hover"],
            text_color=THEME["text"], dropdown_fg_color=THEME["card"], dropdown_text_color=THEME["text"],
            corner_radius=8, height=34, command=lambda _: self._sync_wm_mode_controls(),
        )
        self.wm_mode_menu.grid(row=1, column=1, sticky="ew", padx=(8, 0), pady=(2, 0))
        self.wm_top_inputs = top_inputs

        # Dynamic sub-panel for 9-Grid Position / PNG Logo
        self.wm_dynamic_frame = ctk.CTkFrame(card, fg_color=THEME["surface"], corner_radius=10)
        self.wm_pos_var = ctk.StringVar(value=self.config_data.get("grid_position", "Bottom-Right"))
        self.wm_logo_var = ctk.StringVar(value=self.config_data.get("logo_path", ""))

        self.wm_pos_row = ctk.CTkFrame(self.wm_dynamic_frame, fg_color="transparent")
        ctk.CTkLabel(self.wm_pos_row, text="Placement:", font=ctk.CTkFont(size=12, weight="bold"), text_color=THEME["text"]).pack(side="left", padx=(12, 8), pady=7)
        ctk.CTkOptionMenu(
            self.wm_pos_row, values=GRID_POSITIONS, variable=self.wm_pos_var,
            fg_color=THEME["card"], button_color=THEME["primary"], button_hover_color=THEME["primary_hover"],
            text_color=THEME["text"], dropdown_fg_color=THEME["card"], dropdown_text_color=THEME["text"],
            corner_radius=8,
        ).pack(side="left", expand=True, fill="x", padx=(0, 12), pady=7)

        self.wm_logo_row = ctk.CTkFrame(self.wm_dynamic_frame, fg_color="transparent")
        ctk.CTkButton(
            self.wm_logo_row, text="Select Logo PNG", width=130, height=30, corner_radius=8,
            fg_color=THEME["primary"], hover_color=THEME["primary_hover"], text_color="#FFFFFF",
            command=self._wm_pick_logo,
        ).pack(side="left", padx=(12, 8), pady=(0, 8))
        self.wm_logo_status = ctk.CTkLabel(
            self.wm_logo_row,
            text=Path(self.wm_logo_var.get()).name if self.wm_logo_var.get() else "No logo selected",
            font=ctk.CTkFont(size=11), text_color=THEME["muted"], anchor="w",
        )
        self.wm_logo_status.pack(side="left", expand=True, fill="x", padx=(0, 12), pady=(0, 8))

        # Layer 1 & Layer 3 sliders
        self.wm_opacity_var = self._add_slider(card, "Watermark Opacity", 0, 100, int(self.config_data.get("watermark_opacity_percent", 60)), "%")
        self.wm_blur_var = self._add_slider(card, "Base Image Blur", 0, 100, int(self.config_data.get("image_blur_percent", 15)), "%")
        self.wm_bright_var = self._add_slider(card, "Base Brightness", 50, 130, int(self.config_data.get("image_brightness_percent", 100)), "%")

        # Layer 2 Frosted Bars
        self.wm_bars_var = ctk.BooleanVar(value=bool(self.config_data.get("enable_protection_bars", True)))
        ctk.CTkSwitch(
            card, text="Frosted Anti-Copy Bars (Layer 2)", variable=self.wm_bars_var,
            progress_color=THEME["primary"], text_color=THEME["text"], font=ctk.CTkFont(size=12, weight="bold"),
        ).pack(anchor="w", padx=20, pady=(10, 2))

        init_bars = max(1, min(10, int(self.config_data.get("bar_count", 5))))
        self.wm_bar_count_var = self._add_slider(card, "Number of Bars", 1, 10, init_bars, "")
        self.wm_bar_veil_var = self._add_slider(card, "Bar Veil Opacity", 0, 100, int(self.config_data.get("bar_opacity_percent", 50)), "%")
        self.wm_bar_frost_var = self._add_slider(card, "Bar Frosted Blur", 0, 100, int(self.config_data.get("bar_frosted_blur_percent", 35)), "%")

        # Watermark-only smart toggles
        toggles = ctk.CTkFrame(card, fg_color=THEME["surface"], corner_radius=12)
        toggles.pack(fill="x", padx=20, pady=(10, 4))

        self.wm_auto_contrast_var = ctk.BooleanVar(value=bool(self.config_data.get("auto_contrast", True)))
        ctk.CTkSwitch(
            toggles, text="Auto-Adaptive Text Contrast (Dark / Light)", variable=self.wm_auto_contrast_var,
            progress_color=THEME["primary"], text_color=THEME["text"], font=ctk.CTkFont(size=12),
        ).pack(anchor="w", padx=14, pady=(10, 5))

        self.wm_force_var = ctk.BooleanVar(value=bool(self.config_data.get("force_reprocess", False)))
        ctk.CTkSwitch(
            toggles, text="Force Re-stamp Already Watermarked Files", variable=self.wm_force_var,
            progress_color=THEME["primary"], text_color=THEME["text"], font=ctk.CTkFont(size=12),
        ).pack(anchor="w", padx=14, pady=(5, 10))

        # Step 2: Apply Watermark (+ optional native Photo Viewer preview for 1st image)
        self._section_label(card, "STEP 2 — APPLY WATERMARK")
        run_row = ctk.CTkFrame(card, fg_color="transparent")
        run_row.pack(fill="x", padx=20, pady=(0, 6))

        self.wm_test_btn = ctk.CTkButton(
            run_row, text="Preview 1st Image", width=155, height=38, corner_radius=10,
            border_color=THEME["border"], border_width=1,
            font=ctk.CTkFont(size=13, weight="bold"), command=self._wm_preview_in_viewer,
        )
        self.wm_test_btn.pack(side="left", padx=(0, 8))
        self._set_btn_state(self.wm_test_btn, False, "surface")

        self.wm_run_btn = ctk.CTkButton(
            run_row, text="Apply Watermark", height=38, corner_radius=10,
            font=ctk.CTkFont(size=14, weight="bold"), command=self._wm_start,
        )
        self.wm_run_btn.pack(side="left", expand=True, fill="x")
        self._set_btn_state(self.wm_run_btn, False, "primary")

        self.wm_cancel_btn = ctk.CTkButton(
            run_row, text="Cancel", width=80, height=38, corner_radius=10,
            fg_color=THEME["danger"], hover_color=THEME["danger_hover"], text_color="#FFFFFF",
            font=ctk.CTkFont(size=13, weight="bold"), command=self._cancel_active_batch,
        )

        self.wm_progress = ctk.CTkProgressBar(card, progress_color=THEME["primary"], fg_color=THEME["surface"], height=9)
        self.wm_progress.set(0)
        self.wm_progress.pack(fill="x", padx=20, pady=(2, 4))

        self.wm_progress_lbl = ctk.CTkLabel(card, text="Import images to begin.", font=ctk.CTkFont(size=12), text_color=THEME["muted"])
        self.wm_progress_lbl.pack(anchor="w", padx=20, pady=(0, 6))

        # Step 3: Export
        self._section_label(card, "STEP 3 — EXPORT")
        exp_row = ctk.CTkFrame(card, fg_color="transparent")
        exp_row.pack(fill="x", padx=20, pady=(0, 18))

        self.wm_export_btn = ctk.CTkButton(
            exp_row, text="Export Watermarked Images", height=38, corner_radius=10,
            font=ctk.CTkFont(size=14, weight="bold"), command=self._wm_export,
        )
        self.wm_export_btn.pack(side="left", expand=True, fill="x", padx=(0, 8))
        self._set_btn_state(self.wm_export_btn, False, "mint")

        self.wm_open_btn = ctk.CTkButton(
            exp_row, text="Open Folder", width=112, height=38, corner_radius=10,
            border_color=THEME["border"], border_width=1,
            command=lambda: self.wm_last_export and open_folder_in_explorer(self.wm_last_export),
        )
        self.wm_open_btn.pack(side="left")
        self._set_btn_state(self.wm_open_btn, False, "surface")

    def _sync_wm_mode_controls(self) -> None:
        mode = self.wm_mode_var.get()
        show_pos = mode in {"9-Grid Position", "PNG Logo"}
        show_logo = mode == "PNG Logo"

        self.wm_pos_row.pack_forget()
        self.wm_logo_row.pack_forget()
        self.wm_dynamic_frame.pack_forget()

        if show_pos or show_logo:
            self.wm_dynamic_frame.pack(fill="x", padx=20, pady=(0, 6), after=self.wm_top_inputs)
            if show_pos:
                self.wm_pos_row.pack(fill="x")
            if show_logo:
                self.wm_logo_row.pack(fill="x")

    def _collect_live_config(self) -> dict:
        cfg = self.config_data.copy()
        cfg.update(
            {
                "watermark_text": self.wm_text_var.get().strip(),
                "watermark_mode": self.wm_mode_var.get(),
                "grid_position": self.wm_pos_var.get(),
                "logo_path": self.wm_logo_var.get().strip(),
                "convert_target_format": self.conv_target_var.get(),
                "watermark_opacity_percent": int(self.wm_opacity_var.get()),
                "image_blur_percent": int(self.wm_blur_var.get()),
                "image_brightness_percent": int(self.wm_bright_var.get()),
                "enable_protection_bars": bool(self.wm_bars_var.get()),
                "bar_count": int(self.wm_bar_count_var.get()),
                "bar_opacity_percent": int(self.wm_bar_veil_var.get()),
                "bar_frosted_blur_percent": int(self.wm_bar_frost_var.get()),
                "auto_contrast": bool(self.wm_auto_contrast_var.get()),
                "strip_metadata_on_watermark": False,
                "force_reprocess": bool(self.wm_force_var.get()),
            }
        )
        self.config_data = cfg
        return cfg

    def _wm_import_files(self) -> None:
        paths = filedialog.askopenfilenames(
            title="Select Images to Watermark",
            filetypes=[("Supported Images", "*.png *.jpg *.jpeg *.webp")],
        )
        if paths:
            self._wm_load_paths([Path(p) for p in paths])

    def _wm_import_folder(self) -> None:
        folder = filedialog.askdirectory(title="Select Folder of Images")
        if folder:
            candidates = sorted(p for p in Path(folder).iterdir() if p.is_file() and p.suffix.lower() in SUPPORTED_EXTS)
            self._wm_load_paths(candidates)

    def _wm_load_paths(self, raw_paths: list[Path]) -> None:
        fmt_counts, records = inspect_image_batch(raw_paths)
        if not records:
            messagebox.showwarning(APP_NAME, "No readable PNG, JPG, or WebP images were found.")
            return

        max_cap = int(self.config_data.get("max_batch_size", 100))
        if len(records) > max_cap:
            messagebox.showinfo(APP_NAME, f"Selected {len(records)} images — loading the first {max_cap} (configurable in config.json).")
            records = records[:max_cap]
            fmt_counts, records = inspect_image_batch([r["path"] for r in records])

        self.wm_records = records
        self.wm_staged = []
        self._reset_sub_staging("watermark")

        fmt_summary = ", ".join(f"{cnt} {fmt}" for fmt, cnt in fmt_counts.items())
        noun = "image" if len(records) == 1 else "images"
        self.wm_status_pill.configure(
            text=f"{len(records)} {noun} ready  •  Detected: {fmt_summary}",
            fg_color=THEME["mint"], text_color=THEME["text"],
        )

        self._clear_container(self.wm_queue_box)
        for idx, rec in enumerate(records, start=1):
            row = ctk.CTkFrame(self.wm_queue_box, fg_color=THEME["card"], corner_radius=8)
            row.pack(fill="x", padx=4, pady=2)
            ctk.CTkLabel(
                row, text=f"{idx}.  {rec['path'].name}", font=ctk.CTkFont(size=12), text_color=THEME["text"], anchor="w"
            ).pack(side="left", padx=10, pady=4, expand=True, fill="x")
            ctk.CTkLabel(
                row, text=f"{rec['width']}×{rec['height']} px", font=ctk.CTkFont(size=11), text_color=THEME["muted"]
            ).pack(side="left", padx=(0, 8))
            ctk.CTkLabel(
                row, text=f" {rec['format']} ", fg_color=THEME["surface"], text_color=THEME["primary"],
                corner_radius=6, font=ctk.CTkFont(size=11, weight="bold"),
            ).pack(side="right", padx=10, pady=4)

        self._set_btn_state(self.wm_test_btn, True, "surface")
        self._set_btn_state(self.wm_run_btn, True, "primary")
        self._set_btn_state(self.wm_export_btn, False, "mint")
        self.wm_progress.set(0)
        self.wm_progress_lbl.configure(text="Click Preview 1st Image to check your look, or Apply Watermark directly.")

    def _wm_clear(self) -> None:
        if self.is_processing:
            return
        self.wm_records = []
        self.wm_staged = []
        self._reset_sub_staging("watermark")
        max_cap = int(self.config_data.get("max_batch_size", 100))
        self.wm_status_pill.configure(
            text=f"No images imported yet  •  Max {max_cap} per batch",
            fg_color=THEME["surface"], text_color=THEME["muted"],
        )
        self._render_empty_queue_note(self.wm_queue_box, "Imported images will be listed here (original files stay untouched).")
        self._set_btn_state(self.wm_test_btn, False, "surface")
        self._set_btn_state(self.wm_run_btn, False, "primary")
        self._set_btn_state(self.wm_export_btn, False, "mint")
        self.wm_progress.set(0)
        self.wm_progress_lbl.configure(text="Import images to begin.")

    def _wm_pick_logo(self) -> None:
        path = filedialog.askopenfilename(title="Choose Transparent PNG Logo", filetypes=[("PNG Images", "*.png")])
        if path:
            self.wm_logo_var.set(path)
            self.wm_logo_status.configure(text=Path(path).name)

    def _wm_preview_in_viewer(self) -> None:
        """
        Renders the 1st imported image into a temporary PNG and opens it in the
        laptop's native Photos app (full quality, zoomable, zero GUI glitches).
        """
        if not self.wm_records or self.is_processing:
            return

        cfg = self._collect_live_config()
        if cfg["watermark_mode"] == "PNG Logo" and not Path(cfg["logo_path"]).is_file():
            messagebox.showwarning(APP_NAME, "Please select a valid PNG logo file first.")
            return

        src_path = self.wm_records[0]["path"]
        try:
            self.wm_progress_lbl.configure(text=f"Generating preview for {src_path.name}...")
            self.update_idletasks()

            with Image.open(src_path) as raw:
                oriented = safe_transpose(raw)
                protected_img, contrast_used = apply_protection_pipeline(oriented, cfg)

            preview_file = self.staging_root / "prooflab_quick_preview.png"
            save_image_clean(protected_img, preview_file, "PNG", strip_metadata=True, embed_tag=False)
            open_folder_in_explorer(preview_file)

            self.wm_progress_lbl.configure(text=f"Opened preview in Photos ({src_path.name} • Tone: {contrast_used}).")
            print(f"[PREVIEW] Opened {src_path.name} in native viewer ({contrast_used}).")
        except Exception as exc:
            print(f"[PREVIEW ERROR] {src_path.name}: {exc}")
            self.wm_progress_lbl.configure(text=f"Preview failed on {src_path.name}.")
            messagebox.showerror(APP_NAME, f"Could not generate preview for {src_path.name}:\n\n{exc}")

    def _wm_start(self) -> None:
        if not self.wm_records or self.is_processing:
            return
        cfg = self._collect_live_config()
        if cfg["watermark_mode"] == "PNG Logo" and not Path(cfg["logo_path"]).is_file():
            messagebox.showwarning(APP_NAME, "Please select a valid PNG logo file first.")
            return

        save_config(self.config_path, cfg)
        staging = self._reset_sub_staging("watermark")
        self.wm_staged = []
        self.cancel_event.clear()
        self.is_processing = True

        self.wm_run_btn.configure(text="Processing...")
        self._set_btn_state(self.wm_run_btn, False, "primary")
        self._set_btn_state(self.wm_test_btn, False, "surface")
        self.wm_import_files_btn.configure(state="disabled")
        self.wm_import_folder_btn.configure(state="disabled")
        self.wm_clear_btn.configure(state="disabled")
        self._set_btn_state(self.wm_export_btn, False, "mint")
        self.wm_cancel_btn.pack(side="left", padx=(8, 0))
        self.wm_progress.set(0)
        self.wm_progress_lbl.configure(text="Running watermark engine... watch VS Code terminal for live logs.")

        files = [r["path"] for r in self.wm_records]

        def worker():
            def on_prog(cur, tot, fname, st):
                self.after(0, lambda: (self.wm_progress.set(cur / max(1, tot)), self.wm_progress_lbl.configure(text=f"Processing {cur}/{tot} — {fname} ({st})")))
            res = process_watermark_batch(files, staging, cfg, self.cancel_event, on_prog)
            self.after(0, lambda: self._wm_finish(res))

        threading.Thread(target=worker, daemon=True).start()

    def _wm_finish(self, res: dict) -> None:
        self.is_processing = False
        self.wm_staged = res["staged_files"]
        self.wm_cancel_btn.pack_forget()
        self.wm_run_btn.configure(text="Apply Watermark")
        self._set_btn_state(self.wm_run_btn, True, "primary")
        self._set_btn_state(self.wm_test_btn, True, "surface")
        self.wm_import_files_btn.configure(state="normal")
        self.wm_import_folder_btn.configure(state="normal")
        self.wm_clear_btn.configure(state="normal")

        p, s, f, t = res["processed"], res["skipped"], res["failed"], res["elapsed"]
        if res["cancelled"]:
            self.wm_progress_lbl.configure(text=f"Cancelled — Watermarked: {p} | Skipped: {s} ({t:.1f}s)")
        else:
            self.wm_progress.set(1.0)
            self.wm_progress_lbl.configure(text=f"Done in {t:.1f}s — Watermarked: {p} | Skipped: {s} | Failed: {f}")

        if self.wm_staged:
            self._set_btn_state(self.wm_export_btn, True, "mint")
        elif s > 0 and p == 0:
            messagebox.showinfo(
                APP_NAME,
                f"All {s} file(s) are already watermarked by {APP_NAME}!\n\n"
                "Skipped to prevent double-watermarking. Enable 'Force Re-stamp' to re-process them.",
            )

    def _wm_export(self) -> None:
        dest = self._export_staged_files(self.wm_staged, "Choose Folder to Export Watermarked Images")
        if dest:
            self.wm_last_export = dest
            self._set_btn_state(self.wm_open_btn, True, "surface")

    # =======================================================================
    # TAB 2: FORMAT CONVERTER
    # =======================================================================
    def _build_converter_tab(self) -> None:
        tab = ctk.CTkFrame(self.workspace_host, fg_color="transparent")
        self.tab_frames["converter"] = tab

        card = ctk.CTkFrame(tab, fg_color=THEME["card"], border_color=THEME["border"], border_width=1, corner_radius=16)
        card.pack(fill="both", expand=True, padx=24, pady=2)

        head = ctk.CTkFrame(card, fg_color="transparent")
        head.pack(fill="x", padx=20, pady=(16, 4))

        ctk.CTkLabel(
            head, text="BATCH FORMAT CONVERTER",
            font=ctk.CTkFont(size=15, weight="bold"), text_color=THEME["primary"],
        ).pack(anchor="w")
        ctk.CTkLabel(
            head,
            text="Convert 1–100 images cleanly between PNG, JPG, and WebP locally — zero watermarks, zero blur.",
            font=ctk.CTkFont(size=12), text_color=THEME["muted"],
        ).pack(anchor="w", pady=(2, 0))

        # Step 1: Import + Queue
        self._section_label(card, "STEP 1 — IMPORT IMAGES")
        btn_row = ctk.CTkFrame(card, fg_color="transparent")
        btn_row.pack(fill="x", padx=20, pady=(0, 8))

        self.conv_import_files_btn = ctk.CTkButton(
            btn_row, text="Import Images", height=36, corner_radius=10,
            fg_color=THEME["primary"], hover_color=THEME["primary_hover"], text_color="#FFFFFF",
            font=ctk.CTkFont(size=13, weight="bold"), command=self._conv_import_files,
        )
        self.conv_import_files_btn.pack(side="left", expand=True, fill="x", padx=(0, 8))

        self.conv_import_folder_btn = ctk.CTkButton(
            btn_row, text="Import Folder", height=36, corner_radius=10,
            fg_color=THEME["surface"], hover_color=THEME["border"], text_color=THEME["primary"],
            border_color=THEME["primary"], border_width=1,
            font=ctk.CTkFont(size=13, weight="bold"), command=self._conv_import_folder,
        )
        self.conv_import_folder_btn.pack(side="left", expand=True, fill="x", padx=(0, 8))

        self.conv_clear_btn = ctk.CTkButton(
            btn_row, text="Clear", width=72, height=36, corner_radius=10,
            fg_color=THEME["surface"], hover_color=THEME["border"], text_color=THEME["muted"],
            command=self._conv_clear,
        )
        self.conv_clear_btn.pack(side="left")

        max_cap = int(self.config_data.get("max_batch_size", 100))
        self.conv_status_pill = ctk.CTkLabel(
            card, text=f"No images imported yet  •  Max {max_cap} per batch",
            fg_color=THEME["surface"], text_color=THEME["muted"], corner_radius=10, height=30,
            font=ctk.CTkFont(size=12),
        )
        self.conv_status_pill.pack(fill="x", padx=20, pady=(0, 8))

        self.conv_queue_box = ctk.CTkScrollableFrame(
            card, fg_color=THEME["surface"], border_color=THEME["border"], border_width=1, corner_radius=12, height=160
        )
        self.conv_queue_box.pack(fill="both", expand=True, padx=20, pady=(0, 8))
        self._render_empty_queue_note(self.conv_queue_box, "Imported images and their detected formats (PNG / JPG / WebP) will appear here.")

        # Step 2: Custom Pill Format Selector (Purple bg -> crisp WHITE text)
        self._section_label(card, "STEP 2 — CHOOSE OUTPUT FORMAT & CONVERT")
        fmt_row = ctk.CTkFrame(card, fg_color="transparent")
        fmt_row.pack(fill="x", padx=20, pady=(0, 8))

        self.conv_target_var = ctk.StringVar(value=str(self.config_data.get("convert_target_format", "PNG")))
        fmt_pill = ctk.CTkFrame(
            fmt_row, fg_color=THEME["surface"], border_color=THEME["border"], border_width=1, corner_radius=10
        )
        fmt_pill.pack(side="left", padx=(0, 12))

        self.conv_fmt_buttons = {}
        for fmt in CONVERT_TARGET_FORMATS:
            btn = ctk.CTkButton(
                fmt_pill,
                text=fmt,
                width=68,
                height=32,
                corner_radius=8,
                font=ctk.CTkFont(size=13, weight="bold"),
                command=lambda f=fmt: self._conv_select_format(f),
            )
            btn.pack(side="left", padx=3, pady=3)
            self.conv_fmt_buttons[fmt] = btn

        self._conv_select_format(self.conv_target_var.get())

        self.conv_run_btn = ctk.CTkButton(
            fmt_row, text="Convert Batch", height=38, corner_radius=10,
            font=ctk.CTkFont(size=14, weight="bold"), command=self._conv_start,
        )
        self.conv_run_btn.pack(side="left", expand=True, fill="x")
        self._set_btn_state(self.conv_run_btn, False, "primary")

        self.conv_cancel_btn = ctk.CTkButton(
            fmt_row, text="Cancel", width=80, height=38, corner_radius=10,
            fg_color=THEME["danger"], hover_color=THEME["danger_hover"], text_color="#FFFFFF",
            font=ctk.CTkFont(size=13, weight="bold"), command=self._cancel_active_batch,
        )

        ctk.CTkLabel(
            card,
            text="Note: Transparent PNGs are automatically flattened onto a clean white background when converting to JPG.",
            font=ctk.CTkFont(size=11), text_color=THEME["muted"],
        ).pack(anchor="w", padx=20, pady=(0, 6))

        self.conv_progress = ctk.CTkProgressBar(card, progress_color=THEME["primary"], fg_color=THEME["surface"], height=9)
        self.conv_progress.set(0)
        self.conv_progress.pack(fill="x", padx=20, pady=(0, 4))

        self.conv_progress_lbl = ctk.CTkLabel(card, text="Import images and choose a target format.", font=ctk.CTkFont(size=12), text_color=THEME["muted"])
        self.conv_progress_lbl.pack(anchor="w", padx=20, pady=(0, 6))

        # Step 3: Export
        exp_row = ctk.CTkFrame(card, fg_color="transparent")
        exp_row.pack(fill="x", padx=20, pady=(4, 16))

        self.conv_export_btn = ctk.CTkButton(
            exp_row, text="Export Converted Images", height=38, corner_radius=10,
            font=ctk.CTkFont(size=14, weight="bold"), command=self._conv_export,
        )
        self.conv_export_btn.pack(side="left", expand=True, fill="x", padx=(0, 8))
        self._set_btn_state(self.conv_export_btn, False, "mint")

        self.conv_open_btn = ctk.CTkButton(
            exp_row, text="Open Folder", width=112, height=38, corner_radius=10,
            border_color=THEME["border"], border_width=1,
            command=lambda: self.conv_last_export and open_folder_in_explorer(self.conv_last_export),
        )
        self.conv_open_btn.pack(side="left")
        self._set_btn_state(self.conv_open_btn, False, "surface")

    def _conv_select_format(self, selected_fmt: str) -> None:
        if selected_fmt not in self.conv_fmt_buttons:
            selected_fmt = CONVERT_TARGET_FORMATS[0]
        self.conv_target_var.set(selected_fmt)
        for fmt, btn in self.conv_fmt_buttons.items():
            if fmt == selected_fmt:
                btn.configure(fg_color=THEME["primary"], hover_color=THEME["primary_hover"], text_color="#FFFFFF")
            else:
                btn.configure(fg_color="transparent", hover_color=THEME["border"], text_color=THEME["text"])

    def _conv_import_files(self) -> None:
        paths = filedialog.askopenfilenames(title="Select Images to Convert", filetypes=[("Supported Images", "*.png *.jpg *.jpeg *.webp")])
        if paths:
            self._conv_load_paths([Path(p) for p in paths])

    def _conv_import_folder(self) -> None:
        folder = filedialog.askdirectory(title="Select Folder to Convert")
        if folder:
            candidates = sorted(p for p in Path(folder).iterdir() if p.is_file() and p.suffix.lower() in SUPPORTED_EXTS)
            self._conv_load_paths(candidates)

    def _conv_load_paths(self, raw_paths: list[Path]) -> None:
        fmt_counts, records = inspect_image_batch(raw_paths)
        if not records:
            messagebox.showwarning(APP_NAME, "No readable PNG, JPG, or WebP images were found.")
            return

        max_cap = int(self.config_data.get("max_batch_size", 100))
        if len(records) > max_cap:
            messagebox.showinfo(APP_NAME, f"Selected {len(records)} images — loading the first {max_cap} (configurable in config.json).")
            records = records[:max_cap]
            fmt_counts, records = inspect_image_batch([r["path"] for r in records])

        self.conv_records = records
        self.conv_staged = []
        self._reset_sub_staging("converter")

        fmt_summary = ", ".join(f"{cnt} {fmt}" for fmt, cnt in fmt_counts.items())
        noun = "image" if len(records) == 1 else "images"
        self.conv_status_pill.configure(
            text=f"{len(records)} {noun} ready  •  Detected: {fmt_summary}",
            fg_color=THEME["mint"], text_color=THEME["text"],
        )

        self._clear_container(self.conv_queue_box)
        for idx, rec in enumerate(records, start=1):
            row = ctk.CTkFrame(self.conv_queue_box, fg_color=THEME["card"], corner_radius=8)
            row.pack(fill="x", padx=4, pady=3)
            ctk.CTkLabel(
                row, text=f"{idx}.  {rec['path'].name}", font=ctk.CTkFont(size=12), text_color=THEME["text"], anchor="w"
            ).pack(side="left", padx=10, pady=6, expand=True, fill="x")
            ctk.CTkLabel(
                row, text=f"{rec['width']}×{rec['height']} px", font=ctk.CTkFont(size=11), text_color=THEME["muted"]
            ).pack(side="left", padx=(0, 8))
            ctk.CTkLabel(
                row, text=f" {rec['format']} ", fg_color=THEME["surface"], text_color=THEME["primary"],
                corner_radius=6, font=ctk.CTkFont(size=11, weight="bold"),
            ).pack(side="right", padx=10, pady=5)

        self._set_btn_state(self.conv_run_btn, True, "primary")
        self._set_btn_state(self.conv_export_btn, False, "mint")
        self.conv_progress.set(0)
        self.conv_progress_lbl.configure(text="Pick your target format below and click Convert Batch.")

    def _conv_clear(self) -> None:
        if self.is_processing:
            return
        self.conv_records = []
        self.conv_staged = []
        self._reset_sub_staging("converter")
        max_cap = int(self.config_data.get("max_batch_size", 100))
        self.conv_status_pill.configure(
            text=f"No images imported yet  •  Max {max_cap} per batch",
            fg_color=THEME["surface"], text_color=THEME["muted"],
        )
        self._render_empty_queue_note(self.conv_queue_box, "Imported images and their detected formats (PNG / JPG / WebP) will appear here.")
        self._set_btn_state(self.conv_run_btn, False, "primary")
        self._set_btn_state(self.conv_export_btn, False, "mint")
        self.conv_progress.set(0)
        self.conv_progress_lbl.configure(text="Import images and choose a target format.")

    def _conv_start(self) -> None:
        if not self.conv_records or self.is_processing:
            return

        target_fmt = self.conv_target_var.get()
        save_config(self.config_path, self._collect_live_config())
        staging = self._reset_sub_staging("converter")
        self.conv_staged = []
        self.cancel_event.clear()
        self.is_processing = True

        self.conv_run_btn.configure(text="Converting...")
        self._set_btn_state(self.conv_run_btn, False, "primary")
        self.conv_import_files_btn.configure(state="disabled")
        self.conv_import_folder_btn.configure(state="disabled")
        self.conv_clear_btn.configure(state="disabled")
        self._set_btn_state(self.conv_export_btn, False, "mint")
        self.conv_cancel_btn.pack(side="left", padx=(8, 0))
        self.conv_progress.set(0)
        self.conv_progress_lbl.configure(text=f"Converting batch to {target_fmt}...")

        files = [r["path"] for r in self.conv_records]

        def worker():
            def on_prog(cur, tot, fname, st):
                self.after(0, lambda: (self.conv_progress.set(cur / max(1, tot)), self.conv_progress_lbl.configure(text=f"Converting {cur}/{tot} — {fname}")))
            res = process_format_conversion_batch(files, staging, target_fmt, self.cancel_event, on_prog)
            self.after(0, lambda: self._conv_finish(res, target_fmt))

        threading.Thread(target=worker, daemon=True).start()

    def _conv_finish(self, res: dict, target_fmt: str) -> None:
        self.is_processing = False
        self.conv_staged = res["staged_files"]
        self.conv_cancel_btn.pack_forget()
        self.conv_run_btn.configure(text="Convert Batch")
        self._set_btn_state(self.conv_run_btn, True, "primary")
        self.conv_import_files_btn.configure(state="normal")
        self.conv_import_folder_btn.configure(state="normal")
        self.conv_clear_btn.configure(state="normal")

        p, f, t = res["processed"], res["failed"], res["elapsed"]
        if res["cancelled"]:
            self.conv_progress_lbl.configure(text=f"Cancelled — Converted: {p} ({t:.1f}s)")
        else:
            self.conv_progress.set(1.0)
            self.conv_progress_lbl.configure(text=f"Done in {t:.1f}s — Converted {p} image(s) to {target_fmt} | Failed: {f}")

        if self.conv_staged:
            self._set_btn_state(self.conv_export_btn, True, "mint")

    def _conv_export(self) -> None:
        dest = self._export_staged_files(self.conv_staged, "Choose Folder to Export Converted Images")
        if dest:
            self.conv_last_export = dest
            self._set_btn_state(self.conv_open_btn, True, "surface")

    # =======================================================================
    # TAB 3: EXIF CLEANER
    # =======================================================================
    def _build_exif_tab(self) -> None:
        tab = ctk.CTkFrame(self.workspace_host, fg_color="transparent")
        self.tab_frames["exif"] = tab

        card = ctk.CTkFrame(tab, fg_color=THEME["card"], border_color=THEME["border"], border_width=1, corner_radius=16)
        card.pack(fill="both", expand=True, padx=24, pady=2)

        head = ctk.CTkFrame(card, fg_color="transparent")
        head.pack(fill="x", padx=20, pady=(16, 4))

        ctk.CTkLabel(
            head, text="EXIF & PRIVACY METADATA CLEANER",
            font=ctk.CTkFont(size=15, weight="bold"), text_color=THEME["primary"],
        ).pack(anchor="w")
        ctk.CTkLabel(
            head,
            text="Scan photos for hidden GPS coordinates, camera models & timestamps, and scrub them offline without altering image quality.",
            font=ctk.CTkFont(size=12), text_color=THEME["muted"],
        ).pack(anchor="w", pady=(2, 0))

        # Step 1: Import & Scan
        self._section_label(card, "STEP 1 — IMPORT PHOTOS TO SCAN")
        btn_row = ctk.CTkFrame(card, fg_color="transparent")
        btn_row.pack(fill="x", padx=20, pady=(0, 8))

        self.exif_import_files_btn = ctk.CTkButton(
            btn_row, text="Import Photos", height=36, corner_radius=10,
            fg_color=THEME["primary"], hover_color=THEME["primary_hover"], text_color="#FFFFFF",
            font=ctk.CTkFont(size=13, weight="bold"), command=self._exif_import_files,
        )
        self.exif_import_files_btn.pack(side="left", expand=True, fill="x", padx=(0, 8))

        self.exif_import_folder_btn = ctk.CTkButton(
            btn_row, text="Import Folder", height=36, corner_radius=10,
            fg_color=THEME["surface"], hover_color=THEME["border"], text_color=THEME["primary"],
            border_color=THEME["primary"], border_width=1,
            font=ctk.CTkFont(size=13, weight="bold"), command=self._exif_import_folder,
        )
        self.exif_import_folder_btn.pack(side="left", expand=True, fill="x", padx=(0, 8))

        self.exif_clear_btn = ctk.CTkButton(
            btn_row, text="Clear", width=72, height=36, corner_radius=10,
            fg_color=THEME["surface"], hover_color=THEME["border"], text_color=THEME["muted"],
            command=self._exif_clear,
        )
        self.exif_clear_btn.pack(side="left")

        max_cap = int(self.config_data.get("max_batch_size", 100))
        self.exif_status_pill = ctk.CTkLabel(
            card, text=f"No photos scanned yet  •  Max {max_cap} per batch",
            fg_color=THEME["surface"], text_color=THEME["muted"], corner_radius=10, height=30,
            font=ctk.CTkFont(size=12),
        )
        self.exif_status_pill.pack(fill="x", padx=20, pady=(0, 8))

        self.exif_audit_box = ctk.CTkScrollableFrame(
            card, fg_color=THEME["surface"], border_color=THEME["border"], border_width=1, corner_radius=12, height=160
        )
        self.exif_audit_box.pack(fill="both", expand=True, padx=20, pady=(0, 8))
        self._render_empty_queue_note(self.exif_audit_box, "Import photos to inspect hidden EXIF & GPS metadata before scrubbing.")

        # Step 2: Scrub Metadata
        self._section_label(card, "STEP 2 — STRIP HIDDEN METADATA")
        run_row = ctk.CTkFrame(card, fg_color="transparent")
        run_row.pack(fill="x", padx=20, pady=(0, 6))

        self.exif_run_btn = ctk.CTkButton(
            run_row, text="Strip All Metadata", height=38, corner_radius=10,
            font=ctk.CTkFont(size=14, weight="bold"), command=self._exif_start,
        )
        self.exif_run_btn.pack(side="left", expand=True, fill="x")
        self._set_btn_state(self.exif_run_btn, False, "primary")

        self.exif_cancel_btn = ctk.CTkButton(
            run_row, text="Cancel", width=80, height=38, corner_radius=10,
            fg_color=THEME["danger"], hover_color=THEME["danger_hover"], text_color="#FFFFFF",
            font=ctk.CTkFont(size=13, weight="bold"), command=self._cancel_active_batch,
        )

        ctk.CTkLabel(
            card,
            text="Photos are auto-oriented before EXIF removal so smartphone pictures stay upright and preserve their original format.",
            font=ctk.CTkFont(size=11), text_color=THEME["muted"],
        ).pack(anchor="w", padx=20, pady=(0, 6))

        self.exif_progress = ctk.CTkProgressBar(card, progress_color=THEME["primary"], fg_color=THEME["surface"], height=9)
        self.exif_progress.set(0)
        self.exif_progress.pack(fill="x", padx=20, pady=(0, 4))

        self.exif_progress_lbl = ctk.CTkLabel(card, text="Import photos to scan for hidden metadata.", font=ctk.CTkFont(size=12), text_color=THEME["muted"])
        self.exif_progress_lbl.pack(anchor="w", padx=20, pady=(0, 6))

        # Step 3: Export
        exp_row = ctk.CTkFrame(card, fg_color="transparent")
        exp_row.pack(fill="x", padx=20, pady=(4, 16))

        self.exif_export_btn = ctk.CTkButton(
            exp_row, text="Export Clean Images", height=38, corner_radius=10,
            font=ctk.CTkFont(size=14, weight="bold"), command=self._exif_export,
        )
        self.exif_export_btn.pack(side="left", expand=True, fill="x", padx=(0, 8))
        self._set_btn_state(self.exif_export_btn, False, "mint")

        self.exif_open_btn = ctk.CTkButton(
            exp_row, text="Open Folder", width=112, height=38, corner_radius=10,
            border_color=THEME["border"], border_width=1,
            command=lambda: self.exif_last_export and open_folder_in_explorer(self.exif_last_export),
        )
        self.exif_open_btn.pack(side="left")
        self._set_btn_state(self.exif_open_btn, False, "surface")

    def _exif_import_files(self) -> None:
        paths = filedialog.askopenfilenames(title="Select Photos to Clean", filetypes=[("Supported Images", "*.png *.jpg *.jpeg *.webp")])
        if paths:
            self._exif_load_paths([Path(p) for p in paths])

    def _exif_import_folder(self) -> None:
        folder = filedialog.askdirectory(title="Select Folder to Scan")
        if folder:
            candidates = sorted(p for p in Path(folder).iterdir() if p.is_file() and p.suffix.lower() in SUPPORTED_EXTS)
            self._exif_load_paths(candidates)

    def _exif_load_paths(self, raw_paths: list[Path]) -> None:
        records = inspect_metadata_batch(raw_paths)
        if not records:
            messagebox.showwarning(APP_NAME, "No readable PNG, JPG, or WebP images were found.")
            return

        max_cap = int(self.config_data.get("max_batch_size", 100))
        if len(records) > max_cap:
            messagebox.showinfo(APP_NAME, f"Selected {len(records)} images — loading the first {max_cap} (configurable in config.json).")
            records = records[:max_cap]

        self.exif_records = records
        self.exif_staged = []
        self._reset_sub_staging("exif")

        gps_hits = sum(1 for r in records if r["has_gps"])
        meta_hits = sum(1 for r in records if r["risk"] != "clean")
        summary = f"{len(records)} scanned  •  {meta_hits} with metadata"
        if gps_hits > 0:
            summary += f"  •  {gps_hits} with GPS location!"

        self.exif_status_pill.configure(
            text=summary,
            fg_color=THEME["warn_bg"] if gps_hits > 0 else THEME["mint"],
            text_color=THEME["danger"] if gps_hits > 0 else THEME["text"],
        )

        self._clear_container(self.exif_audit_box)
        for idx, rec in enumerate(records, start=1):
            row = ctk.CTkFrame(self.exif_audit_box, fg_color=THEME["card"], corner_radius=8)
            row.pack(fill="x", padx=4, pady=3)

            ctk.CTkLabel(
                row, text=f"{idx}.  {rec['path'].name}", font=ctk.CTkFont(size=12), text_color=THEME["text"], anchor="w"
            ).pack(side="left", padx=10, pady=6, expand=True, fill="x")

            if rec["risk"] == "high":
                badge_bg, badge_fg = THEME["warn_bg"], THEME["danger"]
            elif rec["risk"] == "medium":
                badge_bg, badge_fg = THEME["surface"], THEME["primary"]
            else:
                badge_bg, badge_fg = THEME["mint"], THEME["text"]

            ctk.CTkLabel(
                row, text=f"  {rec['status']}  ", fg_color=badge_bg, text_color=badge_fg,
                corner_radius=6, font=ctk.CTkFont(size=11, weight="bold"),
            ).pack(side="right", padx=10, pady=5)

        self._set_btn_state(self.exif_run_btn, True, "primary")
        self._set_btn_state(self.exif_export_btn, False, "mint")
        self.exif_progress.set(0)
        self.exif_progress_lbl.configure(text="Click Strip All Metadata to create clean local copies.")

    def _exif_clear(self) -> None:
        if self.is_processing:
            return
        self.exif_records = []
        self.exif_staged = []
        self._reset_sub_staging("exif")
        max_cap = int(self.config_data.get("max_batch_size", 100))
        self.exif_status_pill.configure(
            text=f"No photos scanned yet  •  Max {max_cap} per batch",
            fg_color=THEME["surface"], text_color=THEME["muted"],
        )
        self._render_empty_queue_note(self.exif_audit_box, "Import photos to inspect hidden EXIF & GPS metadata before scrubbing.")
        self._set_btn_state(self.exif_run_btn, False, "primary")
        self._set_btn_state(self.exif_export_btn, False, "mint")
        self.exif_progress.set(0)
        self.exif_progress_lbl.configure(text="Import photos to scan for hidden metadata.")

    def _exif_start(self) -> None:
        if not self.exif_records or self.is_processing:
            return

        staging = self._reset_sub_staging("exif")
        self.exif_staged = []
        self.cancel_event.clear()
        self.is_processing = True

        self.exif_run_btn.configure(text="Scrubbing...")
        self._set_btn_state(self.exif_run_btn, False, "primary")
        self.exif_import_files_btn.configure(state="disabled")
        self.exif_import_folder_btn.configure(state="disabled")
        self.exif_clear_btn.configure(state="disabled")
        self._set_btn_state(self.exif_export_btn, False, "mint")
        self.exif_cancel_btn.pack(side="left", padx=(8, 0))
        self.exif_progress.set(0)
        self.exif_progress_lbl.configure(text="Stripping hidden EXIF & GPS metadata...")

        files = [r["path"] for r in self.exif_records]

        def worker():
            def on_prog(cur, tot, fname, st):
                self.after(0, lambda: (self.exif_progress.set(cur / max(1, tot)), self.exif_progress_lbl.configure(text=f"Scrubbing {cur}/{tot} — {fname}")))
            res = process_exif_strip_batch(files, staging, self.cancel_event, on_prog)
            self.after(0, lambda: self._exif_finish(res))

        threading.Thread(target=worker, daemon=True).start()

    def _exif_finish(self, res: dict) -> None:
        self.is_processing = False
        self.exif_staged = res["staged_files"]
        self.exif_cancel_btn.pack_forget()
        self.exif_run_btn.configure(text="Strip All Metadata")
        self._set_btn_state(self.exif_run_btn, True, "primary")
        self.exif_import_files_btn.configure(state="normal")
        self.exif_import_folder_btn.configure(state="normal")
        self.exif_clear_btn.configure(state="normal")

        p, f, t = res["processed"], res["failed"], res["elapsed"]
        if res["cancelled"]:
            self.exif_progress_lbl.configure(text=f"Cancelled — Cleaned: {p} ({t:.1f}s)")
        else:
            self.exif_progress.set(1.0)
            self.exif_progress_lbl.configure(text=f"Done in {t:.1f}s — Cleaned {p} image(s) | Failed: {f}")

        if self.exif_staged:
            self._set_btn_state(self.exif_export_btn, True, "mint")

    def _exif_export(self) -> None:
        dest = self._export_staged_files(self.exif_staged, "Choose Folder to Export Clean Images")
        if dest:
            self.exif_last_export = dest
            self._set_btn_state(self.exif_open_btn, True, "surface")

    # -----------------------------------------------------------------------
    # Shared Queue, Export, Cancel & Feature Guide Helpers
    # -----------------------------------------------------------------------
    def _clear_container(self, container) -> None:
        for child in container.winfo_children():
            child.destroy()

    def _render_empty_queue_note(self, container, text: str) -> None:
        self._clear_container(container)
        ctk.CTkLabel(
            container, text=text, font=ctk.CTkFont(size=12), text_color=THEME["muted"], wraplength=540
        ).pack(pady=28, padx=16)

    def _cancel_active_batch(self) -> None:
        if self.is_processing:
            self.cancel_event.set()


    @staticmethod
    def _sanitize_name(raw: str) -> str:
        """Removes characters disallowed in Windows/macOS folder & file names."""
        import re
        cleaned = re.sub(r'[<>:"/\\|?*]+', "", raw).strip().strip(".")
        return cleaned

    def _ask_batch_export_options(self, sample_file: Path) -> tuple[str, str, str] | None:
        """
        Compact modal shown before saving 2+ files so the user can name a new
        output folder and/or add a filename prefix or suffix.
        Returns (folder_name, prefix, suffix), or None if cancelled.
        """
        default_folders = {
            "watermark": "Watermarked_Images",
            "converter": "Converted_Images",
            "exif": "Clean_Images",
        }
        result: dict[str, tuple[str, str, str] | None] = {"value": None}

        win = ctk.CTkToplevel(self)
        win.title(f"{APP_NAME} — Export & Rename")
        win.geometry("460x370")
        win.resizable(False, False)
        win.configure(fg_color=THEME["bg"])
        win.transient(self)

        card = ctk.CTkFrame(
            win, fg_color=THEME["card"], border_color=THEME["border"], border_width=1, corner_radius=14
        )
        card.pack(fill="both", expand=True, padx=16, pady=16)

        ctk.CTkLabel(
            card, text="EXPORT & RENAME OPTIONS",
            font=ctk.CTkFont(family="Segoe UI", size=14, weight="bold"), text_color=THEME["primary"],
        ).pack(anchor="w", padx=16, pady=(14, 2))

        ctk.CTkLabel(
            card, text="Optional: create a named folder or add a prefix/suffix before saving.",
            font=ctk.CTkFont(family="Segoe UI", size=12), text_color=THEME["muted"],
        ).pack(anchor="w", padx=16, pady=(0, 10))

        # New folder name input
        folder_var = ctk.StringVar(value=default_folders.get(self.active_tab, "ProofLab_Export"))
        ctk.CTkLabel(
            card, text="New Folder Name (leave blank to save directly in chosen folder)",
            font=ctk.CTkFont(size=12, weight="bold"), text_color=THEME["text"],
        ).pack(anchor="w", padx=16, pady=(2, 2))
        ctk.CTkEntry(
            card, textvariable=folder_var, placeholder_text="e.g. Client_Previews",
            fg_color=THEME["surface"], border_color=THEME["border"], text_color=THEME["text"],
            corner_radius=8, height=34,
        ).pack(fill="x", padx=16, pady=(0, 10))

        # Side-by-side Prefix & Suffix inputs
        affix_row = ctk.CTkFrame(card, fg_color="transparent")
        affix_row.pack(fill="x", padx=16, pady=(0, 10))
        affix_row.grid_columnconfigure(0, weight=1)
        affix_row.grid_columnconfigure(1, weight=1)

        prefix_var = ctk.StringVar(value="")
        suffix_var = ctk.StringVar(value="")

        ctk.CTkLabel(affix_row, text="Filename Prefix", font=ctk.CTkFont(size=12, weight="bold"), text_color=THEME["text"]).grid(row=0, column=0, sticky="w", padx=(0, 6))
        ctk.CTkLabel(affix_row, text="Filename Suffix", font=ctk.CTkFont(size=12, weight="bold"), text_color=THEME["text"]).grid(row=0, column=1, sticky="w", padx=(6, 0))

        ctk.CTkEntry(
            affix_row, textvariable=prefix_var, placeholder_text="e.g. wm_",
            fg_color=THEME["surface"], border_color=THEME["border"], text_color=THEME["text"],
            corner_radius=8, height=32,
        ).grid(row=1, column=0, sticky="ew", padx=(0, 6), pady=(2, 0))

        ctk.CTkEntry(
            affix_row, textvariable=suffix_var, placeholder_text="e.g. _clean",
            fg_color=THEME["surface"], border_color=THEME["border"], text_color=THEME["text"],
            corner_radius=8, height=32,
        ).grid(row=1, column=1, sticky="ew", padx=(6, 0), pady=(2, 0))

        # Live path preview pill
        preview_lbl = ctk.CTkLabel(
            card, text="", fg_color=THEME["surface"], text_color=THEME["muted"],
            corner_radius=8, height=32, font=ctk.CTkFont(size=11), anchor="w", padx=10,
        )
        preview_lbl.pack(fill="x", padx=16, pady=(2, 14))

        def update_example(*_) -> None:
            f_name = self._sanitize_name(folder_var.get())
            pre = self._sanitize_name(prefix_var.get())
            suf = self._sanitize_name(suffix_var.get())
            example_file = f"{pre}{sample_file.stem}{suf}{sample_file.suffix}"
            example_path = f"{f_name}/{example_file}" if f_name else example_file
            preview_lbl.configure(text=f"Preview:  .../{example_path}")

        folder_var.trace_add("write", update_example)
        prefix_var.trace_add("write", update_example)
        suffix_var.trace_add("write", update_example)
        update_example()

        # Action buttons
        btn_row = ctk.CTkFrame(card, fg_color="transparent")
        btn_row.pack(fill="x", padx=16, pady=(0, 14))

        def on_confirm() -> None:
            result["value"] = (
                self._sanitize_name(folder_var.get()),
                self._sanitize_name(prefix_var.get()),
                self._sanitize_name(suffix_var.get()),
            )
            win.destroy()

        ctk.CTkButton(
            btn_row, text="Cancel", width=96, height=36, corner_radius=10,
            fg_color=THEME["surface"], hover_color=THEME["border"], text_color=THEME["muted"],
            font=ctk.CTkFont(size=13, weight="bold"), command=win.destroy,
        ).pack(side="left", padx=(0, 8))

        ctk.CTkButton(
            btn_row, text="Choose Folder & Save", height=36, corner_radius=10,
            fg_color=THEME["primary"], hover_color=THEME["primary_hover"], text_color="#FFFFFF",
            font=ctk.CTkFont(size=13, weight="bold"), command=on_confirm,
        ).pack(side="left", expand=True, fill="x")

        win.update_idletasks()
        try:
            win.grab_set()
        except Exception:
            pass
        win.lift()
        win.focus_force()
        self.wait_window(win)
        return result["value"]

    def _export_staged_files(self, staged_files: list[Path], dialog_title: str) -> Path | None:
        existing = [p for p in staged_files if p.exists()]
        if not existing:
            return None

        # Single image -> Native "Save As" dialog so user can rename directly before saving
        if len(existing) == 1:
            src = existing[0]
            ext = src.suffix.lower()
            type_map = {
                ".png": [("PNG Image", "*.png")],
                ".jpg": [("JPEG Image", "*.jpg")],
                ".jpeg": [("JPEG Image", "*.jpeg")],
                ".webp": [("WebP Image", "*.webp")],
            }
            save_path = filedialog.asksaveasfilename(
                title=dialog_title,
                initialfile=src.name,
                defaultextension=ext,
                filetypes=type_map.get(ext, [("All Files", "*.*")]),
            )
            if not save_path:
                return None

            target = Path(save_path)
            # Keep the real format extension even if the user edited the name without typing it
            if target.suffix.lower() != ext:
                target = target.with_suffix(ext)

            shutil.copy2(src, target)
            print(f"[EXPORT] Saved 1 file to: {target}\n")
            messagebox.showinfo(APP_NAME, f"Export complete!\n\nSaved file to:\n{target}")
            return target.parent

        # Multiple images -> Optional new folder name + prefix/suffix modal, then pick destination
        options = self._ask_batch_export_options(existing[0])
        if options is None:
            return None
        folder_name, prefix, suffix = options

        dest_folder = filedialog.askdirectory(title=dialog_title)
        if not dest_folder:
            return None

        dest_dir = Path(dest_folder)
        if folder_name:
            dest_dir = dest_dir / folder_name
            dest_dir.mkdir(parents=True, exist_ok=True)

        count = 0
        for staged in existing:
            new_name = f"{prefix}{staged.stem}{suffix}{staged.suffix}"
            shutil.copy2(staged, dest_dir / new_name)
            count += 1

        print(f"[EXPORT] Saved {count} file(s) to: {dest_dir}\n")
        messagebox.showinfo(APP_NAME, f"Export complete!\n\nSaved {count} file(s) to:\n{dest_dir}")
        return dest_dir




    def _on_open_feature_guide(self) -> None:
        """Opens the plain-English Quick Feature Guide popup covering all 3 tools."""
        if self._help_window is not None and self._help_window.winfo_exists():
            self._help_window.deiconify()
            self._help_window.lift()
            self._help_window.focus_force()
            return

        win = ctk.CTkToplevel(self)
        win.title(f"{APP_NAME} — Quick Feature Guide")
        win.geometry("560x600")
        win.minsize(460, 460)
        win.configure(fg_color=THEME["bg"])
        win.transient(self)
        win.protocol("WM_DELETE_WINDOW", self._close_feature_guide)
        self._help_window = win

        head = ctk.CTkFrame(win, fg_color="transparent")
        head.pack(fill="x", padx=20, pady=(16, 6))
        ctk.CTkLabel(head, text="QUICK FEATURE GUIDE", font=ctk.CTkFont(size=18, weight="bold"), text_color=THEME["primary"]).pack(anchor="w")
        ctk.CTkLabel(head, text="Each tool is separated so you only run what you need — 100% locally.", font=ctk.CTkFont(size=12), text_color=THEME["muted"]).pack(anchor="w")

        scroll = ctk.CTkScrollableFrame(win, fg_color=THEME["bg"], corner_radius=0, scrollbar_button_color=THEME["border"], scrollbar_button_hover_color=THEME["primary"])
        scroll.pack(fill="both", expand=True, padx=14, pady=(4, 8))

        max_cap = int(self.config_data.get("max_batch_size", 100))
        sections = [
            (
                "Tab 1 — Watermark",
                "Visual watermarking studio with 3 stacked layers:\n"
                "• Base Image Blur & Brightness: Softens or tones the base image.\n"
                "• Frosted Anti-Copy Bars: Pick 1–10 horizontal bars. 'Bar Veil Opacity' controls how milky/white each bar looks; 'Bar Frosted Blur' adds extra blur strictly inside each bar to deter edge tracing.\n"
                "• Watermark Overlay: Choose Diagonal + Corner, Center Diagonal, 9-Grid Position, Tiled Diagonal Grid, or a transparent PNG Logo.\n"
                "• Preview 1st Image: Opens a full-resolution test preview directly in your laptop's Photos viewer before running the full batch.\n"
                "• Auto-Contrast & Smart Skip: Automatically switches text between dark/light and skips files ProofLab already stamped.",
            ),
            (
                "Tab 2 — Format Converter",
                "Convert 1–100 images cleanly to PNG, JPG, or WebP without adding watermarks or blur.\n"
                "• Reads real file headers so you see exact original formats before converting.\n"
                "• Transparent PNGs are safely placed onto a clean white background when converting to JPG.",
            ),
            (
                "Tab 3 — EXIF Cleaner",
                "Scans imported photos and flags hidden EXIF tags and GPS location coordinates.\n"
                "• Strips GPS coordinates, camera model, software info, and timestamps locally.\n"
                "• Auto-orients phone photos first so pictures stay upright after EXIF removal.",
            ),
            (
                "Safe Originals & config.json Tip",
                f"Your original files are never overwritten — exports always save fresh copies to a folder you pick. "
                f"You can also edit max_batch_size (currently {max_cap}), bar_thickness_percent, or diagonal_angle inside config.json.",
            ),
        ]

        for title, text in sections:
            box = ctk.CTkFrame(scroll, fg_color=THEME["card"], border_color=THEME["border"], border_width=1, corner_radius=12)
            box.pack(fill="x", padx=4, pady=5)
            ctk.CTkLabel(box, text=title, font=ctk.CTkFont(size=13, weight="bold"), text_color=THEME["primary"], anchor="w").pack(fill="x", padx=14, pady=(10, 4))
            ctk.CTkLabel(box, text=text, font=ctk.CTkFont(size=12), text_color=THEME["text"], justify="left", anchor="w", wraplength=470).pack(fill="x", padx=14, pady=(0, 10))

        ctk.CTkButton(
            win, text="Got It", height=36, corner_radius=10,
            fg_color=THEME["primary"], hover_color=THEME["primary_hover"], text_color="#FFFFFF",
            font=ctk.CTkFont(size=13, weight="bold"), command=self._close_feature_guide,
        ).pack(fill="x", padx=20, pady=(2, 14))

        win.after(60, win.lift)
        win.after(90, win.focus_force)

    def _close_feature_guide(self) -> None:
        if self._help_window is not None and self._help_window.winfo_exists():
            self._help_window.destroy()
        self._help_window = None

    def _cleanup_staging(self) -> None:
        if self.staging_root.exists():
            shutil.rmtree(self.staging_root, ignore_errors=True)

    def _on_close(self) -> None:
        self._close_feature_guide()
        self.cancel_event.set()
        save_config(self.config_path, self._collect_live_config())
        self._cleanup_staging()
        self.destroy()