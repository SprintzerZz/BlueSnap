# -*- mode: python ; coding: utf-8 -*-
"""Trimmed PyInstaller spec for BlueSnap (Windows 10/11 x64, PySide6 + WinRT).

Keeps only QtCore, QtGui, QtWidgets and required WinRT namespace extensions,
stripping heavy unused Qt6 libraries (WebEngine, QML, Quick, Network, OpenGL,
PDF, Multimedia, SVG, Translations) to keep the portable bundle lean and fast.
"""

from __future__ import annotations

from pathlib import Path
from PyInstaller.utils.hooks import collect_dynamic_libs, collect_submodules

ROOT = Path(SPECPATH).resolve().parent
ENTRY = ROOT / "bluesnap" / "main.py"
ICON_PATH = ROOT / "assets" / "bluesnap.ico"

# WinRT uses PEP 420 namespace packages (`winrt.windows.*`); collect all installed submodules & .pyd libs
winrt_hidden = collect_submodules("winrt")
winrt_bins = collect_dynamic_libs("winrt")

EXCLUDES = [
    # Unused heavy PySide6 / Qt6 modules
    "PySide6.Qt3DAnimation",
    "PySide6.Qt3DCore",
    "PySide6.Qt3DExtras",
    "PySide6.Qt3DInput",
    "PySide6.Qt3DLogic",
    "PySide6.Qt3DRender",
    "PySide6.QtBluetooth",
    "PySide6.QtCharts",
    "PySide6.QtConcurrent",
    "PySide6.QtDataVisualization",
    "PySide6.QtDBus",
    "PySide6.QtDesigner",
    "PySide6.QtGraphs",
    "PySide6.QtGraphsWidgets",
    "PySide6.QtHelp",
    "PySide6.QtHttpServer",
    "PySide6.QtLocation",
    "PySide6.QtMultimedia",
    "PySide6.QtMultimediaWidgets",
    "PySide6.QtNetwork",
    "PySide6.QtNetworkAuth",
    "PySide6.QtNfc",
    "PySide6.QtOpenGL",
    "PySide6.QtOpenGLWidgets",
    "PySide6.QtPdf",
    "PySide6.QtPdfWidgets",
    "PySide6.QtPositioning",
    "PySide6.QtPrintSupport",
    "PySide6.QtQml",
    "PySide6.QtQuick",
    "PySide6.QtQuick3D",
    "PySide6.QtQuickControls2",
    "PySide6.QtQuickWidgets",
    "PySide6.QtRemoteObjects",
    "PySide6.QtScxml",
    "PySide6.QtSensors",
    "PySide6.QtSerialBus",
    "PySide6.QtSerialPort",
    "PySide6.QtSpatialAudio",
    "PySide6.QtSql",
    "PySide6.QtStateMachine",
    "PySide6.QtSvg",
    "PySide6.QtSvgWidgets",
    "PySide6.QtTest",
    "PySide6.QtTextToSpeech",
    "PySide6.QtUiTools",
    "PySide6.QtWebChannel",
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineQuick",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebSockets",
    "PySide6.QtXml",
    # Unused Python stdlib / dev tooling
    "tkinter",
    "tcl",
    "tk",
    "unittest",
    "pytest",
    "pydoc",
    "doctest",
    "pdb",
    "pip",
    "setuptools",
    "wheel",
    "distutils",
]

a = Analysis(
    [str(ENTRY)],
    pathex=[str(ROOT)],
    binaries=winrt_bins,
    datas=[
        (str(ICON_PATH), "assets"),
    ],
    hiddenimports=winrt_hidden + [
        "winrt.runtime",
        "winrt.system",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=EXCLUDES,
    noarchive=False,
    optimize=1,
)

# Prune heavy unused Qt6 DLLs, software OpenGL, D3D shader compiler, and extraneous plugins/translations
_DROP_BINARY_SUBSTRINGS = (
    "qt6network",
    "qt6qml",
    "qt6quick",
    "qt6opengl",
    "qt6pdf",
    "qt6svg",
    "qt6virtualkeyboard",
    "qt6multimedia",
    "qt6sql",
    "qt6printsupport",
    "qt6dbus",
    "qt6xml",
    "qt6websockets",
    "qt6webengine",
    "opengl32sw.dll",
    "d3dcompiler_",
    "qoffscreen.dll",
    "qminimal.dll",
    "qdirect2d.dll",
    "qsvgicon.dll",
    "qsvg.dll",
    "qgif.dll",
    "qjpeg.dll",
    "qwbmp.dll",
    "qwebp.dll",
    "qtiff.dll",
    "qtga.dll",
    "qicns.dll",
    "qpdf.dll",
    "qwindowsvistastyle.dll",
)

_DROP_DATA_SUBSTRINGS = (
    "pyside6\\translations\\",
    "pyside6/translations/",
    "pyside6\\qml\\",
    "pyside6/qml/",
)


def _keep_binary(entry: tuple[str, str, str]) -> bool:
    name_low = entry[0].replace("/", "\\").lower()
    if any(tok in name_low for tok in _DROP_BINARY_SUBSTRINGS):
        return False
    if "\\plugins\\networkinformation\\" in name_low or "\\plugins\\tls\\" in name_low:
        return False
    if "\\plugins\\generic\\" in name_low or "\\plugins\\iconengines\\" in name_low:
        return False
    return True


def _keep_data(entry: tuple[str, str, str]) -> bool:
    name_low = entry[0].lower()
    return not any(tok in name_low for tok in _DROP_DATA_SUBSTRINGS)


a.binaries = [b for b in a.binaries if _keep_binary(b)]
a.datas = [d for d in a.datas if _keep_data(d)]

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="BlueSnap",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(ICON_PATH),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="BlueSnap",
)
