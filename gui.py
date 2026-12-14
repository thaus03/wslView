"""Interface gráfica (CustomTkinter) do wslView.

CustomTkinter não tem um widget de tabela equivalente ao ttk.Treeview,
então a lista de distros é montada como linhas dentro de um
CTkScrollableFrame. Diálogos (messagebox) continuam do tkinter puro,
pois o CustomTkinter não oferece substituto tematizado para eles.
"""
from __future__ import annotations

import sys
import tkinter as tk
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from queue import Empty, Queue
from threading import Event, Thread
from tkinter import messagebox

import customtkinter as ctk

import theme
from theme import COLORS, DIMENSIONS, SPACING
from wsl_manager import (
    Distro,
    WslError,
    WslNotFoundError,
    format_size,
    get_os_pretty_name,
    get_vhdx_size_bytes,
    list_distros,
    shutdown_all,
    start_distro,
    stop_distro,
)

WINDOW_TITLE = "wslView"
WINDOW_SIZE = "760x360"
SCROLLBAR_RESERVE_FALLBACK = 16
ICON_PATH = Path(getattr(sys, "_MEIPASS", Path(__file__).parent)) / "assets" / "icon.ico"
REFRESH_LABEL = "Atualizar"
START_LABEL = "Iniciar"
STOP_LABEL = "Parar"
SHUTDOWN_LABEL = "Encerrar todas..."
DISTRO_STATE_LABELS = {
    "Running": "Em execução",
    "Stopped": "Parada",
    "Installing": "Instalando",
    "Uninstalling": "Desinstalando",
    "Converting": "Convertendo",
    "Exporting": "Exportando",
    "Compacting": "Compactando",
}


@dataclass(frozen=True)
class DistroDetails:
    name: str
    os_name: str | None
    vhdx_size: int | None


@dataclass(frozen=True)
class OperationError:
    message: str
    show_dialog: bool = False


ResultQueue = Queue[list[Distro] | DistroDetails | OperationError | None]


@dataclass(frozen=True)
class ColumnSpec:
    label: str
    minsize: int
    weight: int


COLUMN_SPECS: tuple[ColumnSpec, ...] = (
    ColumnSpec("Distribuição", 200, 3),
    ColumnSpec("Status", 100, 0),
    ColumnSpec("WSL", 50, 0),
    ColumnSpec("S.O.", 190, 2),
    ColumnSpec("VHDX", 90, 0),
)

ctk.set_appearance_mode("System")
ctk.set_default_color_theme("blue")


def _configure_columns(container: ctk.CTkBaseClass) -> None:
    for index, spec in enumerate(COLUMN_SPECS):
        container.grid_columnconfigure(index, weight=spec.weight, minsize=spec.minsize)


class WslViewApp(ctk.CTk):
    """Janela principal do gerenciador de distros WSL."""

    def __init__(self) -> None:
        super().__init__()
        self.title(WINDOW_TITLE)
        self.geometry(WINDOW_SIZE)
        self.minsize(680, 320)
        self.iconbitmap(str(ICON_PATH))

        self._selected_name: str | None = None
        self._has_snapshot = False
        self._row_frames: dict[str, ctk.CTkFrame] = {}
        self._detail_labels: dict[str, tuple[ctk.CTkLabel, ctk.CTkLabel]] = {}
        self._menus: dict[str, tk.Menu] = {}
        self._results: ResultQueue | None = None
        self._poll_id: str | None = None
        self._closed = Event()

        self._build_menubar()
        self._build_widgets()
        self._initial_refresh_id: str | None = self.after_idle(self.refresh)

    def destroy(self) -> None:
        self._closed.set()
        self._results = None
        for callback_id in (self._initial_refresh_id, self._poll_id):
            if callback_id is not None:
                self.after_cancel(callback_id)
        super().destroy()

    def _build_menubar(self) -> None:
        """Menu nativo do Windows (tkinter.Menu — o CustomTkinter não tem
        substituto temático, mesma limitação já aceita pelos diálogos do
        tkinter.messagebox usados no resto do app).

        Guarda os submenus em self._menus pra próximas funcionalidades só
        precisarem de um add_command/add_separator, sem redecidir estrutura.
        O menu "Arquivo" só é criado quando a primeira ação que não depende
        de seleção (Importar/Instalar) existir — um cascade vazio é pior
        experiência que não ter o menu ainda.
        """
        menubar = tk.Menu(self)

        distro_menu = tk.Menu(menubar, tearoff=False)
        distro_menu.add_command(label=REFRESH_LABEL, command=self.refresh)
        distro_menu.add_command(label=START_LABEL, command=self._on_start)
        distro_menu.add_command(label=STOP_LABEL, command=self._on_stop)
        distro_menu.add_separator()
        distro_menu.add_command(label=SHUTDOWN_LABEL, command=self._on_shutdown_all)
        menubar.add_cascade(label="Distribuição", menu=distro_menu)

        ajuda_menu = tk.Menu(menubar, tearoff=False)
        menubar.add_cascade(label="Ajuda", menu=ajuda_menu)

        self.config(menu=menubar)
        self._menus = {"distro": distro_menu, "ajuda": ajuda_menu}

    def _build_widgets(self) -> None:
        self.header = ctk.CTkFrame(self, fg_color="transparent")
        self.header.pack(fill="x", padx=SPACING["md"], pady=(SPACING["md"], 0))
        _configure_columns(self.header)
        for index, spec in enumerate(COLUMN_SPECS):
            ctk.CTkLabel(
                self.header, text=spec.label, anchor="w", font=theme.header_font()
            ).grid(row=0, column=index, sticky="ew", padx=SPACING["xs"])
        self.header.grid_columnconfigure(
            len(COLUMN_SPECS), weight=0, minsize=SCROLLBAR_RESERVE_FALLBACK
        )

        self.list_frame = ctk.CTkScrollableFrame(self)
        self.list_frame.pack(fill="both", expand=True, padx=SPACING["md"], pady=SPACING["md"])

        self._build_button_bar()

        self.status_var = tk.StringVar(value="")
        ctk.CTkLabel(self, textvariable=self.status_var, anchor="w").pack(
            fill="x", padx=SPACING["md"], pady=(0, SPACING["xs"])
        )

        self.after_idle(self._sync_header_spacer)

    def _build_button_bar(self) -> None:
        button_frame = ctk.CTkFrame(self, fg_color="transparent")
        button_frame.pack(fill="x", padx=SPACING["md"], pady=(0, SPACING["md"]))

        primary_group = ctk.CTkFrame(button_frame, fg_color="transparent")
        primary_group.pack(side="left")

        ctk.CTkButton(
            primary_group,
            text=REFRESH_LABEL,
            command=self.refresh,
            width=90,
            height=DIMENSIONS["control_height"],
            corner_radius=DIMENSIONS["corner_radius"],
            fg_color="transparent",
            border_width=1,
            border_color=COLORS["border"],
            text_color=COLORS["on_surface"],
            hover_color=COLORS["surface_alt"],
        ).pack(side="left", padx=(0, SPACING["xs"]))

        ctk.CTkButton(
            primary_group,
            text=START_LABEL,
            command=self._on_start,
            width=90,
            height=DIMENSIONS["control_height"],
            corner_radius=DIMENSIONS["corner_radius"],
        ).pack(side="left", padx=(0, SPACING["xs"]))

        ctk.CTkButton(
            primary_group,
            text=STOP_LABEL,
            command=self._on_stop,
            width=90,
            height=DIMENSIONS["control_height"],
            corner_radius=DIMENSIONS["corner_radius"],
            fg_color="transparent",
            border_width=1,
            border_color=COLORS["border"],
            text_color=COLORS["on_surface"],
            hover_color=COLORS["surface_alt"],
        ).pack(side="left")

        danger_group = ctk.CTkFrame(button_frame, fg_color="transparent")
        danger_group.pack(side="right")

        ctk.CTkFrame(
            danger_group,
            width=DIMENSIONS["divider_width"],
            height=DIMENSIONS["divider_height"],
            fg_color=COLORS["border"],
        ).pack(side="left", padx=SPACING["xl"])

        ctk.CTkButton(
            danger_group,
            text=SHUTDOWN_LABEL,
            command=self._on_shutdown_all,
            width=120,
            height=DIMENSIONS["control_height"],
            corner_radius=DIMENSIONS["corner_radius"],
            fg_color=COLORS["danger"],
            hover_color=COLORS["danger_hover"],
        ).pack(side="left")

    def _sync_header_spacer(self) -> None:
        """Ajusta a coluna-espaçadora do cabeçalho para o tamanho real da
        scrollbar do CTkScrollableFrame, medida após o primeiro layout."""
        width = SCROLLBAR_RESERVE_FALLBACK
        try:
            measured = self.list_frame._scrollbar.winfo_width()
            if measured > 1:
                width = measured
        except AttributeError:
            pass
        self.header.grid_columnconfigure(len(COLUMN_SPECS), minsize=width)

    def refresh(self) -> None:
        if self._initial_refresh_id is not None:
            self.after_cancel(self._initial_refresh_id)
            self._initial_refresh_id = None
        self._submit(self._load_distros)

    def _submit(self, work: Callable[[ResultQueue, Event], None]) -> None:
        if self._closed.is_set() or self._results is not None:
            return
        results: ResultQueue = Queue()
        self._results = results
        closed = self._closed

        def run() -> None:
            try:
                work(results, closed)
            finally:
                results.put(None)

        Thread(target=run, daemon=True).start()
        self._poll_id = self.after(25, self._poll_results, results)

    def _poll_results(self, results: ResultQueue) -> None:
        while self._results is results:
            self._poll_id = None
            try:
                result = results.get_nowait()
            except Empty:
                self._poll_id = self.after(25, self._poll_results, results)
                return
            if result is None:
                self._results = None
                return
            if isinstance(result, list):
                self._render_distros(result)
            elif isinstance(result, DistroDetails):
                self._set_details(result)
            elif result.show_dialog:
                messagebox.showerror(WINDOW_TITLE, result.message)
            else:
                prefix = "Dados desatualizados. " if self._has_snapshot else ""
                self.status_var.set(f"{prefix}{result.message}")

    def _clear_rows(self) -> None:
        for frame in self._row_frames.values():
            frame.destroy()
        self._row_frames.clear()
        self._detail_labels.clear()
        self._selected_name = None

    @staticmethod
    def _load_distros(results: ResultQueue, closed: Event) -> None:
        if closed.is_set():
            return
        try:
            distros = list_distros()
        except WslNotFoundError:
            results.put(OperationError("wsl.exe não encontrado. O WSL está instalado?"))
            return
        except WslError as exc:
            results.put(OperationError(str(exc)))
            return

        results.put(distros)
        for distro in distros:
            if closed.is_set():
                return
            results.put(WslViewApp._load_details(distro))

    @staticmethod
    def _load_details(distro: Distro) -> DistroDetails:
        os_name = None
        vhdx_size = None
        if distro.state == "Running":
            try:
                os_name = get_os_pretty_name(distro.name)
            except (WslError, OSError):
                pass
        if distro.version == "2":
            try:
                vhdx_size = get_vhdx_size_bytes(distro.name)
            except (WslError, OSError):
                pass
        return DistroDetails(distro.name, os_name, vhdx_size)

    def _render_distros(self, distros: list[Distro]) -> None:
        selected = self._selected_name
        self._clear_rows()
        self._has_snapshot = True
        if not distros:
            self.status_var.set("Nenhuma distribuição WSL instalada.")
            return

        for distro in distros:
            self._add_row(distro)
        if selected is not None and selected in self._row_frames:
            self._select(selected)

        status = "1 distribuição encontrada." if len(distros) == 1 else f"{len(distros)} distribuições encontradas."
        self.status_var.set(status)

    def _add_row(self, distro: Distro) -> None:
        label = f"{distro.name} *" if distro.is_default else distro.name
        state = DISTRO_STATE_LABELS.get(distro.state, f"Desconhecido ({distro.state})")
        values = (label, state, distro.version, "—", "—")

        row = ctk.CTkFrame(self.list_frame, fg_color="transparent")
        row.pack(fill="x", pady=SPACING["xs"])
        _configure_columns(row)
        row.bind("<Button-1>", lambda _e, n=distro.name: self._select(n))

        labels = []
        for index, text in enumerate(values):
            widget = ctk.CTkLabel(row, text=text, anchor="w")
            widget.grid(row=0, column=index, sticky="ew", padx=SPACING["xs"])
            widget.bind("<Button-1>", lambda _e, n=distro.name: self._select(n))
            labels.append(widget)

        self._row_frames[distro.name] = row
        self._detail_labels[distro.name] = labels[3], labels[4]

    def _set_details(self, details: DistroDetails) -> None:
        os_label, vhdx_label = self._detail_labels[details.name]
        os_label.configure(text=details.os_name or "—")
        size = format_size(details.vhdx_size) if details.vhdx_size is not None else "—"
        vhdx_label.configure(text=size)

    def _select(self, name: str) -> None:
        if self._selected_name is not None and self._selected_name in self._row_frames:
            self._row_frames[self._selected_name].configure(fg_color="transparent")
        self._selected_name = name
        self._row_frames[name].configure(fg_color=COLORS["selected"])

    def _selected_distro(self) -> str | None:
        if self._selected_name is None:
            messagebox.showinfo(WINDOW_TITLE, "Selecione uma distribuição na lista.")
            return None
        return self._selected_name

    def _on_start(self) -> None:
        if self._closed.is_set() or self._results is not None:
            return
        name = self._selected_distro()
        if name is None:
            return
        self._submit(partial(self._run_action, partial(start_distro, name)))

    def _on_stop(self) -> None:
        if self._closed.is_set() or self._results is not None:
            return
        name = self._selected_distro()
        if name is None:
            return
        self._submit(partial(self._run_action, partial(stop_distro, name)))

    def _on_shutdown_all(self) -> None:
        if self._closed.is_set() or self._results is not None:
            return
        if not messagebox.askyesno(
            WINDOW_TITLE,
            "Isso vai encerrar TODAS as distribuições WSL em execução. Continuar?",
            icon="warning",
        ):
            return
        self._submit(partial(self._run_action, shutdown_all))

    @staticmethod
    def _run_action(action: Callable[[], None], results: ResultQueue, closed: Event) -> None:
        try:
            action()
        except WslError as exc:
            results.put(OperationError(str(exc), show_dialog=True))
            return
        WslViewApp._load_distros(results, closed)
