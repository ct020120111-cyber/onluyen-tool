"""Deterministic v3 release bundler: builds zip package, Widget zip, SHA256SUMS, SBOM, and security audit."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

FIXED_ZIP_TIME = (2026, 12, 16, 0, 0, 0)

INCLUDE_ROOT_FILES = (
    "run.py",
    "auto onluyen 2.0 - Termux.py",
    "pyproject.toml",
    "requirements.txt",
    "requirements-dev.txt",
    "README.md",
    "start.bat",
    "start.sh",
    "install.sh",
    "manifest.json",
)

INCLUDE_DIRS = ("onluyen", "extensions", "docs", "tools")

SKIP_PARTS = {"__pycache__", ".pytest_cache", ".ruff_cache", ".git", ".venv", "release", "releases", "data", "logs", "backups", "build", ".gradle", ".kotlin", ".cxx"}
SKIP_SUFFIXES = {".pyc", ".pyo", ".tmp", ".db", ".sqlite"}
FORBIDDEN_PREFIXES = ("data/", "tests/", "legacy/", ".venv/", ".git/", "logs/", "backups/", "release/", "releases/")
FORBIDDEN_NAMES = {"secrets.json", "onluyen_rukya.db", "tool_users.json", "dashboard_settings.json"}
SECRET_PATTERNS = (
    re.compile(r"AIza[0-9A-Za-z_-]{20,}"),
    re.compile(r"gsk_[A-Za-z0-9]{16,}"),
    re.compile(r"GOCSPX-[0-9A-Za-z_-]{16,}"),
)
CODE_SECRET_PATTERNS = (re.compile(r"_DISCORD_BOT_TOKEN_" + r"EMBEDDED_B64"),)


def collect_release_files(root: Path = ROOT) -> list[Path]:
    """Return sorted list of clean v3 source files relative to ``root``."""
    items: list[Path] = []
    for name in INCLUDE_ROOT_FILES:
        p = root / name
        if p.is_file():
            items.append(p)
    for dname in INCLUDE_DIRS:
        base = root / dname
        if not base.is_dir():
            continue
        for p in sorted(base.rglob("*")):
            if not p.is_file():
                continue
            rel = p.relative_to(root)
            if any(part in SKIP_PARTS for part in rel.parts):
                continue
            if p.suffix.lower() in SKIP_SUFFIXES or p.name in FORBIDDEN_NAMES:
                continue
            items.append(p)
    return sorted(set(items), key=lambda p: p.relative_to(root).as_posix())


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            chunk = f.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def verify_release_archive(zip_path: Path) -> None:
    """Enforce release packaging invariants: root layout, no forbidden/data files, no secret tokens."""
    with zipfile.ZipFile(zip_path, "r") as zf:
        names = set(zf.namelist())
        if "run.py" not in names or "onluyen/__init__.py" not in names:
            raise ValueError("Release archive missing top-level run.py or onluyen/__init__.py")
        for n in names:
            norm = n.replace("\\", "/")
            if norm.startswith(FORBIDDEN_PREFIXES):
                raise ValueError(f"Forbidden path inside release archive: {norm}")
            if Path(norm).name in FORBIDDEN_NAMES or norm.endswith(".db"):
                raise ValueError(f"Forbidden data/secret file inside release archive: {norm}")
            if norm.endswith((".py", ".json", ".js", ".html", ".css", ".md")):
                text = zf.read(n).decode("utf-8", errors="ignore")
                for rx in SECRET_PATTERNS:
                    if rx.search(text):
                        raise ValueError(f"Secret pattern matched inside release archive member: {norm}")
                if not norm.endswith(".md"):
                    for rx in CODE_SECRET_PATTERNS:
                        if rx.search(text):
                            raise ValueError(f"Secret symbol matched inside release archive member: {norm}")


def build_zip_bundle(out_zip: Path, root: Path = ROOT) -> tuple[str, int, list[tuple[str, str]]]:
    """Build deterministic zip archive and return ``(bundle_sha256, byte_size, [(rel, file_sha256), ...])``."""
    out_zip.parent.mkdir(parents=True, exist_ok=True)
    files = collect_release_files(root)
    per_file: list[tuple[str, str]] = []
    tmp_zip = out_zip.with_suffix(".zip.tmp")
    with zipfile.ZipFile(tmp_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for p in files:
            rel = p.relative_to(root).as_posix()
            data = p.read_bytes()
            per_file.append((rel, hashlib.sha256(data).hexdigest()))
            zi = zipfile.ZipInfo(rel, date_time=FIXED_ZIP_TIME)
            zi.compress_type = zipfile.ZIP_DEFLATED
            zi.external_attr = 0o644 << 16
            zf.writestr(zi, data)
    tmp_zip.replace(out_zip)
    verify_release_archive(out_zip)
    return sha256_file(out_zip), out_zip.stat().st_size, per_file


def build_widget_zip(out_zip: Path, root: Path = ROOT) -> tuple[str, int]:
    """Package `extensions/widget/` cleanly under `extension/` root directory for Chrome/Edge unpacked load."""
    ext_dir = root / "extensions" / "widget"
    if not ext_dir.is_dir():
        return "", 0
    out_zip.parent.mkdir(parents=True, exist_ok=True)
    tmp_zip = out_zip.with_suffix(".zip.tmp")
    with zipfile.ZipFile(tmp_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for p in sorted(ext_dir.rglob("*")):
            if not p.is_file():
                continue
            rel = "extension/" + p.relative_to(ext_dir).as_posix()
            zi = zipfile.ZipInfo(rel, date_time=FIXED_ZIP_TIME)
            zi.compress_type = zipfile.ZIP_DEFLATED
            zi.external_attr = 0o644 << 16
            zf.writestr(zi, p.read_bytes())
    tmp_zip.replace(out_zip)
    return sha256_file(out_zip), out_zip.stat().st_size


def generate_sbom(out_sbom: Path, root: Path = ROOT) -> bool:
    """Write CycloneDX SBOM via ``pip_audit`` when available, else fallback dependency JSON."""
    req = root / "requirements.txt"
    out_sbom.parent.mkdir(parents=True, exist_ok=True)
    try:
        res = subprocess.run(
            [sys.executable, "-m", "pip_audit", "-r", str(req), "-f", "cyclonedx-json"],
            capture_output=True,
            text=True,
            timeout=60,
        )
        if res.returncode == 0 and res.stdout.strip().startswith("{"):
            out_sbom.write_text(res.stdout, encoding="utf-8")
            return True
    except (OSError, subprocess.SubprocessError):
        pass

    deps: list[dict[str, str]] = []
    if req.is_file():
        for raw in req.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            name, _, ver = line.partition("==")
            deps.append({"name": name.strip(), "version": ver.strip() or "unspecified"})
    fallback = {
        "bomFormat": "CycloneDX-lite",
        "specVersion": "1.4",
        "component": {"name": "onluyen-tool", "version": "3.0.0"},
        "dependencies": deps,
    }
    out_sbom.write_text(json.dumps(fallback, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return False


def build_release(
    out_dir: Path | None = None,
    version: str = "3.0.0",
    update_manifest: bool = False,
    root: Path = ROOT,
) -> dict[str, object]:
    """Create release zip, Widget extension zip, SHA256SUMS.txt, and SBOM JSON in ``out_dir``."""
    target_dir = out_dir or (root / "release")
    target_dir.mkdir(parents=True, exist_ok=True)
    zip_name = f"onluyen-v{version}.zip"
    zip_path = target_dir / zip_name
    bundle_sha, bundle_size, per_file = build_zip_bundle(zip_path, root=root)

    widget_name = "OnLuyen-Studio-Widget-1.1.0.zip"
    widget_path = target_dir / widget_name
    widget_sha, widget_size = build_widget_zip(widget_path, root=root)

    sbom_name = f"sbom-v{version}.json"
    sbom_path = target_dir / sbom_name
    sbom_pip_audit = generate_sbom(sbom_path, root=root)
    sbom_sha = sha256_file(sbom_path)

    sums_path = target_dir / "SHA256SUMS.txt"
    sum_lines = [
        f"{bundle_sha}  {zip_name}",
        f"{sbom_sha}  {sbom_name}",
    ]
    if widget_sha:
        sum_lines.append(f"{widget_sha}  {widget_name}")
    sums_path.write_text("\n".join(sum_lines) + "\n", encoding="utf-8")

    manifest_path = root / "manifest.json"
    if update_manifest and manifest_path.is_file():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["version"] = version
        manifest["bundle_sha256"] = bundle_sha
        manifest["bundle_size"] = bundle_size
        if widget_sha:
            manifest["widget_sha256"] = widget_sha
        manifest["files"] = {rel: digest for rel, digest in per_file if rel != "manifest.json"}
        manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    return {
        "zip_path": str(zip_path),
        "bundle_sha256": bundle_sha,
        "bundle_size": bundle_size,
        "widget_path": str(widget_path) if widget_sha else "",
        "widget_sha256": widget_sha,
        "widget_size": widget_size,
        "sbom_path": str(sbom_path),
        "sbom_pip_audit": sbom_pip_audit,
        "sums_path": str(sums_path),
        "file_count": len(per_file),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build OnLuyen Tool v3 release artifacts.")
    parser.add_argument("--version", default="3.0.0", help="Release version string")
    parser.add_argument("--out-dir", default="", help="Output directory (defaults to release/)")
    parser.add_argument("--update-manifest", action="store_true", help="Write bundle_sha256, size & files into manifest.json")
    args = parser.parse_args(argv)

    out_dir = Path(args.out_dir).resolve() if args.out_dir else None
    info = build_release(out_dir=out_dir, version=args.version, update_manifest=args.update_manifest)
    print(f"Built {info['zip_path']} ({info['file_count']} files, {info['bundle_size']} bytes, sha256={info['bundle_sha256']})")
    if info["widget_path"]:
        print(f"Built {info['widget_path']} ({info['widget_size']} bytes, sha256={info['widget_sha256']})")
    print(f"SBOM: {info['sbom_path']} (pip_audit={info['sbom_pip_audit']})")
    print(f"Sums: {info['sums_path']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
