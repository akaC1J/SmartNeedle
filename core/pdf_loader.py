"""Loads a PDF and renders individual pages for preview.

Uses PyMuPDF (fitz) exclusively — no second library needed for either
preview rendering or the final vector slicing step.
"""

from __future__ import annotations
import io
import fitz          # PyMuPDF
from PIL import Image
from utils.constants import PREVIEW_DPI


class PDFLoader:
    def __init__(self) -> None:
        self._doc: fitz.Document | None = None
        self.path: str | None = None
        self.page_count: int = 0

    # ------------------------------------------------------------------ #
    # Public API
    # ------------------------------------------------------------------ #

    def load(self, path: str) -> int:
        """Open *path*; returns page count. Closes any previously open doc."""
        if self._doc is not None:
            self._doc.close()
        self._doc = fitz.open(path)
        self.path = path
        self.page_count = len(self._doc)
        return self.page_count

    def close(self) -> None:
        if self._doc is not None:
            self._doc.close()
            self._doc = None

    @property
    def doc(self) -> fitz.Document | None:
        return self._doc

    def get_page_size_pt(self, page_num: int) -> tuple[float, float]:
        """Return (width, height) of *page_num* in PDF points."""
        self._require_doc()
        page = self._doc[page_num]  # type: ignore[index]
        return page.rect.width, page.rect.height

    def render_page(self, page_num: int, dpi: int = PREVIEW_DPI) -> tuple[Image.Image, float]:
        """
        Render *page_num* to a PIL Image at *dpi* resolution.

        Returns:
            image       – RGBA-free RGB PIL image
            render_scale – pixels-per-PDF-point ratio (= dpi / 72)
        """
        self._require_doc()
        page = self._doc[page_num]  # type: ignore[index]
        render_scale = dpi / 72.0
        mat = fitz.Matrix(render_scale, render_scale)
        pix = page.get_pixmap(matrix=mat, alpha=False)
        img = Image.open(io.BytesIO(pix.tobytes("ppm")))
        return img, render_scale

    # ------------------------------------------------------------------ #
    # Private helpers
    # ------------------------------------------------------------------ #

    def _require_doc(self) -> None:
        if self._doc is None:
            raise RuntimeError("No PDF loaded. Call load() first.")
