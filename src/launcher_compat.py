"""Keep launcher management commands out of the game automation process.

PyAppify launchers before 1.1.15 forward their unknown CLI arguments to
main.py. With the newer Python SDK this turns an update query into another
application instance, which schedules another query 30 seconds later.
This module must stay importable without ok, Qt or the OCR dependencies.
"""

import json
import os
import re
import sys
from pathlib import Path

MIN_LAUNCHER_API_VERSION = (1, 1, 15)
LAUNCHER_COMMANDS = frozenset({
    "--get-version-list", "--update-to-version", "--response-file",
    "--get_version_list", "--update_to_version", "--response_file",
})
UPDATE_APIS = ("get_version_list", "get_versions", "update_to_version")
LOCAL_DISABLED_APIS = (*UPDATE_APIS, "create_shortcut")
COMPATIBILITY_MESSAGE = (
    "当前启动器不支持程序内更新接口（需要 PyAppify 1.1.15 或更新版本）。"
    "已阻止重复启动；请退出程序后通过启动器更新，或继续使用源码版。"
)


def reject_launcher_command(argv=None):
    """Return an exit code for misrouted launcher commands, otherwise None.

    The SDK waits for a JSON response, so report an error immediately when a
    response path was supplied. Never construct OK or acquire its app mutex.
    """
    arguments = list(sys.argv[1:] if argv is None else argv)
    if not any(arg.split("=", 1)[0] in LAUNCHER_COMMANDS for arg in arguments):
        return None

    response_path = None
    for index, argument in enumerate(arguments):
        if argument.startswith(("--response-file=", "--response_file=")):
            response_path = argument.split("=", 1)[1]
            break
        if argument in ("--response-file", "--response_file") and index + 1 < len(arguments):
            candidate = arguments[index + 1]
            if not candidate.startswith("--"):
                response_path = candidate
            break

    if response_path:
        try:
            # SDK response names are unique. Do not overwrite an existing file.
            with Path(response_path).open("x", encoding="utf-8") as response:
                json.dump({"error": COMPATIBILITY_MESSAGE}, response, ensure_ascii=False)
        except (OSError, ValueError):
            # pythonw may have no usable stderr. Exiting is essential even if
            # the launcher supplied an invalid or unwritable response path.
            pass
    try:
        if sys.stderr is not None:
            print(COMPATIBILITY_MESSAGE, file=sys.stderr)
    except (OSError, ValueError):
        pass
    return 2


def supports_launcher_api(version):
    """Only enable the protocol for a known compatible stable launcher."""
    if not isinstance(version, str):
        return False
    match = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", version)
    return bool(match and tuple(map(int, match.groups())) >= MIN_LAUNCHER_API_VERSION)


def configure_launcher_compatibility(pyappify_module, *, local_package=False):
    """Block automatic and manual SDK calls before they can spawn an old EXE.

    Use the launcher's version, not the independently versioned Python SDK.
    No launcher/version is provided when running source directly; that also
    must not cause a search for and execution of an unknown launcher.
    """
    if local_package:
        # This fork's offline launcher runs bundled code directly. There is no
        # managed update or shortcut service; disabling PyAppify stops AboutTab
        # update checks and ok-script 3.x background shortcut creation.
        os.environ["OK_DISABLE_PYAPPIFY"] = "1"
        for name in LOCAL_DISABLED_APIS:
            if callable(getattr(pyappify_module, name, None)):
                setattr(pyappify_module, name, None)
        return

    if supports_launcher_api(getattr(pyappify_module, "pyappify_version", None)):
        return

    def unsupported_update(*args, **kwargs):
        raise RuntimeError(COMPATIBILITY_MESSAGE)

    for name in UPDATE_APIS:
        if callable(getattr(pyappify_module, name, None)):
            setattr(pyappify_module, name, unsupported_update)
    if callable(getattr(pyappify_module, "create_shortcut", None)):
        pyappify_module.create_shortcut = None


def prepare_startup():
    """Run before importing ok/config, both in source and in release entries."""
    exit_code = reject_launcher_command()
    if exit_code is not None:
        raise SystemExit(exit_code)

    import pyappify

    configure_launcher_compatibility(
        pyappify, local_package=os.environ.get("OK_GF2_LOCAL_PACKAGE") == "1",
    )
