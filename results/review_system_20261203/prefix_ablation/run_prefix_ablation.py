#!/usr/bin/env python3
"""Replay the production GEMM scheduler with the tail selector and fill controlled separately."""
import csv
import hashlib
import itertools
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
FROZEN_BUILD = ROOT / 'results/review_supplement_20261202/local/followup-final-gemm'
REFERENCE = FROZEN_BUILD.parent / 'SoftPosit-rne-corrected'
ARCHIVE = FROZEN_BUILD.parent / 'softposit-native/libsoftposit-ref.a'
VERILATOR = ROOT.parent / 'software/verilator_src/bin/verilator'
LOCAL = HERE / 'local'
LOGS = HERE / 'logs'
MODES = ('prefix-zero', 'prefix-nar', 'padded-zero', 'padded-nar')
SHAPES = ((1, 1, 65), (2, 3, 1), (2, 3, 2), (2, 3, 3), (2, 3, 4),
          (2, 3, 5), (8, 8, 63), (8, 8, 64), (8, 8, 65), (8, 8, 1025))


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def replace(text, old, new):
    if text.count(old) != 1:
        raise RuntimeError(f'expected a unique frozen benchmark anchor: {old}')
    return text.replace(old, new)


def prepare_driver(text):
    text = replace(text, 'struct BenchmarkOptions {', '''enum class TailMode { kPrefixZero, kPrefixNaR, kPaddedZero, kPaddedNaR };

struct BenchmarkOptions {
  TailMode tail_mode = TailMode::kPrefixZero;''')
    text = replace(text, 'uint8_t valid_lanes = 0;\n};\n\nstd::string hex32',
                   'uint8_t valid_lanes = 0;\n  uint8_t enabled_lanes = 0;\n};\n\nstd::string hex32')
    text = replace(text, 'uint64_t valid_mac_terms = 0;',
                   'uint64_t valid_mac_terms = 0;\n  uint64_t enabled_lanes = 0;')
    text = replace(text, 'dut_.io_vector_size = request->valid_lanes;',
                   'dut_.io_vector_size = request->enabled_lanes;')
    text = replace(text, 'const ElementState& element) {', 'const ElementState& element, TailMode tail_mode) {')
    text = replace(text, '  return request;\n}', '''  const bool padded = tail_mode == TailMode::kPaddedZero || tail_mode == TailMode::kPaddedNaR;
  const bool poison = tail_mode == TailMode::kPrefixNaR || tail_mode == TailMode::kPaddedNaR;
  request.enabled_lanes = padded ? kLanes : request.valid_lanes;
  if (poison) {
    for (size_t lane = request.valid_lanes; lane < kLanes; ++lane) {
      request.lhs[lane] = 0x80000000u;
      request.rhs[lane] = 0x40000000u;
    }
  }
  return request;
}''')
    text = replace(text, 'const Matrix& b, size_t max_inflight,', 'const Matrix& b, size_t max_inflight, TailMode tail_mode,')
    text = replace(text, 'make_request(driver, a, b, element)', 'make_request(driver, a, b, element, tail_mode)')
    text = replace(text, 'metrics.valid_mac_terms += held.request.valid_lanes;',
                   'metrics.valid_mac_terms += held.request.valid_lanes;\n      metrics.enabled_lanes += held.request.enabled_lanes;')
    text = replace(text, '    } else if (option == "--distribution") {', '''    } else if (option == "--tail") {
      const std::string value = read_argument(index);
      if (value == "prefix-zero") options.tail_mode = TailMode::kPrefixZero;
      else if (value == "prefix-nar") options.tail_mode = TailMode::kPrefixNaR;
      else if (value == "padded-zero") options.tail_mode = TailMode::kPaddedZero;
      else if (value == "padded-nar") options.tail_mode = TailMode::kPaddedNaR;
      else throw std::runtime_error("unknown tail mode: " + value);
    } else if (option == "--distribution") {''')
    text = replace(text, 'options.max_inflight, metrics)', 'options.max_inflight, options.tail_mode, metrics)')
    return replace(text, '    print_report(options, metrics, exact_mismatches);', '''    const auto nar = [](uint32_t bits) { return bits == 0x80000000u; };
    std::cout << "enabled_lanes=" << metrics.enabled_lanes
              << " actual_nar=" << std::count_if(actual.begin(), actual.end(), nar)
              << " expected_nar=" << std::count_if(expected.begin(), expected.end(), nar) << '\\n';
    print_report(options, metrics, exact_mismatches);''')


def logged(argv, log, env=None, timeout=120):
    with log.open('x') as output:
        print(shlex.join(map(str, argv)), file=output, flush=True)
        ran = subprocess.run(argv, cwd=ROOT, env=env, stdout=output, stderr=subprocess.STDOUT, timeout=timeout)
    return ran.returncode


def main():
    LOCAL.mkdir(exist_ok=True)
    LOGS.mkdir(exist_ok=True)
    (LOCAL / 'csrc').mkdir(exist_ok=True)
    driver = LOCAL / 'csrc/main_matrix_gemm_p32.cpp'
    source = FROZEN_BUILD / 'csrc/main_matrix_gemm_p32.cpp'
    driver.write_text(prepare_driver(source.read_text()))
    config = LOCAL / 'config.h'
    config.write_text('''#define CONFIG_MATRIX_GEMM_P32_BENCHMARK 1
#define CONFIG_MATRIX_GEMM_P32_M 1
#define CONFIG_MATRIX_GEMM_P32_N 1
#define CONFIG_MATRIX_GEMM_P32_K 1
''')
    rtl = LOCAL / 'PvuTop.sv'
    shutil.copyfile(FROZEN_BUILD / 'vsrc/PvuTop.sv', rtl)
    assert sha(rtl) == 'c755cedbf8187bf7a65b064b3723283c014540c88dd9caca553501a0e3d483d6'
    env = dict(os.environ, VERILATOR_ROOT=str(VERILATOR.parent.parent))
    obj = LOCAL / 'obj'
    cppflags = ('-std=c++17 -O2 -DSOFTPOSIT_FAST_INT64 -DINLINE_LEVEL=5 '
                f'-I{REFERENCE}/source/include -I{REFERENCE}/source/8086-SSE '
                f'-I{REFERENCE}/build/Linux-x86_64-GCC')
    argv = [str(VERILATOR), '--cc', '--exe', '--build', '--top-module', 'PvuTop',
            '--Mdir', str(obj), '-j', '4', '-Wno-fatal', '-CFLAGS', cppflags,
            '-LDFLAGS', str(ARCHIVE), str(rtl), str(driver)]
    build_log = LOGS / 'build.txt'
    if logged(argv, build_log, env, timeout=240):
        raise SystemExit('Verilator build failed')
    executable = obj / 'VPvuTop'
    rows = []
    for (m, n, k), seed, mode in itertools.product(SHAPES, (1, 20261203), MODES):
        log = LOGS / f'{m}x{n}x{k}-{seed}-{mode}.txt'
        args = [str(executable), '--distribution', 'near-unit', '--seed', str(seed),
                '--shape', str(m), str(n), str(k), '--tail', mode]
        code = logged(args, log, env)
        lines = log.read_text().splitlines()
        count_line = next(line for line in lines if line.startswith('enabled_lanes='))
        enabled, got_nar, ref_nar = map(int, re.findall(r'=(\d+)', count_line))
        index = next(i for i, line in enumerate(lines) if line.startswith('M,N,K,seed,'))
        metrics = next(csv.DictReader(lines[index:index + 2]))
        requests = m * n * ((k + 3) // 4)
        slots = requests * 4
        negative_control = mode == 'padded-nar' and k % 4 != 0
        assert int(metrics['requests']) == requests and int(metrics['valid_mac_terms']) == m * n * k
        assert enabled == (slots if mode.startswith('padded-') else m * n * k)
        assert ref_nar == 0 and got_nar == (m * n if negative_control else 0)
        assert int(metrics['exact_mismatches']) == got_nar and code == (1 if negative_control else 0)
        rows.append({'mode': mode, **metrics, 'physical_lane_slots': slots, 'enabled_lanes': enabled,
                     'actual_nar': got_nar, 'expected_nar': ref_nar, 'negative_control': int(negative_control),
                     'exit_code': code, 'log': str(log.relative_to(HERE)), 'log_sha256': sha(log)})
    for _, group in itertools.groupby(rows, key=lambda row: (row['M'], row['N'], row['K'], row['seed'])):
        same_operand_rows = list(group)
        assert len({row['cycles'] for row in same_operand_rows}) == 1
        assert len({row['max_chain_latency'] for row in same_operand_rows}) == 1
    with (HERE / 'results.csv').open('x', newline='') as f:
        out = csv.DictWriter(f, fieldnames=rows[0])
        out.writeheader()
        out.writerows(rows)
    manifest = {'build_command': argv, 'build_log_sha256': sha(build_log),
                'inputs': {os.path.relpath(path, ROOT): sha(path) for path in
                           (source, driver, config, rtl, ARCHIVE, executable, VERILATOR)},
                'cases': len(rows), 'negative_controls': sum(row['negative_control'] for row in rows),
                'csv_sha256': sha(HERE / 'results.csv')}
    (HERE / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
    print(json.dumps({k: manifest[k] for k in ('cases', 'negative_controls', 'csv_sha256')}))


if __name__ == '__main__':
    main()
