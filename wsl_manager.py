"""Funções de baixo nível para interagir com o WSL via wsl.exe."""
from __future__ import annotations

import ctypes
import json
import re
import subprocess
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import Enum
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

CREATE_NO_WINDOW = 0x08000000
WSL_EXE = "wsl.exe"
LXSS_REGISTRY_PATH = r"Software\Microsoft\Windows\CurrentVersion\Lxss"
WSL_LATEST_RELEASE_URL = "https://api.github.com/repos/microsoft/WSL/releases/latest"


class DistroState(str, Enum):
    RUNNING = "Running"
    STOPPED = "Stopped"
    INSTALLING = "Installing"
    UNINSTALLING = "Uninstalling"
    CONVERTING = "Converting"
    EXPORTING = "Exporting"
    COMPACTING = "Compacting"


_DISTRO_STATES = {state.value.casefold(): state for state in DistroState}


@dataclass
class Distro:
    name: str
    state: str
    version: str
    is_default: bool

    def __post_init__(self) -> None:
        self.state = _DISTRO_STATES.get(self.state.casefold(), self.state)


@dataclass(frozen=True)
class WslUpdateCheck:
    installed: str
    latest: str
    available: bool


class WslError(RuntimeError):
    """Classe base para erros ao interagir com o wsl.exe."""

    category = "Falha do WSL"


class _WslSystemError(WslError):
    def __init__(self, message: str, cause: OSError | None = None) -> None:
        super().__init__(message)
        self.code = getattr(cause, "winerror", None) or (cause.errno if cause else None)
        self.detail = str(cause) if cause else ""


class WslNotFoundError(_WslSystemError):
    """Levantado quando wsl.exe não está disponível no sistema."""

    category = "Executável ausente"


class WslAccessError(_WslSystemError):
    category = "Falha de acesso"


class WslCommandError(WslError):
    """Levantado quando wsl.exe roda mas retorna um erro (returncode != 0)."""

    category = "Erro do comando"

    def __init__(self, message: str, returncode: int, stderr: str, detail: str = "") -> None:
        super().__init__(message)
        self.returncode = returncode
        self.stderr = stderr
        self.detail = detail or stderr


class WslTimeoutError(WslError):
    """Levantado quando wsl.exe não responde dentro do tempo limite."""

    category = "Tempo limite"

    def __init__(self, message: str, cause: subprocess.TimeoutExpired | None = None) -> None:
        super().__init__(message)
        self.detail = f"Comando: {cause.cmd!r}\nLimite: {cause.timeout} s" if cause else ""


class WslOutputError(WslError):
    category = "Saída não reconhecida"

    def __init__(self, detail: str) -> None:
        super().__init__("O WSL retornou uma lista de distribuições em formato não reconhecido. Tente novamente.")
        self.detail = detail


def _system_windows_directory() -> Path:
    if sys.platform != "win32":
        raise FileNotFoundError
    buffer = ctypes.create_unicode_buffer(32768)
    length = ctypes.windll.kernel32.GetSystemWindowsDirectoryW(buffer, len(buffer))
    if not 0 < length < len(buffer):
        raise ctypes.WinError()
    return Path(buffer.value)


def _resolve_wsl_executable() -> Path:
    windows = _system_windows_directory()
    sysnative = windows / "Sysnative"
    if sys.maxsize <= 2**32 and sysnative.is_dir():
        return sysnative / WSL_EXE
    return windows / "System32" / WSL_EXE


def _access_error(resource: str, exc: OSError) -> WslAccessError:
    if isinstance(exc, PermissionError) or getattr(exc, "winerror", None) in (5, 740):
        message = f"Acesso negado: {resource}. Verifique as permissões e tente novamente."
    else:
        message = f"Falha ao acessar: {resource}. Tente novamente."
    return WslAccessError(message, exc)


def _run_wsl(args: list[str], timeout: float | None = 15) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(
            [str(_resolve_wsl_executable()), *args],
            capture_output=True,
            check=False,
            creationflags=CREATE_NO_WINDOW,
            timeout=timeout,
        )
    except FileNotFoundError as exc:
        raise WslNotFoundError("wsl.exe não encontrado. Verifique se o WSL está instalado no Windows.", exc) from exc
    except subprocess.TimeoutExpired as exc:
        raise WslTimeoutError("O WSL não respondeu a tempo. Tente novamente.", exc) from exc
    except OSError as exc:
        if args == ["--update"] and (
            isinstance(exc, PermissionError) or getattr(exc, "winerror", None) in (5, 740)
        ):
            raise WslAccessError(
                "A atualização requer permissão. Abra o wslView como administrador e tente novamente.", exc,
            ) from exc
        raise _access_error("wsl.exe", exc) from exc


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
    """Valida e interpreta a tabela de `wsl --list --verbose` já decodificada."""
    lines = [line for line in output.splitlines() if line.strip()]
    if not lines or lines[0].split() != ["NAME", "STATE", "VERSION"]:
        raise WslOutputError(output)

    distros: list[Distro] = []
    names: set[str] = set()
    for line in lines[1:]:
        row = line.strip()
        is_default = row.startswith("*")
        if is_default:
            row = row[1:].lstrip()
        parts = re.split(r"\s{2,}|\t+", row)
        if len(parts) < 3:
            parts = row.rsplit(maxsplit=2)
        if len(parts) != 3:
            raise WslOutputError(output)
        name, state, version = parts
        if not re.fullmatch(r"[1-9][0-9]*", version) or name in names:
            raise WslOutputError(output)
        names.add(name)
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
            f"Falha ao listar as distribuições WSL (código {result.returncode}).",
            result.returncode,
            stderr_text,
            detail,
        )
    return _parse_distro_list(_decode_console_table(result.stdout))


def _run_action(args: list[str], operation: str) -> None:
    result = _run_wsl(args)
    if result.returncode == 0:
        return
    stderr = _decode_console_table(result.stderr).strip()
    detail = stderr or _decode_console_table(result.stdout).strip()
    message = f"Falha ao {operation} (código {result.returncode})."
    raise WslCommandError(message, result.returncode, stderr, detail)


def start_distro(name: str) -> None:
    """Inicia (ou 'acorda') a distro informada."""
    _run_action(["-d", name, "-e", "true"], "iniciar a distribuição")


def stop_distro(name: str) -> None:
    """Termina a distro informada."""
    _run_action(["--terminate", name], "parar a distribuição")


def shutdown_all() -> None:
    """Encerra todas as distros WSL em execução."""
    _run_action(["--shutdown"], "encerrar todas as distros")


def _installed_wsl_version() -> str:
    result = _run_wsl(["--version"])
    stdout = _decode_console_table(result.stdout).strip()
    first_line = stdout.partition("\n")[0].rstrip()
    match = re.fullmatch(r"[^:：]+[:：]\s*([0-9]{1,10}(?:\.[0-9]{1,10}){2,3})", first_line)
    if result.returncode == 0 and match and re.search(r"\bWSL\b", first_line, re.IGNORECASE):
        return match[1]
    message = (
        "O WSL não informou a versão do pacote. Versões antigas integradas ao Windows "
        "podem não oferecer wsl --version. Consulte o Windows Update para essas versões."
    )
    if result.returncode != 0:
        stderr = _decode_console_table(result.stderr).strip()
        detail = stderr or stdout
        if "--version" not in detail:
            message = (
                f"Não foi possível consultar a versão do WSL (código {result.returncode}). "
                "Versões antigas integradas ao Windows podem não oferecer wsl --version."
            )
        raise WslCommandError(message, result.returncode, stderr, detail)
    raise WslError(message)


def _latest_wsl_version() -> str:
    request = Request(WSL_LATEST_RELEASE_URL, headers={
        "Accept": "application/vnd.github+json",
        "User-Agent": "wslView",
    })
    try:
        with urlopen(request, timeout=8) as response:
            payload = json.loads(response.read(1024 * 1024))
    except HTTPError as exc:
        if exc.code == 429 or (exc.code == 403 and exc.headers.get("X-RateLimit-Remaining") == "0"):
            raise WslError("O GitHub limitou as consultas de atualização. Tente novamente mais tarde.") from exc
        raise WslError(f"O GitHub não respondeu à consulta de atualização (HTTP {exc.code}).") from exc
    except (OSError, HTTPException) as exc:
        raise WslError("Não foi possível conectar ao GitHub. Verifique a conexão e tente novamente.") from exc
    except (ValueError, RecursionError) as exc:
        raise WslError("O GitHub retornou uma resposta inválida para a versão estável do WSL.") from exc
    if isinstance(payload, dict) and payload.get("draft") is False and payload.get("prerelease") is False:
        tag = payload.get("tag_name")
        if isinstance(tag, str) and (match := re.fullmatch(r"v?([0-9]{1,10}(?:\.[0-9]{1,10}){2,3})", tag)):
            return match[1]
    raise WslError("Não foi possível identificar uma versão estável do WSL na resposta do GitHub.")


def _wsl_version_key(version: str) -> tuple[int, ...]:
    parts = tuple(map(int, version.split(".")))
    return parts + (0,) * (4 - len(parts))


def check_wsl_update() -> WslUpdateCheck:
    """Compara o pacote instalado com a publicação estável da Microsoft."""
    installed = _installed_wsl_version()
    latest = _latest_wsl_version()
    return WslUpdateCheck(installed, latest, _wsl_version_key(installed) < _wsl_version_key(latest))


def update_wsl() -> bool:
    """Executa o atualizador oficial; retorna se o comando pediu reinicialização."""
    result = _run_wsl(["--update"], timeout=None)
    code = result.returncode & 0xFFFFFFFF
    if code == 0:
        return False
    if code in (3010, 0x80070BC2):
        return True

    stderr = _decode_console_table(result.stderr).strip()
    stdout = _decode_console_table(result.stdout).strip()
    detail = stderr or stdout
    output = f"{stdout}\n{stderr}"
    message = f"Falha ao atualizar o WSL (código {result.returncode})."
    if code in (5, 740, 0x80070005, 0x800702E4) or re.search(
        r"\b(?:ERROR_ELEVATION_REQUIRED|ERROR_ACCESS_DENIED|E_ACCESSDENIED|0x800702E4|0x80070005)\b",
        output, re.IGNORECASE,
    ):
        message = "A atualização requer permissão. Abra o wslView como administrador e tente novamente."
    elif code in (1223, 1602, 0x800704C7, 0x80070642) or re.search(
        r"\b(?:ERROR_CANCELLED|ERROR_INSTALL_USEREXIT|0x800704C7|0x80070642)\b", output, re.IGNORECASE,
    ):
        message = "A instalação da atualização do WSL foi cancelada."
    raise WslCommandError(message, result.returncode, stderr, detail)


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


def get_vhdx_paths(
    names: set[str], *, report_error: Callable[[WslAccessError], None] | None = None,
) -> dict[str, Path]:
    """Indexa os discos WSL2 solicitados em uma única leitura do registro."""
    paths: dict[str, Path] = {}
    if not names:
        return paths
    def report(exc: OSError) -> None:
        error = _access_error("o registro do WSL", exc)
        if report_error is None:
            raise error from exc
        report_error(error)

    try:
        import winreg  # import local: mantém o módulo importável fora do Windows
    except ImportError:
        if report_error is None:
            raise WslAccessError("O registro do WSL só está disponível no Windows.") from None
        report_error(WslAccessError("O registro do WSL só está disponível no Windows."))
        return paths

    try:
        lxss_key_cm = winreg.OpenKey(winreg.HKEY_CURRENT_USER, LXSS_REGISTRY_PATH)
    except FileNotFoundError:
        return paths
    except OSError as exc:
        report(exc)
        return paths

    with lxss_key_cm as lxss_key:
        index = 0
        while True:
            try:
                subkey_name = winreg.EnumKey(lxss_key, index)
            except OSError as exc:
                if getattr(exc, "winerror", None) != 259:
                    report(exc)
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
            except FileNotFoundError:
                continue
            except OSError as exc:
                report(exc)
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
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise _access_error("o arquivo VHDX", exc) from exc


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
