# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for Azhar Download Manager (lean Qt6 + zero-prerequisite bundle)."""

EXCLUDES = [
    # Heavy unrelated packages
    "torch", "tensorflow", "tensorboard", "keras", "tf_keras", "jax", "jaxlib",
    "transformers", "sentence_transformers", "huggingface_hub", "tokenizers",
    "sklearn", "scikit-learn", "scipy", "numpy", "pandas", "matplotlib",
    "seaborn", "bokeh", "altair", "cv2", "skimage", "h5py", "sympy",
    "IPython", "ipykernel", "jupyter", "notebook", "streamlit", "django",
    "flask", "fastapi", "uvicorn", "sqlalchemy", "pytest", "unittest",
    "tkinter", "customtkinter", "yt_dlp", "deepface", "ursina", "toga",
    # Unused PySide6 modules (keep only QtCore, QtGui, QtWidgets)
    "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtQuickWidgets",
    "PySide6.QtSql", "PySide6.QtSvg", "PySide6.QtSvgWidgets",
    "PySide6.QtOpenGL", "PySide6.QtOpenGLWidgets", "PySide6.QtPdf",
    "PySide6.QtPrintSupport", "PySide6.QtTest", "PySide6.QtDBus",
    "PySide6.QtNetwork", "PySide6.QtXml", "PySide6.QtDesigner",
]

a = Analysis(
    ["main.py"],
    pathex=["."],
    binaries=[],
    datas=[
        ("assets/azhar.ico", "assets"),
        ("assets/logo.png", "assets"),
        ("extension", "extension"),
        ("extension-firefox", "extension-firefox"),
        ("extension-packages", "extension-packages"),
        ("Extension Integration Guide/AzharDM-Browser-Integration-Guide.pdf", "Extension Integration Guide"),
        ("docs/AzharDM-Browser-Integration-Guide.pdf", "docs"),
    ],
    hiddenimports=[
        "PySide6.QtCore",
        "PySide6.QtGui",
        "PySide6.QtWidgets",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=EXCLUDES,
    noarchive=False,
    optimize=1,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="AzharDM",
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
    icon="assets/azhar.ico",
    version="installer/version_info.txt",
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="AzharDM",
)
