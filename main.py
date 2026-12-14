"""Ponto de entrada do wslView."""
from __future__ import annotations

import sys
from pathlib import Path
from traceback import format_exc


def _check_platform() -> None:
    if not sys.platform.startswith("win"):
        print("wslView é compatível apenas com Windows.", file=sys.stderr)
        sys.exit(1)


def _smoke_test(report: Path) -> int:
    try:
        from gui import WslViewApp

        app = WslViewApp(refresh_on_start=False)
        try:
            app.update()
            if not app.winfo_viewable():
                raise RuntimeError("A janela do wslView não ficou visível.")
        finally:
            app.destroy()
    except Exception:  # noqa: BLE001 - o executável sem console precisa registrar falhas de inicialização.
        report.write_text(format_exc(), encoding="utf-8")
        return 1
    report.write_text("Janela inicializada e encerrada.", encoding="utf-8")
    return 0


def main() -> None:
    _check_platform()
    if len(sys.argv) == 3 and sys.argv[1] == "--smoke-test":
        sys.exit(_smoke_test(Path(sys.argv[2])))

    from gui import WslViewApp

    app = WslViewApp()
    app.mainloop()


if __name__ == "__main__":
    main()
