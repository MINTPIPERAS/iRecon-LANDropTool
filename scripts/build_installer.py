#!/usr/bin/env python
"""Build Windows installers for one or both iRecon editions.

Run from the repository root::

    python scripts/build_installer.py                  # standard + lab
    python scripts/build_installer.py --edition lab    # lab only

The Python sidecar is built once. Each edition then gets its own
``edition.txt`` marker, frontend build and NSIS installer. Tauri reuses the
same installer path for both editions, so each artifact is copied to
``release/`` immediately after it is produced.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "src-tauri" / "tauri.conf.json"
SIDECAR = ROOT / "src-tauri" / "sidecar" / "irecon-service" / "irecon-service.exe"
SIDECAR_DIR = SIDECAR.parent
STAGED_SIDECAR_DIR = ROOT / "src-tauri" / "target" / "release" / "irecon-service"
INSTALLER_DIR = ROOT / "src-tauri" / "target" / "release" / "bundle" / "nsis"
NSIS_SCRIPT = ROOT / "src-tauri" / "target" / "release" / "nsis" / "x64" / "installer.nsi"
BUILD_DIR = ROOT / "build"
RELEASE_DIR = ROOT / "release"

EDITIONS = ("standard", "lab")
LAB_TITLE = "iRecon 实验室特供版"
LAB_DESCRIPTION = "iRecon 实验室特供版 · Secure local network file transfer"


def run(command: list[str], description: str, *, env: dict[str, str] | None = None) -> None:
    print(f"\n=== {description} ===", flush=True)
    print(" ".join(command), flush=True)
    result = subprocess.run(command, cwd=ROOT, env=env)
    if result.returncode != 0:
        raise SystemExit(f"{description} 失败，退出码 {result.returncode}")


def load_tauri_config() -> dict:
    with CONFIG_PATH.open(encoding="utf-8") as handle:
        return json.load(handle)


def edition_title(edition: str) -> str:
    return LAB_TITLE if edition == "lab" else "iRecon"


def edition_description(edition: str, config: dict) -> str:
    if edition == "lab":
        return LAB_DESCRIPTION
    return str(config.get("bundle", {}).get("shortDescription", ""))


def write_tauri_override(edition: str, config: dict) -> Path:
    """Write the minimal Tauri config override for one edition.

    Tauri uses JSON Merge Patch, so ``app.windows`` must be the complete
    array; a partial window object would drop width/height/visible.
    """
    windows = [dict(window) for window in config["app"]["windows"]]
    windows[0]["title"] = edition_title(edition)
    override = {
        "app": {"windows": windows},
        "bundle": {"shortDescription": edition_description(edition, config)},
    }
    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    path = BUILD_DIR / f"tauri.{edition}.json"
    path.write_text(json.dumps(override, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def write_edition_marker(edition: str) -> None:
    SIDECAR_DIR.mkdir(parents=True, exist_ok=True)
    (SIDECAR_DIR / "edition.txt").write_text(f"{edition}\n", encoding="utf-8")


def expected_installer(config: dict) -> Path:
    name = f"{config['productName']}_{config['version']}_x64-setup.exe"
    return INSTALLER_DIR / name


def build_sidecar() -> None:
    run(
        [sys.executable, "-m", "PyInstaller", "--noconfirm",
         "--distpath", "src-tauri/sidecar", "--workpath", "build",
         "irecon-service.spec"],
        "打包 Python 传输服务 (PyInstaller onedir)",
    )
    if not SIDECAR.is_file():
        raise SystemExit(f"sidecar 未生成: {SIDECAR}")


def clear_staged_sidecar() -> None:
    """Tauri's copy_resources does not delete stale files."""
    if not STAGED_SIDECAR_DIR.exists():
        return
    try:
        shutil.rmtree(STAGED_SIDECAR_DIR)
    except OSError as exc:
        raise SystemExit(f"无法清理旧的 sidecar 资源，请先关闭 iRecon: {exc}") from exc


def verify_bundled_marker(edition: str) -> None:
    marker = STAGED_SIDECAR_DIR / "edition.txt"
    if not marker.is_file():
        raise SystemExit(f"Tauri 未复制版次标记: {marker}")
    value = marker.read_text(encoding="utf-8").strip().lower()
    if value != edition:
        raise SystemExit(f"版次标记不正确: {marker} = {value!r}，期望 {edition!r}")
    if not NSIS_SCRIPT.is_file() or "edition.txt" not in NSIS_SCRIPT.read_text(
        encoding="utf-8", errors="ignore"
    ):
        raise SystemExit(f"NSIS 安装脚本未包含 edition.txt: {NSIS_SCRIPT}")


def build_edition(edition: str, config: dict, npm: str) -> Path:
    print(f"\n########## {edition} 版 ##########", flush=True)
    write_edition_marker(edition)
    clear_staged_sidecar()

    installer = expected_installer(config)
    try:
        installer.unlink(missing_ok=True)
    except OSError as exc:
        raise SystemExit(f"无法删除旧安装包，请先关闭 iRecon: {exc}") from exc

    override = write_tauri_override(edition, config)
    env = os.environ.copy()
    env["VITE_IRECON_EDITION"] = edition
    env["IRECON_EDITION"] = edition
    run(
        [npm, "run", "tauri", "--", "build", "--config", str(override)],
        f"构建 {edition} 版安装包",
        env=env,
    )

    verify_bundled_marker(edition)
    if not installer.is_file():
        raise SystemExit(f"未找到安装包: {installer}")

    RELEASE_DIR.mkdir(parents=True, exist_ok=True)
    target = RELEASE_DIR / (
        f"{config['productName']}_{config['version']}_{edition}_x64-setup.exe"
    )
    shutil.copy2(installer, target)
    print(f"已输出: {target}", flush=True)
    return target


def main() -> int:
    parser = argparse.ArgumentParser(description="构建 iRecon 安装包")
    parser.add_argument(
        "--edition",
        choices=("both", "standard", "lab"),
        default="both",
        help="构建哪个版次，默认两个都构建",
    )
    args = parser.parse_args()
    editions = EDITIONS if args.edition == "both" else (args.edition,)

    npm = shutil.which("npm")
    if npm is None:
        raise SystemExit("找不到 npm，请先安装 Node.js 并加入 PATH")

    config = load_tauri_config()
    build_sidecar()

    built = [build_edition(edition, config, npm) for edition in editions]

    print("\n=== 产物 ===", flush=True)
    for path in built:
        size = path.stat().st_size / (1024 * 1024)
        print(f"  {path}  ({size:.1f} MB)", flush=True)
    return 0


if __name__ == "__main__":
    os.chdir(ROOT)
    sys.exit(main())
