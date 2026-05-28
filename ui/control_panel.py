"""Left-side control panel.

Divided into three sections:
  1. File — open PDF, select page
  2. Calibration — draw rect instructions, size input, apply button
  3. Slicing — orientation, overlap, tile-count preview, slice action
"""

from __future__ import annotations
import tkinter as tk
from tkinter import filedialog, messagebox
import customtkinter as ctk

from utils.constants import A4_PORTRAIT_MM, A4_LANDSCAPE_MM, DEFAULT_OVERLAP_MM, MM_PER_PT


class ControlPanel(ctk.CTkScrollableFrame):
    """Scrollable left sidebar that hosts all user controls."""

    def __init__(self, master: tk.Misc, app, **kwargs) -> None:
        super().__init__(master, **kwargs)
        self._app = app
        self._orientation = tk.StringVar(value='Portrait')
        self._unit = tk.StringVar(value='мм')
        self._build()

    # ──────────────────────────────────── UI construction

    def _build(self) -> None:
        p = dict(padx=10, pady=3)   # default packing padding

        # ── Section 1: File ─────────────────────────────────────────────
        ctk.CTkLabel(self, text='PDF Выкройка',
                     font=ctk.CTkFont(size=14, weight='bold')).pack(**p, anchor='w')

        self._btn_open = ctk.CTkButton(self, text='📂  Открыть PDF…',
                                        command=self._on_open)
        self._btn_open.pack(**p, fill='x')

        # Page selector row
        pg_row = ctk.CTkFrame(self, fg_color='transparent')
        pg_row.pack(**p, fill='x')
        ctk.CTkLabel(pg_row, text='Страница:').pack(side='left')
        self._page_var = tk.StringVar(value='1')
        self._page_entry = ctk.CTkEntry(pg_row, textvariable=self._page_var, width=46)
        self._page_entry.pack(side='left', padx=4)
        ctk.CTkButton(pg_row, text='◄', width=28,
                      command=lambda: self._step_page(-1)).pack(side='left')
        ctk.CTkButton(pg_row, text='►', width=28,
                      command=lambda: self._step_page(+1)).pack(side='left')
        self._lbl_page_total = ctk.CTkLabel(pg_row, text='/ 1')
        self._lbl_page_total.pack(side='left', padx=2)

        self._page_entry.bind('<Return>', lambda _e: self._on_page_changed())

        _separator(self)

        # ── Section 2: Calibration ───────────────────────────────────────
        ctk.CTkLabel(self, text='Калибровка',
                     font=ctk.CTkFont(size=13, weight='bold')).pack(**p, anchor='w')

        ctk.CTkLabel(
            self,
            text='Нарисуйте рамку мышью\n(ЛКМ-drag) над тестовым\nмаркером выкройки.',
            justify='left',
        ).pack(**p, anchor='w')

        # Real size inputs — width and height separately
        unit_row = ctk.CTkFrame(self, fg_color='transparent')
        unit_row.pack(**p, fill='x')
        ctk.CTkLabel(unit_row, text='Единицы:').pack(side='left')
        ctk.CTkOptionMenu(unit_row, variable=self._unit,
                          values=['мм', 'см'], width=65).pack(side='left', padx=6)

        w_row = ctk.CTkFrame(self, fg_color='transparent')
        w_row.pack(**p, fill='x')
        ctk.CTkLabel(w_row, text='Реальная ширина:').pack(side='left')
        self._size_w_var = tk.StringVar(value='100')
        ctk.CTkEntry(w_row, textvariable=self._size_w_var, width=52).pack(
            side='left', padx=4)

        h_row = ctk.CTkFrame(self, fg_color='transparent')
        h_row.pack(**p, fill='x')
        ctk.CTkLabel(h_row, text='Реальная высота:').pack(side='left')
        self._size_h_var = tk.StringVar(value='100')
        ctk.CTkEntry(h_row, textvariable=self._size_h_var, width=52).pack(
            side='left', padx=4)

        self._btn_calib = ctk.CTkButton(
            self, text='Применить калибровку',
            command=self._on_apply_calib,
            state='disabled',
        )
        self._btn_calib.pack(**p, fill='x')

        # Info labels
        self._lbl_rect = ctk.CTkLabel(
            self, text='Рамка: не нарисована', text_color='gray',
            justify='left', wraplength=210,
        )
        self._lbl_rect.pack(**p, anchor='w')

        self._lbl_scale = ctk.CTkLabel(
            self, text='Scale X: 1.0000×    Y: 1.0000×', text_color='gray',
        )
        self._lbl_scale.pack(**p, anchor='w')

        _separator(self)

        # ── Section 3: Slicing ───────────────────────────────────────────
        ctk.CTkLabel(self, text='Нарезка',
                     font=ctk.CTkFont(size=13, weight='bold')).pack(**p, anchor='w')

        ctk.CTkLabel(self, text='Формат: A4').pack(**p, anchor='w')

        # Orientation toggle
        or_row = ctk.CTkFrame(self, fg_color='transparent')
        or_row.pack(**p, fill='x')
        ctk.CTkLabel(or_row, text='Ориентация:').pack(side='left')
        ctk.CTkSegmentedButton(
            or_row,
            values=['Portrait', 'Landscape'],
            variable=self._orientation,
            command=self._on_orient_changed,
            width=160,
        ).pack(side='left', padx=6)

        # Overlap input
        ol_row = ctk.CTkFrame(self, fg_color='transparent')
        ol_row.pack(**p, fill='x')
        ctk.CTkLabel(ol_row, text='Нахлёст:').pack(side='left')
        self._overlap_var = tk.StringVar(value=str(int(DEFAULT_OVERLAP_MM)))
        self._overlap_entry = ctk.CTkEntry(
            ol_row, textvariable=self._overlap_var, width=52)
        self._overlap_entry.pack(side='left', padx=4)
        ctk.CTkLabel(ol_row, text='мм').pack(side='left')
        self._overlap_entry.bind('<KeyRelease>', lambda _e: self._app.update_tile_count())

        # Tile count preview
        self._lbl_tiles = ctk.CTkLabel(
            self, text='Листов: —', text_color='gray'
        )
        self._lbl_tiles.pack(**p, anchor='w')

        _separator(self)

        self._btn_preview = ctk.CTkButton(
            self, text='👁   Предпросмотр',
            command=self._on_preview,
            state='disabled',
            height=36,
        )
        self._btn_preview.pack(padx=10, pady=(6, 2), fill='x')

        # Slice action button
        self._btn_slice = ctk.CTkButton(
            self, text='✂   Нарезать PDF',
            command=self._on_slice,
            state='disabled',
            font=ctk.CTkFont(size=13, weight='bold'),
            height=40,
        )
        self._btn_slice.pack(padx=10, pady=(2, 4), fill='x')

        # Status label (multiline feedback)
        self._lbl_status = ctk.CTkLabel(
            self, text='', wraplength=210, justify='left',
        )
        self._lbl_status.pack(**p, anchor='w')

    # ──────────────────────────────────── event handlers

    def _on_open(self) -> None:
        path = filedialog.askopenfilename(
            title='Выберите PDF-файл выкройки',
            filetypes=[('PDF files', '*.pdf'), ('All files', '*.*')],
        )
        if path:
            self._app.load_pdf(path)

    def _step_page(self, delta: int) -> None:
        try:
            page = int(self._page_var.get()) - 1 + delta
        except ValueError:
            page = 0
        self._page_var.set(str(max(1, page + 1)))
        self._on_page_changed()

    def _on_page_changed(self) -> None:
        try:
            page = int(self._page_var.get()) - 1
        except ValueError:
            return
        self._app.show_page(page)

    def _on_apply_calib(self) -> None:
        try:
            w = float(self._size_w_var.get().replace(',', '.'))
            h = float(self._size_h_var.get().replace(',', '.'))
        except ValueError:
            messagebox.showerror('Ошибка', 'Введите числовые значения ширины и высоты.')
            return
        if self._unit.get() == 'см':
            w *= 10.0
            h *= 10.0
        self._app.apply_calibration(w, h)

    def _on_orient_changed(self, _value: str) -> None:
        self._app.update_tile_count()

    def _on_preview(self) -> None:
        try:
            overlap = float(self._overlap_var.get().replace(',', '.'))
        except ValueError:
            messagebox.showerror('Ошибка', 'Введите числовой нахлёст.')
            return
        self._app.open_preview(overlap, self._orientation.get())

    def _on_slice(self) -> None:
        try:
            overlap = float(self._overlap_var.get().replace(',', '.'))
        except ValueError:
            messagebox.showerror('Ошибка', 'Введите числовой нахлёст.')
            return
        self._app.slice_pdf(overlap, self._orientation.get())

    # ──────────────────────────────────── state updates (called by App)

    def set_pdf_loaded(self, page_count: int) -> None:
        self._lbl_page_total.configure(text=f'/ {page_count}')
        self._page_var.set('1')
        self._btn_preview.configure(state='normal')
        self._btn_slice.configure(state='normal')
        self.set_status('')

    def set_rect_info(self, rect_pt: tuple | None) -> None:
        if rect_pt is None:
            self._lbl_rect.configure(text='Рамка: не нарисована')
            self._btn_calib.configure(state='disabled')
        else:
            x0, y0, x1, y1 = rect_pt
            w_mm = (x1 - x0) * MM_PER_PT
            h_mm = (y1 - y0) * MM_PER_PT
            larger = max(w_mm, h_mm)
            self._lbl_rect.configure(
                text=f'Рамка: {w_mm:.1f} × {h_mm:.1f} мм\n(б. сторона: {larger:.1f} мм)'
            )
            self._btn_calib.configure(state='normal')

    def set_scale_factor(self, sx: float, sy: float) -> None:
        def _color(v: float) -> str:
            if abs(v - 1.0) < 0.001:
                return 'gray'
            if 0.5 < v < 2.0:
                return '#ffb74d'
            return '#ef5350'

        # Use a blended color: red if either axis is extreme
        color = '#ef5350' if (_color(sx) == '#ef5350' or _color(sy) == '#ef5350') \
                else '#ffb74d' if (_color(sx) != 'gray' or _color(sy) != 'gray') \
                else 'gray'
        self._lbl_scale.configure(
            text=f'Scale  X: {sx:.4f}×   Y: {sy:.4f}×',
            text_color=color,
        )

    def set_tile_count(self, rows: int, cols: int) -> None:
        self._lbl_tiles.configure(
            text=f'Листов: {rows * cols}  ({rows} ряд × {cols} кол)'
        )

    def set_status(self, text: str, color: str = 'gray') -> None:
        self._lbl_status.configure(text=text, text_color=color)

    # ──────────────────────────────────── property accessors for App

    def get_orientation(self) -> str:
        return self._orientation.get()

    def get_overlap_mm(self) -> float:
        try:
            return float(self._overlap_var.get().replace(',', '.'))
        except ValueError:
            return DEFAULT_OVERLAP_MM


# ──────────────────────────────────── helpers

def _separator(parent: tk.Widget) -> None:
    ctk.CTkFrame(parent, height=1, fg_color='gray40').pack(
        padx=8, pady=8, fill='x'
    )
