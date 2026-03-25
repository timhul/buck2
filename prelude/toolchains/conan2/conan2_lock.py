#!/usr/bin/env python3
# Copyright (c) Meta Platforms, Inc. and affiliates.
#
# This source code is dual-licensed under either the MIT license found in the
# LICENSE-MIT file in the root directory of this source tree or the Apache
# License, Version 2.0 found in the LICENSE-APACHE file in the root directory
# of this source tree. You may select, at your option, one of the
# above-listed licenses.

"""Generate a Conan 2 lock-file.

Conan 2 differences from Conan 1:
- `conan lock create` CLI is similar but output format is v0.5
- Uses --conf for non-interactive mode instead of env vars
- CONAN_HOME instead of CONAN_USER_HOME
"""

import argparse

import conan2_common


def conan_lock(conan, profile, conanfile, lockfile_out, lockfile, user_home, trace_log):
    env = conan2_common.conan_env(user_home=user_home)

    args = ["lock", "create"]
    args.extend(["--profile", profile])
    args.extend(conan2_common.conan_conf_args())
    if lockfile:
        args.extend(["--lockfile", lockfile])
    args.extend(["--lockfile-out", lockfile_out])
    args.append(conanfile)

    conan2_common.run_conan(conan, *args, env=env)

    # Write placeholder trace file
    conan2_common.write_placeholder_trace(trace_log)


def main():
    parser = argparse.ArgumentParser(
        prog="conan2_lock",
        description="Generate a Conan 2 lock-file.",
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
        "--lockfile-out",
        metavar="FILE",
        type=str,
        required=True,
        help="Path to the lock-file to generate.",
    )
    parser.add_argument(
        "--lockfile",
        metavar="FILE",
        type=str,
        required=False,
        help="Path to an existing Conan lock-file to base resolution on.",
    )
    args = parser.parse_args()

    conan2_common.install_user_home(args.user_home, args.conan_init)

    conan_lock(
        args.conan,
        args.profile,
        args.conanfile,
        args.lockfile_out,
        args.lockfile,
        args.user_home,
        args.trace_file,
    )


if __name__ == "__main__":
    main()
