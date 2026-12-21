"""Build the current fork working tree as a self-contained Windows package."""

import argparse
from datetime import datetime, timezone
import hashlib
from importlib import metadata
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import sysconfig
import urllib.request
import zipfile


ROOT = Path(__file__).resolve().parents[1]
NSIS_URL = "https://github.com/tauri-apps/binary-releases/releases/download/nsis-3.11/nsis-3.11.zip"
NSIS_SHA256 = "c7d27f780ddb6cffb4730138cd1591e841f4b7edb155856901cdf5f214394fa1"
APP_FILES = ("main.py", "main_debug.py", "main_direct_ml.py", "main_direct_ml_debug.py",
             "icon.png", "README.md", "pyproject.toml", "requirements.txt", "THIRD_PARTY_NOTICES.md")
APP_DIRS = ("src", "assets", "i18n", "third_party")
DEV_PACKAGE_PREFIXES = (
    "ruff", "pytest", "_pytest", "pluggy", "iniconfig", "pygments",
)
PREFLIGHT_TEST_PATTERNS = (
    "TestLauncher*.py", "TestPackageLayout.py", "TestReward*.py", "TestHome*.py", "TestPopupRecovery.py",
    "TestActivityLayer.py", "TestActivityAreaModule.py", "TestActivityNavigation.py",
    "TestActivityCornerNavigation.py", "TestActivityKeyboard.py", "TestActivityCornerBlur.py", "TestGf2*.py",
    "TestActivityWorldRecognition.py", "TestActivityWorldEntry.py", "TestActivityHudOcclusion.py",
    "TestActivityRewards.py", "TestActivitySupply*.py",
    "TestFood*.py", "TestTea*.py", "TestCultivation*.py", "TestAutoLoop.py", "TestNativeLoop*.py", "TestAutoBattle.py",
    "TestFastCombat.py", "TestGuildFlow.py", "TestShop*.py", "TestPass*.py", "TestDaily*.py",
    "TestCommunity*.py", "TestEventReward*.py", "TestWeeklyReward*.py", "TestFixedText*.py",
    "TestSavedAccount*.py", "TestArchitectureV2*.py",
)


def sha256(path):
    with Path(path).open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def run(command, **kwargs):
    subprocess.run([str(arg) for arg in command], check=True, **kwargs)


def git(*arguments):
    return subprocess.check_output(["git", "-C", str(ROOT), *arguments], text=True).strip()


def copy_ignore(directory, names):
    return [name for name in names if name in {"__pycache__", ".git", ".venv"}
            or name.endswith((".pyc", ".pyo"))]


def find_tool(name, alternatives):
    found = shutil.which(name)
    if found:
        return Path(found)
    for candidate in alternatives:
        if candidate.is_file():
            return candidate
    raise RuntimeError(f"Required build tool is missing: {name}")


def get_nsis():
    cache = ROOT / ".venv" / "packaging-tools"
    archive = cache / "nsis-3.11.zip"
    directory = cache / "nsis-3.11"
    cache.mkdir(parents=True, exist_ok=True)
    if not archive.exists():
        print("Downloading pinned NSIS 3.11...", flush=True)
        with urllib.request.urlopen(NSIS_URL, timeout=60) as response, archive.open("xb") as output:
            shutil.copyfileobj(response, output)
    if sha256(archive) != NSIS_SHA256:
        raise RuntimeError(f"NSIS archive checksum mismatch: {archive}")
    if not (directory / "makensis.exe").is_file():
        with zipfile.ZipFile(archive) as bundle:
            for item in bundle.infolist():
                if not (cache / item.filename).resolve().is_relative_to(cache.resolve()):
                    raise RuntimeError("Unsafe path in NSIS archive")
            # The official archive already contains the nsis-3.11 directory.
            bundle.extractall(cache)
    if not (directory / "makensis.exe").is_file():
        raise RuntimeError("NSIS archive did not contain the expected compiler")
    return directory / "makensis.exe"


def copy_runtime(destination):
    base = Path(sys.base_prefix)
    packages = Path(sysconfig.get_path("purelib"))
    print(f"Copying standalone Python {sys.version.split()[0]} and installed dependencies...", flush=True)
    destination.mkdir()
    for name in ("python.exe", "pythonw.exe", "python3.dll", "python312.dll", "LICENSE.txt"):
        shutil.copy2(base / name, destination / name)
    for file in base.glob("vcruntime*.dll"):
        shutil.copy2(file, destination / file.name)
    for name in ("DLLs", "Lib", "tcl"):
        if not (base / name).is_dir():
            continue
        def ignore(directory, names):
            excluded = copy_ignore(directory, names)
            if Path(directory) == base / "Lib":
                excluded += [name for name in names if name == "site-packages"]
            return excluded
        shutil.copytree(base / name, destination / name, ignore=ignore)
    def ignore_packages(directory, names):
        excluded = copy_ignore(directory, names)
        if Path(directory) == packages:
            excluded += [
                name for name in names
                if name in {"_virtualenv.py", "_virtualenv.pth"}
                or any(name.lower() == prefix or name.lower().startswith((prefix + "-", prefix + ".", prefix + "_"))
                       for prefix in DEV_PACKAGE_PREFIXES)
            ]
        return excluded
    shutil.copytree(packages, destination / "Lib" / "site-packages", ignore=ignore_packages)
    if (destination / "pyvenv.cfg").exists():
        raise RuntimeError("A distributable runtime must not contain pyvenv.cfg")


def nsis_quote(value):
    return str(value).replace("$", "$$").replace('"', '$\\"')


def move_portable(stage, destination):
    """Keep one runnable copy after the installer and archive have been built."""
    stage, destination = Path(stage).resolve(), Path(destination).resolve()
    build_root, dist_root = (ROOT / "build").resolve(), (ROOT / "dist").resolve()
    if not stage.parent.is_relative_to(build_root) or destination.parent != dist_root:
        raise ValueError("Package move must stay within this checkout's build and dist directories")
    if not stage.is_dir():
        raise FileNotFoundError(stage)
    if destination.exists():
        raise FileExistsError(destination)
    shutil.move(str(stage), str(destination))


def write_installer_script(stage, output, version, destination):
    files = sorted(path.relative_to(stage) for path in stage.rglob("*") if path.is_file())
    directories = sorted({path.parent for path in files}, key=lambda path: len(path.parts), reverse=True)
    # List individual shipped files: uninstall never recursively removes user
    # configs, logs, screenshots or files added after installation.
    delete_files = "\n".join(f'  Delete "$INSTDIR\\{nsis_quote(path)}"' for path in files)
    remove_dirs = "\n".join(f'  RMDir "$INSTDIR\\{nsis_quote(path)}"' for path in directories if str(path) != ".")
    template = '''Unicode true
!include "MUI2.nsh"
Name "ok-gf2 Fork"
OutFile "@OUTPUT@"
InstallDir "$LOCALAPPDATA\\Programs\\ok-gf2-fork"
InstallDirRegKey HKCU "Software\\AmeSugar\\ok-gf2-fork" "InstallDir"
RequestExecutionLevel user
SetCompressor zlib
VIProductVersion "@VERSION@"
VIAddVersionKey /LANG=1033 "ProductName" "ok-gf2 Fork"
VIAddVersionKey /LANG=1033 "FileDescription" "ok-gf2 Fork offline installer"
VIAddVersionKey /LANG=1033 "FileVersion" "@VERSION@"
VIAddVersionKey /LANG=1033 "LegalCopyright" "ok-gf2 contributors"
!define MUI_ICON "@ICON@"
!define MUI_UNICON "@ICON@"
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "SimpChinese"
!insertmacro MUI_LANGUAGE "English"
Section "Install"
  SetShellVarContext current
  SetOutPath "$INSTDIR"
  File /r "@STAGE@\\*"
  WriteUninstaller "$INSTDIR\\Uninstall.exe"
  WriteRegStr HKCU "Software\\AmeSugar\\ok-gf2-fork" "InstallDir" "$INSTDIR"
  WriteRegStr HKCU "Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\ok-gf2-fork" "DisplayName" "ok-gf2 Fork"
  WriteRegStr HKCU "Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\ok-gf2-fork" "DisplayVersion" "@VERSION@"
  WriteRegStr HKCU "Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\ok-gf2-fork" "UninstallString" '"$INSTDIR\\Uninstall.exe"'
  CreateShortCut "$DESKTOP\\ok-gf2 Fork.lnk" "$INSTDIR\\ok-gf2.exe"
  CreateDirectory "$SMPROGRAMS\\ok-gf2 Fork"
  CreateShortCut "$SMPROGRAMS\\ok-gf2 Fork\\ok-gf2 Fork.lnk" "$INSTDIR\\ok-gf2.exe"
SectionEnd
Section "Uninstall"
  SetShellVarContext current
  IfFileExists "$INSTDIR\\build-info.json" 0 abort_uninstall
@DELETE_FILES@
  Delete "$INSTDIR\\Uninstall.exe"
@REMOVE_DIRS@
  RMDir "$INSTDIR"
  Delete "$DESKTOP\\ok-gf2 Fork.lnk"
  Delete "$SMPROGRAMS\\ok-gf2 Fork\\ok-gf2 Fork.lnk"
  RMDir "$SMPROGRAMS\\ok-gf2 Fork"
  DeleteRegKey HKCU "Software\\AmeSugar\\ok-gf2-fork"
  DeleteRegKey HKCU "Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\ok-gf2-fork"
  Goto done
abort_uninstall:
  MessageBox MB_ICONSTOP "Package manifest not found. Uninstall cancelled."
done:
SectionEnd
'''
    for key, value in {"OUTPUT": output, "VERSION": version, "ICON": ROOT / "icon.ico", "STAGE": stage}.items():
        template = template.replace(f"@{key}@", nsis_quote(value))
    template = template.replace("@DELETE_FILES@", delete_files).replace("@REMOVE_DIRS@", remove_dirs)
    destination.write_text(template, encoding="utf-8-sig")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", default="2.0.0.13", help="Four numeric components, e.g. 2.0.0.13")
    parser.add_argument("--skip-shortcut", action="store_true",
                        help="Leave the current entry unchanged until post-build verification")
    args = parser.parse_args()
    if sys.platform != "win32" or sys.version_info[:2] != (3, 12):
        parser.error("Build with Windows Python 3.12 from the project's .venv")
    if not re.fullmatch(r"\d+\.\d+\.\d+\.\d+", args.version) or any(int(x) > 65535 for x in args.version.split(".")):
        parser.error("Version must have four components in the range 0..65535")

    compiler = find_tool("csc.exe", [Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"])
    seven_zip = find_tool("7z.exe", [Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "7-Zip/7z.exe"])
    nsis = get_nsis()
    for pattern in PREFLIGHT_TEST_PATTERNS:
        if not any((ROOT / "tests").glob(pattern)):
            raise RuntimeError(f"Required preflight tests are missing: {pattern}")
        run([sys.executable, "-X", "utf8", "-m", "unittest", "discover", "-s", "tests", "-p", pattern], cwd=ROOT)

    name = f"ok-gf2-fork-{args.version}-win-x64"
    dist = ROOT / "dist"
    dist.mkdir(exist_ok=True)
    outputs = {"portable": dist / name, "zip": dist / f"{name}.zip", "installer": dist / f"{name}-setup.exe"}
    if any(path.exists() for path in outputs.values()):
        raise RuntimeError("Output version already exists. Use a new --version or move the previous artifacts first.")
    work = ROOT / "build" / f"package-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
    stage = work / name
    app = stage / "app"
    app.mkdir(parents=True)
    print(f"Staging current working tree as {name}...", flush=True)
    for directory in APP_DIRS:
        shutil.copytree(ROOT / directory, app / directory, ignore=copy_ignore)
    for file in APP_FILES:
        shutil.copy2(ROOT / file, app / file)
    shutil.copy2(ROOT / "packaging" / "package_check.py", app / "package_check.py")
    source_hashes = {str(path.relative_to(app)).replace("\\", "/"): sha256(path)
                     for path in app.rglob("*") if path.is_file()}
    config_path = app / "src" / "config.py"
    config = config_path.read_text(encoding="utf-8")
    config, count = re.subn(r'^version = ".*"$', f'version = "v{args.version}"', config, count=1, flags=re.MULTILINE)
    if count != 1:
        raise RuntimeError("Could not stamp the staged application's version")
    config_path.write_text(config, encoding="utf-8")
    copy_runtime(stage / "runtime")
    info = {"name": "ok-gf2 Fork", "version": args.version, "source_repo": "https://github.com/AmeSugar/ok-gf2",
            "source_commit": git("rev-parse", "HEAD"), "source_branch": git("branch", "--show-current"),
            "working_tree_dirty": bool(git("status", "--porcelain")),
            "built_at_utc": datetime.now(timezone.utc).isoformat(), "python": sys.version.split()[0],
            "update_mode": "offline", "source_files_sha256": source_hashes,
            "app_files_sha256": {str(path.relative_to(app)).replace("\\", "/"): sha256(path)
                                 for path in app.rglob("*") if path.is_file()},
            "dependencies": dict(sorted(
                (dist.metadata["Name"], dist.version)
                for dist in metadata.distributions()
                if not any(
                    dist.metadata["Name"].lower() == prefix or dist.metadata["Name"].lower().startswith(prefix + "-")
                    for prefix in DEV_PACKAGE_PREFIXES
                )
            ))}
    (stage / "build-info.json").write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
    (stage / "使用说明.txt").write_text(
        f"ok-gf2 Fork v{args.version}\n\n双击 ok-gf2.exe 启动；游戏操作需要管理员权限，启动时会请求提升。\n"
        "本包内含 Python、依赖和 OCR 模型，直接使用随包代码。游戏和社区功能仍需要正常网络连接。\n"
        "本地离线包没有应用内更新功能；新修复通过重新打包安装。\n"
        "用户配置位于 app\\configs，日志位于 logs 和 app\\logs。升级前保存一份配置。\n"
        "诊断命令：ok-gf2.exe --self-test（依赖检查）、--smoke-test（不操作游戏的启动检查）。\n"
        "构建来源与依赖版本见 build-info.json。不要将旧版的整个运行目录覆盖进来。\n", encoding="utf-8-sig")
    print("Compiling the fork launcher...", flush=True)
    run([compiler, "/nologo", "/target:winexe", "/platform:x64", "/optimize+",
         "/reference:System.Windows.Forms.dll", f"/win32icon:{ROOT / 'icon.ico'}",
         f"/win32manifest:{ROOT / 'packaging/launcher.manifest'}", f"/out:{stage / 'ok-gf2.exe'}",
         ROOT / "packaging/Launcher.cs"])
    print("Checking bundled imports and OCR models...", flush=True)
    run([stage / "ok-gf2.exe", "--self-test"], cwd=stage, timeout=90,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
    # The diagnostic log belongs to this build's evidence, not to the artifact.
    logs = stage / "logs"
    if logs.exists():
        evidence = work / "self-test-logs"
        if not logs.resolve().is_relative_to(work.resolve()) or not evidence.resolve().is_relative_to(work.resolve()):
            raise RuntimeError("Diagnostic move must stay inside this build's workspace")
        shutil.move(str(logs), str(evidence))

    print("Building the complete offline installer...", flush=True)
    installer_script = work / "installer.nsi"
    write_installer_script(stage, outputs["installer"], args.version, installer_script)
    run([nsis, "/WX", "/V2", installer_script], cwd=work)
    print("Creating the portable ZIP...", flush=True)
    run([seven_zip, "a", "-tzip", "-mx=5", "-bsp0", "-bso0", outputs["zip"], name], cwd=work)
    print("Moving the ready-to-run folder to dist...", flush=True)
    move_portable(stage, outputs["portable"])
    checksums = {path.name: sha256(path) for key, path in outputs.items() if key != "portable"}
    (dist / f"{name}-SHA256SUMS.txt").write_text("".join(f"{value}  {key}\n" for key, value in checksums.items()), encoding="ascii")
    if not args.skip_shortcut:
        print("Updating the checkout's ok-gf2 shortcut...", flush=True)
        run(["pwsh.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
             ROOT / "scripts/create_launcher.ps1", "-PackageDirectory", outputs["portable"]],
            cwd=ROOT, creationflags=subprocess.CREATE_NO_WINDOW)
    print(json.dumps({key: str(path) for key, path in outputs.items()}, ensure_ascii=False, indent=2), flush=True)


if __name__ == "__main__":
    main()
