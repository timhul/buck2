#!/usr/bin/env python3
# Copyright (c) Meta Platforms, Inc. and affiliates.
#
# This source code is dual-licensed under either the MIT license found in the
# LICENSE-MIT file in the root directory of this source tree or the Apache
# License, Version 2.0 found in the LICENSE-APACHE file in the root directory
# of this source tree. You may select, at your option, one of the
# above-listed licenses.

"""Initialize a Conan 2 home directory for use in Buck2 build actions.

Conan 2 differences from Conan 1:
- `conan remote add` uses `--force` instead of `-f`
- CONAN_HOME replaces CONAN_USER_HOME
- The home directory is auto-created by Conan 2, but we ensure it exists
  explicitly for Buck2's output tracking
- CONAN_TRACE_FILE no longer exists; we write a placeholder
"""

import argparse
import os

import conan2_common


def conan_init(conan, user_home, trace_log):
    env = conan2_common.conan_env(user_home=user_home)

    # Ensure the user home directory exists.
    # Conan 2 auto-creates it, but Buck2 requires declared outputs to exist
    # before the action completes. We create it preemptively.
    os.makedirs(user_home, exist_ok=True)

    # Configure remotes.
    # Conan 2 ships with conancenter pre-configured by default, but in an
    # isolated home (fresh directory) it may not be present. We add it
    # explicitly with --force to ensure idempotency.
    # TODO[AH] Allow users to define additional remotes.
    remotes = [
        ("conancenter", "https://center2.conan.io", True),
    ]

    for name, url, verify_ssl in remotes:
        args = ["remote", "add", "--force", name, url]
        if not verify_ssl:
            args.append("--insecure")
        conan2_common.run_conan(conan, *args, env=env)

    # Write placeholder trace file (Conan 2 doesn't support CONAN_TRACE_FILE).
    conan2_common.write_placeholder_trace(trace_log)


def main():
    parser = argparse.ArgumentParser(
        prog="conan2_init",
        description="Initialise a Conan 2 home directory.",
    )
    parser.add_argument(
        "--conan",
        metavar="FILE",
        type=str,
        required=True,
        help="Path to the Conan 2 executable.",
    )
    parser.add_argument(
        "--user-home",
        metavar="PATH",
        type=str,
        required=True,
        help="Path to the Conan home directory (CONAN_HOME).",
    )
    parser.add_argument(
        "--trace-file",
        metavar="PATH",
        type=str,
        required=True,
        help="Write a placeholder trace log to this file.",
    )
    args = parser.parse_args()

    conan_init(args.conan, args.user_home, args.trace_file)


if __name__ == "__main__":
    main()
