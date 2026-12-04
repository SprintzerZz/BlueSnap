"""Application entry point for BlueSnap."""

from __future__ import annotations

import argparse
import ctypes
import sys
from pathlib import Path

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from bluesnap import __version__
from bluesnap.config import ConfigStore
from bluesnap.core.service import BlueSnapService
from bluesnap.ui.flyout import BlueSnapFlyout
from bluesnap.ui.theme import current_palette
from bluesnap.ui.tray import BlueSnapTray

ERROR_ALREADY_EXISTS = 183


def _resolve_app_icon() -> QIcon | None:
    candidates: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "assets" / "bluesnap.ico")
    candidates.append(Path(sys.executable).resolve().parent / "assets" / "bluesnap.ico")
    candidates.append(Path(__file__).resolve().parent.parent / "assets" / "bluesnap.ico")
    for path in candidates:
        if path.exists():
            return QIcon(str(path))
    return None


def _run_self_test() -> int:
    """Verify critical WinRT, Win32, vendor, and PySide6 modules load cleanly (used by CI)."""
    import winrt.windows.devices.bluetooth  # noqa: F401
    import winrt.windows.devices.bluetooth.advertisement  # noqa: F401
    import winrt.windows.devices.bluetooth.genericattributeprofile  # noqa: F401
    import winrt.windows.devices.bluetooth.rfcomm  # noqa: F401
    import winrt.windows.devices.enumeration  # noqa: F401
    import winrt.windows.devices.radios  # noqa: F401
    import winrt.windows.networking.sockets  # noqa: F401
    import winrt.windows.storage.streams  # noqa: F401
    from bluesnap.core import vendors, win32_bluetooth, winrt_scanner  # noqa: F401
    from bluesnap import i18n  # noqa: F401

    assert len(i18n.STRINGS["zh"]) == len(i18n.STRINGS["en"])
    print(f"BlueSnap {__version__} self-test OK")
    return 0


def _acquire_single_instance_mutex() -> int | None:
    kernel32 = ctypes.windll.kernel32
    handle = kernel32.CreateMutexW(None, False, "Local\\BlueSnapTraySingleInstanceMutex")
    if not handle:
        return None
    if kernel32.GetLastError() == ERROR_ALREADY_EXISTS:
        kernel32.CloseHandle(handle)
        return None
    return int(handle)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="BlueSnap - Fast Windows Bluetooth tray utility")
    parser.add_argument(
        "--minimized",
        action="store_true",
        help="Start silently in the system tray without popping up the flyout",
    )
    parser.add_argument(
        "--version",
        action="store_true",
        help="Print BlueSnap version and exit",
    )
    parser.add_argument(
        "--self-test",
        action="store_true",
        help="Run a fast frozen-build import smoke test and exit",
    )
    args = parser.parse_args(argv)

    if args.version:
        print(f"BlueSnap {__version__}")
        return 0
    if args.self_test:
        return _run_self_test()

    mutex = _acquire_single_instance_mutex()
    if mutex is None:
        return 0

    app = QApplication(sys.argv)
    app.setApplicationName("BlueSnap")
    app.setApplicationVersion(__version__)
    app.setQuitOnLastWindowClosed(False)
    icon = _resolve_app_icon()
    if icon is not None:
        app.setWindowIcon(icon)

    config_store = ConfigStore()
    service = BlueSnapService(config_store)
    palette = current_palette(config_store.config.theme_mode)

    flyout = BlueSnapFlyout(service, config_store)
    tray = BlueSnapTray(service, palette)

    tray.toggle_flyout_requested.connect(flyout.toggle_flyout)
    tray.open_scan_requested.connect(lambda: flyout.show_above_tray(open_scan=True))
    tray.autostart_toggled.connect(flyout.set_autostart)
    flyout.autostart_changed.connect(tray.set_autostart_checked)
    flyout.theme_changed.connect(tray.set_palette)
    flyout.language_changed.connect(tray.set_language)

    def _quit() -> None:
        tray.hide()
        flyout.close()
        service.shutdown()
        app.quit()

    tray.quit_requested.connect(_quit)
    app.aboutToQuit.connect(service.shutdown)

    service.start()
    if not args.minimized:
        flyout.show_above_tray(open_scan=False)

    try:
        return app.exec()
    finally:
        ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(mutex))


if __name__ == "__main__":
    raise SystemExit(main())
