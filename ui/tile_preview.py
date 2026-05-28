"""Tile assembly preview window.

Opens after slicing to let the user verify that the tiles line up.

Two display modes toggled by the toolbar switch:
  • Borders hidden (default): each tile is cropped to its useful zone
    (the part kept after cutting) and placed edge-to-edge so the full
    assembled pattern is shown with no gaps or overlaps.

  • Borders shown: the full A4 image of every tile (including the
    waste margins outside the cut lines) is displayed.  Adjacent tiles
    overlap by overlap_mm so the user can see that the content in the
    seam zone matches.  Dashed red lines show where to cut.

In both modes:
  • LMB-drag  — move individual tiles to manually check alignment
  • RMB / MMB — pan the whole canvas
  • Scroll    — zoom
  • ⟳ button  — reset tiles to their default positions

Layout maths (all in "world pixels" at zoom = 1, where 1 px = 1/px_per_mm mm)
────────────────────────────────────────────────────────────────────────────────
  step_w = a4_w - overlap       (unique content per column)
  half_o = overlap / 2          (half-overlap cut from each side)

  Assembled mode — tile (c, r) top-left:
    x = c * step_w_px + (half_o_px if c > 0 else 0)
    y = r * step_h_px + (half_o_px if r > 0 else 0)

  Borders mode — tile (c, r) top-left (full image, cut line at half_o from edge):
    x = c * step_w_px
    y = r * step_h_px

  Total layout extents (same for both modes):
    layout_w = (cols - 1) * step_w_px + a4_w_px
    layout_h = (rows - 1) * step_h_px + a4_h_px
"""

from __future__ import annotations
import io
import tkinter as tk
import customtkinter as ctk
import fitz
from PIL import Image, ImageTk

# Render tiles from the output PDF at this DPI (used as the base "world" scale)
_RENDER_DPI = 96
_PX_PER_MM  = _RENDER_DPI / 25.4   # ≈ 3.78 px/mm

_ZOOM_STEP  = 1.15
_ZOOM_MIN   = 0.06
_ZOOM_MAX   = 10.0


class TilePreviewWindow(ctk.CTkToplevel):
    """Preview window showing sliced tiles in an interactive canvas."""

    def __init__(
        self,
        master,
        pdf_source: str | bytes,
        rows: int,
        cols: int,
        a4_size_mm: tuple[float, float],
        overlap_mm: float,
    ) -> None:
        super().__init__(master)
        self.title(f'Предпросмотр сборки — {rows} ряд × {cols} кол')
        self.geometry('1200x820')
        self.minsize(600, 400)

        self._rows = rows
        self._cols = cols
        self._a4_w_mm, self._a4_h_mm = a4_size_mm
        self._overlap_mm = overlap_mm
        self._half_o_mm  = overlap_mm / 2.0

        # Base pixel sizes at zoom = 1
        self._a4_w_px   = round(self._a4_w_mm   * _PX_PER_MM)
        self._a4_h_px   = round(self._a4_h_mm   * _PX_PER_MM)
        self._step_w_px = round((self._a4_w_mm - overlap_mm) * _PX_PER_MM)
        self._step_h_px = round((self._a4_h_mm - overlap_mm) * _PX_PER_MM)
        self._half_o_px = round(self._half_o_mm  * _PX_PER_MM)

        # View state
        self._show_borders = tk.BooleanVar(value=False)
        self._zoom  = 1.0
        self._pan_x = 40.0
        self._pan_y = 40.0

        # Tile data
        self._n = rows * cols
        self._full_imgs: list[Image.Image] = []

        # Per-tile drag offsets in world px (zoom-independent, added to default pos)
        self._offsets: list[list[float]] = []

        # Keep PhotoImage references alive so Tkinter doesn't GC them
        self._photo_refs: list[ImageTk.PhotoImage | None] = []

        # Drag state
        self._drag_tile: int | None = None
        self._drag_cx0 = self._drag_cy0 = 0.0
        self._drag_ox0 = self._drag_oy0 = 0.0

        # Pan state
        self._pan_active = False
        self._pan_cx0 = self._pan_cy0 = 0.0
        self._pan_px0 = self._pan_py0 = 0.0

        self._hq_timer: str | None = None

        self._build_ui()
        self._load_tiles(pdf_source)

    # ─────────────────────────────────────────── UI construction

    def _build_ui(self) -> None:
        self.grid_rowconfigure(1, weight=1)
        self.grid_columnconfigure(0, weight=1)

        tb = ctk.CTkFrame(self, height=46, corner_radius=0)
        tb.grid(row=0, column=0, sticky='ew')

        ctk.CTkButton(
            tb, text='⟳  Сбросить раскладку', width=170,
            command=self._on_reset,
        ).pack(side='left', padx=(10, 6), pady=8)

        ctk.CTkSwitch(
            tb, text='Показать поля',
            variable=self._show_borders,
            command=self._on_toggle_borders,
            width=130,
        ).pack(side='left', padx=8, pady=8)

        ctk.CTkLabel(
            tb,
            text='ЛКМ — двигать лист  │  ПКМ/СКМ — панорама  │  Колёсико — масштаб',
            text_color='gray', font=ctk.CTkFont(size=11),
        ).pack(side='left', padx=16, pady=8)

        self._canvas = tk.Canvas(self, bg='#2b2b2b', highlightthickness=0)
        self._canvas.grid(row=1, column=0, sticky='nsew')

        # Zoom
        self._canvas.bind('<MouseWheel>', self._on_scroll)
        self._canvas.bind('<Button-4>',   self._on_scroll)
        self._canvas.bind('<Button-5>',   self._on_scroll)

        # Pan (middle + right click)
        for btn in (2, 3):
            self._canvas.bind(f'<Button-{btn}>',        self._on_pan_down)
            self._canvas.bind(f'<B{btn}-Motion>',       self._on_pan_drag)
            self._canvas.bind(f'<ButtonRelease-{btn}>', self._on_pan_up)

        # Tile drag (left click)
        self._canvas.bind('<Button-1>',        self._on_lb_down)
        self._canvas.bind('<B1-Motion>',       self._on_lb_drag)
        self._canvas.bind('<ButtonRelease-1>', self._on_lb_up)

    # ─────────────────────────────────────────── tile loading

    def _load_tiles(self, pdf_source: str | bytes) -> None:
        """Render every page of the sliced PDF into PIL images."""
        if isinstance(pdf_source, (str, bytes)):
            doc = fitz.open(pdf_source) if isinstance(pdf_source, str) \
                else fitz.open(stream=pdf_source, filetype='pdf')
        else:
            doc = fitz.open(pdf_source)
        mat = fitz.Matrix(_RENDER_DPI / 72.0, _RENDER_DPI / 72.0)
        try:
            for i in range(min(doc.page_count, self._n)):
                pix = doc[i].get_pixmap(matrix=mat, alpha=False)
                img = Image.open(io.BytesIO(pix.tobytes('ppm'))).copy()
                self._full_imgs.append(img)
        finally:
            doc.close()

        self._offsets    = [[0.0, 0.0] for _ in self._full_imgs]
        self._photo_refs = [None] * len(self._full_imgs)

        # Fit and draw once the window has settled its geometry
        self.after(80, self._fit_and_draw)

    # ─────────────────────────────────────────── layout / coordinates

    def _default_pos(self, idx: int) -> tuple[float, float]:
        """World-coord top-left for tile idx depending on the current mode."""
        r, c = divmod(idx, self._cols)
        if self._show_borders.get():
            # Full tile; physical origin at (c*step_w, r*step_h)
            return float(c * self._step_w_px), float(r * self._step_h_px)
        else:
            # Cropped tile; position at the global left/top cut line
            x = c * self._step_w_px + (self._half_o_px if c > 0 else 0)
            y = r * self._step_h_px + (self._half_o_px if r > 0 else 0)
            return float(x), float(y)

    def _world_pos(self, idx: int) -> tuple[float, float]:
        dx, dy = self._default_pos(idx)
        return dx + self._offsets[idx][0], dy + self._offsets[idx][1]

    def _to_canvas(self, wx: float, wy: float) -> tuple[float, float]:
        return wx * self._zoom + self._pan_x, wy * self._zoom + self._pan_y

    def _to_world(self, cx: float, cy: float) -> tuple[float, float]:
        return (cx - self._pan_x) / self._zoom, (cy - self._pan_y) / self._zoom

    def _tile_at(self, cx: float, cy: float) -> int | None:
        """Return the topmost tile index under canvas point, or None."""
        wx, wy = self._to_world(cx, cy)
        # Reverse order so the topmost-drawn tile is tested first
        for idx in range(self._n - 1, -1, -1):
            if idx >= len(self._full_imgs):
                continue
            tx, ty = self._world_pos(idx)
            r, c   = divmod(idx, self._cols)
            if self._show_borders.get():
                iw, ih = float(self._a4_w_px), float(self._a4_h_px)
            else:
                lc = self._half_o_px if c > 0              else 0
                rc = self._half_o_px if c < self._cols - 1 else 0
                tc = self._half_o_px if r > 0              else 0
                bc = self._half_o_px if r < self._rows - 1 else 0
                iw = float(self._a4_w_px - lc - rc)
                ih = float(self._a4_h_px - tc - bc)
            if tx <= wx < tx + iw and ty <= wy < ty + ih:
                return idx
        return None

    # ─────────────────────────────────────────── fit / reset

    def _fit_and_draw(self) -> None:
        """Zoom and pan so the full tile grid fits the canvas at 90 %."""
        cw = self._canvas.winfo_width()  or 900
        ch = self._canvas.winfo_height() or 700
        # Both modes span the same physical area
        lw = (self._cols - 1) * self._step_w_px + self._a4_w_px
        lh = (self._rows - 1) * self._step_h_px + self._a4_h_px
        lw = max(lw, 1)
        lh = max(lh, 1)
        self._zoom  = min(cw / lw, ch / lh) * 0.90
        self._pan_x = (cw - lw * self._zoom) / 2.0
        self._pan_y = (ch - lh * self._zoom) / 2.0
        self._redraw()

    def _on_reset(self) -> None:
        self._offsets = [[0.0, 0.0] for _ in self._full_imgs]
        self._redraw()

    # ─────────────────────────────────────────── drawing

    def _tile_img(self, idx: int) -> Image.Image:
        """Return the image to display for tile idx (cropped or full)."""
        if idx >= len(self._full_imgs):
            return Image.new('RGB', (self._a4_w_px, self._a4_h_px), 200)
        r, c = divmod(idx, self._cols)
        img  = self._full_imgs[idx]
        if self._show_borders.get():
            return img
        # Crop to the useful zone (between the two cut lines)
        l  = self._half_o_px if c > 0              else 0
        t  = self._half_o_px if r > 0              else 0
        ri = (self._a4_w_px - self._half_o_px) if c < self._cols - 1 else self._a4_w_px
        bi = (self._a4_h_px - self._half_o_px) if r < self._rows - 1 else self._a4_h_px
        return img.crop((l, t, ri, bi))

    def _redraw(self, fast: bool = False) -> None:
        """Full redraw: delete all canvas items and recreate from scratch."""
        self._canvas.delete('all')
        new_refs: list[ImageTk.PhotoImage | None] = [None] * self._n
        resample = Image.BILINEAR if fast else Image.LANCZOS

        # Draw dragged tile last so it appears on top
        order = list(range(len(self._full_imgs)))
        if self._drag_tile is not None and self._drag_tile < len(order):
            order.remove(self._drag_tile)
            order.append(self._drag_tile)

        for idx in order:
            r, c  = divmod(idx, self._cols)
            wx, wy = self._world_pos(idx)
            cx, cy = self._to_canvas(wx, wy)

            base = self._tile_img(idx)
            nw   = max(1, round(base.width  * self._zoom))
            nh   = max(1, round(base.height * self._zoom))
            scaled = base.resize((nw, nh), resample)

            # Thin border so tiles stand out on the dark background
            self._canvas.create_rectangle(
                cx - 1, cy - 1, cx + nw, cy + nh,
                outline='#444444', width=1,
            )

            ph = ImageTk.PhotoImage(scaled)
            new_refs[idx] = ph
            self._canvas.create_image(cx, cy, anchor='nw', image=ph)

            if self._show_borders.get() and self._overlap_mm > 0:
                self._draw_cut_overlay(r, c, cx, cy, nw, nh)

        self._photo_refs = new_refs

    def _draw_cut_overlay(
        self, r: int, c: int,
        tile_cx: float, tile_cy: float,
        tile_w_px: int, tile_h_px: int,
    ) -> None:
        """Draw the dashed cut lines and shade the waste margins on one tile."""
        ho   = self._half_o_px * self._zoom
        red  = '#ff3333'
        dash = (7, 4)
        lw   = 1.5

        # Cut line x/y positions relative to the tile's canvas origin
        left_x   = ho         if c > 0              else None
        right_x  = tile_w_px - ho if c < self._cols - 1 else None
        top_y    = ho         if r > 0              else None
        bottom_y = tile_h_px - ho if r < self._rows - 1 else None

        # Vertical cut lines
        for lx in (left_x, right_x):
            if lx is not None:
                x = tile_cx + lx
                self._canvas.create_line(
                    x, tile_cy, x, tile_cy + tile_h_px,
                    fill=red, width=lw, dash=dash,
                )

        # Horizontal cut lines
        for ly in (top_y, bottom_y):
            if ly is not None:
                y = tile_cy + ly
                self._canvas.create_line(
                    tile_cx, y, tile_cx + tile_w_px, y,
                    fill=red, width=lw, dash=dash,
                )

        # Shade waste margins with a 50 % stipple so the content is still
        # legible but clearly marked as the part to discard
        gray = '#000000'
        stip = 'gray50'

        def _shade(x0: float, y0: float, x1: float, y1: float) -> None:
            if x1 > x0 and y1 > y0:
                self._canvas.create_rectangle(
                    x0, y0, x1, y1,
                    fill=gray, stipple=stip, outline='',
                )

        lx0 = tile_cx
        ly0 = tile_cy
        lx1 = tile_cx + tile_w_px
        ly1 = tile_cy + tile_h_px

        if left_x   is not None: _shade(lx0,            ly0, lx0 + left_x,   ly1)
        if right_x  is not None: _shade(lx0 + right_x,  ly0, lx1,            ly1)
        if top_y    is not None: _shade(lx0,            ly0, lx1,            ly0 + top_y)
        if bottom_y is not None: _shade(lx0,            ly0 + bottom_y, lx1, ly1)

    # ─────────────────────────────────────────── zoom

    def _on_scroll(self, event: tk.Event) -> None:
        up = event.num == 4 or getattr(event, 'delta', 0) > 0
        factor = _ZOOM_STEP if up else 1.0 / _ZOOM_STEP
        new_z  = max(_ZOOM_MIN, min(_ZOOM_MAX, self._zoom * factor))
        actual = new_z / self._zoom
        cx, cy = float(event.x), float(event.y)
        self._pan_x = cx - (cx - self._pan_x) * actual
        self._pan_y = cy - (cy - self._pan_y) * actual
        self._zoom  = new_z
        self._redraw(fast=True)
        self._schedule_hq()

    # ─────────────────────────────────────────── pan

    def _on_pan_down(self, event: tk.Event) -> None:
        self._pan_active = True
        self._pan_cx0, self._pan_cy0 = float(event.x), float(event.y)
        self._pan_px0, self._pan_py0 = self._pan_x, self._pan_y
        self._canvas.config(cursor='fleur')

    def _on_pan_drag(self, event: tk.Event) -> None:
        if not self._pan_active:
            return
        self._pan_x = self._pan_px0 + event.x - self._pan_cx0
        self._pan_y = self._pan_py0 + event.y - self._pan_cy0
        self._redraw(fast=True)

    def _on_pan_up(self, _event: tk.Event) -> None:
        self._pan_active = False
        self._canvas.config(cursor='')
        self._schedule_hq()

    # ─────────────────────────────────────────── tile drag

    def _on_lb_down(self, event: tk.Event) -> None:
        tile = self._tile_at(float(event.x), float(event.y))
        if tile is None:
            return
        self._drag_tile = tile
        self._drag_cx0, self._drag_cy0 = float(event.x), float(event.y)
        self._drag_ox0 = self._offsets[tile][0]
        self._drag_oy0 = self._offsets[tile][1]
        self._canvas.config(cursor='fleur')

    def _on_lb_drag(self, event: tk.Event) -> None:
        if self._drag_tile is None:
            return
        dcx = (event.x - self._drag_cx0) / self._zoom
        dcy = (event.y - self._drag_cy0) / self._zoom
        self._offsets[self._drag_tile][0] = self._drag_ox0 + dcx
        self._offsets[self._drag_tile][1] = self._drag_oy0 + dcy
        self._redraw(fast=True)

    def _on_lb_up(self, _event: tk.Event) -> None:
        self._drag_tile = None
        self._canvas.config(cursor='')
        self._schedule_hq()

    # ─────────────────────────────────────────── mode toggle

    def _on_toggle_borders(self) -> None:
        self._redraw()

    # ─────────────────────────────────────────── deferred HQ redraw

    def _schedule_hq(self) -> None:
        if self._hq_timer:
            self.after_cancel(self._hq_timer)
        self._hq_timer = self.after(150, self._do_hq)

    def _do_hq(self) -> None:
        self._hq_timer = None
        self._redraw(fast=False)
