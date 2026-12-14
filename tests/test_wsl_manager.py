"""Testes de wsl_manager.py sem wsl.exe ou registro reais."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from subprocess import CompletedProcess, TimeoutExpired
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, call, patch

from wsl_manager import (
    Distro,
    WslCommandError,
    WslTimeoutError,
    _decode_console_table,
    _parse_distro_list,
    format_size,
    get_vhdx_size_bytes,
    list_distros,
    shutdown_all,
    start_distro,
    stop_distro,
)


class ParseDistroListTests(unittest.TestCase):
    def test_marca_distro_padrao(self) -> None:
        output = "NAME      STATE     VERSION\n" "* Ubuntu   Running   2\n"
        distros = _parse_distro_list(output)
        self.assertEqual(distros, [Distro(name="Ubuntu", state="Running", version="2", is_default=True)])

    def test_distro_nao_padrao(self) -> None:
        output = "NAME      STATE     VERSION\n" "  Debian  Stopped   1\n"
        distros = _parse_distro_list(output)
        self.assertEqual(distros, [Distro(name="Debian", state="Stopped", version="1", is_default=False)])

    def test_varias_distros(self) -> None:
        output = (
            "NAME       STATE     VERSION\n"
            "* Ubuntu   Running   2\n"
            "  Debian   Stopped   1\n"
            "  Alpine   Stopped   2\n"
        )
        distros = _parse_distro_list(output)
        self.assertEqual(len(distros), 3)
        self.assertEqual([d.name for d in distros], ["Ubuntu", "Debian", "Alpine"])
        self.assertTrue(distros[0].is_default)
        self.assertFalse(distros[1].is_default)

    def test_linha_curta_e_descartada(self) -> None:
        output = "NAME      STATE     VERSION\n" "  incompleta\n" "  Ubuntu  Running   2\n"
        distros = _parse_distro_list(output)
        self.assertEqual(len(distros), 1)
        self.assertEqual(distros[0].name, "Ubuntu")

    def test_saida_so_com_cabecalho(self) -> None:
        self.assertEqual(_parse_distro_list("NAME      STATE     VERSION\n"), [])

    def test_saida_vazia(self) -> None:
        self.assertEqual(_parse_distro_list(""), [])


class DecodeConsoleTableTests(unittest.TestCase):
    def test_utf16_com_bom(self) -> None:
        raw = "NAME\tSTATE\n".encode("utf-16")  # inclui BOM
        self.assertEqual(_decode_console_table(raw), "NAME\tSTATE\n")

    def test_utf16le_sem_bom(self) -> None:
        raw = "NAME\tSTATE\n".encode("utf-16-le")  # sem BOM
        self.assertEqual(_decode_console_table(raw), "NAME\tSTATE\n")

    def test_fallback_utf8(self) -> None:
        raw = "erro!".encode("utf-8")
        self.assertEqual(len(raw) % 2, 1)
        self.assertEqual(_decode_console_table(raw), "erro!")

    def test_utf8_com_numero_par_de_bytes(self) -> None:
        raw = b"Falha na execu\xc3\xa7\xc3\xa3o!"
        self.assertEqual(len(raw) % 2, 0)
        self.assertEqual(_decode_console_table(raw), "Falha na execução!")


class WslListTests(unittest.TestCase):
    def test_lista_tabela_utf8_par_com_crlf(self) -> None:
        raw = b"NAME STATE VERSION\r\n* Ubuntu Running 2\r\n"
        self.assertEqual(len(raw) % 2, 0)
        with patch("wsl_manager._run_wsl", return_value=CompletedProcess("wsl", 0, raw, b"")):
            self.assertEqual(list_distros(), [Distro("Ubuntu", "Running", "2", True)])

    def test_confirma_lista_vazia_com_modo_quiet(self) -> None:
        verbose = CompletedProcess("wsl", 1, "Nenhuma distro".encode("utf-16-le"), b"")
        quiet = CompletedProcess("wsl", 0, b"", b"")
        with patch("wsl_manager._run_wsl", side_effect=[verbose, quiet]) as run:
            self.assertEqual(list_distros(), [])
        self.assertEqual(run.call_args_list, [
            call(["--list", "--verbose"]),
            call(["--list", "--all", "--quiet"]),
        ])

    def test_exibe_stderr_quando_modo_quiet_lista_distro(self) -> None:
        verbose = CompletedProcess("wsl", 2, b"", "Acesso negado".encode("utf-16-le"))
        quiet = CompletedProcess("wsl", 0, "Ubuntu\n".encode("utf-16-le"), b"")
        with (
            patch("wsl_manager._run_wsl", side_effect=[verbose, quiet]),
            self.assertRaisesRegex(WslCommandError, "Acesso negado") as raised,
        ):
            list_distros()
        self.assertEqual(raised.exception.returncode, 2)

    def test_preserva_stdout_original_quando_modo_quiet_falha(self) -> None:
        verbose = CompletedProcess("wsl", 2, "Falha ao listar".encode("utf-16-le"), b"")
        for quiet in (CompletedProcess("wsl", 3, b"", b""), WslTimeoutError("timeout")):
            with (
                self.subTest(quiet=quiet),
                patch("wsl_manager._run_wsl", side_effect=[verbose, quiet]),
                self.assertRaisesRegex(WslCommandError, "Falha ao listar") as raised,
            ):
                list_distros()
            self.assertEqual(raised.exception.returncode, 2)


class WslActionTests(unittest.TestCase):
    def test_codigo_de_saida_e_timeout_das_acoes(self) -> None:
        actions = (
            (start_distro, ("Ubuntu",), ["-d", "Ubuntu", "-e", "true"], "iniciar Ubuntu"),
            (stop_distro, ("Ubuntu",), ["--terminate", "Ubuntu"], "parar Ubuntu"),
            (shutdown_all, (), ["--shutdown"], "encerrar todas as distros"),
        )
        for action, args, cmd, operation in actions:
            with self.subTest(operation=operation), patch("wsl_manager.subprocess.run") as run:
                run.return_value = CompletedProcess(cmd, 0, b"", b"")
                self.assertIsNone(action(*args))
                self.assertEqual(run.call_args.args[0], ["wsl.exe", *cmd])

                run.return_value = CompletedProcess(cmd, 1, b"", "Falha!".encode("utf-16-le"))
                with self.assertRaises(WslCommandError) as raised:
                    action(*args)
                self.assertEqual(raised.exception.returncode, 1)
                self.assertEqual(raised.exception.stderr, "Falha!")
                self.assertIn(operation, str(raised.exception))
                self.assertIn("Falha!", str(raised.exception))

                run.side_effect = TimeoutExpired(cmd, 15)
                with self.assertRaises(WslTimeoutError):
                    action(*args)

    def test_usa_stdout_quando_stderr_esta_vazio(self) -> None:
        result = CompletedProcess(["--shutdown"], 3, b"erro", b"")
        with (
            patch("wsl_manager.subprocess.run", return_value=result),
            self.assertRaisesRegex(WslCommandError, "erro"),
        ):
            shutdown_all()


class FormatSizeTests(unittest.TestCase):
    def test_limites_das_unidades_binarias(self) -> None:
        for size, expected in (
            (1023, "1023 B"),
            (1024, "1.0 KiB"),
            (1536, "1.5 KiB"),
            (1023 * 1024, "1023.0 KiB"),
            (1024 ** 2, "1.0 MiB"),
            (1023 * 1024 ** 2, "1023.0 MiB"),
            (1024 ** 3, "1.0 GiB"),
            (1023 * 1024 ** 3, "1023.0 GiB"),
            (1024 ** 4, "1.0 TiB"),
        ):
            with self.subTest(size=size):
                self.assertEqual(format_size(size), expected)


class VhdxSizeTests(unittest.TestCase):
    @staticmethod
    def _registry_patch(base_path: Path, filename: str | None = None):
        values = {"DistributionName": "Ubuntu", "BasePath": str(base_path)}
        if filename is not None:
            values["VhdFileName"] = filename

        def query_value(_key, name):
            if name not in values:
                raise FileNotFoundError(name)
            return values[name], 1

        winreg = MagicMock()
        winreg.EnumKey.side_effect = ["guid", OSError]
        winreg.QueryValueEx.side_effect = query_value
        return patch.dict(sys.modules, {"winreg": winreg})

    def test_usa_ext4_quando_nome_nao_esta_no_registro(self) -> None:
        with TemporaryDirectory() as directory:
            base_path = Path(directory)
            (base_path / "ext4.vhdx").write_bytes(b"disco padrao")
            with self._registry_patch(base_path):
                self.assertEqual(get_vhdx_size_bytes("Ubuntu"), 12)

    def test_usa_disco_registrado_com_caminho_unicode_e_outro_vhdx(self) -> None:
        with TemporaryDirectory(prefix="Distribuição-") as directory:
            base_path = Path(directory)
            (base_path / "backup.vhdx").write_bytes(b"backup")
            (base_path / "disco da distribuição.vhd").write_bytes(b"disco registrado")
            with self._registry_patch(base_path, "disco da distribuição.vhd"):
                self.assertEqual(get_vhdx_size_bytes("Ubuntu"), 16)

    def test_retorna_none_quando_o_disco_correto_nao_existe(self) -> None:
        with TemporaryDirectory() as directory:
            base_path = Path(directory)
            (base_path / "backup.vhdx").write_bytes(b"backup")
            for filename in (None, "ausente.vhdx"):
                with self.subTest(filename=filename), self._registry_patch(base_path, filename):
                    self.assertIsNone(get_vhdx_size_bytes("Ubuntu"))


if __name__ == "__main__":
    unittest.main()
