# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 打包配置（onedir）。
产物：dist/ITestGUI/ITestGUI.exe + model/ + lib/ffmpeg.exe + edgedriver.exe
"""
import os
import sys

from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs

HERE = os.path.abspath(os.getcwd())

datas = [
    ('model', 'model'),
    ('lib', 'lib'),
    ('edgedriver.exe', '.'),
]
datas += collect_data_files('vosk')
datas += collect_dynamic_libs('vosk')
datas += collect_data_files('pydub')

hiddenimports = [
    'selenium',
    'selenium.webdriver.edge.webdriver',
    'selenium.webdriver.chrome.webdriver',
    'selenium.webdriver.firefox.webdriver',
    'openai',
    'vosk',
    'pydub',
    'yaml',
    'loguru',
    'speech_recognition',
    'husky_spider_utils',
    'itest_core',
    'ai_bridge',
    'audio_conv',
]

a = Analysis(
    ['gui.py'],
    pathex=[HERE],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['matplotlib', 'numpy.testing', 'scipy', 'pandas', 'PyQt5', 'PySide6'],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='ITestGUI',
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
    icon=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name='ITestGUI',
)
