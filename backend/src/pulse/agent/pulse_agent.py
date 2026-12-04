#!/usr/bin/env python3
"""Pulse agent: reports your Slurm jobs to Pulse from a cluster login node.

Use it on clusters where Pulse can't sign in by itself (2FA, SSH certificates).
It runs as you and needs only Python 3.6+ and the Slurm CLI: no root, no
packages, no daemon. Cron starts it every minute; each run reports for about a
minute at the pace the server asks for.

  python3 pulse-agent.py install <server-url> <token>   set up and verify
  python3 pulse-agent.py status                         send one report now
  python3 pulse-agent.py uninstall                      stop and remove
  python3 pulse-agent.py loop                           run in the foreground
                                                        (if cron isn't available)
"""

import base64
import contextlib
import fcntl
import json
import os
import pwd
import random
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional, Sequence, Tuple

VERSION = "1"
CONFIG_DIR = os.path.expanduser("~/.config/pulse-agent")
CONFIG_PATH = os.path.join(CONFIG_DIR, "config.json")
LOCK_PATH = os.path.join(CONFIG_DIR, "lock")
STATE_PATH = os.path.join(CONFIG_DIR, "state.json")  # file offsets the server has
LOG_PATH = os.path.join(CONFIG_DIR, "agent.log")  # errors, since cron discards output
LOG_MAX_BYTES = 64 * 1024
CRON_TAG = "# pulse-agent"

RUN_SECONDS = 55  # cron starts the next run a minute later
STATS_SAMPLE_SECONDS = 60  # node stats start a job step; keep them rare
DEFAULT_INTERVAL = 30
MIN_INTERVAL = 5
COMMAND_TIMEOUT = 30
STATS_TIMEOUT = 20
LOG_TAIL_BYTES = 16384
# A report must stay under the server's size limit for agent reports
# (pulse.constants.MAX_AGENT_REPORT_BYTES); jobs that don't fit go in a later one.
REPORT_BUDGET_BYTES = 12 * 1024 * 1024
LOG_TAIL_LINES = 40
# A failed job's output is read once more, stderr included (as on the server).
FAILURE_LOG_LINES = 80
FAILURE_READS_PER_POLL = 8
FAILED_STATES = ("FAILED", "OUT_OF_MEMORY", "NODE_FAIL", "BOOT_FAIL", "SPECIAL_EXIT")
LOOKBACK = "now-48hours"

# Must match pulse.slurm.parsing.SACCT_FIELDS; the backend tests check this.
SACCT_FIELDS = (
    "JobID",
    "JobName",
    "Partition",
    "State",
    "NNodes",
    "AllocTRES",
    "ReqTRES",
    "NodeList",
    "Submit",
    "Start",
    "End",
    "TimelimitRaw",
    "ElapsedRaw",
    "ExitCode",
)
# Metric file rules: must match pulse.metrics.discovery (the backend tests check this).
CHUNK_BYTES = 256 * 1024
CONFIG_MAX_BYTES = 64 * 1024
MAX_METRIC_FILES = 8
MAX_CONFIG_FILES = 4
SEARCH_DEPTH = 4
PRUNE_DIRS = (".git", "node_modules", "__pycache__", ".venv", "venv", ".cache")
CONFIG_NAMES = (
    "hparams.yaml",
    "hparams.json",
    "config.yaml",
    "config.yml",
    "config.json",
    "params.json",
    "args.json",
)
START_SLACK_SECONDS = 120
MIN_JOB_ID_DIGITS = 4
DISCOVERY_SECONDS = 60  # walking shared filesystems is slow; don't repeat it often

# Must match pulse.slurm.parsing.SAFE_JOB_ID; the backend tests check this.
SAFE_JOB_ID = re.compile(r"^[0-9][0-9_+\[\]-]*$")

# Must match pulse.slurm.parsing.SQUEUE_FORMAT; the backend tests check this.
SQUEUE_FORMAT = "%i|%S|%r"

# Must match pulse.slurm.parsing.NODE_STATS_SCRIPT (the backend tests check this).
NODE_STATS_SCRIPT = r"""h=$(hostname -s)
vmstat 1 2 | tail -1 | awk -v h="$h" '{print h "\tcpu\t" 100-$15}'
awk -v h="$h" '/^MemTotal:/{t=$2} /^MemAvailable:/{a=$2}
  END{if (t>0) print h "\tmem\t" (t-a)*100/t}' /proc/meminfo
nvidia-smi --query-gpu=index,utilization.gpu,memory.used,memory.total \
  --format=csv,noheader,nounits 2>/dev/null |
  awk -F', *' -v h="$h" '{print h "\tgpu\t" $1 "\t" $2 "\t" $3 "\t" $4}'
"""


class AgentError(Exception):
    def __init__(self, message: str, fatal: bool = False) -> None:
        super().__init__(message)
        self.fatal = fatal


def main(argv: List[str]) -> int:
    command = argv[1] if len(argv) > 1 else ""
    if command == "install" and len(argv) == 4:
        return install(argv[2].rstrip("/"), argv[3])
    if command == "run":
        return run(RUN_SECONDS)
    if command == "loop":
        return run(float("inf"))
    if command == "status":
        return status()
    if command == "uninstall":
        return uninstall()
    print(__doc__)
    return 2


def install(server: str, token: str) -> int:
    if not server.startswith(("https://", "http://")):
        print("✗ The server address must start with https:// (copy the command from Pulse).")
        return 2
    config = {"server": server, "token": token}
    try:
        report(config, include_stats=False)
    except AgentError as exc:
        print("✗ {}".format(exc))
        return 1
    save_config(config)
    if add_cron_entry():
        print("✓ Connected. Pulse now receives your jobs from this cluster.")
    else:
        print("✓ Connected, but cron isn't available on this node. Keep the agent running with:")
        print("  nohup {} {} loop >/dev/null 2>&1 &".format(sys.executable, script_path()))
    return 0


def status() -> int:
    try:
        interval = report(load_config(), include_stats=False)
    except AgentError as exc:
        print("✗ {}".format(exc))
        return 1
    print("✓ Reported to Pulse. Next report in {}s.".format(interval))
    return 0


def uninstall() -> int:
    remove_cron_entry()
    for path in (CONFIG_PATH, LOCK_PATH, STATE_PATH, LOG_PATH, LOG_PATH + ".1"):
        if os.path.exists(path):
            os.remove(path)
    print("✓ Pulse agent removed.")
    return 0


def run(duration: float) -> int:
    config = load_config()
    lock = acquire_lock()
    if lock is None:
        return 0  # another run is still going
    deadline = time.monotonic() + duration
    last_stats_sample = -float("inf")
    discovered = {}  # type: Dict[str, Tuple[float, List[str]]]
    while True:
        include_stats = time.monotonic() - last_stats_sample >= STATS_SAMPLE_SECONDS
        if include_stats:
            last_stats_sample = time.monotonic()
        try:
            interval = report(config, include_stats, discovered)
        except AgentError as exc:
            log(str(exc))
            if exc.fatal:
                return 1
            interval = DEFAULT_INTERVAL
        if time.monotonic() + interval > deadline:
            return 0
        time.sleep(interval)


# Reporting


def report(
    config: Dict[str, str],
    include_stats: bool,
    discovered: Optional[Dict[str, Tuple[float, List[str]]]] = None,
) -> int:
    """Send one snapshot; returns the server's requested delay before the next."""
    state = load_state()
    payload = collect(
        include_stats,
        state.get("cursors", {}),
        {} if discovered is None else discovered,
        state.get("ended", []),
    )
    body = json.dumps(payload).encode()
    request = urllib.request.Request(
        config["server"] + "/api/agent/report",
        data=body,
        headers={
            "Authorization": "Bearer " + config["token"],
            "Content-Type": "application/json",
            "User-Agent": "pulse-agent/" + VERSION,
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=COMMAND_TIMEOUT) as response:
            reply = json.loads(response.read().decode())
    except urllib.error.HTTPError as exc:
        if exc.code == 401:
            raise AgentError(
                "Pulse rejected this agent's token. Copy a fresh install command from the app.",
                fatal=True,
            ) from exc
        raise AgentError("Pulse answered HTTP {}.".format(exc.code)) from exc
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise AgentError("Can't reach Pulse at {}: {}".format(config["server"], exc)) from exc
    if isinstance(reply.get("cursors"), dict):
        save_json(STATE_PATH, {"cursors": reply["cursors"], "ended": reply.get("ended", [])})
    cancel_jobs(reply.get("cancel"))
    return max(MIN_INTERVAL, int(reply.get("next_report_in", DEFAULT_INTERVAL)))


def cancel_jobs(job_ids: object) -> None:
    """Run scancel on the jobs the owner cancelled in Pulse; ids are checked first."""
    if not isinstance(job_ids, list):
        return
    for job_id in job_ids:
        if not isinstance(job_id, str) or not SAFE_JOB_ID.match(job_id):
            continue
        try:
            run_command(["scancel", job_id])
        except AgentError as exc:
            log("cancel {}: {}".format(job_id, exc))


def collect(
    include_stats: bool,
    cursors: Dict[str, Dict[str, int]],
    discovered: Dict[str, Tuple[float, List[str]]],
    ended: Sequence[str] = (),
) -> Dict[str, object]:
    """Raw Slurm output for the server to parse; the agent stays deliberately dumb."""
    payload = {"agent_version": VERSION, "sacct": "", "jobs": {}, "error": None}  # type: Dict[str, object]
    try:
        sacct = run_command(
            [
                "sacct",
                "-X",
                "-P",
                "-n",
                "-u",
                current_user(),
                "-S",
                LOOKBACK,
                "-o",
                ",".join(SACCT_FIELDS),
            ],
            env={"SLURM_TIME_FORMAT": "%s"},
        )
    except AgentError as exc:
        payload["error"] = str(exc)
        return payload
    payload["sacct"] = sacct
    payload["squeue"] = pending_queue(sacct)
    jobs = {}  # type: Dict[str, object]
    used = len(json.dumps(sacct))
    running = running_jobs(sacct)
    job_ids = [line.split("|", 1)[0] for line in sacct.splitlines() if line]
    random.shuffle(running)  # with more jobs than fit, each still gets its turn
    for job_id, nodes, started in running:
        telemetry = job_telemetry(
            job_id,
            nodes if include_stats else 0,
            cursors.get(job_id, {}),
            discovered,
            started,
            job_ids,
        )
        size = len(json.dumps(telemetry))
        if used + size > REPORT_BUDGET_BYTES:
            continue  # unread bytes stay unread; the next report picks them up
        used += size
        jobs[job_id] = telemetry
    for job_id in failed_jobs(sacct, ended):
        jobs[job_id] = final_output(job_id)
    payload["jobs"] = jobs
    return payload


def running_jobs(sacct: str) -> List[Tuple[str, int, Optional[float]]]:
    """(job id, node count, start time) of running jobs."""
    jobs = []
    state_col = SACCT_FIELDS.index("State")
    nodes_col = SACCT_FIELDS.index("NNodes")
    start_col = SACCT_FIELDS.index("Start")
    for line in sacct.splitlines():
        cols = line.split("|")
        if len(cols) != len(SACCT_FIELDS):
            continue
        state = (cols[state_col].split() or [""])[0]
        if state in ("RUNNING", "COMPLETING"):
            nodes, start = cols[nodes_col], cols[start_col]
            jobs.append(
                (
                    cols[0],
                    int(nodes) if nodes.isdigit() else 1,
                    float(start) if start.isdigit() else None,
                )
            )
    return jobs


def pending_queue(sacct: str) -> str:
    """squeue's start estimates for pending jobs; optional, so errors are ignored."""
    state_col = SACCT_FIELDS.index("State")
    rows = [line.split("|") for line in sacct.splitlines()]
    if not any(len(c) == len(SACCT_FIELDS) and c[state_col] == "PENDING" for c in rows):
        return ""
    try:
        return run_command(
            ["squeue", "-h", "-u", current_user(), "-t", "PENDING", "-o", SQUEUE_FORMAT],
            env={"SLURM_TIME_FORMAT": "%s"},
        )
    except AgentError:
        return ""


def failed_jobs(sacct: str, ended: Sequence[str]) -> List[str]:
    """Failed jobs the server hasn't seen fail yet, newest first."""
    jobs = []
    state_col = SACCT_FIELDS.index("State")
    end_col = SACCT_FIELDS.index("End")
    for line in sacct.splitlines():
        cols = line.split("|")
        if len(cols) != len(SACCT_FIELDS) or cols[0] in ended:
            continue
        if (cols[state_col].split() or [""])[0] in FAILED_STATES:
            end = cols[end_col]
            jobs.append((int(end) if end.isdigit() else 0, cols[0]))
    jobs.sort(reverse=True)
    return [job_id for _, job_id in jobs[:FAILURE_READS_PER_POLL]]


def final_output(job_id: str) -> Dict[str, object]:
    """The end of a failed job's stdout and stderr, where it usually says why."""
    try:
        info = run_command(["scontrol", "show", "job", "-o", job_id])
    except AgentError:
        return {}
    telemetry = {}  # type: Dict[str, object]
    stdout_path = scontrol_field(info, "StdOut")
    stderr_path = scontrol_field(info, "StdErr")
    if stdout_path:
        telemetry["log_tail"], telemetry["log_mtime"] = read_tail(stdout_path, FAILURE_LOG_LINES)
    if stderr_path and stderr_path != stdout_path:
        telemetry["err_tail"] = read_tail(stderr_path, FAILURE_LOG_LINES)[0]
    return telemetry


def job_telemetry(
    job_id: str,
    stats_nodes: int,  # nodes to sample usage on; 0 skips sampling this time
    cursors: Dict[str, int],
    discovered: Dict[str, Tuple[float, List[str]]],
    started: Optional[float] = None,
    job_ids: Sequence[str] = (),
) -> Dict[str, object]:
    telemetry = {}  # type: Dict[str, object]
    try:
        info = run_command(["scontrol", "show", "job", "-o", job_id])
    except AgentError:
        return telemetry
    stdout_path = scontrol_field(info, "StdOut")
    if stdout_path:
        lines, mtime = read_tail(stdout_path)
        telemetry["log_tail"] = lines
        telemetry["log_mtime"] = mtime
    work_dir = scontrol_field(info, "WorkDir")
    if work_dir:
        cached = discovered.get(job_id)
        if cached is None or time.monotonic() - cached[0] >= DISCOVERY_SECONDS:
            cached = (
                time.monotonic(),
                find_metric_files(work_dir, job_id, started, job_ids),
            )
            discovered[job_id] = cached
        telemetry["files"] = read_chunks(cached[1], cursors)
    if stats_nodes:
        with contextlib.suppress(AgentError):
            telemetry["node_stats"] = run_command(
                [
                    "srun",
                    "--jobid=" + job_id,
                    "--overlap",
                    "-N{}".format(stats_nodes),
                    "--ntasks-per-node=1",
                    "bash",
                    "-c",
                    NODE_STATS_SCRIPT,
                ],
                timeout=STATS_TIMEOUT,
            )
    return telemetry


def read_tail(path: str, lines: int = LOG_TAIL_LINES) -> Tuple[List[str], Optional[int]]:
    try:
        with open(path, "rb") as handle:
            handle.seek(0, os.SEEK_END)
            size = handle.tell()
            handle.seek(max(0, size - LOG_TAIL_BYTES))
            text = handle.read().decode("utf-8", "replace")
        return text.splitlines()[-lines:], int(os.stat(path).st_mtime)
    except OSError:
        return [], None


def classify(path: str) -> Optional[str]:
    name = os.path.basename(path).lower()
    if name.startswith("events.out.tfevents."):
        return "tfevents"
    if name.endswith(".jsonl") and "metric" in name:
        return "jsonl"
    if name.endswith(".csv") and ("metric" in name or name == "progress.csv"):
        return "csv"
    if name in CONFIG_NAMES:
        return "config"
    return None


def folder_pattern(job_ids: Sequence[str]) -> Optional[Any]:
    """Matches a folder named after any of these jobs (see pulse.metrics.discovery)."""
    ids = sorted(
        set(i for i in job_ids if re.match(r"^\d+(_\d+)?$", i) and len(i) >= MIN_JOB_ID_DIGITS),
        key=len,
        reverse=True,
    )
    if not ids:
        return None
    return re.compile(r"(?<!\d)(?:" + "|".join(re.escape(i) for i in ids) + r")(?![\d])")


def own_files(
    found: List[Tuple[float, str]],
    work_dir: str,
    job_id: str,
    started: Optional[float],
    other_jobs: Sequence[str],
) -> List[Tuple[float, str]]:
    """The files this job wrote; the same rules as pulse.metrics.discovery.own_files."""
    root = work_dir.rstrip("/") + "/"

    def folders(path: str) -> str:
        return os.path.dirname(path[len(root) :] if path.startswith(root) else path)

    mine = folder_pattern([job_id])
    if mine is not None:
        in_own = [f for f in found if mine.search(folders(f[1]))]
        if in_own:
            return in_own
    others = folder_pattern([i for i in other_jobs if i != job_id])
    return [
        (mtime, path)
        for mtime, path in found
        if not (others and others.search(folders(path)))
        and (
            started is None or classify(path) == "config" or mtime >= started - START_SLACK_SECONDS
        )
    ]


def find_metric_files(
    work_dir: str,
    job_id: str = "",
    started: Optional[float] = None,
    job_ids: Sequence[str] = (),
) -> List[str]:
    """The job's own newest metric files and config files under its working directory."""
    found = []  # type: List[Tuple[float, str]]
    base_depth = work_dir.rstrip(os.sep).count(os.sep)
    for root, dirs, files in os.walk(work_dir):
        if root.count(os.sep) - base_depth >= SEARCH_DEPTH - 1:
            dirs[:] = []
        else:
            dirs[:] = [d for d in dirs if d not in PRUNE_DIRS]
        for name in files:
            path = os.path.join(root, name)
            # Skip symlinks: in a shared folder, one could point at someone's private files.
            if classify(path) and not os.path.islink(path):
                with contextlib.suppress(OSError):
                    found.append((os.path.getmtime(path), path))
    found.sort(reverse=True)
    found = own_files(found, work_dir, job_id, started, job_ids)
    metrics = [p for _, p in found if classify(p) != "config"][:MAX_METRIC_FILES]
    configs = [p for _, p in found if classify(p) == "config"][:MAX_CONFIG_FILES]
    return metrics + configs


def read_chunks(paths: List[str], cursors: Dict[str, int]) -> List[Dict[str, object]]:
    """Bytes the server hasn't seen yet, base64-encoded, one entry per file."""
    chunks = []
    for path in paths:
        try:
            size = os.path.getsize(path)
            offset = cursors.get(path, 0)
            if classify(path) == "config":
                if offset == size:
                    continue
                offset, limit = 0, CONFIG_MAX_BYTES
            else:
                if offset == size:
                    continue
                offset, limit = (0 if offset > size else offset), CHUNK_BYTES
            with open(path, "rb") as handle:
                handle.seek(offset)
                data = handle.read(limit)
        except OSError:
            continue
        chunks.append(
            {"path": path, "offset": offset, "size": size, "data": base64.b64encode(data).decode()}
        )
    return chunks


def scontrol_field(output: str, name: str) -> Optional[str]:
    for word in output.split():
        if word.startswith(name + "="):
            return word[len(name) + 1 :]
    return None


# System helpers


def run_command(
    args: List[str], env: Optional[Dict[str, str]] = None, timeout: int = COMMAND_TIMEOUT
) -> str:
    full_env = dict(os.environ, **(env or {}))
    try:
        result = subprocess.run(
            args,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            universal_newlines=True,
            env=full_env,
            timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise AgentError("{} failed: {}".format(args[0], exc)) from exc
    if result.returncode != 0:
        raise AgentError(
            "{} exited {}: {}".format(args[0], result.returncode, result.stderr.strip()[:200])
        )
    return result.stdout


def current_user() -> str:
    return os.environ.get("USER") or pwd.getpwuid(os.getuid()).pw_name


def script_path() -> str:
    return os.path.abspath(__file__)


def load_config() -> Dict[str, str]:
    try:
        with open(CONFIG_PATH) as handle:
            config = json.load(handle)  # type: Dict[str, str]
            return config
    except (OSError, ValueError):
        raise AgentError(
            "Not installed. Run the install command from the Pulse app.", fatal=True
        ) from None


def save_config(config: Dict[str, str]) -> None:
    save_json(CONFIG_PATH, config)


def load_state() -> Dict[str, Any]:
    """What the server last acknowledged: file offsets ("cursors") and the
    failed jobs it has already read ("ended")."""
    try:
        with open(STATE_PATH) as handle:
            state = json.load(handle)
    except (OSError, ValueError):
        return {}
    return state if isinstance(state, dict) else {}


def save_json(path: str, data: object) -> None:
    os.makedirs(CONFIG_DIR, mode=0o700, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as handle:
        json.dump(data, handle)


def acquire_lock() -> Optional[object]:
    os.makedirs(CONFIG_DIR, mode=0o700, exist_ok=True)
    handle = open(LOCK_PATH, "w")
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        return None
    return handle  # keep the handle alive to hold the lock


def read_crontab() -> Optional[List[str]]:
    try:
        result = subprocess.run(
            ["crontab", "-l"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            universal_newlines=True,
        )
    except OSError:
        return None  # no cron on this node
    return result.stdout.splitlines() if result.returncode == 0 else []


def write_crontab(lines: List[str]) -> bool:
    try:
        result = subprocess.run(
            ["crontab", "-"],
            input="\n".join(lines) + "\n",
            universal_newlines=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
    except OSError:
        return False
    return result.returncode == 0


def add_cron_entry() -> bool:
    lines = read_crontab()
    if lines is None:
        return False
    entry = "* * * * * {} {} run >/dev/null 2>&1 {}".format(sys.executable, script_path(), CRON_TAG)
    return write_crontab([line for line in lines if CRON_TAG not in line] + [entry])


def remove_cron_entry() -> None:
    lines = read_crontab()
    if lines:
        write_crontab([line for line in lines if CRON_TAG not in line])


def log(message: str) -> None:
    """Report a problem on stderr and in agent.log (cron throws stderr away)."""
    line = "{} pulse-agent: {}\n".format(time.strftime("%Y-%m-%d %H:%M:%S"), message)
    sys.stderr.write(line)
    with contextlib.suppress(OSError):
        os.makedirs(CONFIG_DIR, mode=0o700, exist_ok=True)
        if os.path.exists(LOG_PATH) and os.path.getsize(LOG_PATH) > LOG_MAX_BYTES:
            os.replace(LOG_PATH, LOG_PATH + ".1")  # keep one old file
        with open(LOG_PATH, "a") as handle:
            handle.write(line)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
