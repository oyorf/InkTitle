"""Build a local Windows zip from the plugin and isolated smoke-test files."""
import json
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from install_windows import ROOT, PLUGIN, assets


def build():
    version = json.loads((ROOT / PLUGIN / "plugin.json").read_text(encoding="utf-8"))["version"]
    output = ROOT / "dist" / f"InkTitle-{version}-Windows.zip"
    output.parent.mkdir(exist_ok=True)
    extras = ("Check InkTitle.cmd", "Install InkTitle.cmd", "install_windows.py",
              "WINDOWS.md", "tests/smoke.py", "tests/title_fixture.py")
    files = sorted([*assets(), *map(Path, extras)])
    with ZipFile(output, "w") as archive:
        for relative in files:
            src = ROOT / relative
            if src.is_symlink() or not src.resolve().is_relative_to(ROOT):
                raise ValueError(f"Invalid package path: {relative}")
            entry = ZipInfo("InkTitle/" + relative.as_posix())
            entry.compress_type = ZIP_DEFLATED
            archive.writestr(entry, src.read_bytes())
    with ZipFile(output) as archive:
        if archive.testzip() is not None:
            raise ValueError("Package integrity check failed")
    return output


if __name__ == "__main__":
    print(build())
