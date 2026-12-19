#!/usr/bin/env python
"""Django's command-line utility for administrative tasks."""
import os
import shutil
import signal
import subprocess
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_RUNSERVER_PORT = 8001
ZROK_SHARE_NAME = "public:davomat-kamera"
ZROK_FALLBACK_PATHS = (
    BASE_DIR / "zrok2.exe",
    BASE_DIR / "zrok.exe",
    Path(r"C:\Users\Fenix_Systems\Documents\SIRTQI\online_test\zrok2.exe"),
    BASE_DIR / "zrok2",
    BASE_DIR / "zrok",
    Path.home() / ".local" / "bin" / "zrok2",
    Path("/usr/local/bin/zrok2"),
    Path("/usr/bin/zrok2"),
)


def _ensure_project_venv():
    """Re-run with the project virtualenv Python when invoked from global Python."""
    if os.name == "nt":
        candidates = (
            (BASE_DIR / ".venv_win", BASE_DIR / ".venv_win" / "Scripts" / "python.exe"),
            (BASE_DIR / ".venv", BASE_DIR / ".venv" / "Scripts" / "python.exe"),
            (BASE_DIR / "venv", BASE_DIR / "venv" / "Scripts" / "python.exe"),
        )
    else:
        candidates = (
            (BASE_DIR / ".venv", BASE_DIR / ".venv" / "bin" / "python"),
            (BASE_DIR / ".venv", BASE_DIR / ".venv" / "bin" / "python3"),
            (BASE_DIR / "venv", BASE_DIR / "venv" / "bin" / "python"),
            (BASE_DIR / "venv", BASE_DIR / "venv" / "bin" / "python3"),
        )

    for venv_dir, venv_python in candidates:
        if not venv_python.exists():
            continue
        # Compare sys.prefix rather than sys.executable so Linux venv symlinks match properly.
        if Path(sys.prefix).resolve() == venv_dir.resolve():
            return
        result = subprocess.run([str(venv_python), str(Path(__file__).resolve()), *sys.argv[1:]])
        sys.exit(result.returncode)


def _find_zrok_binary():
    """Locate zrok2/zrok executable in PATH or known local paths."""
    for name in ("zrok2", "zrok"):
        found = shutil.which(name)
        if found:
            return found
    for path in ZROK_FALLBACK_PATHS:
        if path.exists():
            return str(path)
    return None


def _resolve_runserver_port(argv):
    """Return target runserver port, defaulting to 8001 if no addrport is given."""
    value_flags = {"--settings", "--pythonpath", "-v", "--verbosity"}
    idx = 2
    while idx < len(argv):
        arg = argv[idx]
        if arg.startswith("-"):
            idx += 2 if arg in value_flags else 1
            continue
        port_part = arg.rsplit(":", 1)[-1]
        if port_part.isdigit():
            return int(port_part)
        return DEFAULT_RUNSERVER_PORT

    argv.insert(2, f"127.0.0.1:{DEFAULT_RUNSERVER_PORT}")
    return DEFAULT_RUNSERVER_PORT


def _start_zrok_if_runserver():
    """Start zrok2 public share alongside Django runserver in the outer process."""
    if len(sys.argv) < 2 or sys.argv[1] != "runserver":
        return None

    local_only = "--local" in sys.argv
    if local_only:
        sys.argv[:] = [arg for arg in sys.argv if arg != "--local"]

    if os.environ.get("RUN_MAIN") == "true":
        return None

    port = _resolve_runserver_port(sys.argv)
    if local_only or os.environ.get("ZROK_DISABLE") == "1":
        return None

    zrok_bin = _find_zrok_binary()
    if not zrok_bin:
        print("[zrok2] Topilmadi; faqat Django serveri ishga tushirilmoqda.")
        return None

    cmd = [
        zrok_bin,
        "share",
        "public",
        "-n",
        ZROK_SHARE_NAME,
        "--headless",
        f"http://127.0.0.1:{port}",
    ]
    kwargs = {}
    if os.name == "nt":
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    print(f"[zrok2] Tunnel ishga tushirilmoqda -> https://davomat-kamera.shares.zrok.io (port {port})")
    return subprocess.Popen(cmd, **kwargs)


def _stop_zrok(proc):
    """Gracefully stop zrok2 so it releases the named share."""
    if proc is None or proc.poll() is not None:
        return
    try:
        if os.name == "nt":
            proc.send_signal(signal.CTRL_BREAK_EVENT)
        else:
            proc.send_signal(signal.SIGINT)
        proc.wait(timeout=5)
    except Exception:
        proc.terminate()


def main():
    """Run administrative tasks."""
    _ensure_project_venv()
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    try:
        from django.core.management import execute_from_command_line
    except ImportError as exc:
        raise ImportError(
            "Couldn't import Django. Are you sure it's installed and "
            "available on your PYTHONPATH environment variable? Did you "
            "forget to activate a virtual environment?"
        ) from exc

    zrok_proc = _start_zrok_if_runserver()
    try:
        execute_from_command_line(sys.argv)
    finally:
        _stop_zrok(zrok_proc)


if __name__ == '__main__':
    main()
