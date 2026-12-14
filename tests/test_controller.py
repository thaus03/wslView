"""Testes de estado e ações com adaptadores em memória e sem Tk."""
from __future__ import annotations

import unittest
from pathlib import Path
from queue import Queue
from threading import Event
from unittest.mock import Mock

from controller import (
    DistroDetails,
    OperationError,
    RegistryAdapter,
    ResultQueue,
    WslAdapter,
    WslController,
)
from wsl_manager import Distro, DistroState, WslTimeoutError


class WslControllerTests(unittest.TestCase):
    def test_acao_bem_sucedida_carrega_e_aplica_um_novo_snapshot(self) -> None:
        running = Distro("Ubuntu", "Running", "2", True)
        start = Mock()
        disk = Path("/discos/ubuntu.vhdx")
        paths = Mock(return_value={"Ubuntu": disk})
        size = Mock(return_value=2048)
        controller = WslController(
            WslAdapter(list_distros=lambda: [running], get_os_pretty_name=lambda _: "Ubuntu LTS", start_distro=start),
            RegistryAdapter(get_vhdx_paths=paths, get_vhdx_size_bytes=size),
        )
        stopped = Distro("Ubuntu", "Stopped", "2", True)
        controller.apply_snapshot([stopped])
        results: ResultQueue = Queue()

        target = controller.action_target("Ubuntu", DistroState.STOPPED)
        self.assertEqual(target, "Ubuntu")
        controller.start("Ubuntu", results, Event())

        start.assert_called_once_with("Ubuntu")
        paths.assert_called_once()
        self.assertEqual(paths.call_args.args, ({"Ubuntu"},))
        size.assert_called_once_with("Ubuntu", {"Ubuntu": disk})
        snapshot = results.get_nowait()
        self.assertIsInstance(snapshot, list)
        assert isinstance(snapshot, list)
        self.assertEqual(snapshot, [running])
        self.assertEqual(controller.apply_snapshot(snapshot), {"Ubuntu": stopped})
        self.assertIsNone(controller.action_target("Ubuntu", DistroState.STOPPED))
        self.assertEqual(controller.action_target("Ubuntu", DistroState.RUNNING), "Ubuntu")
        self.assertEqual(results.get_nowait(), DistroDetails("Ubuntu", "Ubuntu LTS", 2048))
        self.assertTrue(results.empty())

    def test_timeout_da_listagem_preserva_snapshot_e_invalida_cache_de_so(self) -> None:
        distro = Distro("Ubuntu", "Running", "1", True)
        listing = Mock(side_effect=[[distro], WslTimeoutError("Tempo esgotado"), [distro]])
        os_name = Mock(side_effect=["Ubuntu antigo", "Ubuntu atualizado"])
        paths = Mock(return_value={})
        controller = WslController(
            WslAdapter(list_distros=listing, get_os_pretty_name=os_name), RegistryAdapter(get_vhdx_paths=paths),
        )
        results: ResultQueue = Queue()
        closed = Event()
        controller.load_distros(results, closed)
        controller.apply_snapshot([distro])
        self.assertEqual(results.get_nowait(), [distro])
        self.assertEqual(results.get_nowait(), DistroDetails("Ubuntu", "Ubuntu antigo", None))

        controller.load_distros(results, closed)
        failure = results.get_nowait()
        self.assertIsInstance(failure, OperationError)
        assert isinstance(failure, OperationError)
        self.assertEqual((failure.operation, failure.category), ("Listar distribuições", "Tempo limite"))
        self.assertTrue(failure.stale)
        self.assertTrue(results.empty())
        paths.assert_called_once()
        self.assertEqual(controller.distros, {"Ubuntu": distro})

        controller.load_distros(results, closed)
        self.assertEqual(results.get_nowait(), [distro])
        self.assertEqual(results.get_nowait(), DistroDetails("Ubuntu", "Ubuntu atualizado", None))
        self.assertEqual(os_name.call_count, 2)


if __name__ == "__main__":
    unittest.main()
