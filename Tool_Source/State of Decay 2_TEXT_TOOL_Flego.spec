# -*- mode: python ; coding: utf-8 -*-


a = Analysis(
    ['F:/Preklady/_APK/UE5 Tools/State of Decay 2/Tool_Source/sod2_text_tool.py'],
    pathex=[],
    binaries=[],
    datas=[],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['tkinter', 'numpy', 'matplotlib', 'cv2', 'PyQt6', 'PIL', 'vtk', 'customtkinter', 'capstone', 'cryptography', 'Crypto', 'fontTools'],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='State of Decay 2_TEXT_TOOL_Flego',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['F:/Preklady/_APK/UE5 Tools/State of Decay 2/Tool_Source/app_icon.ico'],
)
