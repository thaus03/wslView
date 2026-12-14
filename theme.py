"""Tokens de design e estilos ttk do wslView.

Não substitui o tema de fábrica do CustomTkinter (`set_default_color_theme("blue")`,
ver gui.py) — apenas nomeia os valores que hoje escapam dele: destrutivo,
seleção de linha, borda/texto usados nos botões "outline" e o divisor de grupos.
"""
from __future__ import annotations

from tkinter import font as tkfont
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
    "divider_width": 1,
    "divider_height": 20,
}

COLORS = {
    "danger": "#B3261E",
    "danger_hover": "#8C1D17",
    "selected": ("gray80", "gray25"),
    "border": ("#979DA2", "#565B5E"),
    "on_surface": ("gray10", "#DCE4EE"),
    "surface_alt": ("gray86", "gray17"),
    "table": ("gray98", "gray14"),
    "focus": ("#005BB5", "#89BFFF"),
    "muted": ("#64696D", "#A6ADB4"),
}

FONT_SIZE = 13
FONT_FAMILY_CANDIDATES = ("Segoe UI Variable", "Segoe UI", "Tahoma")
BUTTON_STYLES = ("WslView.TButton", "Primary.WslView.TButton", "Danger.WslView.TButton")


def configure_typography(style: ttk.Style, widget_scaling: float) -> None:
    available = set(tkfont.families(root=style.master))
    family = next((name for name in FONT_FAMILY_CANDIDATES if name in available), None)
    if family is None:
        family = tkfont.nametofont("TkDefaultFont", root=style.master).actual("family")
    size = -round(FONT_SIZE * widget_scaling)
    body = (family, size)
    linespace = tkfont.Font(root=style.master, family=family, size=size).metrics("linespace")
    style.configure("WslView.Treeview", font=body, rowheight=linespace + round(4 * widget_scaling))
    style.configure("WslView.Treeview.Heading", font=(family, size, "bold"))
    for name in BUTTON_STYLES:
        style.configure(name, font=body)


def configure_table(style: ttk.Style, mode: str) -> None:
    index = 1 if mode == "Dark" else 0
    background = COLORS["table"][index]
    foreground = COLORS["on_surface"][index]
    surface = COLORS["surface_alt"][index]
    border = COLORS["border"][index]
    focus = [("focus", COLORS["focus"][index])]
    style.configure("WslView.Treeview", background=background, fieldbackground=background,
                    foreground=foreground, borderwidth=2, bordercolor=border,
                    lightcolor=border, darkcolor=border)
    style.map("WslView.Treeview", background=[("selected", COLORS["selected"][index])],
              foreground=[("selected", foreground)], bordercolor=focus, lightcolor=focus, darkcolor=focus)
    style.configure("WslView.Treeview.Heading", background=surface, foreground=foreground,
                    bordercolor=border, lightcolor=surface, darkcolor=surface)
    style.map("WslView.Treeview.Heading", background=[("active", surface)])
    style.configure("WslView.Vertical.TScrollbar", troughcolor=background, background=surface,
                    arrowcolor=foreground, bordercolor=border, lightcolor=surface, darkcolor=surface)
    style.map("WslView.Vertical.TScrollbar", background=[("active", border)])


def configure_buttons(style: ttk.Style, mode: str) -> None:
    index = 1 if mode == "Dark" else 0
    surface = COLORS["surface_alt"][index]
    border = COLORS["border"][index]
    focus = COLORS["focus"][index]
    palettes = (
        (COLORS["table"][index], COLORS["on_surface"][index], surface),
        ("#1F6AA5", "white", "#144870"),
        (COLORS["danger"], "white", COLORS["danger_hover"]),
    )
    for name, (background, foreground, hover) in zip(BUTTON_STYLES, palettes, strict=True):
        style.configure(name, background=background, foreground=foreground, padding=(12, 5),
                        bordercolor=border, lightcolor=border, darkcolor=border, focuscolor=focus)
        style.map(name, background=[("disabled", surface), ("active", hover)],
                  foreground=[("disabled", COLORS["muted"][index])],
                  bordercolor=[("focus", focus)], lightcolor=[("focus", focus)],
                  darkcolor=[("focus", focus)])
