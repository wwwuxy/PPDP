#!/usr/bin/env python3
"""Rebuild the exact streaming SoC with a passive cycle observer in its testbench."""
import argparse
import json
import os
from pathlib import Path
import sys


HERE = Path(__file__).resolve().parent
FROZEN = HERE.parents[1] / "review_system_20261203"
sys.path.insert(0, str(FROZEN))
from experiment import ARA, replace_once, run, sha  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tag", default="profile")
    tag = parser.parse_args().tag
    assert Path(tag).name == tag
    work = HERE / "local" / tag
    work.mkdir(parents=True)
    original = FROZEN / "local" / "stream" / "sources.f"
    sources = original.read_text().splitlines()
    tb, = (Path(line) for line in sources if line.endswith("/ara_tb_verilator.sv"))
    monitor = HERE / "profile.svh"
    private_tb = work / tb.name
    private_tb.write_text(replace_once(tb.read_text(), "endmodule : ara_tb_verilator",
                                       monitor.read_text() + "\nendmodule : ara_tb_verilator"))
    flist = work / original.name
    flist.write_text("\n".join(str(private_tb) if line == str(tb) else line
                               for line in sources) + "\n")
    snapshot = json.loads((FROZEN / "stream-build.json").read_text())
    for path, hashes in snapshot["substitutions"].items():
        assert sha(Path(path)) == hashes["before"]
        substitute, = (Path(line) for line in sources if
                       Path(line).name == Path(path).name)
        assert sha(substitute) == hashes["after"]
    assert sha(FROZEN / "dfpvu_gemv_engine.sv") == snapshot["engine_sha256"]
    pvu, = (Path(line) for line in sources if line.endswith("/PvuTop.sv"))
    assert sha(pvu) == snapshot["rtl_sha256"]
    argv = snapshot["steps"]["verilate"]["command"]
    argv[argv.index("-f") + 1] = str(flist)
    argv[argv.index("--Mdir") + 1] = str(work)
    env = dict(os.environ, VERILATOR_ROOT=str(Path(argv[0]).parent.parent))
    manifest = {"base_manifest_sha256": sha(FROZEN / "stream-build.json"),
                "base_filelist_sha256": sha(original), "monitor_sha256": sha(monitor),
                "base_testbench_sha256": sha(tb), "profile_testbench_sha256": sha(private_tb),
                "steps": {}}
    for stage, args, cwd in [("verilate", argv, ARA / "hardware"),
                             ("compile", ["make", "-j10", "-f", "Vara_tb_verilator.mk"], work)]:
        log = HERE / f"{tag}-{stage}.txt"
        code = run(args, log, cwd, 900, env)
        manifest["steps"][stage] = {"command": args, "exit_code": code, "log_sha256": sha(log)}
        if stage == "compile" and code == 0:
            manifest["executable_sha256"] = sha(work / "Vara_tb_verilator")
        (HERE / f"{tag}-build.json").write_text(json.dumps(manifest, indent=2) + "\n")
        print(stage, code, flush=True)
        if code:
            return code
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
