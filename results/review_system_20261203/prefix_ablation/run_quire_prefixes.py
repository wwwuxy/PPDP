#!/usr/bin/env python3
"""Compare ordered P32 with ideal once-rounded P32 on identical growing dot prefixes."""
import csv
import ctypes as ct
from fractions import Fraction
import hashlib
import json
import math
from pathlib import Path
import platform
import sys

import numpy as np


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
REFERENCE = ROOT / 'results/review_supplement_20261202/quire_reference'
sys.path.insert(0, str(REFERENCE))
from run_reference import Kernel, fraction_round, round_helper, units  # noqa: E402


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_csv(path, rows):
    with path.open('x', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(rows)


def main():
    manifest_path = REFERENCE / 'manifest.json'
    dots_path = REFERENCE / 'dots.csv'
    helper_path = REFERENCE / 'local/integer-helper.so'
    kernel_path = REFERENCE.parent / 'accuracy/local/build/libaccuracy.so'
    samples = json.loads(manifest_path.read_text())['samples']
    helper = ct.CDLL(str(helper_path))
    helper.round_integer_reference.argtypes = [ct.c_char_p, ct.c_bool]
    helper.round_integer_reference.restype = ct.c_uint32
    kernel = Kernel()
    recorded = {}
    with dots_path.open() as stream:
        for row in csv.DictReader(stream):
            if row['module'] == 'mlp.down_proj':
                recorded[row['profile'], int(row['sample'])] = row

    sources = {str(p.relative_to(ROOT)): sha(p) for p in
               (manifest_path, dots_path, helper_path, kernel_path, REFERENCE / 'run_reference.py', Path(__file__))}
    rows, metrics = [], []
    for artifact in samples:
        if artifact['module'] != 'mlp.down_proj':
            continue
        model = artifact['profile']
        fixture = ROOT / artifact['encoded_sample']
        digest = sha(fixture)
        assert digest == artifact['encoded_sample_sha256']
        sources[str(fixture.relative_to(ROOT))] = digest
        with np.load(fixture) as encoded:
            a, b = (encoded[f'{field}_p32_bits'][::4] for field in ('input', 'weight'))
            coords = encoded['coordinates'][::4]
        assert a.shape == b.shape and a.shape[0] == len(coords) == 64
        n, full_k = a.shape
        lengths = (16, 64, 256, 1024, full_k)
        products = []
        packed = {int(raw): units(int(raw)) for raw in np.unique(np.concatenate((a.ravel(), b.ravel())))}
        for av, bv in zip(a, b):
            products.append([packed[int(x)] * packed[int(y)] for x, y in zip(av, bv)])

        for k in lengths:
            lhs, rhs = (np.ascontiguousarray(t[:, :k]) for t in (a, b))
            ordered = np.empty(n, dtype=np.uint32)
            ordered_float = np.empty(n, dtype=np.float64)
            kernel.lib.dot_p32(lhs.ctypes.data, rhs.ctypes.data, ordered.ctypes.data,
                              ordered_float.ctypes.data, n, k)
            observed = []
            for i, (sequence, used_bits, (token, channel)) in enumerate(zip(products, ordered, coords)):
                exact = sum(sequence[:k])
                ideal = round_helper(helper, exact)
                assert ideal == fraction_round(Fraction(exact, 1 << 240))
                if k == full_k:
                    old = recorded[model, i * 4]
                    assert (int(old['token']), int(old['channel'])) == (token, channel)
                    assert (int(old['ordered_p32_hex'], 16), int(old['ideal_p32_hex'], 16),
                            int(old['Q_integer_units_2^-240'])) == (used_bits, ideal, exact)
                order_error = units(int(used_bits), 240) - exact
                ideal_error = units(ideal, 240) - exact
                observed.append((exact, order_error, ideal_error))
                rows.append({'model': model, 'sample': i * 4, 'token': int(token), 'channel': int(channel),
                             'K': k, 'exact_units_2^-240': exact, 'ordered_hex': f'{used_bits:08x}',
                             'ideal_hex': f'{ideal:08x}', 'ordered_error_units_2^-240': order_error,
                             'ideal_error_units_2^-240': ideal_error})
            energy = sum(q*q for q, _, _ in observed)
            metrics.append({'model': model, 'K': k, 'outputs': n, 'full': int(k == full_k),
                            'ordered_NRMSE': math.sqrt(sum(o*o for _, o, _ in observed) / energy),
                            'ideal_NRMSE': math.sqrt(sum(i*i for _, _, i in observed) / energy),
                            'ideal_better': sum(abs(i) < abs(o) for _, o, i in observed),
                            'equal_errors': sum(abs(i) == abs(o) for _, o, i in observed),
                            'ordered_better': sum(abs(i) > abs(o) for _, o, i in observed)})
    assert len(rows) == 960 and len(metrics) == 15
    raw_csv = HERE / 'quire-prefix-dots.csv'
    summary_csv = HERE / 'quire-prefix-summary.csv'
    write_csv(raw_csv, rows)
    write_csv(summary_csv, metrics)
    result = {'input_sha256': sources, 'summary_sha256': sha(summary_csv), 'dots_sha256': sha(raw_csv),
              'model_count': 3, 'projection_per_model': 'mlp.down_proj', 'selected_coordinate_step': 4,
              'lengths_per_model': 5, 'independent_round_checks': len(rows), 'full_prior_checks': 192,
              'numpy': np.__version__, 'python': platform.python_version(),
              'scope': 'software exact product accumulation, error relative to exact same-P32-input dot'}
    (HERE / 'quire-prefix-manifest.json').write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps({key: result[key] for key in ('model_count', 'independent_round_checks', 'full_prior_checks')}))


if __name__ == '__main__':
    main()
