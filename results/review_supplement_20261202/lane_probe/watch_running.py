#!/usr/bin/env python3
"""Bound an already-started lane runner using PID/start-time/ancestry checks.

This watcher exists because the 900-second stage budget was specified after
the initial runner had already started. Future run_probe.py runs have the same
limit built into their subprocess handling.
"""
import argparse
import json
import os
from pathlib import Path
import re
import signal
import time

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("runner_pid", type=int)
parser.add_argument("--seconds", type=float, default=900)
args = parser.parse_args()
here = Path(__file__).resolve().parent
log = here / "logs/watchdog.jsonl"
ticks = os.sysconf("SC_CLK_TCK")


def info(pid):
    try:
        directory = Path("/proc") / str(pid)
        stat = (directory / "stat").read_text()
        fields = stat[stat.rfind(")") + 2:].split()
        return {"pid": pid, "ppid": int(fields[1]), "start_ticks": int(fields[19]),
                "argv": (directory / "cmdline").read_bytes().decode(errors="replace").strip("\0").split("\0"),
                "cwd": str((directory / "cwd").resolve()),
                "elapsed_seconds": float(Path("/proc/uptime").read_text().split()[0]) - int(fields[19]) / ticks}
    except (OSError, ValueError, IndexError):
        return None


def write(event):
    with log.open("a") as stream:
        stream.write(json.dumps(event) + "\n")


root = info(args.runner_pid)
if root is None or not any("lane_probe/run_probe.py" in a for a in root["argv"]):
    raise SystemExit("Refusing to watch a PID whose command is not the lane_probe runner")
write({"event": "watcher_started", "limit_seconds": args.seconds, "runner": root,
       "policy": "only verified runner descendants; PID and start_ticks rechecked immediately before each signal"})
seen = set()
while True:
    current = info(args.runner_pid)
    if current is None or current["start_ticks"] != root["start_ticks"] or current["argv"] != root["argv"]:
        write({"event": "runner_finished"})
        break
    processes = {}
    for path in Path("/proc").iterdir():
        if path.name.isdecimal():
            entry = info(int(path.name))
            if entry:
                processes[entry["pid"]] = entry
    for stage in [p for p in processes.values() if p["ppid"] == args.runner_pid]:
        match = re.search(r"/lane_probe/local/lanes-(\d+)/source$", stage["cwd"])
        if not match:
            continue
        identity = (stage["pid"], stage["start_ticks"])
        if identity not in seen:
            write({"event": "stage_observed", "MAX_VECTOR_SIZE": int(match.group(1)), "process": stage})
            seen.add(identity)
        if stage["elapsed_seconds"] < args.seconds:
            continue
        selected = {stage["pid"]: stage}
        depths = {stage["pid"]: 0}
        changed = True
        while changed:
            changed = False
            for candidate in processes.values():
                if candidate["pid"] not in selected and candidate["ppid"] in selected:
                    selected[candidate["pid"]] = candidate
                    depths[candidate["pid"]] = depths[candidate["ppid"]] + 1
                    changed = True
        write({"event": "stage_timeout", "MAX_VECTOR_SIZE": int(match.group(1)),
               "reason": "authorized 900-second per-stage budget exceeded", "root_stage": stage,
               "verified_descendant_snapshot": list(selected.values())})
        for signal_number in (signal.SIGTERM, signal.SIGKILL):
            for entry in sorted(selected.values(), key=lambda e: depths[e["pid"]], reverse=True):
                now = info(entry["pid"])
                if now and now["start_ticks"] == entry["start_ticks"] and now["argv"] == entry["argv"]:
                    try:
                        os.kill(entry["pid"], signal_number)
                        write({"event": "signal_sent", "signal": signal_number, "verified_process": now})
                    except ProcessLookupError:
                        pass
            if signal_number == signal.SIGTERM:
                time.sleep(2)
    time.sleep(1)
