"""Cross-platform OnLuyen Tool v3 bootstrapper, storage migrator, and CLI launcher."""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

MIN_PYTHON = (3, 10)
ROOT = Path(__file__).resolve().parent


def ensure_min_python() -> None:
    if sys.version_info < MIN_PYTHON:
        ver = ".".join(str(x) for x in sys.version_info[:3])
        raise SystemExit(f"OnLuyen Tool v3 yêu cầu Python >= 3.10 (hiện tại: {ver}).")


def _venv_python() -> Path:
    if os.name == "nt":
        return ROOT / ".venv" / "Scripts" / "python.exe"
    return ROOT / ".venv" / "bin" / "python"


def _pip_install(python_exe: Path, req_file: Path | None = None, packages: list[str] | None = None) -> int:
    cmd = [str(python_exe), "-m", "pip", "install", "--disable-pip-version-check"]
    if req_file is not None:
        cmd.extend(["-r", str(req_file)])
    if packages:
        cmd.extend(packages)
    res = subprocess.run(cmd, cwd=str(ROOT), check=False)
    return int(res.returncode)


def ensure_runtime_venv(install_deps: bool = False) -> Path:
    """Return usable Python executable; reuse active interpreter if already valid or `.venv`."""
    try:
        import segno  # noqa: F401
        if not install_deps:
            return Path(sys.executable)
    except ImportError:
        pass

    vpy = _venv_python()
    if vpy.exists():
        if install_deps and (ROOT / "requirements.txt").is_file():
            _pip_install(vpy, req_file=ROOT / "requirements.txt")
        return vpy

    if os.environ.get("ONLUYEN_NO_VENV") == "1" or os.environ.get("TERMUX_VERSION"):
        if install_deps and not os.environ.get("ONLUYEN_OFFLINE") and (ROOT / "requirements.txt").is_file():
            _pip_install(Path(sys.executable), req_file=ROOT / "requirements.txt")
        return Path(sys.executable)

    print("[BOOT] Creating .venv for OnLuyen Tool v3...")
    try:
        subprocess.run([sys.executable, "-m", "venv", str(ROOT / ".venv")], check=True)
    except (subprocess.CalledProcessError, OSError) as exc:
        print(f"[BOOT] Venv unavailable ({exc}); continuing with active Python runtime.")
        return Path(sys.executable)
    if (ROOT / "requirements.txt").is_file():
        _pip_install(vpy, req_file=ROOT / "requirements.txt")
    return vpy


def _install_optional(target: str) -> int:
    mapping = {
        "whisper": ["faster-whisper==1.2.1"],
        "dev": ["-r", str(ROOT / "requirements-dev.txt")],
    }
    key = target.strip().lower()
    if key not in mapping:
        print(f"Gói tùy chọn không hỗ trợ: {target}. Chọn: whisper, dev")
        return 2
    vpy = _venv_python() if _venv_python().exists() else Path(sys.executable)
    if key == "dev":
        return subprocess.run([str(vpy), "-m", "pip", "install", *mapping[key]], cwd=str(ROOT), check=False).returncode
    return _pip_install(vpy, packages=mapping[key])


def main(argv: list[str] | None = None) -> int:
    ensure_min_python()
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--install-deps", action="store_true")
    parser.add_argument("--prepare", action="store_true")
    parser.add_argument("--install-optional", default="")
    parser.add_argument("--no-venv", action="store_true")
    known, rest = parser.parse_known_args(argv if argv is not None else sys.argv[1:])

    if known.no_venv:
        os.environ["ONLUYEN_NO_VENV"] = "1"
    if known.install_optional:
        return _install_optional(known.install_optional)

    if known.prepare:
        py = ensure_runtime_venv(install_deps=not bool(os.environ.get("ONLUYEN_OFFLINE")))
        if Path(py).resolve() != Path(sys.executable).resolve():
            res = subprocess.run(
                [str(py), "-c", "import onluyen.app; print('PREPARE_OK')"],
                cwd=str(ROOT),
                check=False,
            )
            return int(res.returncode)
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        import onluyen.app  # noqa: F401
        print("PREPARE_OK", flush=True)
        return 0

    if any(flag in rest for flag in ("-h", "--help", "--version")):
        from onluyen.app import main as app_main

        return app_main(rest)

    py = ensure_runtime_venv(install_deps=known.install_deps)
    if Path(py).resolve() != Path(sys.executable).resolve() and not os.environ.get("ONLUYEN_BOOTSTRAPPED"):
        env = dict(os.environ, ONLUYEN_BOOTSTRAPPED="1")
        return subprocess.run([str(py), str(Path(__file__).resolve()), *rest], cwd=str(ROOT), env=env, check=False).returncode

    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))

    from onluyen.app import main as app_main
    from onluyen.utils.paths import get_paths, migrate_storage_layout

    paths = get_paths()
    migrate_storage_layout(paths)
    return app_main(rest)


if __name__ == "__main__":
    raise SystemExit(main())
