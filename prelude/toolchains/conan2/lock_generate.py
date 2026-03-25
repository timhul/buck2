#!/usr/bin/env python3
# Copyright (c) Meta Platforms, Inc. and affiliates.
#
# This source code is dual-licensed under either the MIT license found in the
# LICENSE-MIT file in the root directory of this source tree or the Apache
# License, Version 2.0 found in the LICENSE-APACHE file in the root directory
# of this source tree. You may select, at your option, one of the
# above-listed licenses.

"""Generate Buck2 build targets for Conan 2 packages.

Conan 2 lockfiles (v0.5) are flat reference lists — they do NOT contain the
dependency graph or package IDs. This script consumes both:
1. The lockfile — for pinned references with revisions
2. The graph info JSON — from `conan graph info --format=json` for dependency
   relationships AND package IDs

The graph info JSON has this structure:
    {
        "graph": {
            "nodes": {
                "0": { "ref": "conanfile", ... },  // root node
                "1": { "ref": "zlib/1.3.1#rev", "package_id": "abc", "dependencies": {"2": {...}} },
                ...
            }
        }
    }

Each node's "dependencies" is a dict mapping node IDs to info dicts with
keys like "ref", "build", "direct", etc.
"""

import argparse
import json

import conan2_common


def parse_lockfile(lockfile):
    """Parse a Conan 2 lockfile (v0.5) into a set of pinned references.

    Returns a set of normalized reference keys (name/version#revision).
    Lockfile entries may have %timestamp suffixes which are stripped.
    Note: Conan 2 lockfiles do NOT contain package IDs.
    """
    with open(lockfile) as f:
        data = json.load(f)

    version = data.get("version", "")
    assert version == "0.5", "Unsupported Conan lockfile version: {}".format(version)

    refs = set()
    for entry in data.get("requires", []):
        name, version, revision, _, _ = conan2_common.parse_reference(entry)
        ref_key = conan2_common.format_reference(name, version, revision)
        refs.add(ref_key)

    build_refs = set()
    for entry in data.get("build_requires", []):
        name, version, revision, _, _ = conan2_common.parse_reference(entry)
        ref_key = conan2_common.format_reference(name, version, revision)
        build_refs.add(ref_key)

    return refs, build_refs


def parse_graph_info(graph_info_path):
    """Parse the `conan graph info --format=json` output.

    Returns a dict mapping normalized reference keys to package info including
    package_id and dependency relationships.

    The graph JSON structure:
        data["graph"]["nodes"] = {
            "0": {"ref": "conanfile", ...},  # root — skip
            "1": {"ref": "zlib/1.3.1#rev", "package_id": "abc", "dependencies": {...}},
            ...
        }

    Each dependency entry: {"ref": "zlib/1.3.1", "build": false, ...}
    """
    with open(graph_info_path) as f:
        data = json.load(f)

    # nodes is a dict with string keys ("0", "1", ...)
    nodes = data.get("graph", {}).get("nodes", {})

    # First pass: build a map from node_id to ref_key
    node_id_to_ref = {}
    pkgs = {}

    for node_id, node in nodes.items():
        ref = node.get("ref")
        if ref is None or ref == "conanfile":
            continue

        name, version, revision, _, _ = conan2_common.parse_reference(ref)
        ref_key = conan2_common.format_reference(name, version, revision)
        node_id_to_ref[node_id] = ref_key

        pkgs[ref_key] = {
            "name": name,
            "reference": ref_key,
            "package_id": node.get("package_id", ""),
            "requires": [],
            "build_requires": [],
        }

    # Second pass: resolve dependencies using node IDs
    for node_id, node in nodes.items():
        ref = node.get("ref")
        if ref is None or ref == "conanfile":
            continue

        name, version, revision, _, _ = conan2_common.parse_reference(ref)
        ref_key = conan2_common.format_reference(name, version, revision)

        deps = node.get("dependencies", {})
        for dep_node_id, dep_info in deps.items():
            dep_ref_key = node_id_to_ref.get(dep_node_id)
            if dep_ref_key is None:
                continue

            if dep_info.get("build", False):
                pkgs[ref_key]["build_requires"].append(dep_ref_key)
            else:
                pkgs[ref_key]["requires"].append(dep_ref_key)

    return pkgs


def filter_packages(pkgs, lockfile_refs, lockfile_build_refs):
    """Filter packages to only those present in the lockfile.

    Also marks build_requires based on lockfile categorization.
    """
    filtered = {}
    all_locked = lockfile_refs | lockfile_build_refs
    for ref_key, pkg in pkgs.items():
        # Only include packages that are in the lockfile
        if ref_key in all_locked:
            pkg["is_build_require"] = ref_key in lockfile_build_refs
            filtered[ref_key] = pkg
    return filtered


def generate_targets(lockfile_label, pkgs, targets_out):
    """Write Buck2 targets for the packages to targets_out."""
    package_template = """\

conan_package(
    name = {name!r},
    lockfile = {lockfile!r},
    reference = {reference!r},
    package_id = {package_id!r},
    deps = {deps!r},
    build_deps = {build_deps!r},
)
"""
    with open(targets_out, "w") as f:
        for pkg in pkgs.values():
            name = "_package_" + pkg["name"]
            reference = pkg["reference"]
            package_id = pkg["package_id"]
            deps = [
                ":_package_" + pkgs[dep_key]["name"]
                for dep_key in pkg["requires"]
                if dep_key in pkgs
            ]
            build_deps = [
                ":_package_" + pkgs[dep_key]["name"]
                for dep_key in pkg["build_requires"]
                if dep_key in pkgs
            ]
            f.write(
                package_template.format(
                    name=name,
                    lockfile=lockfile_label,
                    reference=reference,
                    package_id=package_id,
                    deps=deps,
                    build_deps=build_deps,
                )
            )


def main():
    parser = argparse.ArgumentParser(
        prog="lock_generate",
        description="Generate Buck2 build targets for Conan 2 packages.",
    )
    parser.add_argument(
        "--lockfile",
        metavar="FILE",
        type=str,
        required=True,
        help="Path to the Conan 2 lock-file.",
    )
    parser.add_argument(
        "--lockfile-label",
        metavar="LABEL",
        type=str,
        required=True,
        help="Buck2 label for the Conan lock-file.",
    )
    parser.add_argument(
        "--graph-info",
        metavar="FILE",
        type=str,
        required=True,
        help="Path to the dependency graph JSON from conan_graph.",
    )
    parser.add_argument(
        "--targets-out",
        metavar="FILE",
        type=str,
        required=True,
        help="Write the generated targets to this file.",
    )
    args = parser.parse_args()

    lockfile_refs, lockfile_build_refs = parse_lockfile(args.lockfile)
    pkgs = parse_graph_info(args.graph_info)
    pkgs = filter_packages(pkgs, lockfile_refs, lockfile_build_refs)
    generate_targets(args.lockfile_label, pkgs, args.targets_out)


if __name__ == "__main__":
    main()
