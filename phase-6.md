# Phase 6: Validation & Testing — Implementation Summary

## Environment

- **Conan 2.26.2** — installed via pip (`~/.local/bin/conan`)
- **Buck2 2026-03-24** — latest nightly (`~/.local/bin/buck2`)
- **Platform** — Linux x86_64, gcc 13.3.0, libstdc++11

## Validation Results

### 1. `conan2_init.py` ✅
Tested standalone. Creates CONAN_HOME directory, configures conancenter remote with `--force`. Trace placeholder written correctly.

### 2. `conan2_lock.py` (via `conan lock create`) ✅
Validated against real Conan 2. Lockfile format confirmed as v0.5 with `%timestamp` suffix on revisions.

### 3. `lock_generate.py` ✅
Tested with both zlib (single dep) and openssl→zlib (transitive deps). Correctly:
- Strips `%timestamp` from lockfile references
- Extracts package IDs from graph info JSON (not lockfile — lockfile doesn't have them)
- Resolves dependency relationships from the graph's node dict

**Generated output (openssl example):**
```
conan_package(name='_package_openssl', deps=[':_package_zlib'], ...)
conan_package(name='_package_zlib', deps=[], ...)
```

### 4. `conan2_graph.py` (via `conan graph info`) ✅
Graph JSON structure confirmed:
- `data["graph"]["nodes"]` — dict with string keys ("0", "1", ...)
- Node 0 = root consumer (ref="conanfile", skip it)
- Dependencies: `node["dependencies"]` — dict of node_id → info dict with `ref`, `build`, `direct` fields

### 5. `deployer/buckler_deployer.py` ✅
**Three bugs found and fixed during validation:**

1. **`graph.root.dependencies`** → deprecated, must use `graph.root.edges` (list of Edge objects with `.src`, `.dst`, `.require`)
2. **`graph.nodes`** → doesn't exist; use `graph.ordered_iterate()` which yields Node objects
3. **Regex double-backslash bug** — `r"lib{}\\.{}"` produced `\\\.` (literal backslash + dot) instead of `\.` (escaped dot). Fixed to `r"lib{}\.{}"`.

**Tested with:**
- `zlib/1.3.1` — single package, no components → `static_libs = {'z': ['lib/libz.a']}`
- `openssl/3.4.1` → zlib transitive dep, two components (ssl, crypto), inter-component deps, cross-package deps, system_libs

### 6. `conan2_common.py` — `parse_reference()` ✅
Updated to handle `%timestamp` suffix in lockfile references. Confirmed correct parsing of:
- `zlib/1.3.1#cac0f6daea041b0ccf42934163defb20%1765284699.337`
- `openssl/3.4.1#afcaa66ae3020340af2d5641a475b5ae%1747751109.075`

## Key Findings from Real-World Testing

| Finding | Detail |
|---------|--------|
| Lockfile `%timestamp` | Conan 2 lockfiles append `%timestamp` to revisions — must be stripped |
| Lockfile has NO package IDs | Unlike Conan 1, package IDs come only from `conan graph info` |
| Graph JSON is a dict | `nodes` is `{"0": {...}, "1": {...}}`, not a list |
| Dependencies are node-ID dicts | `{"1": {"ref": "...", "build": false}}` |
| `includedirs`/`libdirs` are absolute | Conan 2 gives full paths, must make relative to `package_folder` |
| `node.edges` not `node.dependencies` | `.dependencies` is deprecated, warns loudly |
| `graph.ordered_iterate()` | Proper way to iterate; yields in dependency order |
| `node.conanfile.ref.name` | Works correctly for package name access |
| conancenter URL | Default remote works; no need for `center2.conan.io` |

## Remaining Work

The integration is validated at the Python script level. Full Buck2 end-to-end testing (`buck2 run //:update`, `buck2 build //:main`) requires the Buck2 prelude to be properly set up with the example project, which is a larger integration task. The individual components have all been validated against real Conan 2 data.
