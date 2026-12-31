"""Build the user's native Codex marketplace from the single plugin source."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent
PLUGIN = Path("plugins/ink-title")
INDEX = Path(".agents/plugins/marketplace.json")
sys.path.insert(0, str(ROOT / PLUGIN))
import runtime


def assets():
    yield INDEX
    for pattern in ("*.py", "_tomli/*.py", "_tomli/LICENSE", "*.json", "hooks/hooks.json", "skills/*/SKILL.md",
                    "skills/*/agents/openai.yaml", "assets/*.svg", "ui/*.js",
                    "ui/*.css", "ui/index.html", "ui/guide/*.png"):
        for file in sorted((ROOT / PLUGIN).glob(pattern)):
            if file.is_file() and not file.is_symlink() and not file.name.startswith("."):
                yield file.relative_to(ROOT)


def stage(destination, launcher):
    """Generate machine-specific launch metadata only in the Windows runtime copy."""
    if launcher not in ("python", "py -3"):
        raise ValueError("Unsupported Python launcher")
    for relative in assets():
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / relative, target)
    plugin = destination / PLUGIN
    manifest = plugin / "mcp.json"
    config = json.loads(manifest.read_text(encoding="utf-8"))
    server = config["mcpServers"]["ink_title"]
    # Absolute executables outside the package can be excluded by Codex discovery.
    server["command"], *flags = launcher.split()
    server["args"] = [*flags, "-I", "-B", "-X", "utf8", "${PLUGIN_ROOT}/panel.py"]
    manifest.write_text(json.dumps(config, indent=2), encoding="utf-8")
    hook_file = plugin / "hooks/hooks.json"
    hooks = json.loads(hook_file.read_text(encoding="utf-8"))
    for groups in hooks["hooks"].values():
        for group in groups:
            for hook in group["hooks"]:
                hook["commandWindows"] = hook["commandWindows"].replace("python ", launcher + " ", 1)
    hook_file.write_text(json.dumps(hooks, indent=2), encoding="utf-8")


def install(cli, market):
    def run(*args):
        raw = subprocess.check_output([cli, "plugin", *args, "--json"], encoding="utf-8", timeout=90)
        return json.loads(raw)

    entry = run("marketplace", "add", str(market))
    if entry["marketplaceName"] != "ink-title" or not Path(entry["installedRoot"]).samefile(market):
        raise RuntimeError("InkTitle marketplace points to another directory. Check the existing installation.")
    installed = Path(run("add", "ink-title@ink-title")["installedPath"])
    for relative in assets():
        if relative != INDEX and (market / relative).read_bytes() != (installed / relative.relative_to(PLUGIN)).read_bytes():
            raise RuntimeError(f"Installed files did not match the package: {relative}")
    return installed


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--launcher", choices=("python", "py -3"), default="python")
    args = parser.parse_args()
    if not runtime.WINDOWS or sys.version_info < (3, 9):
        raise RuntimeError("Native Windows and Python 3.9+ are required.")
    cli = runtime.windows_cli()
    subprocess.run([cli, "--version"], check=True, timeout=15)
    print("Python", sys.version.split()[0])
    if args.check:
        # The smoke test redirects all Codex state before loading the plugin.
        with tempfile.TemporaryDirectory(prefix="InkTitle 测试 ") as tmp:
            market = Path(tmp) / "marketplace"
            stage(market, args.launcher)
            env = {**os.environ, "PATH": str(Path(cli).parent) + os.pathsep + os.environ.get("PATH", "")}
            subprocess.run([sys.executable, "-B", "-X", "utf8", str(ROOT / "tests/smoke.py"), str(market)],
                           env=env, check=True, timeout=180)
        print("PASS. No changes to your Codex settings or chats.")
        return
    market = Path(os.environ["LOCALAPPDATA"]) / "InkTitle/marketplace"
    stage(market, args.launcher)
    installed = install(cli, market)
    print("InkTitle installed:", installed)
    print("Restart Codex. Review SessionStart, UserPromptSubmit and Stop in Settings > Hooks.")
    print('Say "Open InkTitle settings" in Codex.')


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, OSError, ValueError, subprocess.SubprocessError) as exc:
        sys.exit(f"InkTitle: {exc}")
