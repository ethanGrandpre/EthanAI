# -*- mode: python ; coding: utf-8 -*-
import sys
from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files, copy_metadata
from PyInstaller.utils.win32.versioninfo import (
    FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo, VarStruct, VSVersionInfo,
)
sys.path.insert(0, SPECPATH)
from ethanai import VERSION

version = None
if sys.platform == "win32":
    number = tuple(map(int, VERSION.split("."))) + (0,)
    version = VSVersionInfo(
        ffi=FixedFileInfo(filevers=number, prodvers=number, mask=0x3f, flags=0, OS=0x40004,
                          fileType=1, subtype=0, date=(0, 0)),
        kids=[StringFileInfo([StringTable("040904B0",
              [StringStruct("FileDescription", "EthanAI Desktop"), StringStruct("FileVersion", VERSION),
               StringStruct("ProductName", "EthanAI"), StringStruct("ProductVersion", VERSION),
               StringStruct("OriginalFilename", "EthanAI.exe")])]),
              VarFileInfo([VarStruct("Translation", [1033, 1200])])],
    )

runtime_notices = [
    "Pygments", "Markdown", "psutil", "latex2mathml", "requests", "certifi", "charset-normalizer",
    "idna", "urllib3", "PySide6-Essentials", "shiboken6",
]
notices = [(str(Path(SPECPATH) / "licenses"), "licenses")]
for package in runtime_notices:
    notices.extend(copy_metadata(package))
python_license = Path(sys.base_prefix) / "LICENSE.txt"
if python_license.is_file():
    notices.append((str(python_license), "licenses/python"))

analysis = Analysis(
    ["main.py"], pathex=[SPECPATH], binaries=[],
    datas=[(str(Path(SPECPATH) / "ethanai" / "assets"), "ethanai/assets")] + notices + collect_data_files("latex2mathml"),
    hiddenimports=["markdown.extensions.fenced_code", "markdown.extensions.tables", "markdown.extensions.codehilite",
                   "pygments.lexers.python", "pygments.lexers.shell", "pygments.lexers.javascript",
                   "pygments.lexers.data", "pygments.lexers.markup", "pygments.lexers.c_cpp",
                   "pygments.lexers.sql", "pygments.lexers.rust", "pygments.lexers.go",
                   "pygments.lexers.dotnet", "pygments.lexers.web"],
    hookspath=[], hooksconfig={}, runtime_hooks=[],
    excludes=["PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtNetwork", "PySide6.QtOpenGL",
              "tkinter", "matplotlib", "numpy", "pytest"], noarchive=False,
)
pyz = PYZ(analysis.pure)
exe = EXE(pyz, analysis.scripts, [], exclude_binaries=True, name="EthanAI", debug=False,
          strip=False, upx=False, console=False, version=version,
          icon=str(Path(SPECPATH) / "ethanai" / "assets" / "ethanai.ico"))
coll = COLLECT(exe, analysis.binaries, analysis.datas, strip=False, upx=False, name="EthanAI")
