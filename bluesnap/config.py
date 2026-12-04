"""Persistent user preferences and Windows startup registry management for BlueSnap."""

from __future__ import annotations

import json
import os
import sys
import winreg
from dataclasses import asdict, dataclass, field
from pathlib import Path

APP_NAME = "BlueSnap"
RUN_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"


def default_config_path() -> Path:
    appdata = os.environ.get("APPDATA")
    if appdata:
        return Path(appdata) / APP_NAME / "config.json"
    return Path.home() / ".bluesnap" / "config.json"


def build_startup_command() -> str:
    """Build a zero-console Windows startup command for both venv and frozen builds."""
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" --minimized'
    pyw = Path(sys.executable).with_name("pythonw.exe")
    exe = str(pyw if pyw.exists() else Path(sys.executable))
    return f'"{exe}" -m bluesnap --minimized'


@dataclass
class BlueSnapConfig:
    pinned_addresses: list[str] = field(default_factory=list)
    tray_device_address: str = ""  # Optional user-selected device to highlight on tray icon
    hide_unnamed_scan: bool = True
    low_battery_threshold: int = 20
    low_battery_notify: bool = True
    battery_poll_seconds: int = 25
    scan_duration_seconds: int = 12
    launch_at_startup: bool = False
    pin_flyout_window: bool = False
    auto_switch_audio_output: bool = True
    theme_mode: str = "system"  # "system" | "dark" | "light"
    language: str = "system"    # "system" | "zh" | "en"

    def is_pinned(self, address: str) -> bool:
        return address.upper() in self.pinned_addresses

    def toggle_pin(self, address: str) -> bool:
        addr = address.upper()
        if addr in self.pinned_addresses:
            self.pinned_addresses.remove(addr)
            return False
        self.pinned_addresses.insert(0, addr)
        return True


class ConfigStore:
    """JSON persistence + HKCU Run registry synchronization for BlueSnapConfig."""

    def __init__(self, path: Path | None = None, sync_registry: bool = True) -> None:
        self.path = path or default_config_path()
        self.config = self.load()
        if sync_registry:
            reg_enabled = self.is_startup_registry_enabled()
            if reg_enabled is not None:
                self.config.launch_at_startup = reg_enabled

    def load(self) -> BlueSnapConfig:
        if not self.path.exists():
            return BlueSnapConfig()
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            valid = {k: v for k, v in raw.items() if k in BlueSnapConfig.__dataclass_fields__}
            cfg = BlueSnapConfig(**valid)
            cfg.pinned_addresses = [a.upper() for a in cfg.pinned_addresses if isinstance(a, str)]
            if cfg.theme_mode not in ("system", "dark", "light"):
                cfg.theme_mode = "system"
            if cfg.language not in ("system", "zh", "en"):
                cfg.language = "system"
            return cfg
        except Exception:
            return BlueSnapConfig()

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(
            json.dumps(asdict(self.config), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        tmp.replace(self.path)

    @staticmethod
    def is_startup_registry_enabled() -> bool | None:
        """Read actual HKCU\\...\\Run\\BlueSnap state from Windows Registry."""
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_REG_PATH, 0, winreg.KEY_READ) as key:
                try:
                    val, _ = winreg.QueryValueEx(key, APP_NAME)
                    return bool(val)
                except FileNotFoundError:
                    return False
        except OSError:
            return None

    @staticmethod
    def apply_startup_registry(enabled: bool, command: str | None = None) -> bool:
        """Enable or disable launch at Windows login via HKCU Run key."""
        cmd = command or build_startup_command()
        try:
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                RUN_REG_PATH,
                0,
                winreg.KEY_SET_VALUE,
            ) as key:
                if enabled:
                    winreg.SetValueEx(key, APP_NAME, 0, winreg.REG_SZ, cmd)
                else:
                    try:
                        winreg.DeleteValue(key, APP_NAME)
                    except FileNotFoundError:
                        pass
            return True
        except OSError:
            return False
