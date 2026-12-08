#!/usr/bin/env python3
"""Rebuild the frozen 1 MiB Ara shell with the packed GEMV endpoints."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shlex
import subprocess

HERE = Path(__file__).resolve().parent
PACKED = HERE.parent
FROZEN = PACKED.parent / "review_system_20261203"
BASE = FROZEN / "local/stream"
ARA = PACKED.parent / "review_supplement_20261202/local/ara"


def sha(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def edit(text, substitutions):
    for old, new in substitutions:
        if text.count(old) != 1:
            raise ValueError(f"Cannot uniquely find {old!r} in frozen source")
        text = text.replace(old, new)
    return text


def control(text):
    return edit(text, [
        ("input  logic [63:0] status_i", "input  logic [63:0] status_i, traffic_i, cycles_i, events_i"),
        ("9: ReadOnlyReg,", "12: ReadOnlyReg, 11: ReadOnlyReg, 10: ReadOnlyReg, 9: ReadOnlyReg,"),
        ("{384'b0, status_i, 576'b0}", "{192'b0, events_i, cycles_i, traffic_i, status_i, 576'b0}"),
        ("{48'b0, 8'hff, 72'b0}", "{24'b0, 32'hffffffff, 72'b0}"),
    ])


def soc(text, grant_interval, shared_service=False):
    substitutions = [
        ("  logic [127:0] engine_data;", "  logic [127:0] engine_data;\n"
         "  logic [63:0] engine_traffic, engine_cycles, engine_events;"),
        ("dfpvu_gemv_engine accelerator",
         f"packed_gemv_mmio #(.PrefetchTiles({int(shared_service)})) accelerator"),
        (".command_i(engine_command), .status_o(engine_status),",
         ".command_i(engine_command), .status_o(engine_status),\n"
         "    .traffic_o(engine_traffic), .cycles_o(engine_cycles), .events_o(engine_events),"),
        (".start_o(engine_start), .status_i(engine_status)",
         ".start_o(engine_start), .status_i(engine_status),\n"
         "    .traffic_i(engine_traffic), .cycles_i(engine_cycles), .events_i(engine_events)"),
    ]
    if shared_service and grant_interval == 4:
        substitutions.extend([
            ("  assign engine_gnt = engine_req && !l2_req;",
             "  logic [1:0] sram_slot;\n"
             "  logic l2_gnt;\n"
             "  `FF(sram_slot, sram_slot + 2'd1, 2'd0);\n"
             "  assign l2_gnt = l2_req && sram_slot == 2'd0;\n"
             "  assign engine_gnt = engine_req && !l2_req && sram_slot == 2'd0;"),
            (".mem_gnt_i   (l2_req                        ), // Always available",
             ".mem_gnt_i   (l2_gnt                        ),"),
            (".req_i  (l2_req || engine_gnt", ".req_i  (l2_gnt || engine_gnt"),
            ("`FF(l2_rvalid, l2_req, 1'b0);", "`FF(l2_rvalid, l2_gnt, 1'b0);"),
        ])
    elif grant_interval == 4:
        substitutions.append(("  assign engine_gnt = engine_req && !l2_req;",
                              "  logic [1:0] engine_slot;\n"
                              "  `FF(engine_slot, engine_slot + 2'd1, 2'd0);\n"
                              "  assign engine_gnt = engine_req && !l2_req && engine_slot == 2'd0;"))
    return edit(text, substitutions)


def simulator_name(grant_interval, shared_service=False, profile=False):
    if shared_service:
        return f"obj-shared{grant_interval}" + ("-profile" if profile else "")
    return "obj" if grant_interval == 1 else f"obj-grant{grant_interval}"


def build(jobs, grant_interval, shared_service=False, profile=False):
    work = HERE / "local" / simulator_name(grant_interval, shared_service, profile)
    tag = f"build-shared{grant_interval}" if shared_service else (
        "build" if grant_interval == 1 else f"build-grant{grant_interval}")
    if profile:
        tag += "-profile"
    work.mkdir(parents=True, exist_ok=True)
    logs = HERE / "logs"
    logs.mkdir(exist_ok=True)
    pinned = json.loads((FROZEN / "stream-build.json").read_text())
    sources = (BASE / "sources.f").read_text().splitlines()
    substitutions = {}
    for name in ("ara_soc.sv", "ctrl_registers.sv"):
        source = BASE / name
        before = next(v["after"] for k, v in pinned["substitutions"].items() if Path(k).name == name)
        if sha(source) != before:
            raise ValueError(f"Frozen source changed: {source}")
        output = work / name
        text = source.read_text()
        output.write_text(soc(text, grant_interval, shared_service) if name == "ara_soc.sv" else control(text))
        substitutions[str(source)] = str(output)
    if profile:
        source, = (Path(line) for line in sources if line.endswith("/ara_tb_verilator.sv"))
        output = work / source.name
        extra = (HERE / "shared_traffic.svh").read_text()
        extra = extra.replace("@L2_GRANT@", "l2_gnt" if grant_interval == 4 else "l2_req")
        trailer = "endmodule : ara_tb_verilator"
        output.write_text(edit(source.read_text(), [(trailer, extra + "\n" + trailer)]))
        substitutions[str(source)] = str(output)
    frozen, = (source for source in sources if source.endswith("/PvuTop.sv"))
    if sha(frozen) != pinned["rtl_sha256"]:
        raise ValueError("Frozen PvuTop checksum changed")
    source_list = work / "sources.f"
    modules = [*(PACKED / f"{name}.sv" for name in
                 ("ordered_mac", "posit_exchange", "packed_gemv", "compare_top")), HERE / "soc_engine.sv"]
    source_list.write_text("\n".join([
        *(substitutions.get(line, line) for line in sources if not line.endswith("/dfpvu_gemv_engine.sv")),
        *map(str, modules),
    ]) + "\n")
    verilate = pinned["steps"]["verilate"]["command"]
    verilate[verilate.index("-f") + 1] = str(source_list)
    verilate[verilate.index("--Mdir") + 1] = str(work)
    env = dict(os.environ, VERILATOR_ROOT=str(Path(verilate[0]).parent.parent))
    record = {"grant_interval": grant_interval, "shared_service": shared_service, "profile": profile,
              "frozen_posit_sha256": sha(frozen),
              "inputs": {str(p): sha(p) for p in [
        BASE / "sources.f", source_list, *map(Path, substitutions),
        *map(Path, substitutions.values()), *modules,
    ]}, "steps": {}}
    for stage, args, cwd in [
        ("verilate", verilate, ARA / "hardware"),
        ("compile", ["make", f"-j{jobs}", "-f", "Vara_tb_verilator.mk"], work),
    ]:
        log = logs / f"{tag}-{stage}.log"
        with log.open("w") as stream:
            print(shlex.join(args), file=stream, flush=True)
            code = subprocess.run(args, cwd=cwd, env=env, stdout=stream, stderr=subprocess.STDOUT,
                                  timeout=1200).returncode
        record["steps"][stage] = {"command": args, "exit_code": code, "log_sha256": sha(log)}
        if stage == "compile" and code == 0:
            record["simulator_sha256"] = sha(work / "Vara_tb_verilator")
        (HERE / f"{tag}.json").write_text(json.dumps(record, indent=2) + "\n")
        print(f"{stage}: {code}", flush=True)
        if code:
            return code
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jobs", type=int, default=6)
    parser.add_argument("--grant-interval", choices=(1, 4), type=int, default=1)
    parser.add_argument("--shared-service", action="store_true")
    parser.add_argument("--profile", action="store_true")
    args = parser.parse_args()
    if args.profile and not args.shared_service:
        parser.error("traffic profiling requires shared service")
    raise SystemExit(build(args.jobs, args.grant_interval, args.shared_service, args.profile))
