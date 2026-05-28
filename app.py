"""Main application window.

Wires together:
  PDFLoader    → render preview on CanvasView
  CanvasView   → calibration rect → CalibrationModel
  ControlPanel → user inputs → slice_pdf()
"""

from __future__ import annotations
import os
from math import ceil
from tkinter import filedialog, messagebox
import customtkinter as ctk

from core.pdf_loader import PDFLoader
from core.calibration import CalibrationModel
from core import slicer as slicer_mod
from ui.canvas_view import CanvasView
from ui.control_panel import ControlPanel
from ui.tile_preview import TilePreviewWindow
from utils.constants import (
    A4_PORTRAIT_MM, A4_LANDSCAPE_MM,
    MM_PER_PT,
)


class App(ctk.CTk):
    def __init__(self) -> None:
        super().__init__()
        self.title('SmartNeedle — PDF Pattern Slicer')
        self.geometry('1280x820')
        self.minsize(900, 600)

        self._loader = PDFLoader()
        self._calib = CalibrationModel()
        self._current_page: int = 0

        self._build_ui()

    # ──────────────────────────────────── UI construction

    def _build_ui(self) -> None:
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        # Left scrollable control panel (fixed width)
        self._panel = ControlPanel(self, app=self, width=245, corner_radius=0)
        self._panel.grid(row=0, column=0, sticky='nsew')

        # Interactive canvas (fills remaining space)
        self._canvas_view = CanvasView(
            self,
            on_rect_changed=self._on_rect_changed,
            bg='#1e1e1e',
        )
        self._canvas_view.grid(row=0, column=1, sticky='nsew', padx=2, pady=2)

    # ──────────────────────────────────── file loading

    def load_pdf(self, path: str) -> None:
        try:
            page_count = self._loader.load(path)
        except Exception as exc:
            messagebox.showerror('Ошибка загрузки', str(exc))
            return

        self._calib.reset()
        self._current_page = 0
        self._panel.set_pdf_loaded(page_count)
        self._panel.set_scale_factor(1.0, 1.0)
        self._panel.set_status(f'Загружено: {os.path.basename(path)}')
        self.show_page(0)

    def show_page(self, page_num: int) -> None:
        if self._loader.doc is None:
            return
        page_num = max(0, min(page_num, self._loader.page_count - 1))
        self._current_page = page_num
        try:
            img, render_scale = self._loader.render_page(page_num)
        except Exception as exc:
            messagebox.showerror('Ошибка рендеринга', str(exc))
            return
        self._canvas_view.load_page(img, render_scale)
        self.update_tile_count()

    # ──────────────────────────────────── calibration

    def _on_rect_changed(self, rect_pt: tuple | None) -> None:
        """Called by CanvasView whenever the calibration rect is finalised."""
        if rect_pt is not None:
            self._calib.set_rect(*rect_pt)
        else:
            self._calib.reset()
            self._panel.set_scale_factor(1.0, 1.0)

        self._panel.set_rect_info(rect_pt)
        self.update_tile_count()

    def apply_calibration(self, real_w_mm: float, real_h_mm: float) -> None:
        try:
            sx, sy = self._calib.compute(real_w_mm, real_h_mm)
        except ValueError as exc:
            messagebox.showerror('Ошибка калибровки', str(exc))
            return
        self._panel.set_scale_factor(sx, sy)
        self._panel.set_status(
            f'Калибровка: X={sx:.4f}×  Y={sy:.4f}×', '#4caf50'
        )
        self.update_tile_count()

    # ──────────────────────────────────── tile-count preview

    def update_tile_count(self) -> None:
        """Recompute and display the expected tile grid size."""
        if self._loader.doc is None:
            return
        try:
            overlap = self._panel.get_overlap_mm()
            a4_w, a4_h = self._get_a4_size()
            w_pt, h_pt = self._loader.get_page_size_pt(self._current_page)
            phys_w = w_pt * MM_PER_PT * self._calib.scale_x
            phys_h = h_pt * MM_PER_PT * self._calib.scale_y
            step_w = a4_w - overlap
            step_h = a4_h - overlap
            if step_w <= 0 or step_h <= 0:
                self._panel.set_tile_count(0, 0)
                return
            cols = max(1, ceil(phys_w / step_w))
            rows = max(1, ceil(phys_h / step_h))
            self._panel.set_tile_count(rows, cols)
        except Exception:
            pass

    # ──────────────────────────────────── slicing

    def slice_pdf(self, overlap_mm: float, orientation: str) -> None:
        if self._loader.doc is None:
            messagebox.showwarning('Нет файла', 'Сначала откройте PDF.')
            return

        if not self._calib.is_calibrated:
            ok = messagebox.askyesno(
                'Без калибровки',
                'Калибровка не выполнена.\n'
                'Будет использован Scale Factor = 1.0 (без коррекции масштаба).\n\n'
                'Продолжить?',
            )
            if not ok:
                return

        # Propose default output filename next to the source file
        src = self._loader.path or ''
        base, _ext = os.path.splitext(src)
        default_name = os.path.basename(base) + '_sliced.pdf'

        out_path = filedialog.asksaveasfilename(
            title='Сохранить нарезанный PDF',
            initialfile=default_name,
            initialdir=os.path.dirname(src) if src else os.path.expanduser('~'),
            defaultextension='.pdf',
            filetypes=[('PDF files', '*.pdf')],
        )
        if not out_path:
            return

        a4_size = self._get_a4_size()
        self._panel.set_status('Нарезаю…', '#ffb74d')
        self.update()   # flush UI before blocking call

        try:
            rows, cols = slicer_mod.slice_pdf(
                doc=self._loader.doc,
                page_num=self._current_page,
                scale_x=self._calib.scale_x,
                scale_y=self._calib.scale_y,
                a4_size_mm=a4_size,
                overlap_mm=overlap_mm,
                output_path=out_path,
                progress_cb=self._on_progress,
            )
        except Exception as exc:
            messagebox.showerror('Ошибка нарезки', str(exc))
            self._panel.set_status('Ошибка.', '#ef5350')
            return

        self._panel.set_status(
            f'Готово! {rows * cols} листов ({rows}×{cols}).', '#4caf50'
        )

    def open_preview(self, overlap_mm: float, orientation: str) -> None:
        if self._loader.doc is None:
            return
        a4_size = self._get_a4_size()
        self._panel.set_status('Формирую предпросмотр…', '#ffb74d')
        self.update()
        try:
            data, rows, cols = slicer_mod.slice_to_bytes(
                doc=self._loader.doc,
                page_num=self._current_page,
                scale_x=self._calib.scale_x,
                scale_y=self._calib.scale_y,
                a4_size_mm=a4_size,
                overlap_mm=overlap_mm,
            )
        except Exception as exc:
            messagebox.showerror('Ошибка предпросмотра', str(exc))
            self._panel.set_status('Ошибка.', '#ef5350')
            return
        self._panel.set_status('')
        TilePreviewWindow(
            self,
            pdf_source=data,
            rows=rows,
            cols=cols,
            a4_size_mm=a4_size,
            overlap_mm=overlap_mm,
        )

    def _on_progress(self, current: int, total: int) -> None:
        self._panel.set_status(f'Нарезаю… {current}/{total}', '#ffb74d')
        self.update()

    # ──────────────────────────────────── helpers

    def _get_a4_size(self) -> tuple[float, float]:
        orient = self._panel.get_orientation()
        return A4_PORTRAIT_MM if orient == 'Portrait' else A4_LANDSCAPE_MM
