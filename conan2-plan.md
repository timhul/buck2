# Buck2 Conan 2 Integration — Implementation Plan

## Executive Summary

The existing Buck2 Conan integration (`prelude/toolchains/conan/`) targets Conan 1.61.x exclusively. Conan 2.x introduced breaking changes across CLI commands, lockfile format, profile format, cache layout, and the generator/extension API. This plan details a **Conan 2-only** new integration path alongside the existing Conan 1 code, with a clear deprecation path for Conan 1.

**Recommendation:** Support Conan 2 only in the new code path. Conan 1 reached end-of-life; maintaining dual support adds significant complexity for diminishing returns. The existing Conan 1 files remain untouched for users who need them during transition.

---

## Breaking Changes: Conan 1 → Conan 2

| Area | Conan 1 | Conan 2 | Impact |
|------|---------|---------|--------|
| **Lockfile format** | v0.4, `graph_lock` field with node graph | v0.5+, flat `requires`/`build_requires` lists, `packages` dict | `lock_generate.py` — complete rewrite of parser |
| **Profile `[env]`** | `[env]` section | `[env]` removed; use `[buildenv]` | `defs.bzl` `_conan_profile_impl` |
| **CLI: lock create** | `conan lock create --lockfile-out` | `conan lock create --lockfile-out` (mostly compatible but output format differs) | `conan_lock.py` |
| **CLI: install** | `conan install --install-folder --output-folder --manifests --json` | `conan install --output-folder --deployer` (no `--install-folder`, no `--manifests`, `--json` changed) | `conan_package.py`, `conan_generate.py` |
| **CLI: remote** | `conan remote add -f <name> <url>` | `conan remote add <name> <url>` (no `-f` force flag; use `--force`) | `conan_init.py` |
| **Cache layout** | `~/.conan/data/<name>/<ver>/<user>/<channel>/package/<pkg_id>` | `~/.conan2/p/<hash>/p/` (content-addressable, no user/channel path) | `conan_common.py` — all path functions |
| **User home env var** | `CONAN_USER_HOME` | `CONAN_HOME` | `conan_common.py` `conan_env()` |
| **Trace file env var** | `CONAN_TRACE_FILE` | Removed; use `--core:tools.build:verbosity=verbose` or hook | `conan_common.py` `conan_env()` |
| **Other env vars** | `CONAN_CPU_COUNT`, `CONAN_NON_INTERACTIVE`, `CONAN_PRINT_RUN_COMMANDS`, `CONAN_USER_HOME_SHORT` | `core.net.retry` via conf, `tools.build:jobs`, `core:non_interactive` via CLI `--confirm` or conf | `conan_common.py` `conan_env()` |
| **Generator API** | `from conans.model import Generator` class-based | `from conan.tools.files` + deploy API or custom command; `conan install --deployer=...` | `buckler/conanfile.py` — complete rewrite |
| **Package references** | `name/version@user/channel#revision` | `name/version#revision` (user/channel removed) | `conan_common.py` `parse_reference()` |
| **Revisions** | Optional (`CONAN_REVISIONS_ENABLED=1`) | Always enabled, mandatory | Simplifies revision handling |

---

## Architecture Decision

### Strategy: Parallel `conan2/` directory

Create a new `prelude/toolchains/conan2/` directory with fresh implementations. This avoids polluting the existing Conan 1 code and provides a clean migration path.

```
prelude/toolchains/conan/     ← existing Conan 1 (untouched)
prelude/toolchains/conan2/    ← new Conan 2 implementation
├── BUCK
├── defs.bzl
├── conan2_common.py
├── conan2_init.py
├── conan2_lock.py
├── conan2_package.py
├── conan2_generate.py
├── conan2_update.py
├── conan2_package_extract.py
├── lock_generate.py
└── deployer/
    └── buckler_deployer.py
```

---

## Phase 1: Core Infrastructure

### 1.1 `conan2_common.py` — Rewrite utility layer

**Changes from `conan_common.py`:**

- **`parse_reference(ref)`** — Simplify. Conan 2 references are `name/version#revision` (no `@user/channel`). Still parse legacy format gracefully but don't require user/channel.

- **Cache path functions** — Complete rewrite. Conan 2 uses a content-addressable cache:
  ```
  $CONAN_HOME/p/<hash>/e/   (export: recipe)
  $CONAN_HOME/p/<hash>/p/   (package: binaries)
  ```
  Instead of hardcoded path construction, we need to query the cache via `conan cache path <ref>` to discover package locations.

- **`conan_env()`** — Update environment variables:
  - `CONAN_USER_HOME` → `CONAN_HOME`
  - Remove `CONAN_TRACE_FILE` (no longer supported)
  - Remove `CONAN_CPU_COUNT` → use `tools.build:jobs=1` via `--conf`
  - Remove `CONAN_NON_INTERACTIVE` → pass `--confirm` flag instead
  - Remove `CONAN_PRINT_RUN_COMMANDS` → use `tools.build:verbosity=verbose` via `--conf`
  - Remove `CONAN_USER_HOME_SHORT` (Windows short paths no longer relevant)

- **`install_user_home()`** — Keep as-is (copy directory tree). The concept still applies; only the env var and internal structure changed.

- **`install_generator()`** — Remove. Conan 2 uses deployers, not the old generator plugin system.

- **`install_reference()` / `extract_reference()` / `extract_package()`** — Rewrite to work with Conan 2's content-addressable cache. Instead of constructing paths from name/version/user/channel, parse `conan cache path` output or read the cache's `db/` SQLite database. Alternatively, use `conan cache save` / `conan cache restore` for portable cache transfer.

- **`run_conan()`** — Add a variant that captures stdout/stderr for parsing JSON output.

### 1.2 `conan2_init.py` — Fix initialization

**Changes from `conan_init.py`:**

- The Conan 2 `conan remote add` doesn't use `-f`; use `--force` instead.
- Conan 2 auto-creates the home directory on first command. However, Buck2 expects the output directory to exist. **Explicitly `mkdir`** the `user_home` directory after running the remote command.
- The trace file is no longer auto-generated. **Write a placeholder** to satisfy Buck2's output tracking.
- ConanCenter remote URL changed: `https://center.conan.io` → may need `https://center2.conan.io` or is auto-configured.

```python
def conan_init(conan, user_home, trace_log):
    env = conan2_common.conan_env(user_home=user_home)
    
    # Conan 2 auto-creates home, but we ensure it exists for Buck2
    os.makedirs(user_home, exist_ok=True)
    
    remotes = [("conancenter", "https://center2.conan.io")]
    for name, url in remotes:
        conan2_common.run_conan(conan, "remote", "add", "--force", name, url, env=env)
    
    # Write placeholder trace (Conan 2 doesn't support CONAN_TRACE_FILE)
    with open(trace_log, "w") as f:
        f.write("")
```

### 1.3 `defs.bzl` — Profile format fix

**In `_conan_profile_impl`:**

Replace:
```python
content.append("[env]")
```
With:
```python
content.append("[buildenv]")
```

The `[env]` section was deprecated in Conan 2. All tool environment variables must go under `[buildenv]`. The variable syntax also changes — Conan 2 uses:
```ini
[buildenv]
CC={{ os.path.join(profile_dir, "CC") }}
```
But the `$PROFILE_DIR` substitution used by the existing code should still work if we test carefully. May need to switch to absolute paths or Conan 2's `{{ profile_dir }}` Jinja syntax.

**Also in `_conan_profile_impl`:**
- Remove any `user`/`channel` related settings if present in future expansions.
- Consider adding `compiler.cppstd` which Conan 2 emphasizes more strongly.

---

## Phase 2: Lockfile Handling

### 2.1 `conan2_lock.py` — Updated lock creation

**Changes from `conan_lock.py`:**

CLI differences:
- Conan 1: `conan lock create --profile <p> --build missing --lockfile <lf> --lockfile-out <out> <conanfile>`
- Conan 2: `conan lock create --profile <p> --build=missing --lockfile-out <out> <conanfile>`
  - Note: `--lockfile` for input lockfile is still supported
  - `--build missing` → `--build=missing` (both forms may work, but use `=` for safety)

The lock file will be created as JSON format v0.5 (Conan 2). Same pattern: run conan, produce lockfile, write trace placeholder.

### 2.2 `lock_generate.py` — Complete lockfile parser rewrite

This is the **most critical change**. The Conan 2 lockfile format is fundamentally different.

**Conan 1 lockfile (v0.4):**
```json
{
  "version": "0.4",
  "graph_lock": {
    "nodes": {
      "0": { ... },  // root
      "1": { "ref": "zlib/1.2.13@...", "package_id": "abc123", "requires": ["2"], ... },
      "2": { ... }
    }
  }
}
```

**Conan 2 lockfile (v0.5):**
```json
{
  "version": "0.5",
  "requires": [
    "zlib/1.3.1#revision1:package_id1#prev1",
    "openssl/3.2.0#revision2:package_id2#prev2"
  ],
  "build_requires": [
    "cmake/3.27.7#revision3:package_id3#prev3"
  ],
  "python_requires": []
}
```

**New parser:**
```python
def parse_lockfile(lockfile):
    with open(lockfile) as f:
        data = json.load(f)
    
    version = data.get("version", "")
    assert version == "0.5", f"Unsupported lockfile version: {version}"
    
    pkgs = {}
    for i, entry in enumerate(data.get("requires", []), start=1):
        # Format: "name/version#revision:package_id#package_revision"
        ref_part, pkg_part = entry.split(":")
        name = ref_part.split("/")[0]
        package_id = pkg_part.split("#")[0]
        
        pkgs[str(i)] = {
            "name": name,
            "reference": ref_part,
            "package_id": package_id,
            "requires": [],  # Conan 2 lockfile doesn't encode dep graph
            "build_requires": [],
        }
    
    # Build requires
    for i, entry in enumerate(data.get("build_requires", []), start=len(pkgs) + 1):
        ref_part, pkg_part = entry.split(":")
        name = ref_part.split("/")[0]
        package_id = pkg_part.split("#")[0]
        
        pkgs[str(i)] = {
            "name": name,
            "reference": ref_part,
            "package_id": package_id,
            "requires": [],
            "build_requires": [],
            "is_build_require": True,
        }
    
    return pkgs
```

**Critical issue:** Conan 2 lockfiles are **flat lists** — they don't encode the dependency graph between packages. The Conan 1 integration relied on `requires` fields in each node to build the Buck2 dependency graph.

**Solution options:**
1. **Use `conan graph info --format=json`** to obtain the full dependency graph, then cross-reference with the lockfile for pinned versions. This produces a rich JSON with dependency relationships.
2. **Use `conan graph info --format=dot`** for a DOT graph representation.
3. **Parse `conanfile.txt` requires and recursively resolve** via Conan CLI.

**Recommended: Option 1.** Add a new step between lock creation and target generation that runs `conan graph info --lockfile <lockfile> --format=json <conanfile>` and parses the dependency graph from the output. This gives us:
- Package references with revisions
- Package IDs
- Direct dependency relationships per node
- Build require vs regular require distinction

This means `lock_generate.py` needs a **new input**: the graph info JSON, not just the lockfile.

### 2.3 New: `conan2_graph.py` — Dependency graph resolution

New script to produce the dependency graph:

```python
def conan_graph_info(conan, conanfile, lockfile, profile, user_home, output, trace_log):
    env = conan2_common.conan_env(user_home=user_home)
    args = ["graph", "info"]
    args.extend(["--lockfile", lockfile])
    args.extend(["--profile", profile])
    args.extend(["--format=json"])
    args.append(conanfile)
    
    result = subprocess.check_output([conan] + args, env=env)
    with open(output, "w") as f:
        f.write(result.decode())
```

The graph info JSON contains the full node graph with `dependencies` arrays. The `lock_generate.py` rewrite would consume this JSON instead of (or in addition to) the lockfile.

**New rule in `defs.bzl`:**
```python
conan_graph = rule(
    impl = _conan_graph_impl,
    attrs = {
        "conanfile": attrs.source(),
        "lockfile": attrs.source(),
        ...
    },
)
```

---

## Phase 3: Package Building

### 3.1 `conan2_package.py` — Updated package install

**CLI changes for `conan install`:**

| Conan 1 | Conan 2 |
|---------|---------|
| `--install-folder <path>` | Removed; generators write to `--output-folder` |
| `--output-folder <path>` | `--output-folder <path>` (still works) |
| `--manifests <path>` | Removed entirely |
| `--json <path>` | Changed format; use `--format=json` |
| `--generator BucklerGenerator` | Removed; use `--deployer=<deployer_script>` |
| `<reference>@` | `--requires=<reference>` (for package refs) |

**New install invocation:**
```python
args = ["install"]
args.extend(["--build=missing"])
args.extend(["--lockfile", lockfile])
args.extend(["--output-folder", output_folder])
args.extend(["--format=json"])
args.extend(["--requires", reference])
```

**Cache handling:**
The `install_reference()` / `extract_reference()` / `extract_package()` pattern needs rethinking. Conan 2's cache is content-addressable; we can't just copy directories by name/version/user/channel.

Options:
1. **`conan cache save` / `conan cache restore`** — Export/import cache entries as `.tgz` files. This is the portable way.
2. **`conan cache path <ref>`** — Query the actual filesystem path, then copy.

**Recommended: Option 2** for individual packages (faster, no tar overhead), with `conan cache save` as a fallback for portability.

```python
def get_cache_path(conan, reference, env):
    """Get the filesystem path to a package in Conan 2's cache."""
    result = subprocess.check_output(
        [conan, "cache", "path", reference],
        env=env, text=True
    ).strip()
    return result
```

### 3.2 `verify_build_and_cached_deps()`

The `--json` output format changed in Conan 2. The `installed` array structure is different. Need to check the actual Conan 2 `--format=json` output and adapt the verification logic accordingly. May need to use `conan list` instead.

---

## Phase 4: Generator / Deployer (Buckler)

### 4.1 `deployer/buckler_deployer.py` — Replace Buckler generator

Conan 2 replaced the `Generator` class API with **deployers** and **custom commands**.

**Conan 1 Buckler** (`buckler/conanfile.py`):
- Subclasses `Generator` from `conans.model`
- Accesses `self.deps_build_info.dependencies` for package metadata
- Iterates `dep_cpp_info` with `.rootpath`, `.include_paths`, `.lib_paths`, `.libs`, etc.

**Conan 2 equivalent** — Use a deployer:

```python
# deployer/buckler_deployer.py
from conan.tools.files import copy
import os

def deploy(graph, output_folder, **kwargs):
    """Conan 2 deployer that generates Buck2 import targets."""
    result = ""
    
    for require, dep in graph.items():
        if dep.context == "host":
            cpp_info = dep.cpp_info
            # Access: cpp_info.includedirs, cpp_info.libdirs, cpp_info.libs,
            #         cpp_info.defines, cpp_info.cflags, cpp_info.cxxflags,
            #         cpp_info.system_libs, cpp_info.components
            # ...generate Buck2 targets...
    
    targets_path = os.path.join(output_folder, "conan-imports.bzl")
    with open(targets_path, "w") as f:
        f.write(result)
```

**Key API differences:**
- `dep_cpp_info.cppflags` → `cpp_info.cxxflags` in Conan 2
- `dep_cpp_info.rootpath` → `dep.package_folder`
- Components accessed via `cpp_info.components` (dict of component name → cpp_info)
- Library discovery logic can remain similar

**Invocation:**
```bash
conan install <conanfile> --deployer=buckler_deployer --output-folder=<path>
```

The deployer file needs to be discoverable by Conan. Options:
1. Place it in the Conan extensions folder (`$CONAN_HOME/extensions/deployers/`)
2. Use a full path: `--deployer=/path/to/buckler_deployer.py`

**Recommended: Option 2** — pass the absolute path, keeping the deployer under Buck2's prelude.

### 4.2 `conan2_generate.py` — Updated generation

Replace `conan_generate.py`:
- Remove `--install-folder`, `--manifests` arguments
- Remove `install_generator()` call (old plugin system)
- Use `--deployer=<path_to_buckler_deployer>` instead of `--generator BucklerGenerator`
- Output collection changes: the deployer writes directly to `output_folder`

---

## Phase 5: Starlark Rules (`defs.bzl`)

### 5.1 New rules and providers

Create `prelude/toolchains/conan2/defs.bzl` with:

- **Same providers** — `ConanInitInfo`, `ConanLockInfo`, `ConanPackageInfo`, `ConanToolchainInfo`, `ConanProfileInfo` (unchanged interface)
- **New provider** — `ConanGraphInfo` for the dependency graph step
- **New rule** — `conan_graph` to run `conan graph info` and produce the dependency graph JSON
- **Updated `conan_profile`** — Use `[buildenv]` instead of `[env]`
- **Updated `conan_lock`** — Same interface, different CLI args internally
- **Updated `lock_generate`** — Takes graph info JSON as additional input
- **Updated `conan_package`** — New CLI args, new cache handling
- **Updated `conan_generate`** — Deployer instead of generator
- **All Python script references** — Point to `conan2/` scripts

### 5.2 Updated user-facing workflow

```python
# toolchains/BUCK
load("@prelude//toolchains/conan2:defs.bzl", "conan_init", "conan_profile", "system_conan_toolchain")

system_conan_toolchain(
    name = "conan",
    conan_path = "conan",  # Must be Conan 2.x
    visibility = ["PUBLIC"],
)

conan_profile(
    name = "conan-profile",
    arch = "x86_64",
    os = "Linux",
    build_type = "Release",
    compiler = "gcc",
    compiler_version = "13",
    compiler_libcxx = "libstdc++11",  # Note: Conan 2 prefers libstdc++11
)

conan_init(
    name = "conan-init",
    profile = ":conan-profile",
    visibility = ["PUBLIC"],
)
```

```python
# project/BUCK
load(
    "@prelude//toolchains/conan2:defs.bzl",
    "conan_generate",
    "conan_graph",
    "conan_lock",
    "conan_update",
    "lock_generate",
)

conan_lock(
    name = "lock",
    conanfile = "conanfile.txt",
)

conan_graph(
    name = "graph",
    conanfile = "conanfile.txt",
    lockfile = ":lock",
)

lock_generate(
    name = "lock-generate",
    lockfile = ":lock",
    graph_info = ":graph",  # NEW: dependency graph input
)

conan_generate(
    name = "conan-generate",
    conanfile = "conanfile.txt",
    lockfile = ":lock",
)

conan_update(
    name = "update",
    lockfile = ":lock",
    lock_generate = ":lock-generate",
    conan_generate = ":conan-generate",
    conanfile = "conanfile.txt",
    lockfile_name = "conan.lock",
    targets_name = "conan/BUCK",
)
```

---

## Phase 6: Example and Testing

### 6.1 Update example

Create `examples/toolchains/conan2_toolchain/` mirroring the existing `conan_toolchain` example but using Conan 2 APIs.

### 6.2 Test matrix

| Test | Description |
|------|-------------|
| Basic single package | `conanfile.txt` with `zlib/1.3.1` |
| Transitive dependencies | Package with transitive deps (e.g., `openssl` → `zlib`) |
| Components | Package with components (e.g., `openssl` has `crypto` and `ssl`) |
| Cross-compilation | Profile targeting different arch |
| Build requires | Packages that are build-time only (e.g., `cmake`) |
| Cache isolation | Verify Buck2-controlled cache doesn't conflict with user's global Conan cache |
| Incremental update | Change `conanfile.txt`, re-run `buck2 run //:update` |

---

## File-by-File Summary

| File | Action | Effort |
|------|--------|--------|
| `prelude/toolchains/conan2/defs.bzl` | New — adapted from conan/defs.bzl | High |
| `prelude/toolchains/conan2/conan2_common.py` | New — rewrite of conan_common.py | High |
| `prelude/toolchains/conan2/conan2_init.py` | New — small changes from conan_init.py | Low |
| `prelude/toolchains/conan2/conan2_lock.py` | New — CLI arg changes | Low |
| `prelude/toolchains/conan2/conan2_graph.py` | New — dependency graph resolution | Medium |
| `prelude/toolchains/conan2/lock_generate.py` | New — complete parser rewrite | High |
| `prelude/toolchains/conan2/conan2_package.py` | New — CLI and cache changes | Medium |
| `prelude/toolchains/conan2/conan2_generate.py` | New — deployer integration | Medium |
| `prelude/toolchains/conan2/conan2_update.py` | New — minimal changes | Low |
| `prelude/toolchains/conan2/conan2_package_extract.py` | New — likely unchanged from original | Low |
| `prelude/toolchains/conan2/deployer/buckler_deployer.py` | New — complete rewrite of buckler | High |
| `prelude/toolchains/conan2/BUCK` | New — register Python scripts as targets | Low |
| `examples/toolchains/conan2_toolchain/` | New — full working example | Medium |
| `prelude/toolchains/conan/defs.bzl` | Add deprecation notice in docstring | Trivial |

---

## Implementation Order

1. **`conan2_common.py`** — Foundation. Everything depends on this.
2. **`conan2_init.py`** + **`defs.bzl` (profile + init rules)** — Get a working Conan 2 home.
3. **`conan2_lock.py`** + **`conan2_graph.py`** + **`lock_generate.py`** — Lockfile + graph.
4. **`deployer/buckler_deployer.py`** + **`conan2_generate.py`** — Package metadata extraction.
5. **`conan2_package.py`** — Individual package building.
6. **`conan2_update.py`** + **`conan2_package_extract.py`** — Glue.
7. **`defs.bzl`** (remaining rules) + **`BUCK`** — Wire it all together.
8. **Example + tests** — Validate end-to-end.

---

## Open Questions

1. **Deployer vs custom command?** Conan 2 also supports custom commands (`conan <custom>`). A deployer is simpler and fits the install workflow better. Custom commands might be needed if we need more control over the output.

2. **Cache portability.** The current Conan 1 approach copies cache directories between Buck2 actions. With Conan 2's content-addressable cache, `conan cache save`/`restore` might be more robust than raw filesystem copies. Needs benchmarking — tar overhead vs. reliability.

3. **Profile Jinja templates.** Conan 2 profiles support Jinja2 templates. The current `$PROFILE_DIR` hack works for Conan 1 but may need adaptation. Test whether Conan 2 respects the same variable substitution or needs `{{ os.path.dirname(profile_path) }}`.

4. **Minimum Conan 2 version.** Target Conan 2.1+ (stable post-2.0 release) to avoid early 2.0.x bugs. Document the minimum version requirement.

5. **`conanfile.py` vs `conanfile.txt`.** Conan 2 still supports both. The integration should work with either, same as Conan 1.
