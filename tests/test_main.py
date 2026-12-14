"""Testa o sinal do smoke sem exigir Tk ou WSL reais."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

from main import _smoke_test


class SmokeTests(unittest.TestCase):
    def test_smoke_confirma_janela_visivel_e_encerra_sem_refresh(self) -> None:
        app = Mock()
        app.winfo_viewable.return_value = True
        factory = Mock(return_value=app)
        with TemporaryDirectory() as directory, patch.dict(sys.modules, {"gui": SimpleNamespace(WslViewApp=factory)}):
            report = Path(directory) / "smoke.txt"
            self.assertEqual(_smoke_test(report), 0)
            self.assertEqual(report.read_text(encoding="utf-8"), "Janela inicializada e encerrada.")
        factory.assert_called_once_with(refresh_on_start=False)
        app.update.assert_called_once()
        app.destroy.assert_called_once()

    def test_smoke_emite_diagnostico_quando_a_janela_nao_aparece(self) -> None:
        app = Mock()
        app.winfo_viewable.return_value = False
        factory = Mock(return_value=app)
        with TemporaryDirectory() as directory, patch.dict(sys.modules, {"gui": SimpleNamespace(WslViewApp=factory)}):
            report = Path(directory) / "smoke.txt"
            self.assertEqual(_smoke_test(report), 1)
            self.assertIn("não ficou visível", report.read_text(encoding="utf-8"))
        app.destroy.assert_called_once()
