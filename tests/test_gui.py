"""Testes do worker da GUI, sem Tk ou WSL reais."""
from __future__ import annotations

import sys
import unittest
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from subprocess import CompletedProcess, TimeoutExpired
from threading import Event, get_ident
from time import monotonic, sleep
from types import ModuleType, SimpleNamespace
from unittest.mock import MagicMock, Mock, call, patch

from wsl_manager import WslError


class FakeRoot:
    def __init__(self) -> None:
        self.callbacks = {}
        self.title = Mock()
        self.geometry = Mock()
        self.minsize = Mock()
        self.iconbitmap = Mock()
        self.config = Mock()
        self.tk = Mock()
        self.clipboard_clear = Mock()
        self.clipboard_append = Mock()

    def after(self, _delay, callback, *args):
        callback_id = object()
        self.callbacks[callback_id] = (callback, args)
        return callback_id

    def after_idle(self, callback):
        return self.after(0, callback)

    def after_cancel(self, callback_id):
        self.callbacks.pop(callback_id, None)

    def pump(self):
        for callback_id in list(self.callbacks):
            if callback_id in self.callbacks:
                callback, args = self.callbacks.pop(callback_id)
                callback(*args)

    def destroy(self):
        self.callbacks.clear()


class FakeTable:
    def __init__(self):
        self.rows = {}
        self.selected = ()
        self.scroll = 0.0
        self.focus = Mock()
        self.see = Mock()

    def get_children(self):
        return tuple(self.rows)

    def delete(self, *items):
        for item in items:
            del self.rows[item]
        self.selected = tuple(item for item in self.selected if item not in items)

    def insert(self, _parent, index, *, iid, values):
        row = dict(zip(("distro", "state", "version", "os", "vhdx"), values, strict=True))
        items = list(self.rows.items())
        items.insert(index, (iid, row))
        self.rows = dict(items)

    def index(self, item):
        return list(self.rows).index(item)

    def move(self, item, _parent, index):
        row = self.rows.pop(item)
        items = list(self.rows.items())
        items.insert(index, (item, row))
        self.rows = dict(items)

    def yview(self):
        return self.scroll, 1.0

    def yview_moveto(self, fraction):
        self.scroll = fraction

    def set(self, item, column, value=None):
        if value is None:
            return self.rows[item][column]
        self.rows[item][column] = value

    def selection(self):
        return self.selected

    def selection_set(self, item):
        self.selected = (item,)


def _load_gui():
    tk = ModuleType("tkinter")
    tk.messagebox = SimpleNamespace(showerror=Mock(), showinfo=Mock(), askyesno=Mock(return_value=True))
    tk.Menu = Mock(side_effect=lambda *_args, **_kwargs: Mock())
    tk.font = ModuleType("tkinter.font")
    tk.ttk = ModuleType("tkinter.ttk")
    ctk = ModuleType("customtkinter")
    ctk.__version__ = "5.2.2"
    ctk.CTk = FakeRoot
    ctk.CTkFrame = lambda *args, **kwargs: Mock()
    ctk.CTkLabel = lambda *args, **kwargs: Mock()
    ctk.set_appearance_mode = Mock()
    ctk.set_default_color_theme = Mock()
    path = Path(__file__).resolve().parents[1] / "gui.py"
    spec = spec_from_file_location("_test_wslview_gui", path)
    gui = module_from_spec(spec)
    with patch.dict(sys.modules, {
        spec.name: gui,
        "tkinter": tk,
        "tkinter.font": tk.font,
        "tkinter.ttk": tk.ttk,
        "customtkinter": ctk,
        "theme": None,
    }):
        del sys.modules["theme"]
        spec.loader.exec_module(gui)
    return gui


def _listing(*rows):
    table = "NAME STATE VERSION\n" + "\n".join(rows)
    return CompletedProcess("wsl", 0, table.encode("utf-16-le"), b"")


class GuiWorkerTests(unittest.TestCase):
    def setUp(self):
        resolver = patch("wsl_manager._resolve_wsl_executable", return_value=Path("/Windows/System32/wsl.exe"))
        resolver.start()
        self.addCleanup(resolver.stop)
        self.gui = _load_gui()
        self.main_thread = get_ident()
        def build_widgets(app):
            app.status_var = Mock()
            app._table = FakeTable()
            app._refresh_button = Mock()
            app._start_button = Mock()
            app._stop_button = Mock()
            app._shutdown_button = Mock()

        with (
            patch.object(self.gui.WslViewApp, "_build_widgets", build_widgets),
        ):
            self.app = self.gui.WslViewApp()
        self.addCleanup(lambda: self.app.destroy() if not self.app._closed.is_set() else None)

    def pump_until(self, ready):
        deadline = monotonic() + 3
        while not ready():
            self.app.pump()
            if monotonic() >= deadline:
                self.fail("A operação gráfica não terminou a tempo")
            sleep(0.005)

    def test_primeira_seta_seleciona_a_primeira_linha_sem_foco_previo(self):
        self.app._render_distros([self.gui.Distro("Ubuntu", "Stopped", "1", True)])
        self.app._table.focus.return_value = ""

        self.assertEqual(self.app._select_first_row(None), "break")
        self.assertEqual(self.app._selected_distro(), "Ubuntu")
        self.app._table.focus.assert_called_with("Ubuntu")

        self.app._table.focus.return_value = "Ubuntu"
        self.assertIsNone(self.app._select_first_row(None))

    def test_tipografia_ttk_usa_pixels_escalados_e_altura_da_fonte(self):
        style = Mock()
        tkfont = Mock()
        tkfont.families.return_value = ("Tahoma", "Segoe UI")
        tkfont.Font.return_value.metrics.return_value = 22

        with patch.object(self.gui.theme, "tkfont", tkfont):
            self.gui.theme.configure_typography(style, 1.5)

        body = ("Segoe UI", -20)
        tkfont.Font.assert_called_once_with(root=style.master, family="Segoe UI", size=-20)
        tkfont.Font.return_value.metrics.assert_called_once_with("linespace")
        self.assertEqual(style.configure.call_args_list, [
            call("WslView.Treeview", font=body, rowheight=28),
            call("WslView.Treeview.Heading", font=("Segoe UI", -20, "bold")),
            call("WslView.TButton", font=body),
            call("Primary.WslView.TButton", font=body),
            call("Danger.WslView.TButton", font=body),
        ])

    def test_reserva_rodape_antes_de_expandir_tabela(self):
        layout = Mock()
        with (
            patch.object(self.gui.ctk, "CTkFrame", side_effect=[layout.table, layout.buttons, Mock(), Mock(), Mock()]),
            patch.object(self.gui.ctk, "CTkLabel", return_value=layout.status),
            patch.object(self.gui.ctk, "ScalingTracker", create=True),
            patch.object(self.gui.tk, "StringVar", create=True),
            patch.object(self.gui.ttk, "Style", create=True),
            patch.object(self.gui.ttk, "Treeview", create=True),
            patch.object(self.gui.ttk, "Scrollbar", create=True),
            patch.object(self.gui.ttk, "Button", create=True),
            patch.object(self.app, "_configure_styles"),
            patch.object(self.app, "_configure_table_scale"),
            patch.object(self.gui.ctk, "get_appearance_mode", create=True),
        ):
            self.app._build_widgets()

        pack_order = [(name, kwargs.get("side"), kwargs.get("expand")) for name, _, kwargs in layout.mock_calls]
        self.assertEqual(pack_order, [
            ("status.pack", "bottom", None),
            ("buttons.pack", "bottom", None),
            ("table.pack", None, True),
        ])

    def test_menu_exibe_apenas_submenus_com_acoes(self):
        menubar = self.app.config.call_args.kwargs["menu"]
        help_menu = self.app._help_menu
        self.assertEqual(menubar.add_cascade.call_args_list, [
            call(label="Distribuição", menu=self.app._distro_menu),
            call(label="Ajuda", menu=help_menu),
        ])
        self.assertEqual(self.app._distro_menu.add_command.call_count, 4)
        self.assertEqual(help_menu.method_calls[:5], [
            call.add_command(label="Tamanho do VHDX", command=self.app._show_vhdx_help),
            call.add_command(label="Verificar atualizações do WSL", command=self.app._on_check_wsl_update),
            call.add_command(label="Copiar diagnóstico", command=self.app._copy_diagnostic, state="disabled"),
            call.add_separator(),
            call.add_command(label="Sobre o wslView", command=self.app._show_about),
        ])
        help_menu.add_command.call_args_list[0].kwargs["command"]()
        message = self.gui.messagebox.showinfo.call_args.args[1]
        self.assertIn("tamanho lógico do arquivo", message)
        self.assertIn("Não mostra o espaço usado dentro do Linux", message)

    def test_menu_sobre_exibe_versoes_e_repositorio(self):
        self.app.tk.call.return_value = "8.6.12"
        command = self.app._help_menu.add_command.call_args.kwargs["command"]
        with patch.object(self.gui, "python_version", return_value="3.11.9"):
            command()

        self.app.tk.call.assert_called_once_with("set", "tk_patchLevel")
        self.gui.messagebox.showinfo.assert_called_once_with(
            "Sobre o wslView",
            f"wslView — versão {self.gui.__version__}\n"
            "Gerenciador de distribuições WSL no Windows.\n\n"
            "Autor: thaus03\n"
            "Repositório: https://github.com/thaus03/wslView\n\n"
            "Python 3.11.9\nTk 8.6.12\nCustomTkinter 5.2.2",
            parent=self.app,
        )

    def test_menu_ajuda_distingue_atualizado_erro_e_cancelamento_sem_instalar(self):
        self.app._help_menu.add_command.assert_any_call(
            label="Verificar atualizações do WSL", command=self.app._on_check_wsl_update,
        )
        command = self.app._help_menu.add_command.call_args_list[1].kwargs["command"]
        result = self.gui.WslUpdateCheck
        self.gui.messagebox.askyesno.return_value = False
        with (
            patch.object(self.app._controller, "load_distros") as refresh,
            patch.object(self.app._controller.wsl, "update_wsl") as update,
            patch.object(self.app._controller.wsl, "check_wsl_update", side_effect=[
                result("3.0.5.0", "3.0.5", False),
                WslError("Verifique a conexão"),
                result("2.9.9.0", "3.0.5", True),
            ]),
        ):
            self.app.pump()
            self.pump_until(lambda: self.app._results is None)
            refresh.reset_mock()
            for _ in range(3):
                command()
                self.pump_until(lambda: self.app._results is None)
            update.assert_not_called()
            refresh.assert_not_called()

        self.gui.messagebox.showinfo.assert_called_once()
        self.assertIn("O WSL está atualizado", self.gui.messagebox.showinfo.call_args.args[1])
        self.gui.messagebox.showerror.assert_called_once_with("wslView", "Verifique a conexão")
        self.gui.messagebox.askyesno.assert_called_once()
        self.assertIn("Instalar agora?", self.gui.messagebox.askyesno.call_args.args[1])
        self.assertEqual(self.gui.messagebox.askyesno.call_args.kwargs["default"], "no")

    def test_confirmar_instalacao_executa_no_worker_bloqueia_acoes_e_atualiza_lista(self):
        started, release = Event(), Event()
        self.addCleanup(release.set)
        threads = []

        def install():
            threads.append(get_ident())
            started.set()
            release.wait(3)
            return True

        result = self.gui.WslUpdateCheck("2.9.9.0", "3.0.5", True)
        with (
            patch.object(self.app._controller.wsl, "check_wsl_update", return_value=result),
            patch.object(self.app._controller.wsl, "update_wsl", side_effect=install) as update,
            patch.object(self.app._controller.wsl, "list_distros", return_value=[
                self.gui.Distro("Debian", "Stopped", "1", False),
            ]) as list_distros,
        ):
            self.app.pump()
            self.pump_until(lambda: self.app._results is None)
            self.app._table.selection_set("Debian")
            self.app._on_check_wsl_update()
            self.pump_until(started.is_set)
            self.app._on_check_wsl_update()
            self.app.refresh()
            self.app._on_start()
            self.app._on_shutdown_all()
            list_distros.assert_called_once()
            self.gui.messagebox.askyesno.assert_called_once()
            for button in (
                self.app._refresh_button, self.app._start_button, self.app._stop_button, self.app._shutdown_button,
            ):
                button.configure.assert_called_with(state="disabled")
            self.app._help_menu.entryconfigure.assert_called_with("Verificar atualizações do WSL", state="disabled")
            release.set()
            self.pump_until(lambda: self.app._results is None)
            update.assert_called_once()
            self.assertEqual(list_distros.call_count, 2)

        self.assertNotEqual(threads, [self.main_thread])
        self.assertIn("Reinicie o Windows", self.gui.messagebox.showinfo.call_args.args[1])
        self.assertEqual(self.app._table.rows["Debian"]["state"], "Parada")
        self.app._help_menu.entryconfigure.assert_called_with("Verificar atualizações do WSL", state="normal")

    def test_falha_na_instalacao_do_wsl_exibe_o_erro_e_atualiza_lista(self):
        result = self.gui.WslUpdateCheck("2.9.9.0", "3.0.5", True)
        with (
            patch.object(self.app._controller.wsl, "check_wsl_update", return_value=result),
            patch.object(self.app._controller.wsl, "update_wsl", side_effect=WslError("Permissão necessária")),
            patch.object(self.app._controller.wsl, "list_distros", return_value=[]) as list_distros,
        ):
            self.app.pump()
            self.pump_until(lambda: self.app._results is None)
            self.app._on_check_wsl_update()
            self.pump_until(lambda: self.app._results is None)
            self.assertEqual(list_distros.call_count, 2)
        self.gui.messagebox.showerror.assert_called_once_with("wslView", "Permissão necessária")
        self.gui.messagebox.showinfo.assert_not_called()

    def test_exibe_estado_vazio_quando_wsl_confirma_lista_vazia(self):
        responses = [
            CompletedProcess("wsl", 1, "Nenhuma distro".encode("utf-16-le"), b""),
            CompletedProcess("wsl", 0, b"", b""),
        ]
        with patch("wsl_manager.subprocess.run", side_effect=responses):
            self.app.pump()
            self.pump_until(lambda: self.app._results is None)

        self.assertEqual(self.app._table.rows, {})
        self.app.status_var.set.assert_called_once_with("Nenhuma distribuição WSL instalada.")

    def test_falha_de_refresh_mantem_as_linhas_e_a_selecao(self):
        responses = [_listing("* Ubuntu Stopped 1"), TimeoutExpired("wsl", 15)]
        with patch("wsl_manager.subprocess.run", side_effect=responses):
            self.app.pump()
            self.pump_until(lambda: self.app._results is None)
            self.app._table.selection_set("Ubuntu")
            row = self.app._table.rows["Ubuntu"]
            self.app.refresh()
            self.pump_until(lambda: self.app._results is None)

        self.assertIs(self.app._table.rows["Ubuntu"], row)
        self.assertEqual(self.app._selected_distro(), "Ubuntu")
        message = self.app.status_var.set.call_args.args[0]
        self.assertIn("Dados desatualizados", message)
        self.assertIn("não respondeu a tempo", message)

    def test_refresh_preserva_selecao_apenas_se_a_distro_continua_na_lista(self):
        responses = [
            _listing("* Ubuntu Stopped 1"),
            _listing("* Debian Stopped 1", "Ubuntu Stopped 1"),
            _listing("* Debian Stopped 1"),
        ]
        with patch("wsl_manager.subprocess.run", side_effect=responses):
            self.app.pump()
            self.pump_until(lambda: self.app._results is None)
            self.app._table.selection_set("Ubuntu")
            self.app._table.focus("Ubuntu")
            self.app.refresh()
            self.pump_until(lambda: self.app._results is None)
            self.assertEqual(self.app._selected_distro(), "Ubuntu")
            self.app._table.focus.assert_called_once_with("Ubuntu")
            self.app.refresh()
            self.pump_until(lambda: self.app._results is None)

        self.assertIsNone(self.app._selected_distro())
        self.assertNotIn("Ubuntu", self.app._table.rows)

    def test_refresh_aplica_diferencas_sem_recriar_linhas_nem_perder_rolagem(self):
        table = self.app._table
        distro = self.gui.Distro
        initial = [
            distro("Ubuntu", "Stopped", "1", True),
            distro("Debian", "Stopped", "1", False),
            distro("Alpine", "Stopped", "1", False),
            distro("Arch", "Stopped", "1", False),
        ]
        self.app._render_distros(initial)
        debian = table.rows["Debian"]
        table.selection_set("Debian")
        table.yview_moveto(0.25)
        details = self.gui.DistroDetails("Debian", None, None)

        with (
            patch.object(table, "insert", wraps=table.insert) as insert,
            patch.object(table, "delete", wraps=table.delete) as delete,
            patch.object(table, "move", wraps=table.move) as move,
            patch.object(table, "set", wraps=table.set) as set_cell,
        ):
            self.app._render_distros(list(initial))
            self.app._set_details(details)
            insert.assert_not_called()
            delete.assert_not_called()
            move.assert_not_called()
            self.assertEqual(set_cell.call_args_list, [call("Debian", "os"), call("Debian", "vhdx")])
            self.assertEqual(table.yview()[0], 0.25)

            self.app._render_distros([
                initial[2],
                distro("Fedora", "Stopped", "1", False),
                distro("Debian", "Running", "2", True),
                initial[3],
            ])
            insert.assert_called_once()
            delete.assert_called_once_with("Ubuntu")

        self.assertEqual(table.get_children(), ("Alpine", "Fedora", "Debian", "Arch"))
        self.assertIs(table.rows["Debian"], debian)
        self.assertEqual(debian["distro"], "Debian *")
        self.assertEqual(debian["state"], "Em execução")
        self.assertEqual(debian["version"], "2")
        self.assertEqual(table.yview()[0], 0.5)
        self.assertEqual(table.selection(), ("Debian",))

    def test_async_no_inicio_e_no_refresh_e_lista_antes_dos_detalhes(self):
        listing_started = Event()
        detail_started = Event()
        release_listing = Event()
        release_detail = Event()
        self.addCleanup(release_listing.set)
        self.addCleanup(release_detail.set)
        threads = []

        def run(cmd, **_kwargs):
            threads.append(get_ident())
            if "--list" in cmd:
                listing_started.set()
                release_listing.wait(3)
                return _listing("* Ubuntu Running 1")
            detail_started.set()
            release_detail.wait(3)
            return CompletedProcess(cmd, 0, b'PRETTY_NAME="Ubuntu LTS"\n', b"")

        with patch("wsl_manager.subprocess.run", side_effect=run) as runner:
            runner.assert_not_called()
            self.app.pump()
            self.assertTrue(listing_started.wait(3))
            self.app.refresh()
            self.app._on_shutdown_all()
            runner.assert_called_once()
            self.gui.messagebox.askyesno.assert_not_called()

            ui_thread = Mock()
            self.app.after_idle(lambda: ui_thread(get_ident()))
            self.app.pump()
            ui_thread.assert_called_once_with(self.main_thread)
            self.assertEqual(self.app._table.rows, {})

            release_listing.set()
            self.assertTrue(detail_started.wait(3))
            self.pump_until(lambda: "Ubuntu" in self.app._table.rows)
            self.assertEqual(self.app._table.rows["Ubuntu"]["os"], "—")
            self.assertEqual(self.app._table.rows["Ubuntu"]["state"], "Em execução")
            previous_results = self.app._results
            release_detail.set()
            self.pump_until(lambda: self.app._results is None)
            self.assertEqual(self.app._table.rows["Ubuntu"]["os"], "Ubuntu LTS")
            self.assertEqual(self.app.callbacks, {})
            self.assertTrue(all(thread != self.main_thread for thread in threads))

            listing_started.clear()
            release_listing.clear()
            self.app.refresh()
            self.assertTrue(listing_started.wait(3))
            previous_results.put([self.gui.Distro("Antiga", "Stopped", "1", False)])
            self.app._poll_results(previous_results)
            self.app.after_idle(lambda: ui_thread(get_ident()))
            self.app.pump()
            self.assertEqual(ui_thread.call_count, 2)
            self.assertNotIn("Antiga", self.app._table.rows)
            release_listing.set()
            self.pump_until(lambda: self.app._results is None)
            self.assertEqual(runner.call_count, 3)
            self.assertEqual(self.app.callbacks, {})

    def test_refresh_reutiliza_so_ate_mudanca_de_estado(self):
        listing = [
            _listing("* Ubuntu Running 1"),
            _listing("* Ubuntu Running 1"),
            _listing("* Ubuntu Stopped 1"),
            _listing("* Ubuntu Running 1"),
        ]
        with (
            patch("wsl_manager.subprocess.run", side_effect=listing),
            patch.object(self.app._controller.wsl, "get_os_pretty_name", side_effect=[
                "Ubuntu antigo", "Ubuntu novo",
            ]) as get_os,
        ):
            for pretty_name, calls in (("Ubuntu antigo", 1), ("Ubuntu antigo", 1), ("—", 1), ("Ubuntu novo", 2)):
                self.app.refresh()
                self.pump_until(lambda: self.app._results is None)
                self.assertEqual(self.app._table.rows["Ubuntu"]["os"], pretty_name)
                self.assertEqual(get_os.call_args_list, [call("Ubuntu")] * calls)

    def test_ignora_resultado_do_worker_depois_de_fechar(self):
        started = Event()
        release = Event()
        self.addCleanup(release.set)

        def run(*_args, **_kwargs):
            started.set()
            release.wait(3)
            return _listing("* Ubuntu Running 1")

        with patch("wsl_manager.subprocess.run", side_effect=run) as runner:
            self.app.pump()
            self.assertTrue(started.wait(3))
            results = self.app._results
            self.app.destroy()
            release.set()
            self.assertEqual(results.get(timeout=3)[0].name, "Ubuntu")
            self.assertIsNone(results.get(timeout=3))
            self.app._poll_results(results)
            self.assertEqual(self.app._table.rows, {})
            self.assertEqual(self.app.callbacks, {})
            runner.assert_called_once()

    def test_timeout_e_falha_de_disco_nao_ocultam_outras_distros(self):
        responses = [
            _listing("* Ubuntu Running 2", "Debian Running 2", "Alpine Stopped 1"),
            TimeoutExpired("cat", 15),
            CompletedProcess("cat", 0, b'PRETTY_NAME="Debian GNU/Linux"\n', b""),
        ]
        disk = Mock()
        disk.stat.return_value = SimpleNamespace(st_size=2048)
        inaccessible_disk = Mock()
        inaccessible_disk.stat.side_effect = PermissionError("acesso negado")
        with (
            patch("wsl_manager.subprocess.run", side_effect=responses) as runner,
            patch.object(
                self.app._controller.registry, "get_vhdx_paths", return_value={"Ubuntu": disk, "Debian": inaccessible_disk},
            ) as paths,
        ):
            self.app.pump()
            self.pump_until(lambda: self.app._results is None)
        rows = self.app._table.rows
        self.assertEqual(list(rows), ["Ubuntu", "Debian", "Alpine"])
        self.assertEqual(rows["Ubuntu"]["os"], "—")
        self.assertEqual(rows["Ubuntu"]["vhdx"], "2.0 KiB")
        self.assertEqual(rows["Debian"]["os"], "Debian GNU/Linux")
        self.assertEqual(rows["Debian"]["vhdx"], "—")
        self.assertEqual(runner.call_count, 3)
        paths.assert_called_once_with({"Ubuntu", "Debian"}, report_error=unittest.mock.ANY)
        disk.stat.assert_called_once()
        inaccessible_disk.stat.assert_called_once()
        self.assertIn("Verifique as permissões", self.app.status_var.set.call_args.args[0])
        self.assertNotIn("Dados desatualizados", self.app.status_var.set.call_args.args[0])

    def test_diagnostico_do_registro_so_e_copiado_por_solicitacao(self):
        winreg = MagicMock()
        winreg.OpenKey.side_effect = PermissionError(13, "negado", "/privado")
        with (
            patch.dict(sys.modules, {"winreg": winreg}),
            patch("wsl_manager.subprocess.run", return_value=_listing("* Ubuntu Stopped 2")),
        ):
            self.app.pump()
            self.pump_until(lambda: self.app._results is None)

        self.assertEqual(self.app._table.rows["Ubuntu"]["vhdx"], "—")
        status = self.app.status_var.set.call_args.args[0]
        self.assertIn("Verifique as permissões", status)
        self.assertNotIn("/privado", status)
        self.app.clipboard_append.assert_not_called()
        self.app._help_menu.entryconfigure.assert_any_call("Copiar diagnóstico", state="normal")
        self.app._help_menu.add_command.call_args_list[2].kwargs["command"]()
        self.app.clipboard_clear.assert_called_once()
        self.app.clipboard_append.assert_called_once()
        diagnostic = self.app.clipboard_append.call_args.args[0]
        for part in ("Operação: Consultar registro", "Categoria: Falha de acesso", "Código: 13", "/privado"):
            self.assertIn(part, diagnostic)

    def test_diagnostico_inclui_codigo_sistema_ou_comando_e_limite(self):
        missing = FileNotFoundError(2, "não encontrado", "/privado/wsl.exe")
        missing.winerror = 3
        timeout = TimeoutExpired(["/privado/wsl.exe", "--list", "--verbose"], 15)
        for cause, expected in (
            (missing, ("Executável ausente", "Código: 3", "/privado/wsl.exe")),
            (timeout, ("Tempo limite", "--list", "--verbose", "Limite: 15 s")),
        ):
            with self.subTest(cause=cause), patch("wsl_manager.subprocess.run", side_effect=cause):
                self.app.clipboard_append.reset_mock()
                self.app.refresh()
                self.pump_until(lambda: self.app._results is None)
                self.assertNotIn("/privado", self.app.status_var.set.call_args.args[0])
                self.app.clipboard_append.assert_not_called()
                self.app._help_menu.add_command.call_args_list[2].kwargs["command"]()
                diagnostic = self.app.clipboard_append.call_args.args[0]
                self.assertIn("Operação: Listar distribuições", diagnostic)
                for part in expected:
                    self.assertIn(part, diagnostic)

    def test_diagnostico_inclui_rejeicao_do_comando_de_versao_pelo_wsl_antigo(self):
        rejection = "Opção de linha de comando inválida: --version"
        responses = [
            _listing("* Ubuntu Stopped 1"),
            CompletedProcess("wsl", 1, b"", rejection.encode("utf-16-le")),
        ]
        with patch("wsl_manager.subprocess.run", side_effect=responses):
            self.app.pump()
            self.pump_until(lambda: self.app._results is None)
            self.app._on_check_wsl_update()
            self.pump_until(lambda: self.app._results is None)

        message = self.gui.messagebox.showerror.call_args.args[1]
        self.assertIn("Consulte o Windows Update", message)
        self.assertNotIn(rejection, message)
        self.app.clipboard_append.assert_not_called()
        self.app._help_menu.add_command.call_args_list[2].kwargs["command"]()
        diagnostic = self.app.clipboard_append.call_args.args[0]
        for part in ("Operação: Verificar atualização do WSL", "Código: 1", rejection):
            self.assertIn(part, diagnostic)

    def test_refresh_enumera_registro_uma_vez_e_ignora_disco_wsl1(self):
        winreg = MagicMock()
        root = object()
        entries = {"Alpine": object(), "Ubuntu": object(), "Debian": object()}
        names = {key: name for name, key in entries.items()}
        winreg.OpenKey.side_effect = lambda key, name: MagicMock(
            __enter__=Mock(return_value=root if key is winreg.HKEY_CURRENT_USER else entries[name]),
        )
        winreg.EnumKey.side_effect = lambda _, index: tuple(entries)[index]
        winreg.QueryValueEx.side_effect = lambda key, field: (
            names[key] if field == "DistributionName" else "discos", 1,
        )
        listing = _listing("* Ubuntu Stopped 2", "Debian Stopped 2", "Alpine Stopped 1")

        with (
            patch.dict(sys.modules, {"winreg": winreg}),
            patch("wsl_manager.subprocess.run", return_value=listing),
            patch("wsl_manager.Path.stat", return_value=SimpleNamespace(st_size=2048)) as stat,
        ):
            for _ in range(2):
                self.app.refresh()
                self.pump_until(lambda: self.app._results is None)

        self.assertEqual(winreg.EnumKey.call_args_list, [call(root, i) for _ in range(2) for i in range(3)])
        self.assertEqual(sum(c.args[0] is winreg.HKEY_CURRENT_USER for c in winreg.OpenKey.call_args_list), 2)
        self.assertEqual(stat.call_count, 4)
        winreg.QueryValueEx.assert_any_call(entries["Alpine"], "DistributionName")
        self.assertNotIn(call(entries["Alpine"], "BasePath"), winreg.QueryValueEx.call_args_list)
        self.assertEqual(self.app._table.rows["Alpine"]["vhdx"], "—")

    def test_acoes_mostram_falha_e_atualizam_so_no_sucesso(self):
        handlers = (
            (self.app._on_start, "-d", "Stopped"),
            (self.app._on_stop, "--terminate", "Running"),
            (self.app._on_shutdown_all, "--shutdown", "Stopped"),
        )
        for handler, command, state in handlers:
            with self.subTest(command=command):
                with patch.object(self.app._controller.wsl, "list_distros", return_value=[
                    self.gui.Distro("Ubuntu", state, "1", True),
                ]), patch.object(self.app._controller.wsl, "get_os_pretty_name", return_value=None):
                    self.app.refresh()
                    self.pump_until(lambda: self.app._results is None)
                self.app._table.selection_set("Ubuntu")
                self.gui.messagebox.showerror.reset_mock()
                with patch("wsl_manager.subprocess.run", return_value=CompletedProcess(command, 1, b"erro", b"")) as runner:
                    handler()
                    self.pump_until(lambda: self.app._results is None)
                self.assertEqual(runner.call_args.args[0][1], command)
                runner.assert_called_once()
                self.gui.messagebox.showerror.assert_called_once()
                self.assertIn("código 1", self.gui.messagebox.showerror.call_args.args[1])
                self.assertEqual(self.app._last_error.detail, "erro")

                started = Event()
                release = Event()
                self.addCleanup(release.set)

                def run(cmd, started=started, release=release, **_kwargs):
                    if "--list" in cmd:
                        return _listing("* Ubuntu Stopped 1", "Debian Stopped 1")
                    started.set()
                    release.wait(3)
                    return CompletedProcess(cmd, 0, b"", b"")

                self.gui.messagebox.showerror.reset_mock()
                with patch("wsl_manager.subprocess.run", side_effect=run) as runner:
                    handler()
                    self.assertTrue(started.wait(3))
                    ping = Mock()
                    self.app.after_idle(ping)
                    self.app.refresh()
                    self.app.pump()
                    ping.assert_called_once()
                    runner.assert_called_once()
                    self.app._start_button.configure.assert_called_with(state="disabled")
                    self.app._stop_button.configure.assert_called_with(state="disabled")
                    release.set()
                    self.pump_until(lambda: self.app._results is None)
                    self.assertEqual(runner.call_count, 2)
                self.gui.messagebox.showerror.assert_not_called()
                self.assertIn("Debian", self.app._table.rows)

    def test_cancelar_confirmacao_de_parar_nao_executa_acao(self):
        self.app._render_distros([self.gui.Distro("Ubuntu", "Running", "1", True)])
        self.app._table.selection_set("Ubuntu")
        self.gui.messagebox.askyesno.return_value = False

        with patch.object(self.app._controller.wsl, "stop_distro") as stop:
            self.app._on_stop()
            stop.assert_not_called()

        self.assertIsNone(self.app._results)
        self.gui.messagebox.askyesno.assert_called_once()
        message = self.gui.messagebox.askyesno.call_args.args[1]
        self.assertIn("Parar a distribuição Ubuntu", message)
        self.assertIn("encerra todos os processos", message)

    def test_menu_e_botoes_respeitam_o_estado_da_distribuicao(self):
        distros = [
            self.gui.Distro("Ubuntu", "STOPPED", "1", True),
            self.gui.Distro("Debian", "Running", "1", False),
            self.gui.Distro("Alpine", "Installing", "2", False),
            self.gui.Distro("Arch", "FutureState", "2", False),
        ]
        self.app._render_distros(distros)
        self.assertEqual(self.app._table.rows["Ubuntu"]["state"], "Parada")
        self.assertEqual(self.app._table.rows["Alpine"]["state"], "Instalando")
        self.assertEqual(self.app._table.rows["Arch"]["state"], "Desconhecido (FutureState)")
        menu = self.app._distro_menu

        for name, start, stop in (
            (None, "disabled", "disabled"),
            ("Ubuntu", "normal", "disabled"),
            ("Debian", "disabled", "normal"),
            ("Alpine", "disabled", "disabled"),
            ("Arch", "disabled", "disabled"),
        ):
            with self.subTest(name=name):
                if name is not None:
                    self.app._table.selection_set(name)
                self.app._sync_action_controls()
                self.app._start_button.configure.assert_called_with(state=start)
                self.app._stop_button.configure.assert_called_with(state=stop)
                self.assertEqual(menu.entryconfigure.call_args_list[-2:], [
                    call("Iniciar", state=start),
                    call("Parar", state=stop),
                ])

        with patch.object(self.app, "_submit") as submit:
            self.app._on_start()
            self.app._on_stop()
            submit.assert_not_called()


if __name__ == "__main__":
    unittest.main()
