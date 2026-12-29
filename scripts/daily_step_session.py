"""One elevated, bounded session for explicit ok-gf2 daily-step requests.

Start once as administrator with --package-config pointing explicitly to the
intended package's app/configs/DailyTask.json. This option is required; the
session never guesses a package or falls back to an old config. Relative paths
are resolved from the caller's working directory before the session starts.
Wait for ready.json with status "ready", then
write a temporary UTF-8 JSON file inside the session directory, close it, and
atomically rename it to request.json WITHOUT replacing an existing request.
Request fields (all required): id, step, options, from_current_screen, timeout.
Example: {"id":"tea-01","step":"tea","options":{},
          "from_current_screen":false,"timeout":240}

Each ID is used once. Results are runs/<id>/session-result.json and
runs/<id>/task/result.json; logs/screenshots stay under the same ID directory.
Accepted requests move to processed/<id>.json after completion. Rejected
requests move to processed/rejected-<unique>.json with a separate receipt.
Create session/STOP to cancel the active runner and stop this session. Idle
limit: one hour; total limit: four hours, plus at most 15 seconds for cleanup.
Only the fixed run_daily_step.py, the explicitly selected config (fixed for
this session), and whitelisted business options are accepted. Configuration
contents are not read or printed by this session. The game must be running.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import importlib.util
import json
import math
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import time
import uuid


ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / "scripts" / "run_daily_step.py"
DEFAULT_SESSION = ROOT / "build" / "daily-live-20260920"
REQUEST_FIELDS = {"id", "step", "options", "from_current_screen", "timeout"}
RESERVED_IDS = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)),
                *(f"LPT{i}" for i in range(1, 10))}
MAX_REQUEST_BYTES = 32768
MAX_STEP_SECONDS = 3600
STOP_GRACE_SECONDS = 15
CREATE_SUSPENDED = 0x00000004  # Win32 flag, not exported by subprocess.


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def write_json(path, value):
    temporary = path.with_name(path.name + ".tmp-" + uuid.uuid4().hex)
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def load_runner():
    # Importing this fixed script does not import ok or initialize the game.
    spec = importlib.util.spec_from_file_location("daily_step_session_runner", RUNNER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def bounded_seconds(value):
    number = float(value)
    if not math.isfinite(number) or not 1 <= number <= 14400:
        raise argparse.ArgumentTypeError("must be between 1 and 14400 seconds")
    return number


def reject_duplicate_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON keys are not accepted")
        result[key] = value
    return result


def validate_request(value, runner, used_ids):
    if not isinstance(value, dict) or set(value) != REQUEST_FIELDS:
        raise ValueError("Request must contain exactly id/step/options/from_current_screen/timeout")
    request_id = value["id"]
    if (not isinstance(request_id, str)
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", request_id)
            or request_id.upper() in RESERVED_IDS):
        raise ValueError("Invalid request id: use 1-64 ASCII letters/digits/underscores/hyphens")
    if request_id.casefold() in used_ids:
        raise ValueError("Request id has already been used in this session")
    step = value["step"]
    if not isinstance(step, str) or step not in runner.STEPS:
        raise ValueError("Unknown daily step")
    options = value["options"]
    if not isinstance(options, dict):
        raise ValueError("options must be an object of whitelisted business values")
    allowed = runner.COMMON_OPTIONS | runner.STEPS[step][1]
    if any(key not in allowed for key in options):
        raise ValueError("An option is outside the selected step's whitelist")
    # Check types before serializing: nested structures, credentials, paths,
    # arbitrary commands and other task controls cannot enter runner arguments.
    if any(type(options[key]) is not allowed[key] for key in options):
        raise ValueError("Invalid business option type")
    safe_options = runner.read_options(
        step, None, [key + "=" + json.dumps(item, ensure_ascii=False)
                     for key, item in options.items()])
    if type(value["from_current_screen"]) is not bool:
        raise ValueError("from_current_screen must be a JSON boolean")
    timeout = value["timeout"]
    if (type(timeout) not in (int, float) or not math.isfinite(timeout)
            or not 1 <= timeout <= MAX_STEP_SECONDS):
        raise ValueError(f"timeout must be between 1 and {MAX_STEP_SECONDS} seconds")
    return {"id": request_id, "step": step, "options": safe_options,
            "from_current_screen": value["from_current_screen"], "timeout": timeout}


class RunnerProcess:
    """Own one fixed runner and its descendants in a Windows Job Object.

    The suspended runner is assigned before it can create its worker. Closing
    this job can only end this invocation's processes; the existing game is
    outside the job. This also prevents orphaned input workers on service exit.
    """

    def __init__(self, command, log_path):
        import psutil
        import win32job

        self.process = None
        self.job = win32job.CreateJobObject(None, "")
        self.log = log_path.open("w", encoding="utf-8")
        try:
            limits = win32job.QueryInformationJobObject(
                self.job, win32job.JobObjectExtendedLimitInformation)
            limits["BasicLimitInformation"]["LimitFlags"] |= win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            win32job.SetInformationJobObject(
                self.job, win32job.JobObjectExtendedLimitInformation, limits)
            environment = os.environ.copy()
            environment["PYTHONUTF8"] = "1"
            environment["PYTHONUNBUFFERED"] = "1"
            self.process = subprocess.Popen(
                command, cwd=ROOT, env=environment, stdout=self.log,
                stderr=subprocess.STDOUT, close_fds=True,
                creationflags=subprocess.CREATE_NO_WINDOW | CREATE_SUSPENDED)
            win32job.AssignProcessToJobObject(self.job, int(self.process._handle))
            psutil.Process(self.process.pid).resume()
        except BaseException:
            if self.process is not None and self.process.poll() is None:
                self.process.terminate()
                self.process.wait(timeout=5)
            self.close()
            raise

    def close(self):
        if self.job is not None:
            self.job.Close()
            self.job = None
        if self.log is not None:
            self.log.close()
            self.log = None


def resolve_package_config(path):
    """Resolve the caller's explicit file without inspecting its contents."""
    selected = path.expanduser().resolve()
    if not selected.is_file():
        raise RuntimeError("--package-config must point to an existing config file")
    return selected


def make_command(request, task_dir, package_config):
    command = [sys.executable, "-X", "utf8", "-u", str(RUNNER),
               "--step", request["step"], "--config", str(package_config),
               "--timeout", str(request["timeout"]), "--run-dir", str(task_dir)]
    for key, value in request["options"].items():
        command.extend(["--set", key + "=" + json.dumps(value, ensure_ascii=False)])
    if request["from_current_screen"]:
        command.append("--from-current-screen")
    return command


def run_session(args):
    package_config = resolve_package_config(args.package_config)
    runner = load_runner()
    runner.require_admin()
    os.chdir(ROOT)
    session = args.session_dir.resolve()
    # Do not resume old commands, overwrite old evidence, or share a directory
    # with another elevated session. The caller must select a fresh path.
    session.mkdir(parents=True, exist_ok=False)
    for name in ("runs", "processing", "processed"):
        (session / name).mkdir()
    started = last_activity = time.monotonic()
    deadline = started + args.total_timeout
    used_ids = set()
    active = None
    shutdown_reason = None
    last_completed = None
    base_ready = {"pid": os.getpid(), "interpreter": sys.executable,
                  "started_utc": utc_now(), "session_dir": str(session),
                  "idle_timeout_seconds": args.idle_timeout,
                  "total_timeout_seconds": args.total_timeout,
                  "steps": list(runner.STEPS)}

    def ready(status):
        write_json(session / "ready.json", base_ready | {
            "status": status, "updated_utc": utc_now(),
            "active_id": active["request"]["id"] if active else None,
            "last_completed_id": last_completed, "shutdown_reason": shutdown_reason})

    def log(event):
        with (session / "session.log").open("a", encoding="utf-8") as output:
            output.write(f"{utc_now()} {event}\n")

    def archive(source, filename):
        destination = session / "processed" / filename
        if destination.exists():
            raise RuntimeError("Refusing to overwrite a processed request")
        source.rename(destination)

    ready("ready")
    log("Session ready")
    print(f"Session ready: {session}", flush=True)
    try:
        while True:
            now = time.monotonic()
            if shutdown_reason is None:
                if (session / "STOP").exists():
                    shutdown_reason = "stop_file"
                elif now >= deadline:
                    shutdown_reason = "total_timeout"
                elif active is None and now - last_activity >= args.idle_timeout:
                    shutdown_reason = "idle_timeout"
                if shutdown_reason:
                    log("Stopping: " + shutdown_reason)
                    ready("stopping")

            if active is not None:
                owned = active["owned"]
                # The child runner has its own deadline and STOP monitor.
                # Also bound it here in case its supervisor itself stalls.
                if shutdown_reason or now >= active["deadline"]:
                    if active["stop_started"] is None:
                        active["stop_started"] = now
                    task_dir = active["run_dir"] / "task"
                    if task_dir.is_dir():
                        (task_dir / "STOP").touch(exist_ok=True)
                    if now - active["stop_started"] >= STOP_GRACE_SECONDS:
                        owned.close()
                        active["forced"] = True
                if owned.process.poll() is not None:
                    owned.close()
                    request = active["request"]
                    result_path = active["run_dir"] / "task" / "result.json"
                    child_status = None
                    if result_path.is_file():
                        try:
                            child_status = json.loads(result_path.read_text(encoding="utf-8")).get("status")
                        except (ValueError, OSError):
                            pass
                    receipt = {"id": request["id"], "step": request["step"],
                               "finished_utc": utc_now(), "runner_exit_code": owned.process.returncode,
                               "runner_status": child_status, "job_forced_termination": active["forced"],
                               "session_stop_reason": shutdown_reason,
                               "result": str(result_path), "log": str(active["run_dir"] / "supervisor.log")}
                    write_json(active["run_dir"] / "session-result.json", receipt)
                    archive(active["claimed"], request["id"] + ".json")
                    log(f"Completed {request['id']}: {child_status}, exit={owned.process.returncode}")
                    last_completed = request["id"]
                    active = None
                    last_activity = now
                    ready("stopping" if shutdown_reason else "ready")
            elif shutdown_reason:
                break
            elif (session / "request.json").exists():
                source = session / "request.json"
                claimed = session / "processing" / (uuid.uuid4().hex + ".json")
                source.rename(claimed)
                try:
                    metadata = claimed.lstat()
                    if (not stat.S_ISREG(metadata.st_mode)
                            or getattr(metadata, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
                            or metadata.st_size > MAX_REQUEST_BYTES):
                        raise ValueError("Request must be a regular JSON file no larger than 32 KiB")
                    raw = json.loads(claimed.read_text(encoding="utf-8-sig"),
                                     object_pairs_hook=reject_duplicate_keys)
                    request = validate_request(raw, runner, used_ids)
                    del raw
                    if request["timeout"] > deadline - now:
                        raise ValueError("Request timeout exceeds the session's remaining lifetime")
                    run_dir = session / "runs" / request["id"]
                    run_dir.mkdir(exist_ok=False)
                    used_ids.add(request["id"].casefold())
                    write_json(run_dir / "accepted.json", request)
                    owned = RunnerProcess(make_command(request, run_dir / "task", package_config),
                                          run_dir / "supervisor.log")
                    active = {"request": request, "run_dir": run_dir, "claimed": claimed,
                              "owned": owned, "deadline": time.monotonic() + request["timeout"] + 1,
                              "stop_started": None, "forced": False}
                    log("Started " + request["id"] + " step=" + request["step"])
                    ready("running")
                except Exception as error:
                    rejected_id = "rejected-" + uuid.uuid4().hex
                    archive(claimed, rejected_id + ".json")
                    write_json(session / "processed" / (rejected_id + ".result.json"),
                               {"status": "rejected", "error": str(error), "timestamp_utc": utc_now()})
                    log("Rejected request: " + str(error))
            try:
                time.sleep(0.2)
            except KeyboardInterrupt:
                shutdown_reason = "keyboard_interrupt"
                ready("stopping")
    finally:
        # Closing the job also covers unexpected service exceptions; it only
        # owns this invocation's runner/worker, never the pre-existing game.
        if active is not None:
            active["owned"].close()
        if shutdown_reason is None:
            shutdown_reason = "service_error"
        ready("stopped")
        log("Session stopped: " + shutdown_reason)
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--package-config", type=Path, required=True,
                        help="Explicit package app/configs/DailyTask.json; no automatic fallback")
    parser.add_argument("--session-dir", type=Path, default=DEFAULT_SESSION,
                        help="Fresh session directory; an existing directory is refused")
    parser.add_argument("--idle-timeout", type=bounded_seconds, default=3600)
    parser.add_argument("--total-timeout", type=bounded_seconds, default=14400)
    args = parser.parse_args(argv)
    try:
        return run_session(args)
    except (OSError, RuntimeError) as error:
        print(f"Cannot run daily-step session: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
