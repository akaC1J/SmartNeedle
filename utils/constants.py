"""Application-wide constants."""

# A4 page dimensions in millimetres
A4_PORTRAIT_MM = (210.0, 297.0)
A4_LANDSCAPE_MM = (297.0, 210.0)

# Unit conversion: 1 PDF point = 1/72 inch = 25.4/72 mm
PT_PER_MM = 72.0 / 25.4   # ≈ 2.8346 pt/mm
MM_PER_PT = 25.4 / 72.0   # ≈ 0.3528 mm/pt

# Default parameter values
DEFAULT_OVERLAP_MM = 20.0

# Preview rendering resolution (dpi)
PREVIEW_DPI = 150

# Crop-mark geometry (mm)
CROP_MARK_ARM_MM = 4.0   # half-length of each arm from the crossing point

# Canvas interaction
HANDLE_RADIUS_PX = 7     # hit-test radius for corner handles (pixels)
MIN_RECT_SIZE_PT = 3.0   # smallest accepted calibration rect side (PDF points)
ZOOM_MIN = 0.05
ZOOM_MAX = 20.0
ZOOM_STEP = 1.15          # zoom factor per scroll tick
