# Copyright (c) Meta Platforms, Inc. and affiliates.
#
# This source code is dual-licensed under either the MIT license found in the
# LICENSE-MIT file in the root directory of this source tree or the Apache
# License, Version 2.0 found in the LICENSE-APACHE file in the root directory
# of this source tree. You may select, at your option, one of the
# above-listed licenses.

"""Common utilities for the Conan 2 integration.

This module provides shared helper functions for interacting with Conan 2.x,
including reference parsing, cache path resolution, environment setup, and
cache directory management for Buck2 build actions.

Conan 2 differences from Conan 1:
- References: name/version#revision (no @user/channel)
- Cache: content-addressable under $CONAN_HOME/p/<hash>/
- Env: CONAN_HOME instead of CONAN_USER_HOME
- Revisions: always enabled (mandatory)
- No CONAN_TRACE_FILE, CONAN_CPU_COUNT, CONAN_NON_INTERACTIVE, etc.
"""

import json
import os
import shutil
import subprocess


def _none(s):
    if not s or s == "_":
        return None
    else:
        return s


def parse_reference(ref):
    """Parse a Conan 2 package reference.

    Conan 2 references take the shape:
        name/version#revision
        name/version#revision%timestamp
        name/version#revision:package_id#package_revision

    Lockfile entries may include a %timestamp suffix after the revision.

    Conan 1 legacy references (name/version@user/channel#revision) are also
    handled gracefully for backward compatibility, but user/channel are ignored.

    Returns (name, version, revision, package_id, package_revision).
    """
    name = None
    version = None
    revision = None
    package_id = None
    package_revision = None

    # Split off package_id part if present (ref:pkg_id#pkg_rev)
    if ":" in ref:
        ref, pkg_part = ref.split(":", 1)
        if "#" in pkg_part:
            package_id, package_revision = pkg_part.split("#", 1)
            # Strip %timestamp from package_revision if present
            if "%" in package_revision:
                package_revision = package_revision.split("%", 1)[0]
        else:
            package_id = pkg_part
            # Strip %timestamp from package_id if present
            if "%" in package_id:
                package_id = package_id.split("%", 1)[0]

    # Strip legacy @user/channel if present (Conan 1 compat)
    if "@" in ref:
        ref = ref.split("@", 1)[0]

    # Split revision
    if "#" in ref:
        ref, revision = ref.split("#", 1)
        # Strip %timestamp from revision if present (lockfile format)
        if "%" in revision:
            revision = revision.split("%", 1)[0]

    # Split name/version
    if "/" in ref:
        name, version = ref.split("/", 1)
    else:
        name = ref

    return (
        _none(name),
        _none(version),
        _none(revision),
        _none(package_id),
        _none(package_revision),
    )


def format_reference(name, version, revision=None):
    """Format a Conan 2 recipe reference string."""
    ref = "{}/{}".format(name, version)
    if revision:
        ref += "#{}".format(revision)
    return ref


def format_package_reference(name, version, revision, package_id, package_revision=None):
    """Format a Conan 2 full package reference string."""
    ref = format_reference(name, version, revision)
    ref += ":{}".format(package_id)
    if package_revision:
        ref += "#{}".format(package_revision)
    return ref


# --- Cache path helpers ---
# Conan 2 uses a content-addressable cache. Paths cannot be constructed
# from the reference alone; we must query Conan or copy entire cache trees.


def get_cache_path(conan, reference, env=None):
    """Query the filesystem path of a package in Conan 2's cache.

    Uses `conan cache path <reference>` to discover the actual location.
    Returns the path as a string.
    """
    result = subprocess.check_output(
        [conan, "cache", "path", reference],
        env=env or {},
        text=True,
    ).strip()
    return result


def cache_save(conan, references, output_path, env=None):
    """Export cache entries to a portable .tgz archive.

    Uses `conan cache save <refs> --file=<output>`.
    """
    args = ["cache", "save"]
    args.extend(references)
    args.extend(["--file", output_path])
    run_conan(conan, *args, env=env)


def cache_restore(conan, archive_path, env=None):
    """Import cache entries from a .tgz archive.

    Uses `conan cache restore <archive>`.
    """
    run_conan(conan, "cache", "restore", archive_path, env=env)


# --- Directory operations ---


def _copytree(src, dst):
    """Recursively copy the source directory tree to the destination.

    Copies symbolic links and ignores dangling symbolic links.
    """
    shutil.copytree(src, dst, symlinks=True, ignore_dangling_symlinks=True)


def install_user_home(user_home, base_user_home):
    """Copy the given base user-home to the current user-home."""
    _copytree(base_user_home, user_home)


def extract_package_from_cache(conan, reference, output, env=None):
    """Copy a package directory out of the Conan 2 cache.

    Uses `conan cache path` to locate the package, then copies it to output.
    """
    cache_path = get_cache_path(conan, reference, env=env)
    _copytree(cache_path, output)


def save_and_restore_references(conan, references, target_env, source_env=None):
    """Transfer cache entries between two Conan homes via save/restore.

    This is the reliable way to copy packages between isolated Buck2 action
    caches, since Conan 2's content-addressable layout makes direct path
    construction impossible.

    Uses a temporary .tgz archive.
    """
    import tempfile

    with tempfile.NamedTemporaryFile(suffix=".tgz", delete=False) as tmp:
        tmp_path = tmp.name
    try:
        cache_save(conan, references, tmp_path, env=source_env)
        cache_restore(conan, tmp_path, env=target_env)
    finally:
        os.unlink(tmp_path)


# --- Environment ---


def conan_env(user_home=None):
    """Generate environment variables needed to invoke Conan 2.

    Conan 2 uses CONAN_HOME instead of CONAN_USER_HOME.
    Most Conan 1 env vars have been removed; configuration is done via
    --conf CLI flags or profile [conf] sections instead.
    """
    env = dict(os.environ)

    if user_home is not None:
        env["CONAN_HOME"] = os.path.abspath(user_home)

    return env


def conan_conf_args():
    """Return common --conf CLI arguments for Conan 2 invocations.

    Replaces the old environment variable approach:
    - CONAN_CPU_COUNT=1        -> tools.build:jobs=1
    - CONAN_NON_INTERACTIVE=1  -> core:non_interactive=True
    - CONAN_PRINT_RUN_COMMANDS -> tools.build:verbosity=verbose
    """
    return [
        "--conf", "tools.build:jobs=1",
        "--conf", "core:non_interactive=True",
    ]


# --- Conan invocation ---


def run_conan(conan, *args, env=None):
    """Run a Conan 2 command, raising on non-zero exit."""
    return subprocess.check_call([conan] + list(args), env=env or {})


def run_conan_output(conan, *args, env=None):
    """Run a Conan 2 command and capture stdout."""
    return subprocess.check_output(
        [conan] + list(args),
        env=env or {},
        text=True,
    )


def run_conan_json(conan, *args, env=None):
    """Run a Conan 2 command with --format=json and parse the output."""
    output = run_conan_output(conan, *args, "--format=json", env=env)
    return json.loads(output)


def write_placeholder_trace(trace_file):
    """Write a placeholder trace file.

    Conan 2 removed CONAN_TRACE_FILE support. Buck2 rules declare trace.log
    as an output artifact, so we write an empty file to satisfy the constraint.
    """
    with open(trace_file, "w") as f:
        f.write("")
