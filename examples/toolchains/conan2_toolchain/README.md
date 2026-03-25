# Conan 2 Toolchain Example

This example demonstrates how to use the Buck2 Conan 2 integration to manage
third-party C/C++ dependencies.

## Prerequisites

- [Buck2](https://buck2.build/) installed
- [Conan 2](https://docs.conan.io/2/) installed (minimum version 2.1+)
- A C/C++ toolchain (gcc, clang, or MSVC)

Verify your Conan version:

```bash
$ conan --version
Conan version 2.x.y
```

## Quick Start

1. **Update import targets** (generates lockfile and Buck2 targets):

   ```bash
   $ buck2 run //cpp/conan:update
   ```

2. **Build the example binary**:

   ```bash
   $ buck2 build //cpp/conan:main
   ```

3. **Run the example**:

   ```bash
   $ buck2 run //cpp/conan:main
   395248644
   ```

4. **Run the test**:

   ```bash
   $ buck2 build //cpp/conan:check_main
   ```

## How It Works

The integration follows a multi-step pipeline:

1. **`conan_lock`** — Runs `conan lock create` to generate a lockfile
   (`conan.lock`) from `conanfile.txt`. This pins all transitive dependency
   versions.

2. **`conan_graph`** — Runs `conan graph info --format=json` to compute the
   full dependency graph. This step is necessary because Conan 2 lockfiles
   (v0.5) are flat lists that don't encode inter-package dependencies.

3. **`lock_generate`** — Parses both the lockfile and graph JSON to generate
   Buck2 `conan_package` targets with correct dependency ordering.

4. **`conan_generate`** — Runs `conan install` with the Buckler deployer to
   generate Buck2 import targets (`conan_component`, `conan_dep`) that expose
   package headers and libraries.

5. **`conan_update`** — Combines the outputs and writes them next to the
   `conanfile.txt` as checked-in files (`conan.lock` and `import/BUCK`).

## Differences from Conan 1 Example

| Aspect | Conan 1 | Conan 2 |
|--------|---------|---------|
| Import path | `@prelude//toolchains/conan:defs.bzl` | `@prelude//toolchains/conan2:defs.bzl` |
| Profile section | `[env]` | `[buildenv]` (automatic) |
| Compiler libcxx | `libstdc++` | `libstdc++11` (recommended) |
| New step | — | `conan_graph` (dependency graph resolution) |
| Generator | `BucklerGenerator` (class-based) | `buckler_deployer.py` (deployer script) |
| Component flags | `cppflags` | `cxxflags` |
| zlib version | `1.2.13` | `1.3.1` |
| `compiler_cppstd` | Not available | Optional attribute |

## File Structure

```
conan2_toolchain/
├── .buckconfig           # Cell configuration
├── .buckroot             # Repository root marker
├── README.md             # This file
├── test_utils.bzl        # Test helper macros
├── toolchains/
│   └── BUCK              # Conan toolchain, profiles, and system toolchains
└── cpp/
    └── conan/
        ├── BUCK          # Conan lock/graph/generate/update rules + binary
        ├── conanfile.txt # Conan 2 dependency declarations
        ├── main.cpp      # Example C++ source using zlib
        └── import/
            └── BUCK      # Generated import targets (from `buck2 run :update`)
```
