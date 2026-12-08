#!/usr/bin/env python3
"""Make a private SoC integration of the frozen four-lane DFPVU."""
import json
import os
from pathlib import Path
import shlex
import sys

from experiment import ARA, BASE, HERE, LOCAL, LOGS, PRIOR, ROOT, replace_once, run, sha


def control(text):
    text = replace_once(text, 'output logic           [DataWidth-1:0] hw_cnt_en_o', '''output logic           [DataWidth-1:0] hw_cnt_en_o,
    output logic [63:0] matrix_o, vector_o, output_o, command_o,
    output logic        start_o,
    input  logic [63:0] status_i''')
    text = replace_once(text, 'NumRegs          = 5', 'NumRegs          = 16')
    start = text.index('  localparam logic [NumRegs-1:0][DataWidth-1:0] RegRstVal')
    end = text.index('  /////////////////', start)
    text = text[:start] + '''  localparam logic [NumRegs-1:0][DataWidth-1:0] RegRstVal = '{
    2: DRAMBaseAddr + DRAMLength, 1: DRAMBaseAddr, default: '0
  };
  localparam logic [NumRegs-1:0][DataWidthInBytes-1:0] AxiReadOnly = '{
    9: ReadOnlyReg, 2: ReadOnlyReg, 1: ReadOnlyReg, default: ReadWriteReg
  };
  logic [447:0] unused;
  assign start_o = |wr_active_q[71:64];

''' + text[end:]
    text = replace_once(text, ".reg_d_i    ('0", ".reg_d_i    ({384'b0, status_i, 576'b0}")
    text = replace_once(text, ".reg_load_i ('0", ".reg_load_i ({48'b0, 8'hff, 72'b0}")
    text = replace_once(text, '{hw_cnt_en, event_trigger, dram_end_address, dram_base_address, exit}',
                        '{unused, command_o, output_o, vector_o, matrix_o, hw_cnt_en, event_trigger,\n'
                        '                 dram_end_address, dram_base_address, exit}')
    return text


def soc(text):
    text = replace_once(text, '  axi_to_mem #(', '''  logic engine_req, engine_we, engine_gnt, engine_rvalid, engine_start;
  logic [63:0] engine_addr, engine_matrix, engine_vector, engine_output, engine_command, engine_status;
  logic [127:0] engine_data;
  logic [63:0] shared_addr;
  assign engine_gnt = engine_req && !l2_req;
  assign shared_addr = l2_req ? l2_addr : engine_addr;
  `FF(engine_rvalid, engine_gnt && !engine_we, 1'b0);

  dfpvu_gemv_engine accelerator (
    .clk_i(clk_i), .rst_ni(rst_ni), .start_i(engine_start),
    .matrix_i(engine_matrix), .vector_i(engine_vector), .output_i(engine_output),
    .command_i(engine_command), .status_o(engine_status),
    .mem_req_o(engine_req), .mem_we_o(engine_we), .mem_addr_o(engine_addr),
    .mem_wdata_o(engine_data), .mem_gnt_i(engine_gnt), .mem_valid_i(engine_rvalid), .mem_rdata_i(l2_rdata)
  );

  axi_to_mem #(''')
    for a, b in [('.req_i  (l2_req', '.req_i  (l2_req || engine_gnt'),
                 ('.we_i   (l2_we', '.we_i   (l2_req ? l2_we : engine_we'),
                 ('.addr_i (l2_addr[', '.addr_i (shared_addr['),
                 ('.wdata_i(l2_wdata', '.wdata_i(l2_req ? l2_wdata : engine_data'),
                 ('.be_i   (l2_be', ".be_i   (l2_req ? l2_be : 16'hffff"),
                 ('.event_trigger_o      (event_trigger)', '''.event_trigger_o      (event_trigger),
    .matrix_o(engine_matrix), .vector_o(engine_vector), .output_o(engine_output),
    .command_o(engine_command), .start_o(engine_start), .status_i(engine_status)''')]:
        text = replace_once(text, a, b)
    return text


def main():
    label = sys.argv[1] if len(sys.argv) == 2 else 'obj'
    assert '/' not in label and label not in ('', '.', '..')
    work = LOCAL / label
    work.mkdir()
    original = (BASE / 'sources.f').read_text().splitlines()
    substitutions = {}
    for suffix, transform in (('ara_soc.sv', soc), ('ctrl_registers.sv', control)):
        src, = (Path(line) for line in original if line.endswith('/' + suffix))
        dst = work / suffix
        dst.write_text(transform(src.read_text()))
        substitutions[str(src)] = str(dst)
    rtl = (HERE.parent / 'review_supplement_20261202/local/followup-division-production'
           / 'vsrc/PvuTop.sv')
    assert sha(rtl) == (HERE / 'production-rtl.sha256').read_text().split()[0]
    engine = HERE / 'dfpvu_gemv_engine.sv'
    flist = work / 'sources.f'
    flist.write_text('\n'.join([*(substitutions.get(line, line) for line in original), str(rtl), str(engine)]) + '\n')
    template = (PRIOR / 'small-memory-sram-verilate.txt').read_text().splitlines()[0]
    verilate = shlex.split(template)
    verilate[verilate.index('-f') + 1] = str(flist)
    verilate[verilate.index('--Mdir') + 1] = str(work)
    env = dict(os.environ, VERILATOR_ROOT=str(Path(verilate[0]).parent.parent))
    manifest = {'rtl_sha256': sha(rtl), 'engine_sha256': sha(engine),
                'substitutions': {old: {'before': sha(Path(old)), 'after': sha(Path(new))}
                                  for old, new in substitutions.items()}, 'steps': {}}
    for stage, args, cwd in [('verilate', verilate, ARA / 'hardware'),
                             ('compile', ['make', '-j12', '-f', 'Vara_tb_verilator.mk'], work)]:
        log = LOGS / f'{label}-{stage}.txt'
        code = run(args, log, cwd, 720, env)
        manifest['steps'][stage] = {'exit_code': code, 'command': args,
                                    'log': str(log.relative_to(HERE)), 'log_sha256': sha(log)}
        binary = work / 'Vara_tb_verilator'
        if stage == 'compile' and code == 0:
            manifest['executable_sha256'] = sha(binary)
        (HERE / f'{label}-build.json').write_text(json.dumps(manifest, indent=2) + '\n')
        print(stage, code, flush=True)
        if code:
            return code
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
