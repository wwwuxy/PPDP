#!/usr/bin/env python3
"""Derive the private INT8 weight reader from the measured packed GEMV scheduler."""
import argparse
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys


HERE = Path(__file__).resolve().parent
PARENT = HERE.parent
sys.path.insert(0, str(PARENT))
from build import CELLS, DEPENDENCIES, FROZEN, ROOT, VERILATOR, sha  # noqa: E402


def substitute(source, edits):
    for before, after in edits:
        if source.count(before) != 1:
            raise ValueError(f"Frozen source did not contain one {before!r}")
        source = source.replace(before, after)
    return source


def scheduler(source):
    return substitute(source, [
        ("// Weight order is tile, K group, output row, term. A narrow beat holds two groups.",
         "// INT8 tiles have one exponent beat, followed by four weight groups per beat."),
        ("3 BF16", "3 symmetric INT8 with power-of-two row scales"),
        ("  logic [63:0] narrow_source;", """  logic [63:0] narrow_source;
  logic [63:0] row_scales;
  logic scale_loaded, load_scale, int8_mode;
  wire [7:0] row_scale = row_scales[8*active_row +: 8];
  wire [31:0] int8_source = head[32*issued[1:0] +: 32];"""),
        ("  assign done = phase == Done;", (HERE / "widen_int8.svh").read_text() + "\n  assign done = phase == Done;"),
        ("  assign tile_groups = groups_per_row << 3;", """  assign int8_mode = !Posit && format_q == 3;
  assign tile_groups = groups_per_row << 3;"""),
        ("(format_q == 0 ? tile_groups : tile_groups >> 1);",
         "(int8_mode ? 16'd1 + (tile_groups >> 2)\n"
         "                           : (format_q == 0 ? tile_groups : tile_groups >> 1));"),
        ("    // Posit16 es=2 and BF16 widen by sign-preserving bit placement.\n"
         "    assign narrowed[32*lane +: 32] = !Posit && format_q == 2 ? widen_half(raw) : {raw, 16'b0};",
         "    assign narrowed[32*lane +: 32] = int8_mode ? widen_int8(int8_source[8*lane +: 8], row_scale)\n"
         "                                  : (!Posit && format_q == 2 ? widen_half(raw) : {raw, 16'b0});"),
        ("assign mac_valid = phase == Weights && has_data && (stream_q || draining)",
         "assign mac_valid = phase == Weights && has_data && (stream_q || draining)\n"
         "                   && (!int8_mode || scale_loaded)"),
        ("  assign discard_beat = load_group || (mac_valid && last_batch_copy && (format_q == 0 || high_half));",
         """  assign load_scale = phase == Weights && int8_mode && !scale_loaded && has_data;
  assign discard_beat = load_group || load_scale ||
                        (mac_valid && (int8_mode ? (&issued[1:0]) : (format_q == 0 || high_half)));"""),
        ("      store_data <= '0;", "      store_data <= '0;\n      row_scales <= '0;\n      scale_loaded <= 1'b0;"),
        ("      if (discard_beat) removed <= removed + 1'b1;",
         """      if (discard_beat) removed <= removed + 1'b1;
      if (load_scale) begin
        row_scales <= head[63:0];
        scale_loaded <= 1'b1;
      end"""),
        ("            row_base <= 0;", "            row_base <= 0;\n            scale_loaded <= 1'b0;"),
        ("            if (format_q != 0 && last_batch_copy) high_half <= !high_half;",
         "            if (format_q != 0 && !int8_mode) high_half <= !high_half;"),
        ("              row_base <= row_base + 16'd8;",
         "              row_base <= row_base + 16'd8;\n              scale_loaded <= 1'b0;"),
    ])


def driver(source):
    return substitute(source, [
        ("0x564d4550", "0x384d4550"),
        ("depth > 8192 || format > 3 || posit > 1", "depth > 8192 || (format != 0 && format != 3) || posit != 0"),
        ("        weights.resize(size_t(rows) * depth / (format == 0 ? 4 : 8));",
         "        weights.resize(format == 3 ? size_t(rows / 8) * (1 + depth / 2)\n"
         "                                   : size_t(rows) * depth / 4);"),
        ("    unsigned weight_reads = 0, vector_reads = 0, writes = 0, macs = 0, exchanges = 0, overlap = 0;",
         "    unsigned weight_reads = 0, vector_reads = 0, writes = 0, macs = 0, exchanges = 0, overlap = 0;\n"
         "    unsigned scale_reads = 0;"),
        ("                ++weight_reads;",
         "                if (addr / 16 != weight_reads) throw std::runtime_error(\"out-of-order weight beat\");\n"
         "                if (fixture.format == 3 && (addr / 16) % (1 + fixture.depth / 2) == 0) ++scale_reads;\n"
         "                ++weight_reads;"),
        ("        || writes != output.size() || macs != fixture.rows * fixture.depth * Batch / 4",
         "        || writes != output.size() || macs != fixture.rows * fixture.depth * Batch / 4\n"
         "        || scale_reads != (fixture.format == 3 ? fixture.rows / 8 : 0)"),
        ("<< vector_reads", r'<< vector_reads << ",\"scale_reads\":" << scale_reads'),
    ])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jobs", type=int, default=5)
    parser.add_argument("--build-tag", default="obj")
    args = parser.parse_args()
    local = HERE / "local"
    if not args.build_tag.replace("-", "").isalnum():
        parser.error("invalid build tag")
    obj = local / args.build_tag
    source_dir = local if args.build_tag == "obj" else local / (args.build_tag + "-source")
    source_dir.mkdir(parents=True, exist_ok=True)
    original_rtl = PARENT / "packed_gemv.sv"
    original_driver = PARENT / "drive.cpp"
    generated_rtl = source_dir / "packed_gemv.sv"
    generated_driver = source_dir / "drive.cpp"
    generated_rtl.write_text(scheduler(original_rtl.read_text()))
    generated_driver.write_text(driver(original_driver.read_text()))
    if sha(FROZEN) != "c755cedbf8187bf7a65b064b3723283c014540c88dd9caca553501a0e3d483d6":
        raise ValueError("Frozen arithmetic RTL hash differs")
    sources = [*DEPENDENCIES, PARENT / "ordered_mac.sv", PARENT / "posit_exchange.sv", generated_rtl,
               PARENT / "compare_top.sv", generated_driver]
    cmd = [VERILATOR / "bin/verilator", "--cc", "--exe", "--build", "--top-module", "compare_top",
           "--Mdir", obj, "-j", str(args.jobs), "-O3", "-Wno-fatal", "-Wno-UNOPTFLAT", "-Wno-WIDTH",
           "-Wno-WIDTHCONCAT", f"-I{CELLS}/include", *sources]
    stem = "build" if args.build_tag == "obj" else f"build-{args.build_tag}"
    with (HERE / f"{stem}.log").open("w") as log:
        print(shlex.join(map(str, cmd)), file=log, flush=True)
        subprocess.run(cmd, cwd=HERE, stdout=log, stderr=subprocess.STDOUT, timeout=360, check=True,
                       env=dict(os.environ, VERILATOR_ROOT=str(VERILATOR)))
    inputs = [*sources, original_rtl, original_driver, HERE / "widen_int8.svh", Path(__file__).resolve()]
    record = {"inputs": {str(p.relative_to(ROOT)): sha(p) for p in inputs},
              "command": list(map(str, cmd)), "binary_sha256": sha(obj / "Vcompare_top")}
    (HERE / f"{stem}.json").write_text(json.dumps(record, indent=2) + "\n")


if __name__ == "__main__":
    main()
