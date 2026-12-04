"""Application entry point for BlueSnap."""

from __future__ import annotations

import argparse
import ctypes
import sys

from PySide6.QtWidgets import QApplication

from bluesnap.config import ConfigStore
from bluesnap.core.service import BlueSnapService
from bluesnap.ui.flyout import BlueSnapFlyout
from bluesnap.ui.theme import current_palette
from bluesnap.ui.tray import BlueSnapTray

ERROR_ALREADY_EXISTS = 183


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
    args = parser.parse_args(argv)

    mutex = _acquire_single_instance_mutex()
    if mutex is None:
        return 0

    app = QApplication(sys.argv)
    app.setApplicationName("BlueSnap")
    app.setQuitOnLastWindowClosed(False)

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
