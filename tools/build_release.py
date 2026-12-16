"""Deterministic v3 release bundler: builds zip package, SHA256SUMS.txt, and SBOM."""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

FIXED_ZIP_TIME = (2026, 12, 15, 0, 0, 0)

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

INCLUDE_DIRS = ("onluyen", "docs", "tools")

SKIP_PARTS = {"__pycache__", ".pytest_cache", ".ruff_cache", ".git", ".venv", "release"}
SKIP_SUFFIXES = {".pyc", ".pyo", ".tmp"}


def collect_release_files(root: Path = ROOT) -> list[Path]:
    """Return sorted list of tracked-clean v3 source files relative to ``root``."""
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
            if p.suffix.lower() in SKIP_SUFFIXES:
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


def build_zip_bundle(out_zip: Path, root: Path = ROOT) -> tuple[str, list[tuple[str, str]]]:
    """Build deterministic zip archive and return ``(bundle_sha256, [(rel, file_sha256), ...])``."""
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
    return sha256_file(out_zip), per_file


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
    """Create release zip, SHA256SUMS.txt, and SBOM JSON in ``out_dir``."""
    target_dir = out_dir or (root / "release")
    target_dir.mkdir(parents=True, exist_ok=True)
    zip_name = f"onluyen-v{version}.zip"
    zip_path = target_dir / zip_name
    bundle_sha, per_file = build_zip_bundle(zip_path, root=root)

    sbom_name = f"sbom-v{version}.json"
    sbom_path = target_dir / sbom_name
    sbom_pip_audit = generate_sbom(sbom_path, root=root)
    sbom_sha = sha256_file(sbom_path)

    sums_path = target_dir / "SHA256SUMS.txt"
    sum_lines = [
        f"{bundle_sha}  {zip_name}",
        f"{sbom_sha}  {sbom_name}",
    ]
    sums_path.write_text("\n".join(sum_lines) + "\n", encoding="utf-8")

    manifest_path = root / "manifest.json"
    if update_manifest and manifest_path.is_file():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["version"] = version
        manifest["bundle_sha256"] = bundle_sha
        manifest["files"] = {rel: digest for rel, digest in per_file}
        manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    return {
        "zip_path": str(zip_path),
        "bundle_sha256": bundle_sha,
        "sbom_path": str(sbom_path),
        "sbom_pip_audit": sbom_pip_audit,
        "sums_path": str(sums_path),
        "file_count": len(per_file),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build OnLuyen Tool v3 release artifacts.")
    parser.add_argument("--version", default="3.0.0", help="Release version string")
    parser.add_argument("--out-dir", default="", help="Output directory (defaults to release/)")
    parser.add_argument("--update-manifest", action="store_true", help="Write bundle_sha256 & files into manifest.json")
    args = parser.parse_args(argv)

    out_dir = Path(args.out_dir).resolve() if args.out_dir else None
    info = build_release(out_dir=out_dir, version=args.version, update_manifest=args.update_manifest)
    print(f"Built {info['zip_path']} ({info['file_count']} files, sha256={info['bundle_sha256']})")
    print(f"SBOM: {info['sbom_path']} (pip_audit={info['sbom_pip_audit']})")
    print(f"Sums: {info['sums_path']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
