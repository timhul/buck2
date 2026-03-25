#!/usr/bin/env python3
# Copyright (c) Meta Platforms, Inc. and affiliates.
#
# This source code is dual-licensed under either the MIT license found in the
# LICENSE-MIT file in the root directory of this source tree or the Apache
# License, Version 2.0 found in the LICENSE-APACHE file in the root directory
# of this source tree. You may select, at your option, one of the
# above-listed licenses.

"""Generate Buck2 imports of Conan 2 built packages.

Conan 2 differences from Conan 1:
- Uses `--deployer=<path>` instead of `--generator BucklerGenerator`
- No `--install-folder` or `--manifests` flags
- No custom generator plugin system; deployers are standalone Python scripts
- Deployer output goes to `--deployer-folder` or `--output-folder`
"""

import argparse
import os
import shutil

import conan2_common


def conan_install_with_deployer(
    conan,
    conanfile,
    lockfile,
    buckler_deployer,
    output_folder,
    user_home,
    install_info,
    trace_log,
):
    env = conan2_common.conan_env(user_home=user_home)

    args = ["install"]
    args.extend(["--build=missing"])
    args.extend(["--lockfile", lockfile])
    args.extend(["--output-folder", output_folder])
    args.extend(conan2_common.conan_conf_args())
    # Use the Buckler deployer to generate Buck2 import targets
    args.extend(["--deployer", os.path.abspath(buckler_deployer)])
    args.extend(["--deployer-folder", output_folder])
    args.append(conanfile)

    conan2_common.run_conan(conan, *args, env=env)

    # Write install info placeholder (Conan 2 --format=json goes to stdout)
    with open(install_info, "w") as f:
        f.write("{}")

    # Write placeholder trace file
    conan2_common.write_placeholder_trace(trace_log)


def extract_generated(output_folder, targets_out):
    """Copy the generated Buck2 import targets file."""
    src = os.path.join(output_folder, "conan-imports.bzl")
    dst = targets_out
    shutil.copy(src, dst)


def main():
    parser = argparse.ArgumentParser(
        prog="conan2_generate",
        description="Generate Buck2 imports of Conan 2 built packages.",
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
        "--buckler-deployer",
        metavar="FILE",
        type=str,
        required=True,
        help="Path to the Buckler deployer script.",
    )
    parser.add_argument(
        "--output-folder",
        metavar="PATH",
        type=str,
        required=True,
        help="Path to the root output folder for generated and built files.",
    )
    parser.add_argument(
        "--user-home",
        metavar="PATH",
        type=str,
        required=True,
        help="Path to the Conan home directory.",
    )
    parser.add_argument(
        "--install-info",
        metavar="PATH",
        type=str,
        required=True,
        help="Write install information JSON file to this location.",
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
        "--targets-out",
        metavar="PATH",
        type=str,
        required=True,
        help="Write the generated targets to this file.",
    )
    args = parser.parse_args()

    conan2_common.install_user_home(args.user_home, args.conan_init)

    os.makedirs(args.output_folder, exist_ok=True)

    conan_install_with_deployer(
        args.conan,
        args.conanfile,
        args.lockfile,
        args.buckler_deployer,
        args.output_folder,
        args.user_home,
        args.install_info,
        args.trace_file,
    )
    extract_generated(args.output_folder, args.targets_out)


if __name__ == "__main__":
    main()
