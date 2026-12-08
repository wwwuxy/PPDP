#!/usr/bin/env python3
"""Isolate the mapped area of adding binary32 exchange to a P32 endpoint."""
import concurrent.futures
import json

from experiment import HERE, LOCAL, LOGS, ROOT, run, sha

REFERENCE = HERE.parent / 'review_supplement_20261202/local'
LIBERTY = ROOT.parent / 'software/openroad_src/test/Nangate45/Nangate45_typ.lib'
RTL = REFERENCE / 'followup-division-production/vsrc/PvuTop.sv'


def wrapper(exchange):
    ports = ['input clock, reset, valid, ready_out', 'input [31:0] tag',
             'input [2:0] lanes', 'input [1:0] mode',
             'output ready_in, valid_out', 'output [31:0] tag_out', 'output [3:0] op_out']
    connections = ['.clock(clock)', '.reset(reset)', '.io_in_valid(valid)',
                   '.io_out_ready(ready_out)', '.io_in_ready(ready_in)', '.io_out_valid(valid_out)',
                   '.io_in_tag(tag)', '.io_out_tag(tag_out)', '.io_out_op(op_out)',
                   '.io_vector_size(lanes)', '.io_Isposit(!f2p)', '.io_Outposit(!p2f)',
                   ".io_op(exchange ? 4'd7 : (mode[0] ? 4'd3 : 4'd1))", ".io_float_posit(f2p)",
                   ".io_float_mode(3'd3)", ".io_src_posit_width(6'd32)",
                   ".io_dst_posit_width(6'd32)", ".io_posit_i3(32'b0)"]
    for lane in range(4):
        ports += [f'input [31:0] a{lane}, b{lane}', f'output [31:0] p{lane}, f{lane}']
        connections += [f'.io_posit_i1_{lane}(a{lane})', f'.io_posit_i2_{lane}(b{lane})',
                        f".io_float_i_{lane}({{32'b0, a{lane}}})", f".io_float_i2_{lane}(64'b0)",
                        f'.io_posit_o_{lane}(p{lane})', f'.io_float_o_{lane}(floats[{lane}])']
    data = ',\n  '.join(ports)
    connection_text = ',\n    '.join(connections)
    return f'''module ExchangeCost(
  {data}
);
  wire exchange = {"mode[1]" if exchange else "1'b0"};
  wire f2p = exchange && !mode[0];
  wire p2f = exchange && mode[0];
  wire [63:0] floats [4];
  assign {{f3, f2, f1, f0}} = {{floats[3][31:0], floats[2][31:0], floats[1][31:0], floats[0][31:0]}};
  PvuTop endpoint (
    {connection_text}
  );
endmodule
'''


def measure(exchange):
    name = 'with-exchange' if exchange else 'raw-p32'
    out = HERE / 'exchange_cost'
    out.mkdir(exist_ok=True)
    work = LOCAL / f'exchange-cost-{name}'
    work.mkdir()
    sv = out / f'{name}.sv'
    sv.write_text(wrapper(exchange))
    stats = out / f'{name}-stat.json'
    script = out / f'{name}.ys'
    script.write_text('\n'.join([
        f'read_slang --ignore-assertions --top ExchangeCost {RTL} {sv}',
        'hierarchy -check -top ExchangeCost',
        'synth -top ExchangeCost -flatten -noabc -noshare -run begin:coarse',
        'opt -fast -full', 'memory_map', 'opt -full', 'techmap', 'opt_expr', 'opt_clean',
        f'dfflibmap -liberty {LIBERTY}', f'read_liberty -lib {LIBERTY}',
        f'abc -fast -liberty {LIBERTY} -D 45000', 'clean', 'check -mapped -assert',
        f'tee -o {stats} stat -json -liberty {LIBERTY}',
    ]) + '\n')
    args = [str(REFERENCE / 'yosys-plugin-enabled/yosys'), '-m',
            str(REFERENCE / 'yosys-slang/build/slang.so'), '-Q', '-T', '-s', str(script)]
    log = LOGS / f'exchange-cost-{name}.txt'
    code = run(args, log, work, 420)
    result = {'name': name, 'exit_code': code, 'args': args, 'log_sha256': sha(log),
              'wrapper_sha256': sha(sv), 'library_sha256': sha(LIBERTY), 'rtl_sha256': sha(RTL)}
    if code == 0:
        stat = json.loads(stats.read_text())['design']
        result['area_um2'] = stat['area']
        result['cells'] = stat['num_cells']
        result['stats_sha256'] = sha(stats)
    return result


if __name__ == '__main__':
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
        rows = list(executor.map(measure, (False, True)))
    (HERE / 'exchange_cost/summary.json').write_text(json.dumps(rows, indent=2) + '\n')
    print(rows, flush=True)
    raise SystemExit(int(any(row['exit_code'] for row in rows)))
