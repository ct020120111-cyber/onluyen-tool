"""Integration test for Stage 6 deterministic release packager."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

from tools.build_release import build_release


def test_build_release_creates_verified_bundle_sums_and_sbom(tmp_path: Path) -> None:
    out_dir = tmp_path / "release_out"
    info = build_release(out_dir=out_dir, version="3.0.0", update_manifest=False)

    zip_path = Path(str(info["zip_path"]))
    sbom_path = Path(str(info["sbom_path"]))
    sums_path = Path(str(info["sums_path"]))

    assert zip_path.is_file()
    assert sbom_path.is_file()
    assert sums_path.is_file()
    assert int(info["file_count"]) >= 70

    sums_text = sums_path.read_text(encoding="utf-8")
    assert str(info["bundle_sha256"]) in sums_text
    assert zip_path.name in sums_text
    assert sbom_path.name in sums_text

    sbom_data = json.loads(sbom_path.read_text(encoding="utf-8"))
    assert "bomFormat" in sbom_data

    with zipfile.ZipFile(zip_path, "r") as zf:
        names = set(zf.namelist())
        assert "run.py" in names
        assert "auto onluyen 2.0 - Termux.py" in names
        assert "onluyen/app.py" in names
        assert "docs/ARCHITECTURE.md" in names
        assert "docs/SECURITY.md" in names
        assert not any(n.startswith(("data/", ".venv/", "logs/", "legacy/", "release/")) for n in names)
