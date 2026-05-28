"""CanvasView — interactive PDF preview widget.

Features
--------
* Zoom   — scroll wheel (or trackpad pinch via Button-4/5 on Linux)
* Pan    — middle-click drag  OR  right-click drag
* Calibration rect — left-click drag draws a new rect; dragging a corner
  handle adjusts an existing rect; releasing the mouse fires on_rect_changed.

Coordinate systems (see utils/geometry.py for the math):
  canvas px  ← zoom/pan/render_scale →  PDF points  ← MM_PER_PT × SF →  mm
"""

from __future__ import annotations
import tkinter as tk
from PIL import Image, ImageTk

from utils.constants import (
    HANDLE_RADIUS_PX,
    MIN_RECT_SIZE_PT,
    ZOOM_MIN, ZOOM_MAX, ZOOM_STEP,
)
from utils.geometry import canvas_to_pdf, pdf_to_canvas


class CanvasView(tk.Frame):
    """Tkinter Frame containing a Canvas with zoom/pan and calibration rect."""

    def __init__(
        self,
        master: tk.Misc,
        on_rect_changed=None,   # callable(rect_pt | None)
        **kwargs,
    ) -> None:
        super().__init__(master, **kwargs)

        # External callback
        self._on_rect_changed = on_rect_changed

        # Rendered page state
        self._pil_img: Image.Image | None = None
        self._img_tk: ImageTk.PhotoImage | None = None
        self._render_scale: float = 1.0   # pixels per PDF point in pil_img

        # View state
        self._zoom: float = 1.0
        self._pan_x: float = 0.0
        self._pan_y: float = 0.0

        # Calibration rect in PDF points (x0, y0, x1, y1), normalised
        self._rect_pdf: tuple[float, float, float, float] | None = None

        # Drag state
        self._drag_mode: str | None = None   # None | 'pan' | 'new_rect' | 'corner_N'
        self._drag_start: tuple[float, float] = (0.0, 0.0)
        self._pan_start: tuple[float, float] = (0.0, 0.0)
        self._anchor_pdf: tuple[float, float] = (0.0, 0.0)

        # Canvas item ids
        self._canvas_img_id: int | None = None

        # Timer for deferred high-quality redraw after interaction stops
        self._hq_timer: str | None = None

        self._build()

    # ──────────────────────────────────── construction

    def _build(self) -> None:
        self._canvas = tk.Canvas(
            self, bg='#2b2b2b', cursor='crosshair', highlightthickness=0
        )
        self._canvas.pack(fill='both', expand=True)

        # Zoom (scroll wheel)
        self._canvas.bind('<MouseWheel>', self._on_scroll)   # Windows / macOS
        self._canvas.bind('<Button-4>',   self._on_scroll)   # Linux scroll up
        self._canvas.bind('<Button-5>',   self._on_scroll)   # Linux scroll down

        # Pan — middle button
        self._canvas.bind('<Button-2>',        self._on_pan_down)
        self._canvas.bind('<B2-Motion>',       self._on_pan_drag)
        self._canvas.bind('<ButtonRelease-2>', self._on_pan_up)

        # Pan — right button (alternative for trackpads without middle button)
        self._canvas.bind('<Button-3>',        self._on_pan_down)
        self._canvas.bind('<B3-Motion>',       self._on_pan_drag)
        self._canvas.bind('<ButtonRelease-3>', self._on_pan_up)

        # Calibration rect — left button
        self._canvas.bind('<Button-1>',        self._on_left_down)
        self._canvas.bind('<B1-Motion>',       self._on_left_drag)
        self._canvas.bind('<ButtonRelease-1>', self._on_left_up)

        # Cursor feedback — change cursor when hovering over a corner handle
        self._canvas.bind('<Motion>', self._on_motion)

    # ──────────────────────────────────── public API

    def load_page(self, pil_img: Image.Image, render_scale: float) -> None:
        """Display a newly rendered PDF page.  Resets the calibration rect."""
        self._pil_img = pil_img
        self._render_scale = render_scale
        self._rect_pdf = None

        # Fit page to canvas on first display
        self._canvas.update_idletasks()
        cw = self._canvas.winfo_width() or 800
        ch = self._canvas.winfo_height() or 600
        iw, ih = pil_img.size
        fit = min(cw / iw, ch / ih) * 0.92
        self._zoom = fit
        self._pan_x = (cw - iw * fit) / 2.0
        self._pan_y = (ch - ih * fit) / 2.0

        self._redraw_image()
        self._update_overlay()
        if self._on_rect_changed:
            self._on_rect_changed(None)

    def get_rect_pdf(self) -> tuple[float, float, float, float] | None:
        return self._rect_pdf

    def clear_rect(self) -> None:
        self._rect_pdf = None
        self._update_overlay()
        if self._on_rect_changed:
            self._on_rect_changed(None)

    # ──────────────────────────────────── coordinate helpers

    def _c2p(self, cx: float, cy: float) -> tuple[float, float]:
        """Canvas pixel → PDF point."""
        return canvas_to_pdf(cx, cy, self._pan_x, self._pan_y,
                             self._zoom, self._render_scale)

    def _p2c(self, px: float, py: float) -> tuple[float, float]:
        """PDF point → canvas pixel."""
        return pdf_to_canvas(px, py, self._pan_x, self._pan_y,
                             self._zoom, self._render_scale)

    def _handle_positions(self) -> list[tuple[float, float]]:
        """Canvas-pixel positions of the four corner handles (TL TR BL BR)."""
        if self._rect_pdf is None:
            return []
        x0, y0, x1, y1 = self._rect_pdf
        return [self._p2c(x, y) for x, y in [(x0, y0), (x1, y0), (x0, y1), (x1, y1)]]

    # Hit radius is larger than the visual handle so it's easy to grab
    _HIT_RADIUS = 14

    # Directional cursors for the four corners: TL, TR, BL, BR
    _CORNER_CURSORS = ('ul_angle', 'ur_angle', 'll_angle', 'lr_angle')

    def _nearest_corner(self, cx: float, cy: float) -> int | None:
        """Return 0-3 index of the nearest corner handle within hit radius, or None."""
        for i, (hx, hy) in enumerate(self._handle_positions()):
            if abs(cx - hx) <= self._HIT_RADIUS and abs(cy - hy) <= self._HIT_RADIUS:
                return i
        return None

    # ──────────────────────────────────── drawing

    def _redraw_image(self, fast: bool = False) -> None:
        """Render only the visible viewport — output size is bounded by canvas size.

        fast=True  → BILINEAR (instant, used during zoom/pan gestures)
        fast=False → LANCZOS  (sharp,  used when interaction has settled)
        """
        if self._pil_img is None:
            return

        cw = self._canvas.winfo_width() or 800
        ch = self._canvas.winfo_height() or 600
        ow, oh = self._pil_img.size

        # Visible region of the PIL image in PIL-pixel coordinates.
        # canvas_px = pil_px * zoom + pan  →  pil_px = (canvas_px - pan) / zoom
        pil_x0 = max(0,  int(-self._pan_x / self._zoom))
        pil_y0 = max(0,  int(-self._pan_y / self._zoom))
        pil_x1 = min(ow, int((cw - self._pan_x) / self._zoom) + 1)
        pil_y1 = min(oh, int((ch - self._pan_y) / self._zoom) + 1)

        if pil_x0 >= pil_x1 or pil_y0 >= pil_y1:
            # Entire image scrolled off-screen
            if self._canvas_img_id is not None:
                self._canvas.itemconfig(self._canvas_img_id, state='hidden')
            return

        # Crop to the visible strip — this is the key optimisation:
        # the resize target is now canvas-sized, not zoom² × image-sized.
        crop = self._pil_img.crop((pil_x0, pil_y0, pil_x1, pil_y1))

        nw = max(1, round((pil_x1 - pil_x0) * self._zoom))
        nh = max(1, round((pil_y1 - pil_y0) * self._zoom))

        resample = Image.BILINEAR if fast else Image.LANCZOS
        scaled = crop.resize((nw, nh), resample)
        self._img_tk = ImageTk.PhotoImage(scaled)

        # Canvas position of the top-left of the cropped region
        place_x = pil_x0 * self._zoom + self._pan_x
        place_y = pil_y0 * self._zoom + self._pan_y

        if self._canvas_img_id is None:
            self._canvas_img_id = self._canvas.create_image(
                place_x, place_y, anchor='nw', image=self._img_tk
            )
        else:
            self._canvas.itemconfig(self._canvas_img_id, state='normal', image=self._img_tk)
            self._canvas.coords(self._canvas_img_id, place_x, place_y)

    def _update_overlay(self) -> None:
        """Redraw the calibration rect and corner handles on the canvas."""
        self._canvas.delete('calib')

        if self._rect_pdf is None:
            return

        x0, y0, x1, y1 = self._rect_pdf
        cx0, cy0 = self._p2c(x0, y0)
        cx1, cy1 = self._p2c(x1, y1)

        # Dashed red rectangle
        self._canvas.create_rectangle(
            cx0, cy0, cx1, cy1,
            outline='#ff4444', width=2, dash=(6, 3),
            tags='calib',
        )

        # Corner handles — solid squares, big enough to grab easily
        r = HANDLE_RADIUS_PX + 2   # visual radius slightly smaller than hit radius
        for hx, hy in self._handle_positions():
            # Outer filled square (red)
            self._canvas.create_rectangle(
                hx - r, hy - r, hx + r, hy + r,
                fill='#ff4444', outline='white', width=1,
                tags='calib',
            )
            # Small white dot in the centre for visual clarity
            dot = 2
            self._canvas.create_rectangle(
                hx - dot, hy - dot, hx + dot, hy + dot,
                fill='white', outline='', tags='calib',
            )

    # ──────────────────────────────────── scroll / zoom

    def _on_scroll(self, event: tk.Event) -> None:
        if event.num == 4 or getattr(event, 'delta', 0) > 0:
            factor = ZOOM_STEP
        else:
            factor = 1.0 / ZOOM_STEP

        new_zoom = max(ZOOM_MIN, min(ZOOM_MAX, self._zoom * factor))
        actual = new_zoom / self._zoom      # may differ from factor at limits
        cx, cy = float(event.x), float(event.y)

        # Keep the point under the cursor stationary
        self._pan_x = cx - (cx - self._pan_x) * actual
        self._pan_y = cy - (cy - self._pan_y) * actual
        self._zoom = new_zoom

        self._redraw_image(fast=True)   # instant BILINEAR during scroll
        self._update_overlay()
        self._schedule_hq()             # sharp LANCZOS once wheel stops

    # ──────────────────────────────────── pan events

    def _on_pan_down(self, event: tk.Event) -> None:
        self._drag_mode = 'pan'
        self._drag_start = (float(event.x), float(event.y))
        self._pan_start = (self._pan_x, self._pan_y)
        self._canvas.config(cursor='fleur')

    def _on_pan_drag(self, event: tk.Event) -> None:
        if self._drag_mode != 'pan':
            return
        dx = event.x - self._drag_start[0]
        dy = event.y - self._drag_start[1]
        self._pan_x = self._pan_start[0] + dx
        self._pan_y = self._pan_start[1] + dy
        self._redraw_image(fast=True)   # BILINEAR while dragging
        self._update_overlay()

    def _on_pan_up(self, event: tk.Event) -> None:  # noqa: ARG002
        self._drag_mode = None
        self._canvas.config(cursor='crosshair')
        self._schedule_hq()     # switch to LANCZOS once pan stops

    # ──────────────────────────────────── high-quality deferred redraw

    def _schedule_hq(self) -> None:
        """Cancel any pending HQ redraw and schedule a new one in 150 ms."""
        if self._hq_timer is not None:
            self.after_cancel(self._hq_timer)
        self._hq_timer = self.after(150, self._do_hq)

    def _do_hq(self) -> None:
        self._hq_timer = None
        self._redraw_image(fast=False)
        self._update_overlay()

    # ──────────────────────────────────── hover cursor feedback

    def _on_motion(self, event: tk.Event) -> None:
        """Change the cursor to a directional arrow when hovering over a corner handle."""
        if self._drag_mode is not None:
            return  # don't interfere while dragging
        corner = self._nearest_corner(float(event.x), float(event.y))
        if corner is not None:
            self._canvas.config(cursor=self._CORNER_CURSORS[corner])
        else:
            self._canvas.config(cursor='crosshair')

    # ──────────────────────────────────── calibration rect events

    def _on_left_down(self, event: tk.Event) -> None:
        cx, cy = float(event.x), float(event.y)

        # If close to an existing corner → drag that corner
        corner = self._nearest_corner(cx, cy)
        if corner is not None:
            self._drag_mode = f'corner_{corner}'
            self._drag_start = (cx, cy)
            self._canvas.config(cursor=self._CORNER_CURSORS[corner])
            return

        # Otherwise start drawing a brand-new rectangle
        self._drag_mode = 'new_rect'
        self._anchor_pdf = self._c2p(cx, cy)
        # Clear previous rect visually while drawing (callback fires on mouse-up)
        self._rect_pdf = None
        self._update_overlay()

    def _on_left_drag(self, event: tk.Event) -> None:
        cx, cy = float(event.x), float(event.y)

        if self._drag_mode == 'new_rect':
            px, py = self._c2p(cx, cy)
            ax, ay = self._anchor_pdf
            self._rect_pdf = (min(ax, px), min(ay, py), max(ax, px), max(ay, py))
            self._update_overlay()

        elif self._drag_mode and self._drag_mode.startswith('corner_'):
            idx = int(self._drag_mode.split('_')[1])
            px, py = self._c2p(cx, cy)
            x0, y0, x1, y1 = self._rect_pdf  # type: ignore[misc]

            # Each corner owns exactly two edges — move only those.
            # 0=TL(x0,y0)  1=TR(x1,y0)  2=BL(x0,y1)  3=BR(x1,y1)
            if idx == 0:
                x0, y0 = px, py
            elif idx == 1:
                x1, y0 = px, py
            elif idx == 2:
                x0, y1 = px, py
            else:
                x1, y1 = px, py

            # Normalise so the rect is always well-formed (x0<x1, y0<y1)
            self._rect_pdf = (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))
            self._update_overlay()

    def _on_left_up(self, event: tk.Event) -> None:  # noqa: ARG002
        if self._drag_mode == 'new_rect' and self._rect_pdf is not None:
            x0, y0, x1, y1 = self._rect_pdf
            if (x1 - x0) < MIN_RECT_SIZE_PT or (y1 - y0) < MIN_RECT_SIZE_PT:
                # Rect too small (probably a stray click) — discard
                self._rect_pdf = None
                self._update_overlay()

        self._drag_mode = None
        self._canvas.config(cursor='crosshair')

        if self._on_rect_changed:
            self._on_rect_changed(self._rect_pdf)
