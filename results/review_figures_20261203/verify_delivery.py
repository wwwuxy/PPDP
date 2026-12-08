#!/usr/bin/env python3
"""Audit the compiled manuscript and regenerate figure assets from the bundle."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET
from zipfile import ZIP_DEFLATED, ZipFile

import matplotlib
from PIL import Image


OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[2]
PAPER = ROOT / 'paper-latex/ipdps'
FIGURES = PAPER / 'figures/current'
GENERATORS = ('technical_diagrams', 'architecture', 'benchmark_plots', 'followup_plots')
DATA = ROOT / 'DFPVU/results'
FOLLOWUP = DATA / 'review_followup_20261203'
SYSTEM = DATA / 'review_system_20261203'
BASELINE = DATA / 'review_supplement_20261202'
INPUTS = [BASELINE / 'accuracy/pooled.csv', BASELINE / 'cross_format_unit/summary.csv',
          SYSTEM / 'system-cycles.csv', SYSTEM / 'system-verification.json',
          FOLLOWUP / 'production_gemm/gemm-results.csv', SYSTEM / 'prefix_ablation/results.csv',
          SYSTEM / 'quire_cost/verification.json', FOLLOWUP / 'task_accuracy/layer0_linear-summary.csv',
          SYSTEM / 'gemma_accuracy/down_proj-summary.csv', SYSTEM / 'gemma_accuracy/mmlu-summary.csv',
          DATA / 'review_supplement_20261203_tied_ppa/logs/physical-grt.txt',
          *(FOLLOWUP / 'logs' / f'physical-{stage}.txt' for stage in (
              'grt', 'route-extracted', 'route-repair', 'route-resume')),
          SYSTEM / 'prefix_ablation/quire-prefix-summary.csv']


def sha(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def inspect(*args):
    return subprocess.check_output(args, text=True)


def audit_manuscript(pdf, assets):
    body = '\n'.join(p.read_text() for p in sorted((PAPER / 'chapters').glob('*.tex')))
    included = re.findall(r'\\includegraphics\[[^\]]+\]\{([^}]+)\}', body)
    assert included == [f'figures/current/{asset.name}' for asset in assets[:12]]
    labels = (OUT / 'figure-labels.txt').read_text()
    assert [int(n) for n in re.findall(r'\{\{(\d+)\}\{\d+\}', labels)] == list(range(1, 13))
    pages = int(re.search(r'^Pages:\s+(\d+)', inspect('pdfinfo', pdf), re.M)[1])
    assert pages <= 10
    text = ' '.join(inspect('pdftotext', '-layout', pdf, '-').split())
    for value in ('4,669', '2,330', '29,299', '17,051', '95,347', '66,401', '82,262', '602 capacitance',
                  '958,464', '4,608', '4,096', 'MMLU'):
        assert value in text, value
    assert not re.search(r'(Fig\.|Table)\s+\?\?', text)
    return pages


def audit_asset(pdf):
    info = inspect('pdfinfo', pdf)
    assert re.search(r'^Pages:\s+1$', info, re.M)
    dims = re.search(r'^Page size:\s+([.\d]+) x ([.\d]+) pts', info, re.M)
    points = [float(v) for v in dims.groups()]
    fonts = inspect('pdffonts', pdf).splitlines()[2:]
    assert fonts and all(line.split()[-5] == 'yes' and 'Type 3' not in line for line in fonts)
    assert len(inspect('pdfimages', '-list', pdf).splitlines()) == 2
    if pdf.stem == 'fig11_task_sensitivity':
        assert 'MMLU (48)' in inspect('pdftotext', '-layout', pdf, '-')
    svg, png = [pdf.with_suffix(suffix) for suffix in ('.svg', '.png')]
    svg_root = ET.parse(svg).getroot()
    assert svg_root.tag.endswith('}svg') and svg_root.get('viewBox')
    assert not any(el.tag.endswith('}image') for el in svg_root.iter())
    with Image.open(png) as raster:
        assert all(abs(d - 450) < 0.1 for d in raster.info['dpi']), png
        assert all(abs(actual - point * 450 / 72) < 2 for actual, point in zip(raster.size, points)), png
    files = [pdf, svg, png]
    return files, {'size_pt': points, 'dpi': 450, 'embedded_fonts': True,
                   'sha256': {p.suffix.lstrip('.'): sha(p) for p in files}}


def main():
    manuscript = OUT / 'ipdps-figures-revised.pdf'
    assets = sorted(FIGURES.glob('fig*.pdf'))
    expected = [f'{i:02d}' for i in range(1, 13)] + ['_s1']
    assert [p.stem[3:5] if p.stem[3].isdigit() else p.stem[3:6] for p in assets] == expected
    pages = audit_manuscript(manuscript, assets)
    records, image_files = {}, []
    for asset in assets:
        files, records[asset.stem] = audit_asset(asset)
        image_files.extend(files)
    sources = [FIGURES / f'{stem}.py' for stem in (*GENERATORS, 'style')]
    manifest = PAPER / 'figures/data-manifest.md'
    bundle = OUT / 'ipdps-figure-assets.zip'
    with ZipFile(bundle, 'w', compression=ZIP_DEFLATED, compresslevel=8) as archive:
        for path in [*image_files, *sources, manifest, *INPUTS]:
            archive.write(path, path.relative_to(ROOT))

    with TemporaryDirectory(prefix='dfpvu-figure-roundtrip.') as temp:
        checkout = Path(temp)
        with ZipFile(bundle) as archive:
            assert archive.testzip() is None
            archive.extractall(checkout)
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1', MPLCONFIGDIR=str(checkout / '.matplotlib'))
        for generator in GENERATORS:
            subprocess.run([sys.executable, str(checkout / FIGURES.relative_to(ROOT) / f'{generator}.py')],
                           check=True, env=env)
        for path in image_files:
            assert sha(checkout / path.relative_to(ROOT)) == sha(path), path

    summary = {'status': 'pass', 'main_figure_count': 12, 'supplementary_figure_count': 1,
               'manuscript_pages': pages, 'manuscript_sha256': sha(manuscript),
               'figure_bundle_sha256': sha(bundle), 'matplotlib': matplotlib.__version__,
               'roundtrip_byte_identical_exports': len(image_files), 'figures': records,
               'input_sha256': {str(path.relative_to(ROOT)): sha(path) for path in INPUTS}}
    (OUT / 'verification.json').write_text(json.dumps(summary, indent=2) + '\n')
    print(f'PASS {len(records)} figures, {len(image_files)} byte-identical exports, {pages} IEEE pages')


if __name__ == '__main__':
    main()
