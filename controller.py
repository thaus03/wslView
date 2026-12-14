"""Estado e operações do painel, sem dependência de widgets."""
from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from queue import Queue
from threading import Event
from typing import Protocol

from wsl_manager import (
    Distro,
    DistroState,
    WslAccessError,
    WslError,
    WslUpdateCheck,
    check_wsl_update,
    get_os_pretty_name,
    get_vhdx_paths,
    get_vhdx_size_bytes,
    list_distros,
    shutdown_all,
    start_distro,
    stop_distro,
    update_wsl,
)


@dataclass
class WslAdapter:
    list_distros: Callable[[], list[Distro]] = list_distros
    get_os_pretty_name: Callable[[str], str | None] = get_os_pretty_name
    start_distro: Callable[[str], None] = start_distro
    stop_distro: Callable[[str], None] = stop_distro
    shutdown_all: Callable[[], None] = shutdown_all
    check_wsl_update: Callable[[], WslUpdateCheck] = check_wsl_update
    update_wsl: Callable[[], bool] = update_wsl


class VhdxPaths(Protocol):
    def __call__(
        self, names: set[str], *, report_error: Callable[[WslAccessError], None] | None = None,
    ) -> dict[str, Path]: ...


@dataclass
class RegistryAdapter:
    get_vhdx_paths: VhdxPaths = get_vhdx_paths
    get_vhdx_size_bytes: Callable[[str, Mapping[str, Path]], int | None] = get_vhdx_size_bytes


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


class WslController:
    def __init__(self, wsl: WslAdapter | None = None, registry: RegistryAdapter | None = None) -> None:
        self.wsl = wsl if wsl is not None else WslAdapter()
        self.registry = registry if registry is not None else RegistryAdapter()
        self.distros: dict[str, Distro] = {}
        self.has_snapshot = False
        self._os_names: dict[tuple[str, str], str] = {}

    def apply_snapshot(self, distros: list[Distro]) -> dict[str, Distro]:
        previous = self.distros
        self.distros = {distro.name: distro for distro in distros}
        self.has_snapshot = True
        return previous

    def action_target(self, name: str | None, state: DistroState) -> str | None:
        if name is not None and name in self.distros and self.distros[name].state is state:
            return name
        return None

    def load_distros(self, results: ResultQueue, closed: Event) -> None:
        if closed.is_set():
            return
        try:
            distros = self.wsl.list_distros()
        except WslError as exc:
            self._os_names.clear()
            results.put(OperationError.from_error("Listar distribuições", exc))
            return

        results.put(distros)
        if closed.is_set():
            return
        running = {(distro.name, distro.version) for distro in distros if distro.state is DistroState.RUNNING}
        self._os_names = {key: value for key, value in self._os_names.items() if key in running}
        paths = self.registry.get_vhdx_paths(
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
        if distro.state is DistroState.RUNNING:
            key = (distro.name, distro.version)
            os_name = self._os_names.get(key)
            if os_name is None:
                try:
                    os_name = self.wsl.get_os_pretty_name(distro.name)
                except WslError as exc:
                    results.put(OperationError.from_error("Consultar sistema da distribuição", exc, stale=False))
                if os_name:
                    self._os_names[key] = os_name
        if distro.version == "2":
            try:
                vhdx_size = self.registry.get_vhdx_size_bytes(distro.name, paths)
            except WslError as exc:
                results.put(OperationError.from_error("Consultar VHDX", exc, stale=False))
        return DistroDetails(distro.name, os_name, vhdx_size)

    def start(self, name: str, results: ResultQueue, closed: Event) -> None:
        self._run_action(partial(self.wsl.start_distro, name), name, "Iniciar distribuição", results, closed)

    def stop(self, name: str, results: ResultQueue, closed: Event) -> None:
        self._run_action(partial(self.wsl.stop_distro, name), name, "Parar distribuição", results, closed)

    def shutdown(self, results: ResultQueue, closed: Event) -> None:
        self._run_action(self.wsl.shutdown_all, None, "Encerrar todas as distribuições", results, closed)

    def _run_action(
        self, action: Callable[[], None], name: str | None, operation: str, results: ResultQueue, closed: Event,
    ) -> None:
        if closed.is_set():
            return
        try:
            action()
        except WslError as exc:
            results.put(OperationError.from_error(operation, exc, show_dialog=True))
            return
        if name is None:
            self._os_names.clear()
        else:
            self._os_names = {key: value for key, value in self._os_names.items() if key[0] != name}
        self.load_distros(results, closed)

    def check_update(self, results: ResultQueue, closed: Event) -> None:
        if closed.is_set():
            return
        try:
            results.put(self.wsl.check_wsl_update())
        except WslError as exc:
            results.put(OperationError.from_error("Verificar atualização do WSL", exc, show_dialog=True))

    def install_update(self, results: ResultQueue, closed: Event) -> None:
        if closed.is_set():
            return
        try:
            results.put(WslUpdateFinished(self.wsl.update_wsl()))
        except WslError as exc:
            results.put(OperationError.from_error("Instalar atualização do WSL", exc, show_dialog=True))
        self._os_names.clear()
        self.load_distros(results, closed)
