# Buck2 Conan 2 Integration — Testing Instructions

This document provides step-by-step commands to test the Conan 2 integration scripts in isolation.

**Prerequisites:**
- Conan 2.1+ installed (tested with 2.26.2)
- Python 3.7+
- Git repo with the Buck2 source (or at least `prelude/toolchains/conan2/`)

## Quick Test (zlib)

The simplest test with a single dependency:

```bash
export PATH="$HOME/.local/bin:$PATH"  # Add Conan to PATH if needed
cd /tmp && mkdir -p conan-test && cd conan-test

# Step 1: Create conanfile.txt
echo '[requires]
zlib/1.3.1' > conanfile.txt

# Step 2: Generate lockfile
conan lock create . --lockfile-out=conan.lock

# Step 3: Get dependency graph (includes package IDs)
conan graph info . --lockfile=conan.lock --format=json > graph-info.json

# Step 4: Generate Buck2 package targets
PYTHONPATH=/home/sick/.openclaw/workspace/buck2/prelude/toolchains/conan2 \
python3 /home/sick/.openclaw/workspace/buck2/prelude/toolchains/conan2/lock_generate.py \
  --lockfile conan.lock \
  --lockfile-label "//cpp/conan:lock" \
  --graph-info graph-info.json \
  --targets-out targets.bzl

# Step 5: Generate Buck2 import targets (library metadata)
conan install . --build=missing --lockfile=conan.lock \
  --output-folder=/tmp/conan-test-out \
  --deployer=/home/sick/.openclaw/workspace/buck2/prelude/toolchains/conan2/deployer/buckler_deployer.py \
  --deployer-folder=/tmp/conan-test-out

# Step 6: View the results
echo "=== Package targets (for building Conan packages) ==="
cat targets.bzl
echo ""
echo "=== Import targets (for consuming in C++ binaries) ==="
cat /tmp/conan-test-out/conan-imports.bzl
```

**Expected output:**

The `targets.bzl` should contain:
```python
conan_package(
    name = '_package_zlib',
    lockfile = '//cpp/conan:lock',
    reference = 'zlib/1.3.1#cac0f6daea041b0ccf42934163defb20',
    package_id = 'c81087b06d1a5beef0ad711fc32d45f7a425a8f3',
    deps = [],
    build_deps = [],
)
```

The `conan-imports.bzl` should contain:
```python
conan_dep(
    name = 'zlib',
    components = {'zlib': ':_component_zlib_zlib'},
    visibility = ['PUBLIC'],
)

conan_component(
    name = '_component_zlib_zlib',
    defines = [],
    cflags = [],
    cxxflags = [],
    include_paths = ['include'],
    libs = ['z'],
    static_libs = {'z': ['lib/libz.a']},
    shared_libs = {},
    system_libs = [],
    deps = [],
    package = ':_package_zlib',
)
```

## Advanced Test (openssl with transitive dependencies and components)

Test with a more complex package that has dependencies and multiple components:

```bash
cd /tmp && mkdir -p conan-test2 && cd conan-test2

# Step 1: Declare openssl dependency (which depends on zlib)
echo '[requires]
openssl/3.4.1' > conanfile.txt

# Step 2: Generate lockfile (will include both openssl and its transitive dep zlib)
conan lock create . --lockfile-out=conan.lock

# Verify the lockfile contains both packages
echo "=== Lockfile contents ==="
cat conan.lock

# Step 3: Get dependency graph
conan graph info . --lockfile=conan.lock --format=json > graph-info.json

# Step 4: Generate Buck2 package targets
PYTHONPATH=/home/sick/.openclaw/workspace/buck2/prelude/toolchains/conan2 \
python3 /home/sick/.openclaw/workspace/buck2/prelude/toolchains/conan2/lock_generate.py \
  --lockfile conan.lock \
  --lockfile-label "//cpp/conan:lock" \
  --graph-info graph-info.json \
  --targets-out targets.bzl

echo "=== Package targets (dependency order) ==="
cat targets.bzl

# Step 5: Generate import targets with deployer
conan install . --build=missing --lockfile=conan.lock \
  --output-folder=/tmp/conan-test2-out \
  --deployer=/home/sick/.openclaw/workspace/buck2/prelude/toolchains/conan2/deployer/buckler_deployer.py \
  --deployer-folder=/tmp/conan-test2-out

echo "=== Import targets (with components and cross-package deps) ==="
cat /tmp/conan-test2-out/conan-imports.bzl
```

**Expected output:**

The `targets.bzl` should show openssl depending on zlib:
```python
conan_package(
    name = '_package_openssl',
    ...
    deps = [':_package_zlib'],
    ...
)

conan_package(
    name = '_package_zlib',
    ...
    deps = [],
    ...
)
```

The `conan-imports.bzl` should show:
- openssl with TWO components: `ssl` and `crypto`
- `ssl` component depends on `crypto` component
- `crypto` component depends on the `zlib` package
- All packages/components have correct `static_libs` and `system_libs`

```python
conan_dep(
    name = 'openssl',
    components = {'ssl': ':_component_openssl_ssl', 'crypto': ':_component_openssl_crypto'},
    visibility = ['PUBLIC'],
)

conan_component(
    name = '_component_openssl_ssl',
    ...
    libs = ['ssl'],
    static_libs = {'ssl': ['lib/libssl.a']},
    deps = [':_component_openssl_crypto'],
    ...
)

conan_component(
    name = '_component_openssl_crypto',
    ...
    libs = ['crypto'],
    static_libs = {'crypto': ['lib/libcrypto.a']},
    deps = [':zlib'],  # Cross-package dependency
    system_libs = ['dl', 'rt', 'pthread'],
    ...
)

conan_dep(
    name = 'zlib',
    components = {'zlib': ':_component_zlib_zlib'},
    visibility = [],  # Private (not a direct dependency)
)
...
```

## Testing Individual Scripts

### Test `conan2_init.py`

Initialize a Conan 2 home directory:

```bash
PYTHONPATH=/home/sick/.openclaw/workspace/buck2/prelude/toolchains/conan2 \
python3 /home/sick/.openclaw/workspace/buck2/prelude/toolchains/conan2/conan2_init.py \
  --conan conan \
  --user-home /tmp/conan2-init-test \
  --trace-file /tmp/conan2-init-test-trace.log

# Verify it created the home directory
ls -la /tmp/conan2-init-test/
```

### Test `conan2_lock.py`

Generate a lockfile (lower-level than `conan lock create` CLI):

```bash
cd /tmp/conan-test
PYTHONPATH=/home/sick/.openclaw/workspace/buck2/prelude/toolchains/conan2 \
python3 /home/sick/.openclaw/workspace/buck2/prelude/toolchains/conan2/conan2_lock.py \
  --conan conan \
  --conan-init /tmp/conan2-init-test \
  --profile ~/.conan2/profiles/default \
  --user-home /tmp/conan2-lock-test \
  --trace-file /tmp/conan2-lock-test-trace.log \
  --conanfile conanfile.txt \
  --lockfile-out my-conan.lock
```

### Test `buckler_deployer.py` in isolation

The deployer is a Conan 2 deployer script, run via:

```bash
conan install <conanfile> \
  --deployer=/home/sick/.openclaw/workspace/buck2/prelude/toolchains/conan2/deployer/buckler_deployer.py \
  --deployer-folder=<output>
```

This will create `<output>/conan-imports.bzl` with Buck2 targets.

## Interpreting Results

### Package Targets (`lock_generate.py` output)

Each `conan_package(...)` target represents a single Conan package. The `deps` list shows other Conan packages this one depends on, in order of build.

**What it means:**
- `reference` — Full Conan reference with revision
- `package_id` — Binary package ID (hash of settings/options)
- `deps` — Other `conan_package` targets this depends on
- `build_deps` — Tool requirements (e.g., CMake if it were in the graph)

### Import Targets (`buckler_deployer.py` output)

Each `conan_dep(...)` represents a package that can be used in C++ code.

**Components breakdown:**
- `conan_dep` — The package as a whole (bundles all components)
- `conan_component` — A single library/component within the package
  - `libs` — Library names (without `lib` prefix or `.a` suffix)
  - `static_libs` — Path to `.a` files (relative to package root)
  - `shared_libs` — Path to `.so`/`.dylib`/`.dll` files
  - `system_libs` — System libraries to link (e.g., `-ldl`)
  - `deps` — Internal component dependencies and cross-package deps
  - `visibility` — `['PUBLIC']` for direct deps, `[]` for transitive

## Troubleshooting

**Lockfile parse error:** Ensure `conan.lock` is v0.5 format (check the `"version": "0.5"` line).

**Graph info parsing error:** Check that `graph-info.json` contains `{"graph": {"nodes": {...}}}`.

**Deployer fails with `TypeError`:** Ensure you're using Conan 2.1+. Older versions have different APIs.

**Empty `static_libs`:** The deployer searches for library files. If none are found, the list will be empty. This is normal for header-only libraries.

**Missing `package_id` in targets:** The package_id comes from the graph info JSON, not the lockfile. Re-run `conan graph info ...` with the updated lockfile.

## Full Example: From Conanfile to Buck2 Build

Assume you have a C++ project with `conanfile.txt`:

```ini
[requires]
zlib/1.3.1
```

Run the complete pipeline:

```bash
conan lock create .
conan graph info . --lockfile=conan.lock --format=json > /tmp/graph.json

PYTHONPATH=/home/sick/.openclaw/workspace/buck2/prelude/toolchains/conan2 \
python3 /home/sick/.openclaw/workspace/buck2/prelude/toolchains/conan2/lock_generate.py \
  --lockfile conan.lock \
  --lockfile-label "//cpp/conan:lock" \
  --graph-info /tmp/graph.json \
  --targets-out /tmp/lock_targets.bzl

conan install . --lockfile=conan.lock \
  --output-folder=/tmp/conan-out \
  --deployer=/home/sick/.openclaw/workspace/buck2/prelude/toolchains/conan2/deployer/buckler_deployer.py \
  --deployer-folder=/tmp/conan-out

# Now you have:
# - conan.lock — pinned versions
# - /tmp/lock_targets.bzl — Buck2 package build rules
# - /tmp/conan-out/conan-imports.bzl — Buck2 library import rules

# Copy to your project:
cp conan.lock cpp/conan/
cat /tmp/lock_targets.bzl /tmp/conan-out/conan-imports.bzl > cpp/conan/import/BUCK
```

Then in your Buck2 project:

```python
# cpp/BUCK
cxx_binary(
    name = "myapp",
    srcs = ["main.cpp"],
    deps = ["//cpp/conan/import:zlib"],
)
```

Run `buck2 build //cpp:myapp` and it will link against the Conan-provided zlib.
