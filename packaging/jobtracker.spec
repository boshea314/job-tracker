# PyInstaller build for Job Tracker. Run from the repository root:
#   uv run pyinstaller packaging/jobtracker.spec --noconfirm
# Output: dist/JobTracker/ (JobTracker.exe on Windows, JobTracker on Linux).
# Nothing personal is bundled: no data/, personal/, config/ or keys.

from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = Path(SPECPATH).parent
SRC = ROOT / "src" / "jobapp"

# Alembic reads its revisions from files at run time, and the letter prompts are read as text.
datas = [
    (str(SRC / "migrations"), "jobapp/migrations"),
    (str(SRC / "letters" / "prompts"), "jobapp/letters/prompts"),
    *[(str(f), "jobapp/forms") for f in (SRC / "forms").glob("*.js")],
    # Form filling drives the user's Chrome through Playwright's driver (Node plus its package).
    *collect_data_files("playwright", include_py_files=False),
]
hidden = (
    collect_submodules("jobapp")
    + collect_submodules("keyring.backends")
    + collect_submodules("sqlalchemy.dialects.sqlite")
    + collect_submodules("sqlalchemy.dialects.postgresql")
    + collect_submodules("playwright")
    + ["psycopg", "psycopg_binary", "alembic.runtime.migration", "logging.config"]
)

a = Analysis(
    [str(ROOT / "packaging" / "launch.py")],
    pathex=[str(ROOT / "src")],
    datas=datas,
    hiddenimports=hidden,
    excludes=["tkinter", "matplotlib", "IPython", "pytest", "streamlit",
              # Qt modules the app doesn't use
              "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtQuickWidgets", "PySide6.QtPdf",
              "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.Qt3DCore",
              "PySide6.QtMultimedia"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="JobTracker",
    console=False,
    upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, name="JobTracker", upx=False)
