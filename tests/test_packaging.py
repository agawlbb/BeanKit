"""The installable source ZIP includes branding but excludes private material."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import zipfile


def test_source_package_includes_brand_assets_only(tmp_path):
    root = Path(__file__).resolve().parents[1]
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    shutil.copy(root / "tests/fixtures/legacy_ha/scripts/build_integration.py", scripts)
    source = tmp_path / "custom_components/fan_control"
    brand = source / "brand"
    brand.mkdir(parents=True)
    (source / "manifest.json").write_text(json.dumps({"version": "0.0.0"}))
    (source / "__init__.py").write_text("")
    for name in ("icon.png", "icon@2x.png"):
        shutil.copy(root / "tests/fixtures/legacy_ha/custom_components/fan_control/brand" / name, brand)
    (source / "private.p8").write_text("synthetic-not-a-key")
    (source / "unrelated.png").write_bytes(b"excluded")
    subprocess.run([sys.executable, str(scripts / "build_integration.py")], check=True)
    with zipfile.ZipFile(tmp_path / "dist/fan_control-0.0.0.zip") as archive:
        assert set(archive.namelist()) == {
            "custom_components/fan_control/manifest.json",
            "custom_components/fan_control/__init__.py",
            "custom_components/fan_control/brand/icon.png",
            "custom_components/fan_control/brand/icon@2x.png",
        }
        for name in ("icon.png", "icon@2x.png"):
            assert archive.read(f"custom_components/fan_control/brand/{name}") == (brand / name).read_bytes()
