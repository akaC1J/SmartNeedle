"""Coordinate-conversion helpers shared across modules.

Three coordinate systems used throughout the app:

  canvas  — pixel position on the Tkinter Canvas widget
  pdf     — PDF points (1 pt = 1/72 inch); native unit of the document
  mm      — millimetres in physical ("real-world") space

Relationship canvas ↔ pdf:
  canvas_x = pdf_x * render_scale * zoom + pan_x
  pdf_x    = (canvas_x - pan_x) / (zoom * render_scale)

Relationship pdf ↔ mm (after calibration):
  mm  = pt  * MM_PER_PT * scale_factor
  pt  = mm  / MM_PER_PT / scale_factor
"""

from utils.constants import PT_PER_MM, MM_PER_PT


def pt_to_mm(value_pt: float) -> float:
    return value_pt * MM_PER_PT


def mm_to_pt(value_mm: float) -> float:
    return value_mm * PT_PER_MM


def canvas_to_pdf(
    cx: float, cy: float,
    pan_x: float, pan_y: float,
    zoom: float, render_scale: float,
) -> tuple[float, float]:
    """Convert canvas-pixel coordinates to PDF-point coordinates."""
    px = (cx - pan_x) / (zoom * render_scale)
    py = (cy - pan_y) / (zoom * render_scale)
    return px, py


def pdf_to_canvas(
    px: float, py: float,
    pan_x: float, pan_y: float,
    zoom: float, render_scale: float,
) -> tuple[float, float]:
    """Convert PDF-point coordinates to canvas-pixel coordinates."""
    cx = px * zoom * render_scale + pan_x
    cy = py * zoom * render_scale + pan_y
    return cx, cy
