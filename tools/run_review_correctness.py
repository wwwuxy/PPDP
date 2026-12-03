#!/usr/bin/env python3
"""Run preserved Verilator experiment snapshots without changing .config."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import time


ROOT = Path(__file__).resolve().parents[1]
SHAPES = [
    ("TAIL_K1", 2, 3, 1), ("TAIL_K2", 2, 3, 2),
    ("TAIL_K3", 2, 3, 3), ("TAIL_K4", 2, 3, 4),
    ("TAIL_K5", 2, 3, 5), ("SQUARE_16", 16, 16, 16),
    ("SQUARE_32_K63", 32, 32, 63), ("SQUARE_32_K64", 32, 32, 64),
    ("SQUARE_32_K65", 32, 32, 65), ("GEMV_ROW", 1, 128, 256),
    ("GEMV_COLUMN", 128, 1, 256), ("WIDE", 16, 128, 64),
    ("TALL", 128, 16, 64), ("CUBE_64", 64, 64, 64),
    ("CUBE_128", 128, 128, 128),
]


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


PROFILES = {
    "qwen3-0.6b": "CONFIG_LLM_P32_PROFILE_QWEN3_0_6B",
    "gemma3-1b": "CONFIG_LLM_P32_PROFILE_GEMMA3_1B",
    "phi4-mini": "CONFIG_LLM_P32_PROFILE_PHI4_MINI",
}


@dataclass
class Case:
    name: str
    configuration: list[str]
    input_class: str
    scope: str
    trace_key: str | None = None


def trace_configuration(profile: str, root: Path) -> list[str]:
    path = str(root)
    if any(character in path for character in '\n\r"$#\\'):
        raise ValueError("trace path contains characters unsupported by the Makefile")
    return [f"{PROFILES[profile]}=y", "CONFIG_LLM_P32_PATH_MODE_CUSTOM=y",
            f'CONFIG_LLM_P32_MAC_TRACE_DIR="{path}"',
            "CONFIG_LLM_P32_AUTO_EXPORT_TRACE=n"]


def build_cases(suites: list[str], *, profile: str = "qwen3-0.6b",
                trace_root: Path | None = None,
                matrix_trace_root: Path | None = None) -> list[Case]:
    cases = []
    fixture = trace_configuration("qwen3-0.6b", ROOT / "test_src/qwen3-p32-fixture")
    if "protocol" in suites:
        cases.append(Case("protocol", ["CONFIG_PVU_PROTOCOL_REGRESSION=y"],
                          "synthetic", "exact-reference-protocol"))
    if "mac_fixture" in suites:
        cases.append(Case("mac_fixture", fixture + [
            "CONFIG_LLM_P32_MAC_WORKLOAD=y", "CONFIG_MATRIX_GEMM_P32_M=1",
            "CONFIG_MATRIX_GEMM_P32_N=3", "CONFIG_MATRIX_GEMM_P32_K=2"],
            "fixture", "checked-in-linear-fixture"))
    if "dot_fixture" in suites:
        cases.append(Case("dot_fixture", fixture + [
            "CONFIG_LLM_P32_DOT_WORKLOAD=y", "CONFIG_LLM_P32_DOT_SAMPLE_COUNT=256"],
            "fixture", "checked-in-linear-fixture"))
    if "matrix" in suites:
        for name, m, n, k in SHAPES:
            cases.append(Case(name, ["CONFIG_MATRIX_GEMM_P32_BENCHMARK=y",
                                    f"CONFIG_MATRIX_GEMM_P32_M={m}",
                                    f"CONFIG_MATRIX_GEMM_P32_N={n}",
                                    f"CONFIG_MATRIX_GEMM_P32_K={k}"],
                              "synthetic", "deterministic-gemm"))
    if "trace_direct" in suites:
        if trace_root is None:
            raise ValueError("trace_direct requires --trace-root")
        base = trace_configuration(profile, trace_root)
        direct = [
            ("MAC", ["CONFIG_LLM_P32_MAC_WORKLOAD=y", "CONFIG_MATRIX_GEMM_P32_M=16",
                     "CONFIG_MATRIX_GEMM_P32_N=16", "CONFIG_MATRIX_GEMM_P32_K=16"]),
            ("conversion", ["CONFIG_LLM_P32_CONVERSION_WORKLOAD=y",
                            'CONFIG_LLM_P32_CONVERSION_TENSOR="input"',
                            "CONFIG_LLM_P32_CONVERSION_SAMPLE_COUNT=256"]),
            ("p16", ["CONFIG_LLM_P32_TO_P16_WORKLOAD=y",
                     'CONFIG_LLM_P32_CONVERSION_TENSOR="input"',
                     "CONFIG_LLM_P32_CONVERSION_SAMPLE_COUNT=256"]),
            ("Dot", ["CONFIG_LLM_P32_DOT_WORKLOAD=y", "CONFIG_LLM_P32_DOT_SAMPLE_COUNT=256"]),
            ("Mul", ["CONFIG_LLM_P32_MUL_WORKLOAD=y", "CONFIG_LLM_P32_MUL_SAMPLE_COUNT=256"]),
            ("integer", ["CONFIG_LLM_P32_TO_INT_WORKLOAD=y",
                         'CONFIG_LLM_P32_TO_INT_TENSOR="input"',
                         "CONFIG_LLM_P32_TO_INT_SAMPLE_COUNT=256"]),
            ("Add", ["CONFIG_LLM_P32_ADD_WORKLOAD=y", "CONFIG_LLM_P32_ADD_SAMPLE_COUNT=256",
                     f'CONFIG_LLM_P32_ADD_TRACE_DIR="{trace_root}"']),
        ]
        for name, configuration in direct:
            cases.append(Case(f"trace_direct_{name}", base + configuration,
                              "real-model-trace", "all-decoder-linear+captured-add", "direct"))
    if "trace_matrix" in suites:
        if matrix_trace_root is None:
            raise ValueError("trace_matrix requires --matrix-trace-root")
        base = trace_configuration(profile, matrix_trace_root)
        for name, m, n, k in SHAPES:
            cases.append(Case(f"trace_matrix_{name}", base + ["CONFIG_LLM_P32_MAC_WORKLOAD=y",
                              f"CONFIG_MATRIX_GEMM_P32_M={m}",
                              f"CONFIG_MATRIX_GEMM_P32_N={n}",
                              f"CONFIG_MATRIX_GEMM_P32_K={k}"], "real-model-trace",
                              "single-attention-projection", "matrix"))
    if "trace_long_k" in suites:
        if matrix_trace_root is None:
            raise ValueError("trace_long_k requires --matrix-trace-root")
        identity = trace_identity(matrix_trace_root, profile, "matrix")
        shape = identity["metadata"]["modules"][0].get("input_shape")
        if (not isinstance(shape, list) or len(shape) != 2
                or any(type(dimension) is not int for dimension in shape)
                or shape[0] < 4 or shape[1] < 2):
            raise ValueError("trace_long_k requires input_shape [M>=4, K>=2] with integer dimensions")
        full_k = shape[1]
        base = trace_configuration(profile, matrix_trace_root)
        for k in (full_k - 1, full_k):
            cases.append(Case(f"trace_long_K{k}", base + ["CONFIG_LLM_P32_MAC_WORKLOAD=y",
                              "CONFIG_MATRIX_GEMM_P32_M=4", "CONFIG_MATRIX_GEMM_P32_N=4",
                              f"CONFIG_MATRIX_GEMM_P32_K={k}"], "real-model-trace",
                              "single-attention-projection-long-k", "matrix"))
    return cases


def trace_identity(root: Path, profile: str, kind: str) -> dict:
    root = root.resolve()
    try:
        metadata = json.loads((root / "metadata.json").read_text())
    except (OSError, ValueError) as error:
        raise ValueError(f"cannot read trace metadata at {root}: {error}") from error
    if not isinstance(metadata, dict) or metadata.get("profile") != profile:
        raise ValueError(f"trace profile does not match --profile {profile}: {root}")
    source = metadata.get("model")
    fixture_root = (ROOT / "test_src").resolve()
    if (not isinstance(source, str) or not source.strip()
            or source.lower() in {"fixture", "synthetic"}
            or root.is_relative_to(fixture_root)):
        raise ValueError(f"real trace requires model provenance; fixture/synthetic trace rejected: {root}")
    modules = metadata.get("modules")
    if not isinstance(modules, list) or not modules:
        raise ValueError(f"trace modules are missing: {root}")
    scope = metadata.get("linear_module_scope")
    if kind == "direct":
        if scope != "all-decoder-linear":
            raise ValueError(f"--trace-root requires all-decoder-linear scope: {root}")
        if not isinstance(metadata.get("add_operations"), list) or not metadata["add_operations"]:
            raise ValueError(f"trace_direct requires captured Add add_operations: {root}")
        recorded_scope = "all-decoder-linear+captured-add"
    elif kind == "matrix":
        if scope != "explicit-subset":
            raise ValueError(f"--matrix-trace-root requires explicit-subset scope: {root}")
        name = modules[0].get("name", "") if isinstance(modules[0], dict) else ""
        if len(modules) != 1 or not name.startswith("self_attn.") or not name.endswith("_proj"):
            raise ValueError(f"matrix trace requires one self_attn projection: {root}")
        recorded_scope = "single-attention-projection"
    else:
        raise ValueError(f"unknown trace scope: {kind}")
    files = {"metadata.json": sha256(root / "metadata.json")}
    groups = [(modules, ("input", "weight", "output")),
              (metadata.get("add_operations", []), ("lhs", "rhs", "output"))]
    for descriptors, tensors in groups:
        if not isinstance(descriptors, list):
            raise ValueError(f"invalid trace descriptors: {root}")
        for descriptor in descriptors:
            prefix = descriptor.get("artifact_prefix") if isinstance(descriptor, dict) else None
            if (not isinstance(prefix, str) or not prefix or prefix in {".", ".."}
                    or "/" in prefix or "\\" in prefix):
                raise ValueError(f"invalid trace artifact_prefix: {prefix!r}")
            for tensor in tensors:
                filename = f"{prefix}.{tensor}.f32"
                try:
                    files[filename] = sha256(root / filename)
                except OSError as error:
                    raise ValueError(f"cannot read trace input {root / filename}: {error}") from error
    sidecar = root / "reference-provenance.json"
    if sidecar.exists():
        files[sidecar.name] = sha256(sidecar)
    return {"root": str(root), "source": source, "profile": profile,
            "scope": recorded_scope, "input_class": "real-model-trace",
            "metadata": metadata, "files": files}


def ensure_phase_input_manifest(output: Path, phase: str, profile: str,
                                trace_roots: dict[str, Path]) -> tuple[Path, str]:
    manifest = {"format_version": 1, "profile": profile,
                "traces": {kind: trace_identity(root, profile, kind)
                           for kind, root in sorted(trace_roots.items())}}
    path = output / f"{phase}-inputs.json"
    if path.exists():
        if json.loads(path.read_text()) != manifest:
            raise ValueError(f"phase trace inputs changed; use a new phase: {phase}")
    else:
        if ((output / f"{phase}-runs.json").exists()
                or (output / f"{phase}-snapshot.json").exists()
                or (output / "local" / phase).exists()):
            raise ValueError(f"existing phase lacks a trace input manifest; use a new phase: {phase}")
        output.mkdir(parents=True, exist_ok=True)
        with path.open("x") as handle:
            handle.write(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    return path, sha256(path)


def ensure_phase_reference_manifest(output: Path, phase: str,
                                    reference_root: Path) -> tuple[Path, str]:
    reference_root = reference_root.resolve()
    source = reference_root / "source"
    inputs = sorted(path for path in source.rglob("*")
                    if path.is_file() and path.suffix in {".c", ".h"})
    platform = reference_root / "build/Linux-x86_64-GCC/platform.h"
    if not inputs or not platform.is_file():
        raise ValueError(f"reference source inputs or platform.h missing: {reference_root}")
    inputs.append(platform)
    marker_path = reference_root / "dfpvu-reference.json"
    marker = None
    if marker_path.exists():
        marker = json.loads(marker_path.read_text())
        inputs.append(marker_path)
    revision = None
    git_path = reference_root / ".git"
    if git_path.exists():
        # An explicit git directory prevents discovery of the enclosing DFPVU repo.
        git_dir = git_path
        if git_path.is_file():
            directive = git_path.read_text().strip()
            if not directive.startswith("gitdir: "):
                raise ValueError(f"invalid reference .git file: {git_path}")
            git_dir = (reference_root / directive.removeprefix("gitdir: ")).resolve()
        git_environment = {key: value for key, value in os.environ.items()
                           if key not in {"GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE"}}
        result = subprocess.run(["git", f"--git-dir={git_dir}", "rev-parse", "--verify", "HEAD"],
                                capture_output=True, text=True, env=git_environment)
        if result.returncode:
            raise ValueError(f"cannot read reference git revision: {git_path}")
        revision = result.stdout.strip()
    manifest = {"format_version": 1, "softposit_root": str(reference_root),
                "git_revision": revision, "marker": marker,
                "files": {str(path.relative_to(reference_root)): sha256(path) for path in inputs}}
    path = output / f"{phase}-reference.json"
    if path.exists():
        if json.loads(path.read_text()) != manifest:
            raise ValueError(f"phase reference source identity changed; use a new phase: {phase}")
    else:
        if ((output / f"{phase}-runs.json").exists()
                or (output / f"{phase}-snapshot.json").exists()
                or (output / "local" / phase).exists()):
            raise ValueError(f"existing phase lacks a reference manifest; use a new phase: {phase}")
        output.mkdir(parents=True, exist_ok=True)
        with path.open("x") as handle:
            handle.write(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    return path, sha256(path)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--phase", required=True)
    parser.add_argument("--output", type=Path,
                        default=ROOT / "results/review_supplement_20261202")
    parser.add_argument("--softposit-root", type=Path, required=True)
    parser.add_argument("--verilator", type=Path, required=True)
    parser.add_argument("--suites", nargs="+", default=["protocol"],
                        choices=["protocol", "mac_fixture", "dot_fixture", "matrix",
                                 "trace_direct", "trace_matrix", "trace_long_k"])
    parser.add_argument("--profile", choices=PROFILES, default="qwen3-0.6b")
    parser.add_argument("--trace-root", type=Path,
                        help="existing all-decoder-linear trace with captured Add operations")
    parser.add_argument("--matrix-trace-root", type=Path,
                        help="existing explicit-subset trace containing one attention projection")
    args = parser.parse_args(argv)
    if not args.phase or Path(args.phase).name != args.phase or args.phase in {".", ".."}:
        parser.error("phase must be a single directory name")
    out = args.output.resolve()
    reference_root = args.softposit_root.resolve()
    args.trace_root = args.trace_root.resolve() if args.trace_root else None
    args.matrix_trace_root = args.matrix_trace_root.resolve() if args.matrix_trace_root else None
    try:
        cases = build_cases(args.suites, profile=args.profile, trace_root=args.trace_root,
                            matrix_trace_root=args.matrix_trace_root)
        trace_roots = {}
        if "trace_direct" in args.suites:
            trace_roots["direct"] = args.trace_root
        if "trace_matrix" in args.suites or "trace_long_k" in args.suites:
            trace_roots["matrix"] = args.matrix_trace_root
        manifest_path, manifest_hash = (ensure_phase_input_manifest(
            out, args.phase, args.profile, trace_roots) if trace_roots else (None, None))
        reference_manifest_path, reference_manifest_hash = ensure_phase_reference_manifest(
            out, args.phase, reference_root)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    build = out / "local" / args.phase
    records_path = out / f"{args.phase}-runs.json"
    records = json.loads(records_path.read_text()) if records_path.exists() else []
    for directory in [out / "logs", out / "configs"]:
        directory.mkdir(parents=True, exist_ok=True)
    snapshot_path = out / f"{args.phase}-snapshot.json"
    if not build.exists():
        if snapshot_path.exists():
            parser.error("existing phase snapshot lacks its local build; use a new phase")
        build.mkdir(parents=True)
        for directory in ["csrc", "src"]:
            shutil.copytree(ROOT / directory, build / directory)
        shutil.copytree(ROOT / "vsrc", build / "vsrc")
        shutil.copy2(ROOT / "makefile", build / "makefile")
        (build / "test_src").symlink_to(ROOT / "test_src", target_is_directory=True)
        (build / "binaries").mkdir()
        snapshot = {str(p.relative_to(build)): sha256(p)
                    for directory in ["csrc", "src", "vsrc"]
                    for p in (build / directory).rglob("*") if p.is_file()}
        with snapshot_path.open("x") as handle:
            handle.write(json.dumps(snapshot, indent=2) + "\n")
    env = dict(os.environ)
    env["PATH"] = str(args.verilator.resolve().parent) + os.pathsep + env["PATH"]
    tool_prefix = args.verilator.resolve().parent.parent
    for tool_root in [tool_prefix / "share/verilator", tool_prefix]:
        if (tool_root / "include/verilated_std.sv").exists():
            env["VERILATOR_ROOT"] = str(tool_root)
            break
    else:
        parser.error("Verilator installation lacks include/verilated_std.sv")
    reference_library = out / "local/softposit-native/libsoftposit-ref.a"
    make = ["make", f"SOFTPOSIT_ROOT={reference_root}",
            f"SOFTPOSIT_REF_DIR={out / 'local/softposit-native'}"]
    completed = {row["case"] for row in records}
    for case in cases:
        name, configuration = case.name, case.configuration
        if name in completed:
            print(f"PRESERVED {args.phase}/{name}; use a new phase to rerun", flush=True)
            continue
        text = "\n".join(configuration) + "\n"
        (build / ".config").write_text(text)
        artifact_name, attempt = name, 1
        while True:
            config_path = out / "configs" / f"{args.phase}-{artifact_name}.config"
            log = out / "logs" / f"{args.phase}-{artifact_name}.txt"
            binary_copy = build / "binaries" / artifact_name
            if not any(path.exists() for path in (config_path, log, binary_copy)):
                break
            attempt += 1
            artifact_name = f"{name}-attempt{attempt}"
        with config_path.open("x") as handle:
            handle.write(text)
        commands = [make + ["config.h"], make + ["run"]]
        print(f"RUN {args.phase}/{name}: {log}", flush=True)
        started = time.time()
        status = 0
        with log.open("x") as handle:
            handle.write(f"cwd: {build}\ninput_class: {case.input_class}\nscope: {case.scope}\n"
                         f"reference_manifest: {reference_manifest_path.relative_to(out)}\n"
                         f"reference_manifest_sha256: {reference_manifest_hash}\n")
            if case.trace_key:
                handle.write(f"profile: {args.profile}\ntrace_key: {case.trace_key}\n"
                             f"trace_manifest: {manifest_path.relative_to(out)}\n"
                             f"trace_manifest_sha256: {manifest_hash}\n")
            for command in commands:
                handle.write("command: " + shlex.join(command) + "\n")
                handle.flush()
                status = subprocess.run(command, cwd=build, env=env,
                                        stdout=handle, stderr=subprocess.STDOUT).returncode
                handle.write(f"command_exit_code: {status}\n")
                if status:
                    break
            reference_library_hash = sha256(reference_library) if reference_library.is_file() else None
            reference_library_fresh = (reference_library.is_file()
                                       and reference_library.stat().st_mtime >= started)
            handle.write(f"reference_library: {reference_library}\n"
                         f"reference_library_sha256: {reference_library_hash}\n"
                         f"reference_library_fresh: {reference_library_fresh}\n")
        binary = build / "obj_dir/VPvuTop"
        binary_hash = None
        # Preserve only a binary produced after this case began, never a stale ELF.
        if binary.exists() and binary.stat().st_mtime >= started:
            shutil.copy2(binary, binary_copy)
            binary_hash = sha256(binary_copy)
        records.append({"case": name, "phase": args.phase, "exit_code": status,
                        "input_class": case.input_class, "scope": case.scope,
                        "reference_manifest": str(reference_manifest_path.relative_to(out)),
                        "reference_manifest_sha256": reference_manifest_hash,
                        "reference_library": str(reference_library.relative_to(out)),
                        "reference_library_sha256": reference_library_hash,
                        "reference_library_fresh": reference_library_fresh,
                        "profile": args.profile if case.trace_key else None,
                        "trace_key": case.trace_key,
                        "trace_manifest": str(manifest_path.relative_to(out)) if case.trace_key else None,
                        "trace_manifest_sha256": manifest_hash if case.trace_key else None,
                        "log": str(log.relative_to(out)),
                        "config": str(config_path.relative_to(out)),
                        "config_sha256": sha256(config_path),
                        "binary_sha256": binary_hash,
                        "rtl_sha256": sha256(build / "vsrc/PvuTop.sv"),
                        "started_epoch": started, "finished_epoch": time.time()})
        records_path.write_text(json.dumps(records, indent=2) + "\n")
        print(f"EXIT {args.phase}/{name}: {status}", flush=True)
        if status and binary_hash is None:
            print("Build did not produce a fresh binary; stopping for diagnosis", flush=True)
            break
    return int(any(row["exit_code"] for row in records))


if __name__ == "__main__":
    raise SystemExit(main())
