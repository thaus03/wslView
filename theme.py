"""Tokens de design e estilos ttk do wslView.

Não substitui o tema de fábrica do CustomTkinter (`set_default_color_theme("blue")`,
ver gui.py) — apenas nomeia os valores que hoje escapam dele: destrutivo,
seleção de linha, borda/texto usados nos botões "outline" e o divisor de grupos.
"""
from __future__ import annotations

from tkinter import ttk

SPACING = {
    "xs": 4,
    "sm": 8,
    "md": 12,
    "lg": 16,
    "xl": 24,
    "xxl": 32,
}

DIMENSIONS = {
    "control_height": 28,
    "divider_width": 1,
    "divider_height": 20,
    "corner_radius": 6,
}

COLORS = {
    "danger": "#B3261E",
    "danger_hover": "#8C1D17",
    "selected": ("gray80", "gray25"),
    "border": ("#979DA2", "#565B5E"),
    "on_surface": ("gray10", "#DCE4EE"),
    "surface_alt": ("gray86", "gray17"),
    "table": ("gray98", "gray14"),
}


def configure_table(style: ttk.Style, mode: str) -> None:
    index = 1 if mode == "Dark" else 0
    background = COLORS["table"][index]
    foreground = COLORS["on_surface"][index]
    surface = COLORS["surface_alt"][index]
    border = COLORS["border"][index]
    style.configure("WslView.Treeview", background=background, fieldbackground=background,
                    foreground=foreground, bordercolor=border, lightcolor=border, darkcolor=border)
    style.map("WslView.Treeview", background=[("selected", COLORS["selected"][index])],
              foreground=[("selected", foreground)])
    style.configure("WslView.Treeview.Heading", background=surface, foreground=foreground,
                    bordercolor=border, lightcolor=surface, darkcolor=surface)
    style.map("WslView.Treeview.Heading", background=[("active", surface)])
    style.configure("WslView.Vertical.TScrollbar", troughcolor=background, background=surface,
                    arrowcolor=foreground, bordercolor=border, lightcolor=surface, darkcolor=surface)
    style.map("WslView.Vertical.TScrollbar", background=[("active", border)])
