"""Testes de wsl_manager.py sem wsl.exe ou registro reais."""
from __future__ import annotations

import json
import sys
import unittest
from errno import EACCES
from pathlib import Path
from subprocess import CompletedProcess, TimeoutExpired
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, call, patch
from urllib.error import HTTPError, URLError

from wsl_manager import (
    WSL_LATEST_RELEASE_URL,
    Distro,
    DistroState,
    WslAccessError,
    WslCommandError,
    WslError,
    WslNotFoundError,
    WslOutputError,
    WslTimeoutError,
    _decode_console_table,
    _parse_distro_list,
    _resolve_wsl_executable,
    check_wsl_update,
    format_size,
    get_vhdx_paths,
    get_vhdx_size_bytes,
    list_distros,
    shutdown_all,
    start_distro,
    stop_distro,
    update_wsl,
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

    def test_linha_curta_invalida_a_tabela(self) -> None:
        output = "NAME      STATE     VERSION\n" "  incompleta\n" "  Ubuntu  Running   2\n"
        with self.assertRaises(WslOutputError):
            _parse_distro_list(output)

    def test_saida_so_com_cabecalho(self) -> None:
        self.assertEqual(_parse_distro_list("NAME      STATE     VERSION\n"), [])

    def test_saida_vazia(self) -> None:
        with self.assertRaises(WslOutputError):
            _parse_distro_list("")

    def test_saida_real(self) -> None:
        fixture = Path(__file__).with_name("fixtures") / "wsl-list-verbose.txt"
        distros = _parse_distro_list(fixture.read_text(encoding="utf-8"))
        self.assertEqual(distros, [
            Distro("Ubuntu", "Running", "2", True),
            Distro("Alpine", "Stopped", "2", False),
            Distro("Ubuntu-20.04", "Stopped", "2", False),
        ])

    def test_preserva_nome_e_estado_inedito(self) -> None:
        raw = "NAME          STATE             VERSION\n* Ubuntu Lab    Future State      2\n"
        self.assertEqual(_parse_distro_list(raw), [Distro("Ubuntu Lab", "Future State", "2", True)])

    def test_normaliza_estados_conhecidos(self) -> None:
        for state in DistroState:
            with self.subTest(state=state):
                distro = Distro("Ubuntu", state.value.upper(), "2", True)
                self.assertIs(distro.state, state)


class DecodeConsoleTableTests(unittest.TestCase):
    def test_utf16_com_bom(self) -> None:
        raw = "NAME\tSTATE\n".encode("utf-16")  # inclui BOM
        self.assertEqual(_decode_console_table(raw), "NAME\tSTATE\n")

    def test_utf16le_sem_bom(self) -> None:
        raw = "NAME\tSTATE\n".encode("utf-16-le")  # sem BOM
        self.assertEqual(_decode_console_table(raw), "NAME\tSTATE\n")

    def test_fallback_utf8(self) -> None:
        raw = b"erro!"
        self.assertEqual(len(raw) % 2, 1)
        self.assertEqual(_decode_console_table(raw), "erro!")

    def test_utf8_com_numero_par_de_bytes(self) -> None:
        raw = b"Falha na execu\xc3\xa7\xc3\xa3o!"
        self.assertEqual(len(raw) % 2, 0)
        self.assertEqual(_decode_console_table(raw), "Falha na execução!")


class WslListTests(unittest.TestCase):
    def test_erro_de_formato_com_codigo_de_saida_zero_nao_vira_lista_vazia(self) -> None:
        for raw in (
            b"Aviso do WSL\n",
            b"NAME STATE VERSION\n  Ubuntu  Running  x\n",
            b"NAME STATE VERSION\n  Ubuntu  Running  2  3\n",
            b"NAME STATE VERSION\n  Ubuntu  Running  2\n  Ubuntu  Stopped  2\n",
        ):
            with (
                self.subTest(raw=raw),
                patch("wsl_manager._run_wsl", return_value=CompletedProcess("wsl", 0, raw, b"")) as run,
                self.assertRaises(WslOutputError) as raised,
            ):
                list_distros()
            self.assertEqual(raised.exception.detail, raw.decode())
            run.assert_called_once_with(["--list", "--verbose"])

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
            self.assertRaisesRegex(WslCommandError, "Falha ao listar") as raised,
        ):
            list_distros()
        self.assertEqual(raised.exception.returncode, 2)
        self.assertEqual(raised.exception.detail, "Acesso negado")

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
            self.assertEqual(raised.exception.detail, "Falha ao listar")


class WslExecutableTests(unittest.TestCase):
    def test_caminho_de_sistema_em_cada_arquitetura(self) -> None:
        with TemporaryDirectory() as directory:
            windows = Path(directory)
            with patch("wsl_manager._system_windows_directory", return_value=windows):
                with patch("wsl_manager.sys.maxsize", 2**31 - 1):
                    self.assertEqual(_resolve_wsl_executable(), windows / "System32" / "wsl.exe")
                    (windows / "Sysnative").mkdir()
                    self.assertEqual(_resolve_wsl_executable(), windows / "Sysnative" / "wsl.exe")
                with patch("wsl_manager.sys.maxsize", 2**63 - 1):
                    self.assertEqual(_resolve_wsl_executable(), windows / "System32" / "wsl.exe")

    def test_executavel_ausente_ou_sem_permissao_nao_tenta_path(self) -> None:
        executable = Path("/Windows/System32/wsl.exe")
        for cause, error, message in (
            (FileNotFoundError(), WslNotFoundError, "Verifique se o WSL está instalado"),
            (PermissionError(EACCES, "negado", "/privado"), WslAccessError, "Verifique as permissões"),
        ):
            with (
                self.subTest(cause=cause),
                patch("wsl_manager._resolve_wsl_executable", return_value=executable),
                patch("wsl_manager.subprocess.run", side_effect=cause) as run,
                self.assertRaisesRegex(error, message) as raised,
            ):
                list_distros()
            self.assertNotIn("/privado", str(raised.exception))
            run.assert_called_once()
            self.assertEqual(run.call_args.args[0], [str(executable), "--list", "--verbose"])


class WslProcessTestCase(unittest.TestCase):
    def setUp(self) -> None:
        resolver = patch("wsl_manager._resolve_wsl_executable", return_value=Path("/Windows/System32/wsl.exe"))
        resolver.start()
        self.addCleanup(resolver.stop)


class WslActionTests(WslProcessTestCase):
    def test_codigo_de_saida_e_timeout_das_acoes(self) -> None:
        actions = (
            (start_distro, ("Ubuntu",), ["-d", "Ubuntu", "-e", "true"], "iniciar a distribuição"),
            (stop_distro, ("Ubuntu",), ["--terminate", "Ubuntu"], "parar a distribuição"),
            (shutdown_all, (), ["--shutdown"], "encerrar todas as distros"),
        )
        for action, args, cmd, operation in actions:
            with self.subTest(operation=operation), patch("wsl_manager.subprocess.run") as run:
                run.return_value = CompletedProcess(cmd, 0, b"", b"")
                self.assertIsNone(action(*args))
                self.assertEqual(run.call_args.args[0], [str(Path("/Windows/System32/wsl.exe")), *cmd])

                run.return_value = CompletedProcess(cmd, 1, b"", "Falha!".encode("utf-16-le"))
                with self.assertRaises(WslCommandError) as raised:
                    action(*args)
                self.assertEqual(raised.exception.returncode, 1)
                self.assertEqual(raised.exception.stderr, "Falha!")
                self.assertIn(operation, str(raised.exception))
                self.assertIn("Falha!", raised.exception.detail)

                run.side_effect = TimeoutExpired(cmd, 15)
                with self.assertRaises(WslTimeoutError):
                    action(*args)

    def test_usa_stdout_quando_stderr_esta_vazio(self) -> None:
        result = CompletedProcess(["--shutdown"], 3, b"erro", b"")
        with (
            patch("wsl_manager.subprocess.run", return_value=result),
            self.assertRaisesRegex(WslCommandError, "Falha ao encerrar") as raised,
        ):
            shutdown_all()
        self.assertEqual(raised.exception.detail, "erro")


class WslUpdateTests(WslProcessTestCase):
    def test_compara_versoes_numericamente_sem_depender_do_idioma(self) -> None:
        for text, encoding, tag, available in (
            ("Versão do WSL: 2.9.9.0\r\nVersão do kernel: 99.5.1", "utf-16-le", "2.10.0", True),
            ("WSL 版本： 2.10.0.0", "utf-8", "v2.10.0", False),
            ("WSL version: 3.0.0", "utf-16", "2.10.0", False),
        ):
            with (
                self.subTest(text=text),
                patch("wsl_manager.subprocess.run", return_value=CompletedProcess([], 0, text.encode(encoding), b""))
                as runner,
                patch("wsl_manager.urlopen") as http,
            ):
                http.return_value.__enter__.return_value.read.return_value = json.dumps({
                    "tag_name": tag, "draft": False, "prerelease": False,
                }).encode()
                result = check_wsl_update()
                self.assertEqual(result.available, available)
                self.assertEqual(result.latest, tag.removeprefix("v"))
                runner.assert_called_once()
                self.assertEqual(runner.call_args.args[0][1:], ["--version"])
                self.assertEqual(http.call_args.args[0].full_url, WSL_LATEST_RELEASE_URL)
                self.assertEqual(http.call_args.kwargs["timeout"], 8)

    def test_wsl_antigo_nao_consulta_github_ou_confunde_versao_do_kernel(self) -> None:
        for code, output in (
            (1, b"Invalid command line option: --version"),
            (0, b"Kernel version: 6.6.1"),
        ):
            with (
                self.subTest(code=code),
                patch("wsl_manager.subprocess.run", return_value=CompletedProcess([], code, output, b"")),
                patch("wsl_manager.urlopen") as http,
            ):
                with self.assertRaisesRegex(WslError, "antigas integradas ao Windows"):
                    check_wsl_update()
                http.assert_not_called()

    def test_distingue_rede_indisponivel_e_limite_do_github(self) -> None:
        for error, message in (
            (URLError("offline"), "Verifique a conexão"),
            (HTTPError(WSL_LATEST_RELEASE_URL, 403, "limit", {"X-RateLimit-Remaining": "0"}, None), "limitou"),
        ):
            with (
                self.subTest(message=message),
                patch("wsl_manager._installed_wsl_version", return_value="2.9.9"),
                patch("wsl_manager.urlopen", side_effect=error),
                self.assertRaisesRegex(WslError, message),
            ):
                check_wsl_update()

    def test_nao_oferece_pre_release_ou_resposta_invalida(self) -> None:
        for response, message in (
            (b'{"tag_name":"3.1.0","draft":false,"prerelease":true}', "versão estável"),
            (b"<html>", "resposta inválida"),
        ):
            with (
                self.subTest(response=response),
                patch("wsl_manager._installed_wsl_version", return_value="2.9.9"),
                patch("wsl_manager.urlopen") as http,
                self.assertRaisesRegex(WslError, message),
            ):
                http.return_value.__enter__.return_value.read.return_value = response
                check_wsl_update()

    def test_instala_pelo_comando_oficial_e_reconhece_reinicio(self) -> None:
        for code, reboot in ((0, False), (3010, True)):
            with self.subTest(code=code), patch("wsl_manager.subprocess.run") as runner:
                runner.return_value = CompletedProcess([], code, b"", b"")
                self.assertEqual(update_wsl(), reboot)
                runner.assert_called_once()
                self.assertEqual(runner.call_args.args[0][1:], ["--update"])
                self.assertIsNone(runner.call_args.kwargs["timeout"])

    def test_instalacao_distingue_permissao_cancelamento_e_falha(self) -> None:
        for code, output, message in (
            (740, b"", "como administrador"),
            (0xFFFFFFFF, b"Error code: Wsl/UpdatePackage/0x800702E4", "como administrador"),
            (1223, b"", "foi cancelada"),
            (1, b"Falha de download", "Falha ao atualizar"),
        ):
            with (
                self.subTest(code=code),
                patch("wsl_manager.subprocess.run", return_value=CompletedProcess([], code, output, b"")),
                self.assertRaisesRegex(WslCommandError, message) as raised,
            ):
                update_wsl()
            self.assertEqual(raised.exception.detail, output.decode())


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
    def test_subchave_sem_acesso_nao_impede_localizar_outro_vhdx(self) -> None:
        winreg = MagicMock()
        root = object()
        entry = object()
        root_key = MagicMock(__enter__=MagicMock(return_value=root))
        good_key = MagicMock(__enter__=MagicMock(return_value=entry))
        winreg.EnumKey.side_effect = ["inacessível", "válida"]
        winreg.OpenKey.side_effect = [root_key, PermissionError(EACCES, "negado"), good_key]
        winreg.QueryValueEx.side_effect = [("Ubuntu", 1), ("/discos", 1), FileNotFoundError()]
        errors: list[WslAccessError] = []
        with patch.dict(sys.modules, {"winreg": winreg}):
            self.assertEqual(get_vhdx_paths({"Ubuntu"}, report_error=errors.append), {
                "Ubuntu": Path("/discos/ext4.vhdx"),
            })
        self.assertEqual([error.code for error in errors], [EACCES])
        self.assertEqual(winreg.EnumKey.call_args_list, [call(root, 0), call(root, 1)])

    def test_registro_ausente_difere_de_acesso_negado(self) -> None:
        winreg = MagicMock()
        with patch.dict(sys.modules, {"winreg": winreg}):
            winreg.OpenKey.side_effect = FileNotFoundError()
            self.assertEqual(get_vhdx_paths({"Ubuntu"}), {})
            winreg.OpenKey.side_effect = PermissionError(EACCES, "negado", "/privado")
            with self.assertRaisesRegex(WslAccessError, "registro do WSL") as raised:
                get_vhdx_paths({"Ubuntu"})
        self.assertEqual(raised.exception.code, EACCES)
        self.assertNotIn("/privado", str(raised.exception))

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
