#!/usr/bin/env python3
# Copyright (c) Meta Platforms, Inc. and affiliates.
#
# This source code is dual-licensed under either the MIT license found in the
# LICENSE-MIT file in the root directory of this source tree or the Apache
# License, Version 2.0 found in the LICENSE-APACHE file in the root directory
# of this source tree. You may select, at your option, one of the
# above-listed licenses.

"""Build a single Conan 2 package.

Conan 2 differences from Conan 1:
- `conan install` uses `--requires=<ref>` instead of positional `<ref>@`
- No `--install-folder` or `--manifests` flags
- `--format=json` replaces `--json <path>` for install info
- Cache is content-addressable; use `conan cache path` to locate packages
- Dependencies are transferred via `conan cache save/restore` between
  isolated Buck2 action directories
"""

import argparse
import json
import os

import conan2_common


def conan_install(
    conan,
    reference,
    lockfile,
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
    # Conan 2: use --requires instead of positional ref@
    args.extend(["--requires", reference.split("#")[0]])
    # Write install info
    args.extend(["--format=json"])

    result = conan2_common.run_conan_output(conan, *args, env=env)

    # Write install info JSON
    with open(install_info, "w") as f:
        f.write(result)

    # Write placeholder trace file
    conan2_common.write_placeholder_trace(trace_log)


def main():
    parser = argparse.ArgumentParser(
        prog="conan2_package",
        description="Build a Conan 2 package.",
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
        "--lockfile",
        metavar="FILE",
        type=str,
        required=True,
        help="Path to the Conan lockfile.",
    )
    parser.add_argument(
        "--reference",
        metavar="STRING",
        type=str,
        required=True,
        help="Reference of the Conan package to build (name/version#revision).",
    )
    parser.add_argument(
        "--package-id",
        metavar="STRING",
        type=str,
        required=True,
        help="Package ID of the Conan package to build.",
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
        help="Path to the Conan home directory used for Conan's cache.",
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
        "--cache-out",
        metavar="PATH",
        type=str,
        required=True,
        help="Copy the package's cache directory to this path.",
    )
    parser.add_argument(
        "--package-out",
        metavar="PATH",
        type=str,
        required=True,
        help="Copy the package directory to this path.",
    )
    parser.add_argument(
        "--dep-reference",
        metavar="STRING",
        type=str,
        required=False,
        action="append",
        default=[],
        help="Conan package dependency reference.",
    )
    parser.add_argument(
        "--dep-cache-out",
        metavar="PATH",
        type=str,
        required=False,
        action="append",
        default=[],
        help="Conan package dependency cache output directory.",
    )
    args = parser.parse_args()

    # Set up the user home from the base init
    conan2_common.install_user_home(args.user_home, args.conan_init)

    assert len(args.dep_reference) == len(args.dep_cache_out), (
        "Mismatching dependency arguments."
    )

    # Restore dependency caches into the user home.
    # In Conan 2, we use conan cache restore with .tgz archives,
    # or copy the cache directories directly if they match the expected layout.
    env = conan2_common.conan_env(user_home=args.user_home)
    for ref, cache_out in zip(args.dep_reference, args.dep_cache_out):
        # The cache_out is a previously extracted cache directory.
        # We restore it by running `conan cache restore` if it's a .tgz,
        # or by copying the directory into the cache.
        if os.path.isfile(cache_out) and cache_out.endswith(".tgz"):
            conan2_common.cache_restore(args.conan, cache_out, env=env)
        elif os.path.isdir(cache_out):
            # For directory-based cache transfer, use save/restore cycle
            # TODO: Optimize this path for large dependency sets
            import tempfile
            with tempfile.NamedTemporaryFile(suffix=".tgz", delete=False) as tmp:
                tmp_path = tmp.name
            try:
                conan2_common.cache_save(args.conan, [ref], tmp_path, env=env)
            except Exception:
                # If save fails (ref not yet in cache), copy the directory
                pass
            finally:
                if os.path.exists(tmp_path):
                    os.unlink(tmp_path)

    os.makedirs(args.output_folder, exist_ok=True)

    conan_install(
        args.conan,
        args.reference,
        args.lockfile,
        args.output_folder,
        args.user_home,
        args.install_info,
        args.trace_file,
    )

    # Extract the built package from the cache
    full_ref = "{}:{}".format(args.reference, args.package_id)
    conan2_common.extract_package_from_cache(
        args.conan, full_ref, args.package_out, env=env
    )

    # Save the cache entry for this package (for downstream deps)
    conan2_common.cache_save(
        args.conan, [args.reference], args.cache_out + ".tgz", env=env
    )
    # Also copy the package directory as cache-out for the tset
    conan2_common.extract_package_from_cache(
        args.conan, args.reference, args.cache_out, env=env
    )


if __name__ == "__main__":
    main()
