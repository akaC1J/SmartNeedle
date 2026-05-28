"""PDF tiling / slicing engine.

Coordinate conventions
----------------------
physical_mm  – millimetres in the "true" physical space after applying
               scale factors (what the user would measure with a ruler)
source_pt    – PDF points in the original source document
output_pt    – PDF points on an A4 output page (standard 72 dpi mapping)

X and Y axes are corrected independently:
  source_x_pt = physical_x_mm * PT_PER_MM / scale_x
  source_y_pt = physical_y_mm * PT_PER_MM / scale_y

This handles printers/scanners that distort axes differently.

Tiling model
------------
The useful content per tile (the "step") is smaller than A4 by the overlap:
    step_w = A4_w - overlap_mm
    step_h = A4_h - overlap_mm

Tile (row r, column c) covers physical content:
    x: [c * step_w,  c * step_w + A4_w]
    y: [r * step_h,  r * step_h + A4_h]

fitz.Page.show_pdf_page() maps the clip onto the full A4 output page while
preserving vector quality.  Areas beyond the source page appear white —
correct for partial last row/column tiles.
"""

from __future__ import annotations
from math import ceil
from typing import Callable
import fitz

from utils.constants import MM_PER_PT, PT_PER_MM, CROP_MARK_ARM_MM


def slice_pdf(
    doc: fitz.Document,
    page_num: int,
    scale_x: float,
    scale_y: float,
    a4_size_mm: tuple[float, float],
    overlap_mm: float,
    output_path: str,
    progress_cb: Callable[[int, int], None] | None = None,
) -> tuple[int, int]:
    """Slice *page_num* of *doc* into A4 tiles and write to *output_path*."""
    out_doc, rows, cols = _build_output_doc(
        doc, page_num, scale_x, scale_y, a4_size_mm, overlap_mm, progress_cb
    )
    try:
        out_doc.save(output_path, garbage=4, deflate=True)
    finally:
        out_doc.close()
    return rows, cols


def slice_to_bytes(
    doc: fitz.Document,
    page_num: int,
    scale_x: float,
    scale_y: float,
    a4_size_mm: tuple[float, float],
    overlap_mm: float,
    progress_cb: Callable[[int, int], None] | None = None,
) -> tuple[bytes, int, int]:
    """Slice into A4 tiles and return raw PDF bytes (no file written)."""
    out_doc, rows, cols = _build_output_doc(
        doc, page_num, scale_x, scale_y, a4_size_mm, overlap_mm, progress_cb
    )
    try:
        data = out_doc.tobytes(garbage=4, deflate=True)
    finally:
        out_doc.close()
    return data, rows, cols


def _build_output_doc(
    doc: fitz.Document,
    page_num: int,
    scale_x: float,
    scale_y: float,
    a4_size_mm: tuple[float, float],
    overlap_mm: float,
    progress_cb: Callable[[int, int], None] | None = None,
) -> tuple[fitz.Document, int, int]:
    if scale_x <= 0 or scale_y <= 0:
        raise ValueError("Scale factors должны быть положительными.")

    page = doc[page_num]
    page_w_pt: float = page.rect.width
    page_h_pt: float = page.rect.height

    # Physical size of the source page after per-axis calibration correction
    phys_w_mm = page_w_pt * MM_PER_PT * scale_x
    phys_h_mm = page_h_pt * MM_PER_PT * scale_y

    a4_w_mm, a4_h_mm = a4_size_mm
    step_w_mm = a4_w_mm - overlap_mm
    step_h_mm = a4_h_mm - overlap_mm

    if step_w_mm <= 0 or step_h_mm <= 0:
        raise ValueError("Нахлёст больше размера страницы. Уменьшите нахлёст.")

    cols = max(1, ceil(phys_w_mm / step_w_mm))
    rows = max(1, ceil(phys_h_mm / step_h_mm))
    total = rows * cols

    a4_w_pt = a4_w_mm * PT_PER_MM
    a4_h_pt = a4_h_mm * PT_PER_MM
    page_rect = fitz.Rect(0, 0, page_w_pt, page_h_pt)

    out_doc = fitz.open()
    for r in range(rows):
        for c in range(cols):
            if progress_cb:
                progress_cb(r * cols + c, total)

            phys_x0 = c * step_w_mm
            phys_y0 = r * step_h_mm

            src_rect = fitz.Rect(
                phys_x0 * PT_PER_MM / scale_x,
                phys_y0 * PT_PER_MM / scale_y,
                (phys_x0 + a4_w_mm) * PT_PER_MM / scale_x,
                (phys_y0 + a4_h_mm) * PT_PER_MM / scale_y,
            )
            clip_rect = src_rect & page_rect
            sc_x = a4_w_pt / src_rect.width
            sc_y = a4_h_pt / src_rect.height
            target_rect = fitz.Rect(
                (clip_rect.x0 - src_rect.x0) * sc_x,
                (clip_rect.y0 - src_rect.y0) * sc_y,
                (clip_rect.x1 - src_rect.x0) * sc_x,
                (clip_rect.y1 - src_rect.y0) * sc_y,
            )

            out_page = out_doc.new_page(width=a4_w_pt, height=a4_h_pt)
            out_page.show_pdf_page(
                target_rect, doc, page_num,
                clip=clip_rect,
                keep_proportion=False,
            )
            _draw_crop_marks(out_page, r, c, rows, cols,
                             a4_w_mm, a4_h_mm, overlap_mm)
            _draw_label(out_page, r, c, a4_w_pt, a4_h_pt)

    if progress_cb:
        progress_cb(total, total)

    return out_doc, rows, cols


# ─────────────────────────────────────────────────────── helpers

def _draw_crop_marks(
    page: fitz.Page,
    r: int, c: int,
    rows: int, cols: int,
    a4_w_mm: float, a4_h_mm: float,
    overlap_mm: float,
) -> None:
    """Draw crop marks for the useful zone:
      - gray crosshairs (+) at the four corners
      - red dashed lines connecting the crosshairs — the actual cut lines
    """
    half_o = overlap_mm / 2
    left   = half_o           if c > 0        else 0.0
    right  = a4_w_mm - half_o if c < cols - 1 else a4_w_mm
    top    = half_o           if r > 0        else 0.0
    bottom = a4_h_mm - half_o if r < rows - 1 else a4_h_mm

    # Convert to PDF points
    lp = left   * PT_PER_MM
    rp = right  * PT_PER_MM
    tp = top    * PT_PER_MM
    bp = bottom * PT_PER_MM

    # ── Gray crosshairs at the four corners ──────────────────────────────
    arm  = CROP_MARK_ARM_MM * PT_PER_MM
    gray = (0.55, 0.55, 0.55)

    for x, y in [(lp, tp), (rp, tp), (lp, bp), (rp, bp)]:
        page.draw_line(fitz.Point(x - arm, y), fitz.Point(x + arm, y),
                       color=gray, width=0.4)
        page.draw_line(fitz.Point(x, y - arm), fitz.Point(x, y + arm),
                       color=gray, width=0.4)

    # ── Red dashed cut lines connecting the crosshairs ───────────────────
    red    = (0.85, 0.1, 0.1)
    dashes = "[4 3] 0"   # 4pt dash, 3pt gap

    # Only draw a cut line on sides that have an adjacent tile
    # (no cut needed at document edges)
    if r > 0:        # top cut line
        page.draw_line(fitz.Point(lp, tp), fitz.Point(rp, tp),
                       color=red, width=0.35, dashes=dashes)
    if r < rows - 1: # bottom cut line
        page.draw_line(fitz.Point(lp, bp), fitz.Point(rp, bp),
                       color=red, width=0.35, dashes=dashes)
    if c > 0:        # left cut line
        page.draw_line(fitz.Point(lp, tp), fitz.Point(lp, bp),
                       color=red, width=0.35, dashes=dashes)
    if c < cols - 1: # right cut line
        page.draw_line(fitz.Point(rp, tp), fitz.Point(rp, bp),
                       color=red, width=0.35, dashes=dashes)


def _draw_label(
    page: fitz.Page,
    r: int, c: int,
    page_w_pt: float, page_h_pt: float,
) -> None:
    """Insert a small tile label in the bottom-right corner."""
    text = f"Row {r + 1}  Col {c + 1}"
    margin = 6.0 * PT_PER_MM
    char_w = 4.0   # rough pt per character at fontsize 7
    x = page_w_pt - margin - len(text) * char_w
    y = page_h_pt - margin
    page.insert_text(
        fitz.Point(max(margin, x), y),
        text,
        fontsize=7,
        color=(0.6, 0.6, 0.6),
    )
