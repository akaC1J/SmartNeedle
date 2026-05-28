"""Entry point for SmartNeedle PDF Pattern Slicer."""
import customtkinter as ctk
from app import App


def main() -> None:
    ctk.set_appearance_mode('dark')
    ctk.set_default_color_theme('blue')
    app = App()
    app.mainloop()


if __name__ == '__main__':
    main()
