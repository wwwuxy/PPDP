#!/usr/bin/env python3
"""Apply only a guarded lane-index width cast in a private AXI source copy."""
import hashlib
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys

HERE = Path(__file__).resolve().parent
small_memory = "--small-memory" in sys.argv
sram_patch = "--sram-patch" in sys.argv
both = "--both" in sys.argv or small_memory
attempt = "small-memory" if small_memory else ("idx-both" if both else "index-width")
if sram_patch:
    attempt += "-sram"
old = json.loads((HERE / "noexpand-runs.json").read_text())["verilate"]["command"]
prior_flist = Path(old[old.index("-f") + 1])
lines = prior_flist.read_text().splitlines()
original = next(Path(line) for line in lines if line.endswith("/axi_dw_downsizer.sv"))
original_text = original.read_text()
text = original_text
for expression in ("w_data[b + mst_port_offset - slv_port_offset]",
                   "mst_req.w.strb[b + mst_port_offset - slv_port_offset]",
                   "mst_resp.r.data[8*(b + mst_port_offset - slv_port_offset) +: 8]"):
    assert text.count(expression) == 1
    text = text.replace(expression, expression.replace(
        "b + mst_port_offset - slv_port_offset", "int'(b + mst_port_offset - slv_port_offset)"))
work = HERE / "local" / attempt
work.mkdir()
private = work / original.name
private.write_text(text)
replaced = {str(original): str(private)}
if both:
    upsizer = next(Path(line) for line in lines if line.endswith("/axi_dw_upsizer.sv"))
    up = upsizer.read_text()
    for expression in ("r_data[b + slv_port_offset - mst_port_offset]",
                       "slv_req_i.w.data[8*(b + slv_port_offset - mst_port_offset) +: 8]",
                       "slv_req_i.w.strb[b + slv_port_offset - mst_port_offset]"):
        assert up.count(expression) == 1
        up = up.replace(expression, expression.replace(
            "b + slv_port_offset - mst_port_offset", "int'(b + slv_port_offset - mst_port_offset)"))
    private_up = work / upsizer.name
    private_up.write_text(up)
    replaced[str(upsizer)] = str(private_up)
if small_memory:
    soc = next(Path(line) for line in lines if line.endswith("/hardware/src/ara_soc.sv"))
    content = soc.read_text()
    capacity = "(2**22) / NrLanes"
    limit = "DRAMLength = 64'h40000000"
    assert content.count(capacity) == content.count(limit) == 1
    # Match the 1 MiB region already registered by the upstream C++ ELF loader.
    # crt0 obtains its stack top from the DRAM end-address register.
    content = content.replace(capacity, "(2**20) / (AxiDataWidth / 8)")
    content = content.replace(limit, "DRAMLength = 64'h00100000")
    private_soc = work / soc.name
    private_soc.write_text(content)
    replaced[str(soc)] = str(private_soc)
if sram_patch:
    sram = next(Path(line) for line in lines if line.endswith("/tech_cells_generic/src/rtl/tc_sram.sv"))
    upstream_patch = sram.parents[4] / "patches/0001-tech-cells-generic-sram.patch"
    private_sram = work / sram.name
    subprocess.run(["patch", "--batch", "--forward", "-o", str(private_sram), str(sram),
                    "-i", str(upstream_patch)], cwd=work, check=True, timeout=30)
    replaced[str(sram)] = str(private_sram)
flist = work / "sources.f"
flist.write_text("\n".join(replaced.get(line, line) for line in lines) + "\n")
old.pop(old.index("-fno-expand"))
old[old.index("-f") + 1] = str(flist)
old[old.index("--Mdir") + 1] = str(work)
ara = HERE.parents[1] / "review_supplement_20261202/local/ara/hardware"
env = dict(os.environ, VERILATOR_ROOT=str(Path(old[0]).parent.parent))
sha = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
meta = {"index_cast_scope": "read/write index already bounded by strobe width",
        "dram_capacity_bytes": 2**20 if small_memory else None,
        "source_sha256": {name: {"original": sha(Path(name)), "private": sha(Path(copy))}
                          for name, copy in replaced.items()},
        "sources_sha256": sha(flist), "steps": {}}
if sram_patch:
    meta["upstream_sram_patch"] = {"path": str(upstream_patch), "sha256": sha(upstream_patch)}
for step, argv, cwd in (("verilate", old, ara),
                        ("native", ["make", "-j12", "-f", "Vara_tb_verilator.mk"], work)):
    log = HERE / f"{attempt}-{step}.txt"
    with log.open("x") as stream:
        stream.write(shlex.join(argv) + "\n")
        stream.flush()
        try:
            code = subprocess.run(argv, cwd=cwd, env=env, stdout=stream,
                                  stderr=subprocess.STDOUT, timeout=600).returncode
        except subprocess.TimeoutExpired:
            code = 124
            stream.write("\nCOMMAND_TIMEOUT\n")
    meta["steps"][step] = {"exit_code": code, "log": log.name, "log_sha256": sha(log)}
    (HERE / f"{attempt}-runs.json").write_text(json.dumps(meta, indent=2) + "\n")
    if code:
        raise SystemExit(code)
