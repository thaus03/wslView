"""Interface gráfica do wslView com CustomTkinter e ttk."""
from __future__ import annotations

import sys
import tkinter as tk
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from platform import python_version
from queue import Empty, Queue
from threading import Event, Thread
from tkinter import messagebox, ttk

import customtkinter as ctk

import theme
from theme import COLORS, DIMENSIONS, SPACING
from wsl_manager import (
    Distro,
    WslError,
    WslUpdateCheck,
    check_wsl_update,
    format_size,
    get_os_pretty_name,
    get_vhdx_paths,
    get_vhdx_size_bytes,
    list_distros,
    shutdown_all,
    start_distro,
    stop_distro,
    update_wsl,
)

__version__ = "0.2.0"
WINDOW_TITLE = "wslView"
WINDOW_SIZE = "760x360"
ICON_PATH = Path(getattr(sys, "_MEIPASS", Path(__file__).parent)) / "assets" / "icon.ico"
REFRESH_LABEL = "Atualizar"
START_LABEL = "Iniciar"
STOP_LABEL = "Parar"
SHUTDOWN_LABEL = "Encerrar todas..."
VHDX_HELP_LABEL = "Tamanho do VHDX"
CHECK_UPDATE_LABEL = "Verificar atualizações do WSL"
COPY_DIAGNOSTIC_LABEL = "Copiar diagnóstico"
ABOUT_LABEL = "Sobre o wslView"
WSL_UPDATE_TITLE = "Atualização do WSL"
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
    operation: str
    category: str
    code: int | None
    detail: str
    show_dialog: bool = False
    stale: bool = True

    @classmethod
    def from_error(
        cls, operation: str, error: WslError, *, show_dialog: bool = False, stale: bool = True,
    ) -> OperationError:
        return cls(
            str(error), operation, error.category,
            getattr(error, "returncode", getattr(error, "code", None)),
            getattr(error, "detail", "")[-1200:],
            show_dialog, stale,
        )


@dataclass(frozen=True)
class WslUpdateFinished:
    reboot_required: bool


ResultQueue = Queue[list[Distro] | DistroDetails | OperationError | WslUpdateCheck | WslUpdateFinished | None]


@dataclass(frozen=True)
class ColumnSpec:
    id: str
    label: str
    width: int
    stretch: bool = False


COLUMN_SPECS: tuple[ColumnSpec, ...] = (
    ColumnSpec("distro", "Distribuição", 200, stretch=True),
    ColumnSpec("state", "Status", 125),
    ColumnSpec("version", "WSL", 50),
    ColumnSpec("os", "S.O.", 190, stretch=True),
    ColumnSpec("vhdx", "VHDX no Windows", 148),
)

ctk.set_appearance_mode("System")
ctk.set_default_color_theme("blue")


class WslViewApp(ctk.CTk):
    """Janela principal do gerenciador de distros WSL."""

    def __init__(self) -> None:
        super().__init__()
        self.title(WINDOW_TITLE)
        self.geometry(WINDOW_SIZE)
        self.minsize(680, 320)
        self.iconbitmap(str(ICON_PATH))

        self._has_snapshot = False
        self._last_error: OperationError | None = None
        self._distros: dict[str, Distro] = {}
        self._os_names: dict[tuple[str, str], str] = {}
        self._results: ResultQueue | None = None
        self._poll_id: str | None = None
        self._closed = Event()

        self._build_menubar()
        self._build_widgets()
        self._sync_action_controls()
        self._initial_refresh_id: str | None = self.after_idle(self.refresh)

    def destroy(self) -> None:
        self._closed.set()
        self._results = None
        for callback_id in (self._initial_refresh_id, self._poll_id):
            if callback_id is not None:
                self.after_cancel(callback_id)
        super().destroy()

    def _build_menubar(self) -> None:
        """Menu nativo da janela."""
        menubar = tk.Menu(self)

        distro_menu = tk.Menu(menubar, tearoff=False)
        distro_menu.add_command(label=REFRESH_LABEL, command=self.refresh)
        distro_menu.add_command(label=START_LABEL, command=self._on_start)
        distro_menu.add_command(label=STOP_LABEL, command=self._on_stop)
        distro_menu.add_separator()
        distro_menu.add_command(label=SHUTDOWN_LABEL, command=self._on_shutdown_all)
        menubar.add_cascade(label="Distribuição", menu=distro_menu)

        help_menu = tk.Menu(menubar, tearoff=False)
        help_menu.add_command(label=VHDX_HELP_LABEL, command=self._show_vhdx_help)
        help_menu.add_command(label=CHECK_UPDATE_LABEL, command=self._on_check_wsl_update)
        help_menu.add_command(label=COPY_DIAGNOSTIC_LABEL, command=self._copy_diagnostic, state="disabled")
        help_menu.add_separator()
        help_menu.add_command(label=ABOUT_LABEL, command=self._show_about)
        menubar.add_cascade(label="Ajuda", menu=help_menu)

        self.config(menu=menubar)
        self._distro_menu = distro_menu
        self._help_menu = help_menu

    def _show_vhdx_help(self) -> None:
        messagebox.showinfo(
            VHDX_HELP_LABEL,
            "A coluna VHDX no Windows mostra o tamanho lógico do arquivo de disco da distribuição WSL2. "
            "Não mostra o espaço usado dentro do Linux nem o espaço fisicamente ocupado no disco do Windows.",
            parent=self,
        )

    def _copy_diagnostic(self) -> None:
        error = self._last_error
        if error is None:
            return
        lines = [f"Operação: {error.operation}", f"Categoria: {error.category}"]
        if error.code is not None:
            lines.append(f"Código: {error.code}")
        lines.append(error.message)
        if error.detail:
            lines.append(f"Detalhe: {error.detail}")
        self.clipboard_clear()
        self.clipboard_append("\n".join(lines))

    def _show_about(self) -> None:
        tk_version = self.tk.call("set", "tk_patchLevel")
        messagebox.showinfo(
            ABOUT_LABEL,
            f"{WINDOW_TITLE} — versão {__version__}\n"
            "Gerenciador de distribuições WSL no Windows.\n\n"
            "Autor: thaus03\n"
            "Repositório: https://github.com/thaus03/wslView\n\n"
            f"Python {python_version()}\nTk {tk_version}\nCustomTkinter {ctk.__version__}",
            parent=self,
        )

    def _build_widgets(self) -> None:
        self._style = ttk.Style(self)
        self._style.theme_use("clam")
        self._configure_styles(ctk.get_appearance_mode())

        table_frame = ctk.CTkFrame(self, fg_color="transparent")
        table_frame.pack(fill="both", expand=True, padx=SPACING["md"], pady=SPACING["md"])
        self._table = ttk.Treeview(
            table_frame,
            columns=tuple(spec.id for spec in COLUMN_SPECS),
            show="headings",
            selectmode="browse",
            takefocus=True,
            style="WslView.Treeview",
        )
        self._table.bind("<Up>", self._select_first_row)
        self._table.bind("<Down>", self._select_first_row)
        self._table.bind("<<TreeviewSelect>>", self._sync_action_controls)
        scrollbar = ttk.Scrollbar(
            table_frame, orient="vertical", command=self._table.yview,
            style="WslView.Vertical.TScrollbar",
        )
        scrollbar.pack(side="right", fill="y")
        self._table.configure(yscrollcommand=scrollbar.set)
        self._table.pack(side="left", fill="both", expand=True)

        for spec in COLUMN_SPECS:
            self._table.heading(spec.id, text=spec.label, anchor="w")
            self._table.column(spec.id, stretch=spec.stretch, anchor="w")

        self._configure_table_scale(ctk.ScalingTracker.get_widget_scaling(self))

        self._build_button_bar()

        self.status_var = tk.StringVar(value="")
        ctk.CTkLabel(self, textvariable=self.status_var, anchor="w").pack(
            fill="x", padx=SPACING["md"], pady=(0, SPACING["xs"])
        )

    def _set_appearance_mode(self, mode_string: str) -> None:
        super()._set_appearance_mode(mode_string)
        if hasattr(self, "_style"):
            self._configure_styles(mode_string)

    def _configure_styles(self, mode: str) -> None:
        theme.configure_table(self._style, mode)
        theme.configure_buttons(self._style, mode)

    def _set_scaling(self, new_widget_scaling: float, new_window_scaling: float) -> None:
        super()._set_scaling(new_widget_scaling, new_window_scaling)
        if hasattr(self, "_table"):
            self._configure_table_scale(new_widget_scaling)

    def _configure_table_scale(self, widget_scaling: float) -> None:
        theme.configure_typography(self._style, widget_scaling)
        for spec in COLUMN_SPECS:
            self._table.column(
                spec.id,
                width=round(spec.width * widget_scaling),
                minwidth=round((80 if spec.stretch else spec.width) * widget_scaling),
            )

    def _select_first_row(self, _event: tk.Event) -> str | None:
        rows = self._table.get_children()
        if not rows or self._table.focus():
            return None
        self._table.focus(rows[0])
        self._table.selection_set(rows[0])
        self._table.see(rows[0])
        return "break"

    def _build_button_bar(self) -> None:
        button_frame = ctk.CTkFrame(self, fg_color="transparent")
        button_frame.pack(fill="x", padx=SPACING["md"], pady=(0, SPACING["md"]))

        primary_group = ctk.CTkFrame(button_frame, fg_color="transparent")
        primary_group.pack(side="left")

        self._refresh_button = ttk.Button(
            primary_group,
            text=REFRESH_LABEL,
            command=self.refresh,
            width=10,
            style="WslView.TButton",
        )
        self._refresh_button.pack(side="left", padx=(0, SPACING["xs"]))

        self._start_button = ttk.Button(
            primary_group,
            text=START_LABEL,
            command=self._on_start,
            width=10,
            style="Primary.WslView.TButton",
        )
        self._start_button.pack(side="left", padx=(0, SPACING["xs"]))

        self._stop_button = ttk.Button(
            primary_group,
            text=STOP_LABEL,
            command=self._on_stop,
            width=10,
            style="WslView.TButton",
        )
        self._stop_button.pack(side="left")

        danger_group = ctk.CTkFrame(button_frame, fg_color="transparent")
        danger_group.pack(side="right")

        ctk.CTkFrame(
            danger_group,
            width=DIMENSIONS["divider_width"],
            height=DIMENSIONS["divider_height"],
            fg_color=COLORS["border"],
        ).pack(side="left", padx=SPACING["xl"])

        self._shutdown_button = ttk.Button(
            danger_group,
            text=SHUTDOWN_LABEL,
            command=self._on_shutdown_all,
            width=16,
            style="Danger.WslView.TButton",
        )
        self._shutdown_button.pack(side="left")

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
        self._sync_action_controls()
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
                self._sync_action_controls()
                return
            if isinstance(result, list):
                self._render_distros(result)
            elif isinstance(result, DistroDetails):
                self._set_details(result)
            elif isinstance(result, WslUpdateCheck):
                if self._report_wsl_update(result):
                    self._results = None
                    self._submit(self._install_wsl_update)
                    return
            elif isinstance(result, WslUpdateFinished):
                message = "O comando de atualização do WSL foi concluído."
                if result.reboot_required:
                    message += "\nReinicie o Windows para concluir a instalação."
                messagebox.showinfo(WSL_UPDATE_TITLE, message, parent=self)
            else:
                self._last_error = result
                self._help_menu.entryconfigure(COPY_DIAGNOSTIC_LABEL, state="normal")
                if result.show_dialog:
                    messagebox.showerror(WINDOW_TITLE, result.message)
                else:
                    prefix = "Dados desatualizados. " if self._has_snapshot and result.stale else ""
                    self.status_var.set(f"{prefix}{result.message}")

    def _on_check_wsl_update(self) -> None:
        self._submit(self._check_wsl_update)

    @staticmethod
    def _check_wsl_update(results: ResultQueue, closed: Event) -> None:
        if closed.is_set():
            return
        try:
            results.put(check_wsl_update())
        except WslError as exc:
            results.put(OperationError.from_error("Verificar atualização do WSL", exc, show_dialog=True))

    def _report_wsl_update(self, result: WslUpdateCheck) -> bool:
        versions = f"Versão instalada: {result.installed}\nVersão estável publicada: {result.latest}"
        if not result.available:
            messagebox.showinfo(WSL_UPDATE_TITLE, f"O WSL está atualizado.\n\n{versions}", parent=self)
            return False
        return messagebox.askyesno(
            WSL_UPDATE_TITLE,
            f"Há uma atualização disponível.\n\n{versions}\n\n"
            "O Windows pode solicitar permissão de administrador. Instalar agora?",
            default="no",
            parent=self,
        )

    def _install_wsl_update(self, results: ResultQueue, closed: Event) -> None:
        if closed.is_set():
            return
        try:
            results.put(WslUpdateFinished(update_wsl()))
        except WslError as exc:
            results.put(OperationError.from_error("Instalar atualização do WSL", exc, show_dialog=True))
        self._os_names.clear()
        self._load_distros(results, closed)

    def _load_distros(self, results: ResultQueue, closed: Event) -> None:
        if closed.is_set():
            return
        try:
            distros = list_distros()
        except WslError as exc:
            self._os_names.clear()
            results.put(OperationError.from_error("Listar distribuições", exc))
            return

        results.put(distros)
        if closed.is_set():
            return
        running = {(distro.name, distro.version) for distro in distros if distro.state == "Running"}
        self._os_names = {key: value for key, value in self._os_names.items() if key in running}
        paths = get_vhdx_paths(
            {distro.name for distro in distros if distro.version == "2"},
            report_error=lambda exc: results.put(OperationError.from_error("Consultar registro", exc, stale=False)),
        )
        for distro in distros:
            if closed.is_set():
                return
            results.put(self._load_details(distro, paths, results))

    def _load_details(self, distro: Distro, paths: dict[str, Path], results: ResultQueue) -> DistroDetails:
        os_name = None
        vhdx_size = None
        if distro.state == "Running":
            key = (distro.name, distro.version)
            os_name = self._os_names.get(key)
            if os_name is None:
                try:
                    os_name = get_os_pretty_name(distro.name)
                except WslError as exc:
                    results.put(OperationError.from_error("Consultar sistema da distribuição", exc, stale=False))
                if os_name:
                    self._os_names[key] = os_name
        if distro.version == "2":
            try:
                vhdx_size = get_vhdx_size_bytes(distro.name, paths)
            except WslError as exc:
                results.put(OperationError.from_error("Consultar VHDX", exc, stale=False))
        return DistroDetails(distro.name, os_name, vhdx_size)

    def _render_distros(self, distros: list[Distro]) -> None:
        previous = self._distros
        self._has_snapshot = True
        self._distros = {distro.name: distro for distro in distros}
        previous_order = list(previous)
        order_changed = previous_order != list(self._distros)
        top = None
        if order_changed and previous:
            first, _ = self._table.yview()
            top = previous_order[round(first * len(previous))]

        removed = previous.keys() - self._distros.keys()
        if removed:
            self._table.delete(*removed)
        for index, (name, distro) in enumerate(self._distros.items()):
            old = previous.get(name)
            if old is None:
                self._table.insert("", index, iid=name, values=(*self._row_values(distro), "—", "—"))
                continue
            if old != distro:
                for spec, before, after in zip(
                    COLUMN_SPECS[:3], self._row_values(old), self._row_values(distro), strict=True,
                ):
                    if before != after:
                        self._table.set(name, spec.id, after)
                if distro.state != "Running" or old.version != distro.version:
                    self._set_detail_cell(name, "os", "—")
                if old.version != distro.version:
                    self._set_detail_cell(name, "vhdx", "—")
            if order_changed and self._table.index(name) != index:
                self._table.move(name, "", index)

        if top is not None and top in self._distros:
            self._table.yview_moveto(self._table.index(top) / len(self._distros))
        if not distros:
            self.status_var.set("Nenhuma distribuição WSL instalada.")
            return
        status = "1 distribuição encontrada." if len(distros) == 1 else f"{len(distros)} distribuições encontradas."
        self.status_var.set(status)

    @staticmethod
    def _row_values(distro: Distro) -> tuple[str, str, str]:
        label = f"{distro.name} *" if distro.is_default else distro.name
        state = DISTRO_STATE_LABELS.get(distro.state, f"Desconhecido ({distro.state})")
        return label, state, distro.version

    def _set_details(self, details: DistroDetails) -> None:
        self._set_detail_cell(details.name, "os", details.os_name or "—")
        size = format_size(details.vhdx_size) if details.vhdx_size is not None else "—"
        self._set_detail_cell(details.name, "vhdx", size)

    def _set_detail_cell(self, name: str, column: str, value: str) -> None:
        if self._table.set(name, column) != value:
            self._table.set(name, column, value)

    def _selected_distro(self) -> str | None:
        selection = self._table.selection()
        return selection[0] if selection else None

    def _action_target(self, state: str) -> str | None:
        if self._closed.is_set() or self._results is not None:
            return None
        name = self._selected_distro()
        if name is not None and name in self._distros and self._distros[name].state == state:
            return name
        return None

    def _sync_action_controls(self, _event: tk.Event | None = None) -> None:
        idle_state = "normal" if self._results is None and not self._closed.is_set() else "disabled"
        for label, button in ((REFRESH_LABEL, self._refresh_button), (SHUTDOWN_LABEL, self._shutdown_button)):
            button.configure(state=idle_state)
            self._distro_menu.entryconfigure(label, state=idle_state)
        self._help_menu.entryconfigure(CHECK_UPDATE_LABEL, state=idle_state)
        for label, button, state in (
            (START_LABEL, self._start_button, "Stopped"),
            (STOP_LABEL, self._stop_button, "Running"),
        ):
            control_state = "normal" if self._action_target(state) is not None else "disabled"
            button.configure(state=control_state)
            self._distro_menu.entryconfigure(label, state=control_state)

    def _on_start(self) -> None:
        name = self._action_target("Stopped")
        if name is None:
            return
        self._submit(partial(self._run_action, partial(start_distro, name), name, "Iniciar distribuição"))

    def _on_stop(self) -> None:
        name = self._action_target("Running")
        if name is None:
            return
        if not messagebox.askyesno(
            WINDOW_TITLE,
            f"Parar a distribuição {name} encerra todos os processos em execução nela. Continuar?",
            icon="warning",
            default="no",
            parent=self,
        ):
            return
        self._submit(partial(self._run_action, partial(stop_distro, name), name, "Parar distribuição"))

    def _on_shutdown_all(self) -> None:
        if self._closed.is_set() or self._results is not None:
            return
        if not messagebox.askyesno(
            WINDOW_TITLE,
            "Isso vai encerrar TODAS as distribuições WSL em execução. Continuar?",
            icon="warning",
        ):
            return
        self._submit(partial(self._run_action, shutdown_all, None, "Encerrar todas as distribuições"))

    def _run_action(
        self, action: Callable[[], None], name: str | None, operation: str, results: ResultQueue, closed: Event,
    ) -> None:
        try:
            action()
        except WslError as exc:
            results.put(OperationError.from_error(operation, exc, show_dialog=True))
            return
        if name is None:
            self._os_names.clear()
        else:
            self._os_names = {key: value for key, value in self._os_names.items() if key[0] != name}
        self._load_distros(results, closed)
