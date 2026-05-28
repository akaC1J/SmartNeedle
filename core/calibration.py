"""Calibration model.

The user draws a rectangle over a known-size reference mark on the pattern
and enters the real-world width and height of that mark.  Two independent
scale factors are computed:

    scale_x = real_w_mm / measured_w_mm
    scale_y = real_h_mm / measured_h_mm

This handles printers that stretch or shrink X and Y axes differently.

scale > 1  → document is too small in that axis (must enlarge when tiling)
scale < 1  → document is too large in that axis (must shrink when tiling)
scale = 1  → axis matches physical dimensions exactly
"""

from __future__ import annotations
from utils.constants import MM_PER_PT, MIN_RECT_SIZE_PT


class CalibrationModel:
    def __init__(self) -> None:
        self.rect_pt: tuple[float, float, float, float] | None = None
        self.scale_x: float = 1.0
        self.scale_y: float = 1.0
        self.is_calibrated: bool = False

    # ------------------------------------------------------------------ #

    def set_rect(self, x0: float, y0: float, x1: float, y1: float) -> None:
        """Store the calibration rectangle (PDF points), normalised x0<x1, y0<y1."""
        self.rect_pt = (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))
        self.is_calibrated = False
        self.scale_x = 1.0
        self.scale_y = 1.0

    def rect_size_mm(self) -> tuple[float, float] | None:
        """Return (width_mm, height_mm) of the drawn rect without any correction."""
        if self.rect_pt is None:
            return None
        x0, y0, x1, y1 = self.rect_pt
        return (x1 - x0) * MM_PER_PT, (y1 - y0) * MM_PER_PT

    def compute(self, real_w_mm: float, real_h_mm: float) -> tuple[float, float]:
        """
        Compute and store scale_x, scale_y from the drawn rect and the
        given real-world dimensions of the reference mark.

        Returns (scale_x, scale_y).
        Raises ValueError on invalid input.
        """
        if self.rect_pt is None:
            raise ValueError("Нарисуйте калибровочную рамку перед применением.")

        x0, y0, x1, y1 = self.rect_pt
        w_pt = x1 - x0
        h_pt = y1 - y0

        if w_pt < MIN_RECT_SIZE_PT or h_pt < MIN_RECT_SIZE_PT:
            raise ValueError(
                f"Рамка слишком маленькая ({w_pt:.1f} × {h_pt:.1f} пт). "
                "Нарисуйте рамку побольше."
            )
        if real_w_mm <= 0 or real_h_mm <= 0:
            raise ValueError("Размеры должны быть положительными числами.")

        self.scale_x = real_w_mm / (w_pt * MM_PER_PT)
        self.scale_y = real_h_mm / (h_pt * MM_PER_PT)
        self.is_calibrated = True
        return self.scale_x, self.scale_y

    def reset(self) -> None:
        """Clear rect and reset both scale factors to 1.0."""
        self.rect_pt = None
        self.scale_x = 1.0
        self.scale_y = 1.0
        self.is_calibrated = False
