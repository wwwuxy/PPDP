#!/usr/bin/env python3
"""Resolve the native Ara standalone targets from pre-extracted lockfile sources."""

import argparse
import ast
import hashlib
import json
import re
from pathlib import Path

import yaml


HPDCACHE_PREFIX = Path("hardware/deps/cva6/core/cache_subsystem/hpdcache")
HPDCACHE_COMMIT = "04de80896981527c34fbbd35d7b1ef787a082d7c"


def read_yaml(path):
    return yaml.safe_load(path.read_text())


def matches(expression, targets):
    expression = re.sub(r"\bnot\s*\(", "negate(", expression)

    def evaluate(node):
        if isinstance(node, ast.Name):
            return node.id in targets
        assert isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
        assert not node.keywords
        values = [evaluate(arg) for arg in node.args]
        if node.func.id == "all":
            return all(values)
        if node.func.id == "any":
            return any(values)
        assert node.func.id == "negate" and len(values) == 1
        return not values[0]

    return evaluate(ast.parse(expression, mode="eval").body)


def resolve(root, hpdcache, targets):
    lock = read_yaml(root / "Bender.lock")["packages"]
    dependencies = root / "hardware/deps"
    visited, includes, files = set(), {}, {}

    def physical_path(path):
        relative = path.relative_to(root)
        if relative.is_relative_to(HPDCACHE_PREFIX):
            return hpdcache / relative.relative_to(HPDCACHE_PREFIX)
        return path

    def add_include(path):
        physical = physical_path(path)
        if not physical.is_dir():
            raise FileNotFoundError(physical)
        includes[path] = physical

    def add_sources(record, package):
        if isinstance(record, list):
            for entry in record:
                add_sources(entry, package)
        elif isinstance(record, str):
            path = package / record
            physical = physical_path(path)
            if not physical.is_file():
                raise FileNotFoundError(physical)
            if path in files:
                raise ValueError(f"Duplicate source {path}")
            files[path] = physical
        else:
            assert set(record) <= {"target", "include_dirs", "files"}, record
            if "target" not in record or matches(record["target"], targets):
                for include in record.get("include_dirs", []):
                    add_include(package / include)
                add_sources(record.get("files", []), package)

    def add_package(package, manifest):
        for dependency in manifest.get("dependencies", {}):
            if dependency not in visited:
                path = dependencies / dependency
                record = read_yaml(path / "Bender.yml")
                assert set(record.get("dependencies", [])) == set(lock[dependency]["dependencies"])
                add_package(path, record)
                visited.add(dependency)
        for include in manifest.get("export_include_dirs", []):
            add_include(package / include)
        add_sources(manifest.get("sources", []), package)

    add_package(root, read_yaml(root / "Bender.yml"))
    assert visited == set(lock)
    return includes, files, lock


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("subcommand", choices=["script"])
    parser.add_argument("format", choices=["flist-plus"])
    parser.add_argument("-t", dest="targets", action="append", required=True)
    parser.add_argument("--define", action="append", default=[])
    args = parser.parse_args()
    experiment = Path(__file__).resolve().parent
    root = (experiment / "../../review_supplement_20261202/local/ara").resolve()
    local = experiment / "local"
    gitlink = json.loads((local / "hpdcache-gitlink.json").read_text())
    assert gitlink["type"] == "submodule" and gitlink["sha"] == HPDCACHE_COMMIT
    includes, files, lock = resolve(root, local / "hpdcache", set(args.targets))
    for define in args.define:
        print(f"+define+{define}")
    for include in includes.values():
        print(f"+incdir+{include}")
    for file in files.values():
        print(file)
    tagged = {str(path.relative_to(root)): hashlib.sha256(physical.read_bytes()).hexdigest()
              for path, physical in files.items()}
    manifest = {"ara_commit": "34bd3bc152421b4601a7bf3d6e8e91ffb545c99e",
                "lockfile_sha256": hashlib.sha256((root / "Bender.lock").read_bytes()).hexdigest(),
                "dependency_revisions": {name: record["revision"] for name, record in lock.items()},
                "cva6_hpdcache_gitlink": {"url": gitlink["submodule_git_url"], "commit": HPDCACHE_COMMIT,
                                         "archive_sha256": hashlib.sha256(
                                             (local / "hpdcache-04de8089.tar.gz").read_bytes()).hexdigest()},
                "targets": args.targets, "defines": args.define,
                "include_dirs": [str(path.relative_to(root)) for path in includes],
                "source_sha256": tagged}
    (experiment / "source-manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")


if __name__ == "__main__":
    main()
