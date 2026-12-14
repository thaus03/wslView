"""Funções de baixo nível para interagir com o WSL via wsl.exe."""
from __future__ import annotations

import subprocess
from collections.abc import Mapping, Set
from dataclasses import dataclass
from pathlib import Path

CREATE_NO_WINDOW = 0x08000000
WSL_EXE = "wsl.exe"
LXSS_REGISTRY_PATH = r"Software\Microsoft\Windows\CurrentVersion\Lxss"


@dataclass
class Distro:
    name: str
    state: str
    version: str
    is_default: bool


class WslError(RuntimeError):
    """Classe base para erros ao interagir com o wsl.exe."""


class WslNotFoundError(WslError):
    """Levantado quando wsl.exe não está disponível no sistema."""


class WslCommandError(WslError):
    """Levantado quando wsl.exe roda mas retorna um erro (returncode != 0)."""

    def __init__(self, message: str, returncode: int, stderr: str) -> None:
        super().__init__(message)
        self.returncode = returncode
        self.stderr = stderr


class WslTimeoutError(WslError):
    """Levantado quando wsl.exe não responde dentro do tempo limite."""


def _run_wsl(args: list[str], timeout: float | None = 15) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(
            [WSL_EXE, *args],
            capture_output=True,
            check=False,
            creationflags=CREATE_NO_WINDOW,
            timeout=timeout,
        )
    except FileNotFoundError as exc:
        raise WslNotFoundError("wsl.exe não encontrado neste sistema") from exc
    except subprocess.TimeoutExpired as exc:
        raise WslTimeoutError(
            f"wsl.exe não respondeu a tempo (comando: {' '.join(args)})"
        ) from exc


def _decode_console_table(raw: bytes) -> str:
    """Decodifica texto do wsl.exe em UTF-16 ou UTF-8 (WSL_UTF8=1)."""
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16", errors="replace")
    if raw[1::2].count(b"\0") > raw[::2].count(b"\0"):
        return raw.decode("utf-16-le", errors="replace")
    return raw.decode("utf-8-sig", errors="replace")


def _decode_linux_output(raw: bytes) -> str:
    """Decodifica a saída repassada por um programa Linux rodado via `wsl -e` (UTF-8)."""
    return raw.decode("utf-8", errors="replace")


def _parse_distro_list(output: str) -> list[Distro]:
    """Parseia a saída de `wsl --list --verbose` já decodificada.

    Função pura (sem subprocess) para poder ser testada com `unittest`
    fora do Windows — `subprocess.run(creationflags=...)` levanta
    ValueError em qualquer SO que não seja Windows, então extrair o
    parsing do corpo de list_distros() é o que torna esse trecho
    testável em Linux/CI.
    """
    distros: list[Distro] = []
    lines = [line for line in output.splitlines() if line.strip()]
    for line in lines[1:]:
        is_default = line.strip().startswith("*")
        cleaned = line.replace("*", "", 1).strip()
        parts = cleaned.split()
        if len(parts) < 3:
            continue
        name, state, version = parts[0], parts[1], parts[2]
        distros.append(Distro(name=name, state=state, version=version, is_default=is_default))
    return distros


def _confirm_no_distros() -> bool:
    try:
        result = _run_wsl(["--list", "--all", "--quiet"])
    except (WslError, OSError):
        return False
    return (
        result.returncode == 0
        and not _decode_console_table(result.stdout).strip()
        and not _decode_console_table(result.stderr).strip()
    )


def list_distros() -> list[Distro]:
    """Lista as distros WSL instaladas com nome, estado e versão."""
    result = _run_wsl(["--list", "--verbose"])
    if result.returncode != 0:
        if _confirm_no_distros():
            return []
        stderr_text = _decode_console_table(result.stderr).strip()
        detail = stderr_text or _decode_console_table(result.stdout).strip()
        raise WslCommandError(
            detail or "wsl.exe retornou um erro ao listar as distros.",
            result.returncode,
            stderr_text,
        )
    return _parse_distro_list(_decode_console_table(result.stdout))


def _run_action(args: list[str], operation: str) -> None:
    result = _run_wsl(args)
    if result.returncode == 0:
        return
    stderr = _decode_console_table(result.stderr).strip()
    detail = stderr or _decode_console_table(result.stdout).strip()
    message = f"Falha ao {operation} (código {result.returncode})."
    if detail:
        message = f"{message}\n{detail}"
    raise WslCommandError(message, result.returncode, stderr)


def start_distro(name: str) -> None:
    """Inicia (ou 'acorda') a distro informada."""
    _run_action(["-d", name, "-e", "true"], f"iniciar {name}")


def stop_distro(name: str) -> None:
    """Termina a distro informada."""
    _run_action(["--terminate", name], f"parar {name}")


def shutdown_all() -> None:
    """Encerra todas as distros WSL em execução."""
    _run_action(["--shutdown"], "encerrar todas as distros")


def get_os_pretty_name(name: str) -> str | None:
    """Lê o PRETTY_NAME de /etc/os-release de uma distro em execução.

    Só deve ser chamada para distros já "Running": rodar em uma distro
    parada a iniciaria como efeito colateral, o que contraria o refresh
    manual e sem custo extra pedido pelo projeto.
    """
    result = _run_wsl(["-d", name, "-e", "cat", "/etc/os-release"])
    if result.returncode != 0:
        return None
    for line in _decode_linux_output(result.stdout).splitlines():
        if line.startswith("PRETTY_NAME="):
            return line.split("=", 1)[1].strip().strip('"')
    return None


def get_vhdx_paths(names: Set[str]) -> dict[str, Path]:
    """Indexa os discos WSL2 solicitados em uma única leitura do registro."""
    paths: dict[str, Path] = {}
    if not names:
        return paths
    import winreg  # import local: mantém o módulo importável fora do Windows

    try:
        lxss_key_cm = winreg.OpenKey(winreg.HKEY_CURRENT_USER, LXSS_REGISTRY_PATH)
    except OSError:
        return paths

    with lxss_key_cm as lxss_key:
        index = 0
        while True:
            try:
                subkey_name = winreg.EnumKey(lxss_key, index)
            except OSError:
                break
            index += 1
            try:
                with winreg.OpenKey(lxss_key, subkey_name) as subkey:
                    distro_name, _ = winreg.QueryValueEx(subkey, "DistributionName")
                    if distro_name not in names or distro_name in paths:
                        continue
                    base_path, _ = winreg.QueryValueEx(subkey, "BasePath")
                    try:
                        filename, _ = winreg.QueryValueEx(subkey, "VhdFileName")
                    except FileNotFoundError:
                        filename = "ext4.vhdx"
            except OSError:
                continue
            paths[distro_name] = Path(base_path) / filename
            if len(paths) == len(names):
                break
    return paths


def get_vhdx_size_bytes(name: str, paths: Mapping[str, Path] | None = None) -> int | None:
    """Tamanho em bytes do arquivo de disco da distro informada.

    Só faz sentido para distros WSL2 (Distro.version == "2"); WSL1 usa
    uma árvore de diretórios real, sem VHDX algum — o chamador deve
    checar a versão antes de chamar esta função.
    """
    vhdx_path = (get_vhdx_paths({name}) if paths is None else paths).get(name)
    if vhdx_path is None:
        return None
    try:
        return vhdx_path.stat().st_size
    except OSError:
        return None


def format_size(size_bytes: int) -> str:
    """Formata um tamanho em bytes como string legível (B/KiB/MiB/GiB/TiB)."""
    if size_bytes < 1024:
        return f"{size_bytes} B"
    size = float(size_bytes)
    for unit in ("KiB", "MiB", "GiB", "TiB"):
        size /= 1024
        if round(size, 1) < 1024 or unit == "TiB":
            return f"{size:.1f} {unit}"
    return f"{size:.1f} TiB"
