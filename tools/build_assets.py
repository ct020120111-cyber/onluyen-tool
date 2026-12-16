"""Asset integrity checker and SHA-256 manifest builder for onluyen/web/static."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB_DIR = ROOT / "onluyen" / "web"
STATIC_DIR = WEB_DIR / "static"
TEMPLATES_DIR = WEB_DIR / "templates"
MANIFEST_OUT = STATIC_DIR / "asset_manifest.json"

REQUIRED_TEMPLATES = (
    "dashboard.html",
    "public_account.html",
    "public_not_found.html",
    "account_chart.html",
    "discord_qa.html",
    "discord_ping.html",
    "discord_create_key.html",
    "discord_approve_device.html",
)


def compute_asset_manifest() -> dict[str, dict[str, object]]:
    files: dict[str, dict[str, object]] = {}
    for p in sorted(STATIC_DIR.rglob("*")):
        if not p.is_file() or p.name == MANIFEST_OUT.name:
            continue
        rel = p.relative_to(STATIC_DIR).as_posix()
        raw = p.read_bytes()
        files[rel] = {"bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}
    return files


def check_assets() -> list[str]:
    errors: list[str] = []
    for tpl in REQUIRED_TEMPLATES:
        if not (TEMPLATES_DIR / tpl).is_file():
            errors.append(f"Missing required template: {tpl}")
    manifest = compute_asset_manifest()
    if not manifest:
        errors.append("No static assets found.")
    for req in ("css/tokens.css", "css/base.css", "css/dashboard.css", "css/auth.css", "js/fx_probe.js", "js/app.js", "js/auth.js", "js/sse.js", "sw.js", "manifest.webmanifest"):
        if req not in manifest:
            errors.append(f"Missing static asset: {req}")
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate and hash OnLuyen Web v3 static assets.")
    parser.add_argument("--check", action="store_true", help="Verify templates & assets exist without writing.")
    args = parser.parse_args(argv)
    errors = check_assets()
    if errors:
        for err in errors:
            print(f"[ERROR] {err}", file=sys.stderr)
        return 1
    manifest = compute_asset_manifest()
    if args.check:
        print(f"Assets OK ({len(manifest)} static files, {len(REQUIRED_TEMPLATES)} templates).")
        return 0
    MANIFEST_OUT.write_text(json.dumps({"files": manifest}, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"Wrote {MANIFEST_OUT} ({len(manifest)} files).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
