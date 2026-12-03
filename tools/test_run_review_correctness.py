#!/usr/bin/env python3
"""Standard-library tests for preserved review runner configuration and identity."""

from __future__ import annotations

import importlib.util
import io
from contextlib import redirect_stderr, redirect_stdout
import json
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest
from unittest import mock


TOOLS = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location("review_runner", TOOLS / "run_review_correctness.py")
runner = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = runner
SPEC.loader.exec_module(runner)


class ConfigurationTests(unittest.TestCase):
    def cases(self, suites, profile="qwen3-0.6b", root=Path("/tmp/direct trace"), matrix=Path("/tmp/matrix trace")):
        self.assertTrue(callable(getattr(runner, "build_cases", None)), "runner must support trace case generation")
        return runner.build_cases(suites, profile=profile, trace_root=root, matrix_trace_root=matrix)

    def make_contract(self, configuration):
        # Ask the real Makefile which executable arguments and C macros result.
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            for name in ("csrc", "vsrc"):
                (directory / name).mkdir()
            (directory / ".config").write_text("\n".join(configuration) + "\n")
            probe = directory / "probe.mk"
            probe.write_text(
                ".PHONY: runner_contract\n"
                "runner_contract:\n"
                "\t@printf '%s\\n' '$(LLM_P32_TRACE_PROFILE)' '$(LLM_P32_TRACE_DIR)' '$(LLM_P32_AUTO_EXPORT_TRACE)' '$(PVU_RUN_ARGS)'\n"
            )
            command = ["make", "-s", "-f", str(runner.ROOT / "makefile"), "-f", str(probe)]
            result = subprocess.run(command + ["runner_contract", "config.h"], cwd=directory,
                                    text=True, capture_output=True, check=True)
            lines = result.stdout.splitlines()
            macros = {}
            for line in (directory / "config.h").read_text().splitlines():
                fields = line.split()
                if len(fields) == 3 and fields[0] == "#define":
                    macros[fields[1]] = fields[2]
            return lines[:3], shlex.split(lines[3]), macros

    def test_direct_cases_expand_to_existing_make_interface(self):
        cases = self.cases(["trace_direct"], profile="gemma3-1b")
        self.assertEqual(len(cases), 7)
        expected = [
            ("CONFIG_LLM_P32_MAC_WORKLOAD", ["16", "16", "16"]),
            ("CONFIG_LLM_P32_CONVERSION_WORKLOAD", ["input", "256"]),
            ("CONFIG_LLM_P32_TO_P16_WORKLOAD", ["input", "256"]),
            ("CONFIG_LLM_P32_DOT_WORKLOAD", ["256"]),
            ("CONFIG_LLM_P32_MUL_WORKLOAD", ["256"]),
            ("CONFIG_LLM_P32_TO_INT_WORKLOAD", ["input", "256"]),
            ("CONFIG_LLM_P32_ADD_WORKLOAD", ["256"]),
        ]
        for case, (workload, arguments) in zip(cases, expected):
            with self.subTest(workload=workload):
                values, actual_args, macros = self.make_contract(case.configuration)
                self.assertEqual(values, ["gemma3-1b", "/tmp/direct trace", "n"])
                self.assertEqual(actual_args, ["/tmp/direct trace"] + arguments)
                self.assertEqual(macros[workload], "1")
                self.assertEqual(macros["CONFIG_LLM_P32_PROFILE_GEMMA3_1B"], "1")
                self.assertEqual(macros["CONFIG_LLM_P32_PATH_MODE_CUSTOM"], "1")
                if workload.endswith("ADD_WORKLOAD"):
                    self.assertIn('CONFIG_LLM_P32_ADD_TRACE_DIR="/tmp/direct trace"', case.configuration)
                    self.assertIn('CONFIG_LLM_P32_MAC_TRACE_DIR="/tmp/direct trace"', case.configuration)

    def test_matrix_cases_use_llm_mac_for_all_fifteen_shapes(self):
        cases = self.cases(["trace_matrix"], profile="phi4-mini")
        expected = [(2, 3, 1), (2, 3, 2), (2, 3, 3), (2, 3, 4), (2, 3, 5),
                    (16, 16, 16), (32, 32, 63), (32, 32, 64), (32, 32, 65),
                    (1, 128, 256), (128, 1, 256), (16, 128, 64), (128, 16, 64),
                    (64, 64, 64), (128, 128, 128)]
        self.assertEqual(len(cases), 15)
        for case, shape in zip(cases, expected):
            with self.subTest(shape=shape):
                values, arguments, macros = self.make_contract(case.configuration)
                self.assertEqual(values, ["phi4-mini", "/tmp/matrix trace", "n"])
                self.assertEqual(arguments, ["/tmp/matrix trace"] + [str(value) for value in shape])
                self.assertEqual(macros["CONFIG_LLM_P32_MAC_WORKLOAD"], "1")
                self.assertNotIn("CONFIG_MATRIX_GEMM_P32_BENCHMARK", macros)

    def test_old_modes_keep_fixture_and_synthetic_contract(self):
        cases = self.cases(["protocol", "mac_fixture", "dot_fixture", "matrix"])
        self.assertEqual([case.name for case in cases[:3]], ["protocol", "mac_fixture", "dot_fixture"])
        self.assertEqual(len(cases), 18)
        self.assertEqual(cases[0].configuration, ["CONFIG_PVU_PROTOCOL_REGRESSION=y"])
        values, arguments, macros = self.make_contract(cases[1].configuration)
        self.assertEqual(arguments, [str(runner.ROOT / "test_src/qwen3-p32-fixture"), "1", "3", "2"])
        self.assertEqual(cases[1].input_class, "fixture")
        self.assertEqual(cases[3].input_class, "synthetic")
        self.assertEqual(macros["CONFIG_LLM_P32_MAC_WORKLOAD"], "1")


class TraceTestCase(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.trace = self.root / "trace"
        self.trace.mkdir()
        self.output = self.root / "results"
        self.metadata = {
            "format_version": 2, "profile": "qwen3-0.6b",
            "linear_module_scope": "all-decoder-linear", "model": "/models/Qwen3-0.6B",
            "modules": [{"name": "self_attn.q_proj", "artifact_prefix": "000_q_proj",
                         "input_shape": [1, 1], "weight_shape": [1, 1],
                         "output_shape": [1, 1], "dtype": "float32-le", "has_bias": False}],
            "add_operations": [{"name": "add.000", "artifact_prefix": "000_add",
                                "shape": [1, 1], "dtype": "float32-le"}],
        }
        for name in ("000_q_proj.input", "000_q_proj.weight", "000_q_proj.output",
                     "000_add.lhs", "000_add.rhs", "000_add.output"):
            (self.trace / (name + ".f32")).write_bytes(b"\x00\x00\x80\x3f")
        self.write_metadata()

    def write_metadata(self):
        (self.trace / "metadata.json").write_text(json.dumps(self.metadata))

    def manifest(self, roots=None):
        self.assertTrue(callable(getattr(runner, "ensure_phase_input_manifest", None)),
                        "real trace stages require an immutable phase input manifest")
        return runner.ensure_phase_input_manifest(
            self.output, "real-phase", "qwen3-0.6b", roots or {"direct": self.trace})


class LongKConfigurationTests(TraceTestCase):
    def setUp(self):
        super().setUp()
        self.metadata["linear_module_scope"] = "explicit-subset"
        self.metadata.pop("add_operations")
        self.module = self.metadata["modules"][0]
        self.module.update(input_shape=[4, 12], weight_shape=[4, 12], output_shape=[4, 4])
        for name, elements in (("input", 48), ("weight", 48), ("output", 16)):
            (self.trace / f"000_q_proj.{name}.f32").write_bytes(b"\x00\x00\x80\x3f" * elements)
        self.write_metadata()

    def cases(self):
        return runner.build_cases(["trace_long_k"], profile="qwen3-0.6b", matrix_trace_root=self.trace)

    def test_long_k_uses_full_projection_width_and_preceding_tail_in_makefile(self):
        cases = self.cases()
        self.assertEqual([case.name for case in cases], ["trace_long_K11", "trace_long_K12"])
        for case, k in zip(cases, ("11", "12")):
            values, arguments, macros = ConfigurationTests.make_contract(self, case.configuration)
            self.assertEqual(values, ["qwen3-0.6b", str(self.trace), "n"])
            self.assertEqual(arguments, [str(self.trace), "4", "4", k])
            self.assertEqual(macros["CONFIG_LLM_P32_MAC_WORKLOAD"], "1")
            self.assertNotIn("CONFIG_MATRIX_GEMM_P32_BENCHMARK", macros)
            self.assertEqual(case.trace_key, "matrix")
            self.assertEqual(case.input_class, "real-model-trace")

    def test_long_k_rejects_invalid_dimensions(self):
        for shape in ([12], [1, 4, 12], [3, 12], [4, 1], [4, 0], [4, "12"], [4, True]):
            with self.subTest(input_shape=shape):
                self.module["input_shape"] = shape
                self.write_metadata()
                with self.assertRaisesRegex(ValueError, "dimension|input_shape|K"):
                    self.cases()

    def test_long_k_requires_selected_matrix_trace_and_matching_profile(self):
        with self.assertRaisesRegex(ValueError, "matrix-trace-root"):
            runner.build_cases(["trace_long_k"])
        self.metadata["profile"] = "phi4-mini"
        self.write_metadata()
        with self.assertRaisesRegex(ValueError, "profile"):
            self.cases()


class InputIdentityTests(TraceTestCase):
    def test_manifest_records_source_metadata_and_tensor_hashes_once(self):
        sidecar = self.trace / "reference-provenance.json"
        sidecar.write_text('{"original_compute_dtype":"torch.bfloat16"}')
        path, digest = self.manifest()
        data = json.loads(path.read_text())
        self.assertEqual(data["profile"], "qwen3-0.6b")
        trace = data["traces"]["direct"]
        self.assertEqual(trace["source"], "/models/Qwen3-0.6B")
        self.assertEqual(trace["metadata"], self.metadata)
        self.assertEqual(trace["files"]["000_q_proj.input.f32"],
                         "e00e5eb9444182f352323374ef4e08ebcb784725fdd4fd612d7730540b3e0c8c")
        self.assertEqual(trace["files"]["reference-provenance.json"], runner.sha256(sidecar))
        before = path.stat().st_mtime_ns
        self.assertEqual(self.manifest(), (path, digest))
        self.assertEqual(path.stat().st_mtime_ns, before)

    def test_wrong_profile_is_rejected_before_creating_a_phase(self):
        self.metadata["profile"] = "phi4-mini"
        self.write_metadata()
        with self.assertRaisesRegex(ValueError, "profile"):
            self.manifest()
        self.assertFalse(self.output.exists())

    def test_missing_profile_and_fixture_source_cannot_be_labeled_real(self):
        del self.metadata["profile"]
        self.write_metadata()
        with self.assertRaisesRegex(ValueError, "profile"):
            self.manifest()
        self.metadata["profile"] = "qwen3-0.6b"
        self.metadata["model"] = "fixture"
        self.write_metadata()
        with self.assertRaisesRegex(ValueError, "fixture|real"):
            self.manifest()

    def test_direct_trace_requires_all_linear_and_captured_add(self):
        self.metadata["linear_module_scope"] = "explicit-subset"
        self.write_metadata()
        with self.assertRaisesRegex(ValueError, "all-decoder-linear"):
            self.manifest()
        self.metadata["linear_module_scope"] = "all-decoder-linear"
        self.metadata["add_operations"] = []
        self.write_metadata()
        with self.assertRaisesRegex(ValueError, "Add|add_operations"):
            self.manifest()

    def test_matrix_trace_requires_one_attention_projection(self):
        with self.assertRaisesRegex(ValueError, "explicit-subset"):
            self.manifest({"matrix": self.trace})
        self.metadata["linear_module_scope"] = "explicit-subset"
        self.write_metadata()
        path, _ = self.manifest({"matrix": self.trace})
        self.assertEqual(json.loads(path.read_text())["traces"]["matrix"]["scope"],
                         "single-attention-projection")

    def test_missing_tensor_is_rejected(self):
        (self.trace / "000_q_proj.weight.f32").unlink()
        with self.assertRaisesRegex(ValueError, "000_q_proj.weight.f32"):
            self.manifest()

    def test_changed_tensor_metadata_or_provenance_rejects_phase_reuse(self):
        for filename in ("000_q_proj.input.f32", "metadata.json", "reference-provenance.json"):
            with self.subTest(filename=filename):
                self.output = self.root / filename.replace(".", "-")
                sidecar = self.trace / "reference-provenance.json"
                sidecar.write_text('{}')
                path, _ = self.manifest()
                preserved = path.read_bytes()
                target = self.trace / filename
                original = target.read_bytes()
                if filename == "metadata.json":
                    self.metadata["prompt"] = "changed prompt"
                    self.write_metadata()
                else:
                    target.write_bytes(original + b"changed")
                with self.assertRaisesRegex(ValueError, "inputs changed|new phase"):
                    self.manifest()
                self.assertEqual(path.read_bytes(), preserved)
                target.write_bytes(original)

    def test_old_phase_without_manifest_is_preserved_and_rejected_for_new_traces(self):
        self.output.mkdir()
        old = self.output / "real-phase-runs.json"
        old.write_text('[{"case":"protocol","exit_code":1}]')
        with self.assertRaisesRegex(ValueError, "new phase|manifest"):
            self.manifest()
        self.assertEqual(json.loads(old.read_text())[0]["exit_code"], 1)


class ReferenceIdentityTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.reference = self.root / "SoftPosit"
        for name in ("source/nested", "build/Linux-x86_64-GCC"):
            (self.reference / name).mkdir(parents=True)
        for name in ("source/p32_add.c", "source/nested/softposit.h",
                     "build/Linux-x86_64-GCC/platform.h"):
            (self.reference / name).write_text("original reference input\n")
        self.output = self.root / "results"

    def manifest(self):
        self.assertTrue(callable(getattr(runner, "ensure_phase_reference_manifest", None)),
                        "every phase requires immutable reference source identity")
        return runner.ensure_phase_reference_manifest(self.output, "phase", self.reference)

    def test_reference_manifest_captures_source_headers_platform_and_marker(self):
        marker = {"status": "locally corrected; not pristine"}
        (self.reference / "dfpvu-reference.json").write_text(json.dumps(marker))
        path, digest = self.manifest()
        data = json.loads(path.read_text())
        self.assertEqual(data["softposit_root"], str(self.reference.resolve()))
        self.assertIsNone(data["git_revision"])
        self.assertEqual(data["marker"], marker)
        self.assertEqual(set(data["files"]), {"source/p32_add.c", "source/nested/softposit.h",
                         "build/Linux-x86_64-GCC/platform.h", "dfpvu-reference.json"})
        before = path.stat().st_mtime_ns
        self.assertEqual(self.manifest(), (path, digest))
        self.assertEqual(path.stat().st_mtime_ns, before)

    def test_reference_change_is_rejected_without_rewriting_manifest(self):
        for name in ("source/p32_add.c", "source/nested/softposit.h",
                     "build/Linux-x86_64-GCC/platform.h", "dfpvu-reference.json"):
            with self.subTest(name=name):
                self.output = self.root / name.replace("/", "-")
                marker = self.reference / "dfpvu-reference.json"
                marker.write_text('{}')
                path, _ = self.manifest()
                preserved = path.read_bytes()
                target = self.reference / name
                original = target.read_bytes()
                target.write_bytes(b'{"changed": true}' if target.suffix == '.json' else b'changed')
                with self.assertRaisesRegex(ValueError, "reference.*changed|new phase"):
                    self.manifest()
                self.assertEqual(path.read_bytes(), preserved)
                target.write_bytes(original)

    def test_parent_git_revision_is_never_used_for_reference_copy(self):
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)
        subprocess.run(["git", "-C", str(self.root), "-c", "user.name=Test", "-c",
                        "user.email=test@example.invalid", "commit", "-q", "--allow-empty", "-m", "test"],
                       check=True)
        path, _ = self.manifest()
        self.assertIsNone(json.loads(path.read_text())["git_revision"])

    def test_reference_own_git_revision_is_recorded(self):
        subprocess.run(["git", "init", "-q", str(self.reference)], check=True)
        subprocess.run(["git", "-C", str(self.reference), "-c", "user.name=Test", "-c",
                        "user.email=test@example.invalid", "commit", "-q", "--allow-empty", "-m", "test"],
                       check=True)
        expected = subprocess.check_output(["git", "-C", str(self.reference), "rev-parse", "HEAD"],
                                           text=True).strip()
        path, _ = self.manifest()
        self.assertEqual(json.loads(path.read_text())["git_revision"], expected)


class RunnerPreservationTests(TraceTestCase):
    def setUp(self):
        super().setUp()
        self.repository = self.root / "repository"
        for name in ("csrc", "src", "vsrc", "test_src"):
            (self.repository / name).mkdir(parents=True)
        (self.repository / "vsrc/PvuTop.sv").write_text("original rtl")
        (self.repository / "makefile").write_text("# no hardware builds in this test\n")
        (self.repository / ".config").write_text("user config preserved\n")
        tool_prefix = self.root / "tools"
        (tool_prefix / "include").mkdir(parents=True)
        (tool_prefix / "include/verilated_std.sv").write_text("test tool layout")
        self.verilator = tool_prefix / "bin/verilator"
        self.reference = self.root / "softposit"
        (self.reference / "source").mkdir(parents=True)
        (self.reference / "source/p32_add.c").write_text("test reference input")
        (self.reference / "build/Linux-x86_64-GCC").mkdir(parents=True)
        (self.reference / "build/Linux-x86_64-GCC/platform.h").write_text("test platform input")
        self.argv = ["--phase", "real-phase", "--output", str(self.output),
                     "--softposit-root", str(self.root / "softposit"),
                     "--verilator", str(self.verilator), "--trace-root", str(self.trace),
                     "--suites", "trace_direct"]

    def execute(self, exit_code=0, argv=None):
        # Replace only the hardware boundary; all snapshot, config, manifest,
        # logging, phase reuse and result recording code runs against real files.
        def command_result(command, **kwargs):
            kwargs["stdout"].write("controlled hardware boundary\n")
            return subprocess.CompletedProcess(command, exit_code)
        with mock.patch.object(runner, "ROOT", self.repository), \
             mock.patch.object(runner.subprocess, "run", side_effect=command_result), \
             redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            return runner.main(self.argv if argv is None else argv)

    def test_rows_and_logs_link_manifest_and_scope_and_resume_preserves_snapshot(self):
        self.assertEqual(self.execute(), 0)
        records_path = self.output / "real-phase-runs.json"
        rows = json.loads(records_path.read_text())
        self.assertEqual(len(rows), 7)
        for row in rows:
            self.assertEqual(row["input_class"], "real-model-trace")
            self.assertEqual(row["scope"], "all-decoder-linear+captured-add")
            self.assertEqual(row["profile"], "qwen3-0.6b")
            self.assertEqual(row["trace_manifest"], "real-phase-inputs.json")
            self.assertEqual(row["trace_manifest_sha256"], runner.sha256(self.output / row["trace_manifest"]))
            log = (self.output / row["log"]).read_text()
            self.assertIn("trace_manifest: real-phase-inputs.json", log)
            self.assertIn("scope: all-decoder-linear+captured-add", log)
        snapshot = self.output / "real-phase-snapshot.json"
        snapshot_bytes, records_bytes = snapshot.read_bytes(), records_path.read_bytes()
        (self.repository / "vsrc/PvuTop.sv").write_text("later rtl")
        self.assertEqual(self.execute(), 0)
        self.assertEqual(snapshot.read_bytes(), snapshot_bytes)
        self.assertEqual(records_path.read_bytes(), records_bytes)
        self.assertEqual((self.output / "local/real-phase/vsrc/PvuTop.sv").read_text(), "original rtl")
        self.assertEqual((self.repository / ".config").read_text(), "user config preserved\n")

    def test_reference_change_blocks_reuse_and_fixture_rows_link_reference(self):
        argv = self.argv[:self.argv.index("--trace-root")] + ["--suites", "mac_fixture"]
        library = self.output / "local/softposit-native/libsoftposit-ref.a"
        library.parent.mkdir(parents=True)
        library.write_bytes(b"controlled compiled archive")
        self.assertEqual(self.execute(argv=argv), 0)
        records = self.output / "real-phase-runs.json"
        row = json.loads(records.read_text())[0]
        self.assertEqual(row["input_class"], "fixture")
        self.assertIn("reference_manifest", row)
        self.assertEqual(row["reference_manifest"], "real-phase-reference.json")
        self.assertEqual(row["reference_manifest_sha256"],
                         runner.sha256(self.output / "real-phase-reference.json"))
        self.assertEqual(row["reference_library_sha256"], runner.sha256(library))
        log = (self.output / row["log"]).read_text()
        self.assertIn("reference_manifest: real-phase-reference.json", log)
        self.assertIn("reference_library_sha256: " + runner.sha256(library), log)
        saved = records.read_bytes()
        (self.reference / "source/p32_add.c").write_text("changed reference input")
        with self.assertRaises(SystemExit) as raised:
            self.execute(argv=argv)
        self.assertEqual(raised.exception.code, 2)
        self.assertEqual(records.read_bytes(), saved)

    def test_long_k_suite_records_matrix_input_manifest(self):
        self.metadata["linear_module_scope"] = "explicit-subset"
        self.metadata["modules"][0].update(input_shape=[4, 12], weight_shape=[4, 12], output_shape=[4, 4])
        self.write_metadata()
        argv = self.argv[:self.argv.index("--trace-root")] + [
            "--matrix-trace-root", str(self.trace), "--suites", "trace_long_k"]
        self.assertEqual(self.execute(argv=argv), 0)
        rows = json.loads((self.output / "real-phase-runs.json").read_text())
        self.assertEqual([row["case"] for row in rows], ["trace_long_K11", "trace_long_K12"])
        manifest = json.loads((self.output / "real-phase-inputs.json").read_text())
        self.assertEqual(set(manifest["traces"]), {"matrix"})
        self.assertTrue(all(row["trace_key"] == "matrix" for row in rows))

    def test_recorded_failure_and_log_are_retained_on_resume(self):
        self.assertEqual(self.execute(exit_code=2), 1)
        records_path = self.output / "real-phase-runs.json"
        first = json.loads(records_path.read_text())[0]
        self.assertEqual(first["exit_code"], 2)
        log = self.output / first["log"]
        saved_log = log.read_bytes()
        self.assertEqual(self.execute(exit_code=2), 1)
        self.assertEqual(json.loads(records_path.read_text())[0], first)
        self.assertEqual(log.read_bytes(), saved_log)

    def test_existing_snapshot_without_local_build_cannot_be_overwritten(self):
        self.output.mkdir()
        snapshot = self.output / "real-phase-snapshot.json"
        snapshot.write_text('{"historic":"snapshot"}')
        argv = self.argv[:self.argv.index("--trace-root")] + ["--suites", "protocol"]
        with self.assertRaises(SystemExit) as raised:
            self.execute(argv=argv)
        self.assertEqual(raised.exception.code, 2)
        self.assertEqual(snapshot.read_text(), '{"historic":"snapshot"}')

    def test_interrupted_case_log_and_config_are_preserved_before_retry(self):
        log = self.output / "logs/real-phase-trace_direct_MAC.txt"
        config = self.output / "configs/real-phase-trace_direct_MAC.config"
        log.parent.mkdir(parents=True)
        config.parent.mkdir(parents=True)
        log.write_text("interrupted failure evidence")
        config.write_text("interrupted configuration")
        self.assertEqual(self.execute(exit_code=2), 1)
        self.assertEqual(log.read_text(), "interrupted failure evidence")
        self.assertEqual(config.read_text(), "interrupted configuration")
        row = json.loads((self.output / "real-phase-runs.json").read_text())[0]
        self.assertNotEqual(self.output / row["log"], log)
        self.assertNotEqual(self.output / row["config"], config)


if __name__ == "__main__":
    unittest.main()
