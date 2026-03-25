#!/usr/bin/env python3
# Copyright (c) Meta Platforms, Inc. and affiliates.
#
# This source code is dual-licensed under either the MIT license found in the
# LICENSE-MIT file in the root directory of this source tree or the Apache
# License, Version 2.0 found in the LICENSE-APACHE file in the root directory
# of this source tree. You may select, at your option, one of the
# above-listed licenses.

"""Compute the Conan 2 dependency graph and output it as JSON.

This is a new step required by the Conan 2 integration because Conan 2
lockfiles (v0.5) are flat lists that do NOT encode the dependency graph
between packages. We use `conan graph info --format=json` to obtain the
full dependency tree with inter-package relationships.

The output JSON is consumed by lock_generate.py to produce Buck2 targets
with correct dependency ordering.
"""

import argparse
import subprocess

import conan2_common


def conan_graph_info(conan, profile, conanfile, lockfile, user_home, graph_out, trace_log):
    env = conan2_common.conan_env(user_home=user_home)

    args = ["graph", "info"]
    args.extend(["--profile", profile])
    args.extend(conan2_common.conan_conf_args())
    args.extend(["--lockfile", lockfile])
    args.extend(["--format=json"])
    args.append(conanfile)

    result = subprocess.check_output(
        [conan] + args,
        env=env,
        text=True,
    )

    with open(graph_out, "w") as f:
        f.write(result)

    # Write placeholder trace file
    conan2_common.write_placeholder_trace(trace_log)


def main():
    parser = argparse.ArgumentParser(
        prog="conan2_graph",
        description="Compute the Conan 2 dependency graph.",
    )
    parser.add_argument(
        "--conan",
        metavar="FILE",
        type=str,
        required=True,
        help="Path to the Conan 2 executable.",
    )
    parser.add_argument(
        "--conan-init",
        metavar="PATH",
        type=str,
        required=True,
        help="Path to the base Conan user-home.",
    )
    parser.add_argument(
        "--profile",
        metavar="FILE",
        type=str,
        required=True,
        help="Path to the Conan profile.",
    )
    parser.add_argument(
        "--user-home",
        metavar="PATH",
        type=str,
        required=True,
        help="Path to the Conan home directory.",
    )
    parser.add_argument(
        "--trace-file",
        metavar="PATH",
        type=str,
        required=True,
        help="Write a placeholder trace log to this file.",
    )
    parser.add_argument(
        "--conanfile",
        metavar="FILE",
        type=str,
        required=True,
        help="Path to the Conanfile.",
    )
    parser.add_argument(
        "--lockfile",
        metavar="FILE",
        type=str,
        required=True,
        help="Path to the Conan lock-file.",
    )
    parser.add_argument(
        "--graph-out",
        metavar="FILE",
        type=str,
        required=True,
        help="Write the dependency graph JSON to this file.",
    )
    args = parser.parse_args()

    conan2_common.install_user_home(args.user_home, args.conan_init)

    conan_graph_info(
        args.conan,
        args.profile,
        args.conanfile,
        args.lockfile,
        args.user_home,
        args.graph_out,
        args.trace_file,
    )


if __name__ == "__main__":
    main()
