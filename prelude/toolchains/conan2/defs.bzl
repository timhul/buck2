# Copyright (c) Meta Platforms, Inc. and affiliates.
#
# This source code is dual-licensed under either the MIT license found in the
# LICENSE-MIT file in the root directory of this source tree or the Apache
# License, Version 2.0 found in the LICENSE-APACHE file in the root directory
# of this source tree. You may select, at your option, one of the
# above-listed licenses.

"""Conan 2 C/C++ Package Manager Toolchain.

Provides a toolchain and rules to use the [Conan 2 package manager][conan] to
manage and install third-party C/C++ dependencies.

This module targets **Conan 2.x only** (minimum 2.1+). For Conan 1.x, use
`@prelude//toolchains/conan:defs.bzl` instead.

[conan]: https://docs.conan.io/2/

## Usage

### Toolchain

First define a Conan toolchain, profile, and user-home in the top-level
package of the `toolchains` cell, i.e. `toolchains//:`. For example:

```
load("@prelude//toolchains/conan2:defs.bzl", "conan_init", "conan_profile", "system_conan_toolchain")

system_conan_toolchain(
    name = "conan",
    conan_path = "conan",
    visibility = ["PUBLIC"],
)

conan_profile(
    name = "conan-profile",
    arch = "x86_64",
    os = "Linux",
    build_type = "Release",
    compiler = "gcc",
    compiler_version = "13",
    compiler_libcxx = "libstdc++11",
)

conan_init(
    name = "conan-init",
    profile = ":conan-profile",
    visibility = ["PUBLIC"],
)
```

### Packages

Define your project dependencies in a `conanfile.txt`:

```
[requires]
zlib/1.3.1
```

Then define targets to generate and update the Conan integration targets:

```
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
    visibility = ["//cpp/conan/import:"],
)

conan_graph(
    name = "graph",
    conanfile = "conanfile.txt",
    lockfile = ":lock",
)

lock_generate(
    name = "lock-generate",
    lockfile = ":lock",
    graph_info = ":graph",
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

On first use or whenever you change a Conan dependency:

```
$ buck2 run //:update
```

### Example

See `examples/toolchains/conan2_toolchain` for a full working example.

## Key Differences from Conan 1 Integration

- Profile uses `[buildenv]` instead of `[env]`
- Lockfile format v0.5 (flat list) — requires `conan_graph` step for deps
- `conan install` uses `--deployer` instead of `--generator`
- Cache is content-addressable (`conan cache path` / `conan cache save`)
- References: `name/version#revision` (no @user/channel)
- `CONAN_HOME` instead of `CONAN_USER_HOME`
"""

load("@prelude//:prelude.bzl", "native")
load("@prelude//cxx:cxx_toolchain_types.bzl", "CxxToolchainInfo")
load("@prelude//utils:utils.bzl", "flatten")

# --- Providers ---

ConanInitInfo = provider(fields = ["profile", "user_home"])
ConanGraphInfo = provider(fields = ["graph_json"])
ConanLockInfo = provider(fields = ["lockfile"])
ConanPackageInfo = provider(fields = ["reference", "package_id", "cache_out", "package_out", "cache_tset"])
ConanProfileInfo = provider(fields = ["config", "inputs"])
ConanToolchainInfo = provider(fields = ["conan"])

# --- Transitive set for package cache dependencies ---

def _project_conan_package_dep(value: (str, Artifact)) -> cmd_args:
    """Generate dependency flags for conan2_package.py"""
    return cmd_args(["--dep-reference", value[0], "--dep-cache-out", value[1]])

ConanPackageCacheTSet = transitive_set(
    args_projections = {
        "dep-flags": _project_conan_package_dep,
    },
)

# --- Package extract rule ---

def _conan_package_extract_impl(ctx: AnalysisContext) -> list[Provider]:
    conan_package_extract = ctx.attrs._conan_package_extract[RunInfo]

    cmd = cmd_args([conan_package_extract])
    sub_targets = {}

    for filename in ctx.attrs.files:
        output = ctx.actions.declare_output(filename, has_content_based_path = False)
        cmd.add(["--file-from", filename, "--file-to", output.as_output()])
        if filename in sub_targets:
            fail("File-name collision: " + filename)
        sub_targets[filename] = [DefaultInfo(default_outputs = [output])]

    i = 0
    for dirname in ctx.attrs.directories:
        prefix = str(i) + "/"
        i += 1
        output = ctx.actions.declare_output(prefix + dirname, has_content_based_path = False)
        cmd.add(["--directory-from", dirname, "--directory-to", output.as_output()])
        if dirname in sub_targets:
            fail("Directory-name collision: " + dirname)
        sub_targets[dirname] = [DefaultInfo(default_outputs = [output])]

    cmd.add(["--package", ctx.attrs.package[ConanPackageInfo].package_out])
    ctx.actions.run(cmd, category = "conan_extract")

    return [DefaultInfo(default_outputs = [], sub_targets = sub_targets)]

_conan_package_extract = rule(
    impl = _conan_package_extract_impl,
    attrs = {
        "directories": attrs.list(attrs.string(), doc = "Directories to extract from the package."),
        "files": attrs.list(attrs.string(), doc = "Files to extract from the package."),
        "package": attrs.dep(providers = [ConanPackageInfo], doc = "The Conan package directory to extract files from."),
        "_conan_package_extract": attrs.dep(providers = [RunInfo], default = "prelude//toolchains/conan2:conan2_package_extract"),
    },
    doc = "Extract files and directories from Conan package directory.",
)

# --- Component and dependency macros ---

def conan_component(
        name: str,
        defines: list[str],
        cflags: list[str],
        cxxflags: list[str],
        include_paths: list[str],
        libs: list[str],
        static_libs: dict[str, list[str]],
        shared_libs: dict[str, list[str]],
        system_libs: list[str],
        deps: list[str],
        package: str):
    """Import a Conan package component.

    Note: Conan 2 uses `cxxflags` instead of Conan 1's `cppflags`.
    """

    extract_name = name + "_extract"
    extract_tpl = ":" + extract_name + "[{}]"
    extract_include_paths = [extract_tpl.format(p) for p in include_paths]
    extract_shared_libs = {name: [extract_tpl.format(lib) for lib in libs] for name, libs in shared_libs.items()}
    extract_static_libs = {name: [extract_tpl.format(lib) for lib in libs] for name, libs in static_libs.items()}

    _conan_package_extract(
        name = extract_name,
        package = package,
        files = flatten(static_libs.values() + shared_libs.values()),
        directories = include_paths,
    )

    if len(libs) == 0:
        native.prebuilt_cxx_library(
            name = name,
            exported_deps = deps,
            header_dirs = extract_include_paths,
            exported_preprocessor_flags = ["-D" + d for d in defines],
            exported_lang_preprocessor_flags = {
                "c": cflags,
                "cxx": cxxflags,
            },
            exported_post_linker_flags = ["-l" + lib for lib in system_libs],
        )
    elif len(libs) == 1:
        lib = libs[0]
        shared_lib = extract_shared_libs[lib][0] if lib in shared_libs else None
        static_lib = extract_static_libs[lib][0] if lib in static_libs else None
        native.prebuilt_cxx_library(
            name = name,
            exported_deps = deps,
            header_dirs = extract_include_paths,
            exported_preprocessor_flags = ["-D" + d for d in defines],
            exported_lang_preprocessor_flags = {
                "c": cflags,
                "cxx": cxxflags,
            },
            exported_post_linker_flags = ["-l" + lib for lib in system_libs],
            shared_lib = shared_lib,
            static_lib = static_lib,
        )
    else:
        fail("Support for package components with multiple libraries is not yet implemented.")

# --- Conan CXX Libraries bundle ---

def _conan_cxx_libraries_impl(ctx: AnalysisContext) -> list[Provider]:
    default_info = DefaultInfo(
        default_outputs = ctx.attrs.main[DefaultInfo].default_outputs + flatten([c[DefaultInfo].default_outputs for c in ctx.attrs.components.values()]),
        sub_targets = {n: c.providers for n, c in ctx.attrs.components.items()},
    )
    providers = [p for p in ctx.attrs.main.providers if type(p) != "DefaultInfo"]
    providers.append(default_info)
    return providers

_conan_cxx_libraries = rule(
    impl = _conan_cxx_libraries_impl,
    attrs = {
        "components": attrs.dict(key = attrs.string(), value = attrs.dep(), doc = "The package's components."),
        "main": attrs.dep(doc = "The main package target, depends on all components."),
    },
    doc = "Helper rule to bundle Conan package components into a single target.",
)

def conan_dep(name: str, components: dict[str, str], **kwargs):
    """Bundle Conan package components into a single target."""
    native.cxx_library(
        name = "_bundle_" + name,
        exported_deps = components.values(),
    )
    _conan_cxx_libraries(
        name = name,
        main = ":_bundle_" + name,
        components = components,
        **kwargs
    )

# --- conan_generate rule ---

def _conan_generate_impl(ctx: AnalysisContext) -> list[Provider]:
    conan_toolchain = ctx.attrs._conan_toolchain[ConanToolchainInfo]
    conan_init = ctx.attrs._conan_init[ConanInitInfo]
    conan_generate = ctx.attrs._conan_generate[RunInfo]

    output_folder = ctx.actions.declare_output("output-folder", has_content_based_path = False)
    user_home = ctx.actions.declare_output("user-home", has_content_based_path = False)
    install_info = ctx.actions.declare_output("install-info.json", has_content_based_path = False)
    trace_log = ctx.actions.declare_output("trace.log", has_content_based_path = False)
    targets_out = ctx.actions.declare_output(ctx.label.name + ".bzl", has_content_based_path = False)

    cmd = cmd_args(
        [conan_generate] +
        ["--conan", conan_toolchain.conan] +
        ["--conan-init", conan_init.user_home] +
        ["--buckler-deployer", ctx.attrs._buckler_deployer] +
        ["--output-folder", output_folder.as_output()] +
        ["--user-home", user_home.as_output()] +
        ["--install-info", install_info.as_output()] +
        ["--trace-file", trace_log.as_output()] +
        ["--conanfile", ctx.attrs.conanfile] +
        ["--lockfile", ctx.attrs.lockfile] +
        ["--targets-out", targets_out.as_output()],
        hidden = [
            conan_init.profile.config,
            conan_init.profile.inputs,
        ],
    )
    ctx.actions.run(cmd, category = "conan_build")

    return [
        DefaultInfo(
            default_outputs = [targets_out],
            other_outputs = [
                output_folder,
                user_home,
                install_info,
                trace_log,
            ],
        ),
    ]

conan_generate = rule(
    impl = _conan_generate_impl,
    attrs = {
        "conanfile": attrs.source(doc = "The conanfile defining the project dependencies."),
        "lockfile": attrs.source(doc = "The Conan lockfile pinning the package versions."),
        "_buckler_deployer": attrs.source(default = "prelude//toolchains/conan2:buckler_deployer"),
        "_conan_generate": attrs.dep(providers = [RunInfo], default = "prelude//toolchains/conan2:conan2_generate"),
        "_conan_init": attrs.dep(providers = [ConanInitInfo], default = "toolchains//:conan-init"),
        "_conan_toolchain": attrs.default_only(attrs.toolchain_dep(default = "toolchains//:conan", providers = [ConanToolchainInfo])),
    },
    doc = "Generate Buck2 import targets for Conan packages using the Buckler deployer.",
)

# --- conan_init rule ---

def _conan_init_impl(ctx: AnalysisContext) -> list[Provider]:
    conan_toolchain = ctx.attrs._conan_toolchain[ConanToolchainInfo]
    conan_init = ctx.attrs._conan_init[RunInfo]

    user_home = ctx.actions.declare_output("user-home", has_content_based_path = False)
    trace_log = ctx.actions.declare_output("trace.log", has_content_based_path = False)

    cmd = cmd_args(
        [conan_init] +
        ["--conan", conan_toolchain.conan] +
        ["--user-home", user_home.as_output()] +
        ["--trace-file", trace_log.as_output()],
    )
    ctx.actions.run(cmd, category = "conan_init")

    return [
        ConanInitInfo(
            user_home = user_home,
            profile = ctx.attrs.profile[ConanProfileInfo],
        ),
        DefaultInfo(default_outputs = [
            user_home,
            trace_log,
        ]),
    ]

conan_init = rule(
    impl = _conan_init_impl,
    attrs = {
        "profile": attrs.dep(providers = [ConanProfileInfo], doc = "The Conan profile to use."),
        "_conan_init": attrs.dep(providers = [RunInfo], default = "prelude//toolchains/conan2:conan2_init"),
        "_conan_toolchain": attrs.default_only(attrs.toolchain_dep(default = "toolchains//:conan", providers = [ConanToolchainInfo])),
    },
    doc = "Generate a Conan 2 user-home directory.",
)

# --- conan_lock rule ---

def _conan_lock_impl(ctx: AnalysisContext) -> list[Provider]:
    conan_toolchain = ctx.attrs._conan_toolchain[ConanToolchainInfo]
    conan_init = ctx.attrs._conan_init[ConanInitInfo]
    conan_lock = ctx.attrs._conan_lock[RunInfo]

    lockfile_out = ctx.actions.declare_output("conan.lock", has_content_based_path = False)
    user_home = ctx.actions.declare_output("user-home", has_content_based_path = False)
    trace_log = ctx.actions.declare_output("trace.log", has_content_based_path = False)

    cmd = cmd_args(
        [conan_lock] +
        ["--conan", conan_toolchain.conan] +
        ["--conan-init", conan_init.user_home] +
        ["--profile", conan_init.profile.config] +
        ["--user-home", user_home.as_output()] +
        ["--trace-file", trace_log.as_output()] +
        ["--conanfile", ctx.attrs.conanfile] +
        ["--lockfile-out", lockfile_out.as_output()] +
        (["--lockfile", ctx.attrs.lockfile] if ctx.attrs.lockfile else []),
        hidden = conan_init.profile.inputs,
    )
    ctx.actions.run(cmd, category = "conan_lock")

    return [
        ConanLockInfo(
            lockfile = lockfile_out,
        ),
        DefaultInfo(
            default_outputs = [lockfile_out],
            other_outputs = [user_home, trace_log],
        ),
    ]

conan_lock = rule(
    impl = _conan_lock_impl,
    attrs = {
        "conanfile": attrs.source(doc = "The conanfile defining the project dependencies."),
        "lockfile": attrs.option(attrs.source(doc = "A pre-existing lockfile to base the dependency resolution on."), default = None),
        "_conan_init": attrs.dep(providers = [ConanInitInfo], default = "toolchains//:conan-init"),
        "_conan_lock": attrs.dep(providers = [RunInfo], default = "prelude//toolchains/conan2:conan2_lock"),
        "_conan_toolchain": attrs.default_only(attrs.toolchain_dep(default = "toolchains//:conan", providers = [ConanToolchainInfo])),
    },
    doc = "Generate a Conan 2 lock-file.",
)

# --- conan_graph rule (NEW in Conan 2 integration) ---

def _conan_graph_impl(ctx: AnalysisContext) -> list[Provider]:
    conan_toolchain = ctx.attrs._conan_toolchain[ConanToolchainInfo]
    conan_init = ctx.attrs._conan_init[ConanInitInfo]
    conan_graph = ctx.attrs._conan_graph[RunInfo]

    graph_json = ctx.actions.declare_output("graph-info.json", has_content_based_path = False)
    user_home = ctx.actions.declare_output("user-home", has_content_based_path = False)
    trace_log = ctx.actions.declare_output("trace.log", has_content_based_path = False)

    cmd = cmd_args(
        [conan_graph] +
        ["--conan", conan_toolchain.conan] +
        ["--conan-init", conan_init.user_home] +
        ["--profile", conan_init.profile.config] +
        ["--user-home", user_home.as_output()] +
        ["--trace-file", trace_log.as_output()] +
        ["--conanfile", ctx.attrs.conanfile] +
        ["--lockfile", ctx.attrs.lockfile] +
        ["--graph-out", graph_json.as_output()],
        hidden = conan_init.profile.inputs,
    )
    ctx.actions.run(cmd, category = "conan_graph")

    return [
        ConanGraphInfo(
            graph_json = graph_json,
        ),
        DefaultInfo(
            default_outputs = [graph_json],
            other_outputs = [user_home, trace_log],
        ),
    ]

conan_graph = rule(
    impl = _conan_graph_impl,
    attrs = {
        "conanfile": attrs.source(doc = "The conanfile defining the project dependencies."),
        "lockfile": attrs.source(doc = "The Conan lockfile pinning the package versions."),
        "_conan_graph": attrs.dep(providers = [RunInfo], default = "prelude//toolchains/conan2:conan2_graph"),
        "_conan_init": attrs.dep(providers = [ConanInitInfo], default = "toolchains//:conan-init"),
        "_conan_toolchain": attrs.default_only(attrs.toolchain_dep(default = "toolchains//:conan", providers = [ConanToolchainInfo])),
    },
    doc = "Compute the Conan 2 dependency graph and output it as JSON.",
)

# --- conan_package rule ---

def _conan_package_impl(ctx: AnalysisContext) -> list[Provider]:
    conan_toolchain = ctx.attrs._conan_toolchain[ConanToolchainInfo]
    conan_init = ctx.attrs._conan_init[ConanInitInfo]
    conan_package = ctx.attrs._conan_package[RunInfo]

    output_folder = ctx.actions.declare_output("output-folder", has_content_based_path = False)
    user_home = ctx.actions.declare_output("user-home", has_content_based_path = False)
    install_info = ctx.actions.declare_output("install-info.json", has_content_based_path = False)
    trace_log = ctx.actions.declare_output("trace.log", has_content_based_path = False)
    cache_out = ctx.actions.declare_output("cache-out", has_content_based_path = False)
    package_out = ctx.actions.declare_output("package", has_content_based_path = False)

    cmd = cmd_args(
        [conan_package] +
        ["--conan", conan_toolchain.conan] +
        ["--conan-init", conan_init.user_home] +
        ["--lockfile", ctx.attrs.lockfile] +
        ["--reference", ctx.attrs.reference] +
        ["--package-id", ctx.attrs.package_id] +
        ["--output-folder", output_folder.as_output()] +
        ["--user-home", user_home.as_output()] +
        ["--install-info", install_info.as_output()] +
        ["--trace-file", trace_log.as_output()] +
        ["--cache-out", cache_out.as_output()] +
        ["--package-out", package_out.as_output()],
        hidden = [
            conan_init.profile.config,
            conan_init.profile.inputs,
        ],
    )

    deps = ctx.actions.tset(
        ConanPackageCacheTSet,
        children = [
            dep[ConanPackageInfo].cache_tset
            for dep in ctx.attrs.deps + ctx.attrs.build_deps
        ],
    )
    cmd.add(deps.project_as_args("dep-flags"))

    ctx.actions.run(cmd, category = "conan_build")

    return [
        ConanPackageInfo(
            reference = ctx.attrs.reference,
            package_id = ctx.attrs.package_id,
            cache_out = cache_out,
            package_out = package_out,
            cache_tset = ctx.actions.tset(ConanPackageCacheTSet, value = (ctx.attrs.reference, cache_out), children = [deps]),
        ),
        DefaultInfo(
            default_outputs = [package_out],
            other_outputs = [
                output_folder,
                user_home,
                install_info,
                trace_log,
                cache_out,
            ],
        ),
    ]

conan_package = rule(
    impl = _conan_package_impl,
    attrs = {
        "build_deps": attrs.list(attrs.dep(providers = [ConanPackageInfo], doc = "Conan build dependencies.")),
        "deps": attrs.list(attrs.dep(providers = [ConanPackageInfo], doc = "Conan package dependencies.")),
        "lockfile": attrs.source(doc = "The Conan lockfile defining the package and its dependencies."),
        "package_id": attrs.string(doc = "The Conan package-id."),
        "reference": attrs.string(doc = "The Conan package reference name/version#revision."),
        "_conan_init": attrs.dep(providers = [ConanInitInfo], default = "toolchains//:conan-init"),
        "_conan_package": attrs.dep(providers = [RunInfo], default = "prelude//toolchains/conan2:conan2_package"),
        "_conan_toolchain": attrs.default_only(attrs.toolchain_dep(default = "toolchains//:conan", providers = [ConanToolchainInfo])),
    },
    doc = "Build a single Conan 2 package.",
)

# --- conan_profile rule ---

def _profile_env_var(name, value) -> cmd_args:
    return cmd_args([name, cmd_args(value, delimiter = " ")], delimiter = "=")

def _make_wrapper_script(ctx, name, tool):
    wrapper = ctx.actions.declare_output(name, has_content_based_path = False)
    return ctx.actions.write(
        wrapper,
        cmd_args([
            "#!/bin/sh",
            '_SCRIPTDIR=`dirname "$0"`',
            cmd_args(
                "exec",
                tool,
                '"$@"',
                delimiter = " ",
                relative_to = (wrapper, 1),
                absolute_prefix = '"$_SCRIPTDIR"/',
            ),
        ]),
        allow_args = True,
        is_executable = True,
    )

def _profile_env_tool(ctx, name, tool):
    """Create a wrapper script and assign it to the profile variable."""
    wrapper, inputs = _make_wrapper_script(ctx, name, tool)
    return cmd_args(_profile_env_var(name, wrapper), hidden = [tool, inputs])

def _conan_profile_impl(ctx: AnalysisContext) -> list[Provider]:
    cxx = ctx.attrs._cxx_toolchain[CxxToolchainInfo]

    content = []

    content.append("[settings]")
    content.append(cmd_args(ctx.attrs.arch, format = "arch={}"))
    content.append(cmd_args(ctx.attrs.os, format = "os={}"))
    content.append(cmd_args(ctx.attrs.build_type, format = "build_type={}"))
    content.append(cmd_args(ctx.attrs.compiler, format = "compiler={}"))
    content.append(cmd_args(ctx.attrs.compiler_version, format = "compiler.version={}"))
    content.append(cmd_args(ctx.attrs.compiler_libcxx, format = "compiler.libcxx={}"))

    # Optional: C++ standard (Conan 2 emphasizes this more)
    if ctx.attrs.compiler_cppstd:
        content.append(cmd_args(ctx.attrs.compiler_cppstd, format = "compiler.cppstd={}"))

    # Conan 2: [buildenv] replaces [env]
    content.append("")
    content.append("[buildenv]")
    content.append(_profile_env_var("CMAKE_FIND_ROOT_PATH", ""))

    content.append(_profile_env_tool(ctx, "AR", cxx.linker_info.archiver))
    if cxx.as_compiler_info:
        content.append(_profile_env_tool(ctx, "AS", cxx.as_compiler_info.compiler))

    if cxx.binary_utilities_info:
        if cxx.binary_utilities_info.nm:
            content.append(_profile_env_tool(ctx, "NM", cxx.binary_utilities_info.nm))
        if cxx.binary_utilities_info.ranlib:
            content.append(_profile_env_tool(ctx, "RANLIB", cxx.binary_utilities_info.ranlib))
        if cxx.binary_utilities_info.strip:
            content.append(_profile_env_tool(ctx, "STRIP", cxx.binary_utilities_info.strip))
    if cxx.c_compiler_info:
        content.append(_profile_env_tool(ctx, "CC", cxx.c_compiler_info.compiler))
        content.append(_profile_env_var("CFLAGS", cxx.c_compiler_info.compiler_flags))
    if cxx.cxx_compiler_info:
        content.append(_profile_env_tool(ctx, "CXX", cxx.cxx_compiler_info.compiler))
        content.append(_profile_env_var("CXXFLAGS", cxx.cxx_compiler_info.compiler_flags))

    output = ctx.actions.declare_output(ctx.label.name, has_content_based_path = False)
    content = cmd_args(
        content,
        relative_to = (output, 1),
        absolute_prefix = "$PROFILE_DIR/",
    )
    _, args_inputs = ctx.actions.write(output, content, allow_args = True)

    return [
        DefaultInfo(default_outputs = [output]),
        ConanProfileInfo(config = output, inputs = cmd_args(content, hidden = args_inputs)),
    ]

conan_profile = rule(
    impl = _conan_profile_impl,
    attrs = {
        "arch": attrs.string(doc = "The target architecture"),
        "build_type": attrs.string(doc = "The Conan build-type, e.g. Release or Debug"),
        "compiler": attrs.string(doc = "The name of the C/C++ compiler, e.g. gcc, clang, or Visual Studio."),
        "compiler_cppstd": attrs.option(attrs.string(doc = "The C++ standard, e.g. 17, 20, gnu17."), default = None),
        "compiler_libcxx": attrs.string(doc = "The C++ standard library, e.g. libstdc++11, or libc++"),
        "compiler_version": attrs.string(doc = "The version of the C/C++ compiler, e.g. 13 for gcc, 17 for clang."),
        "os": attrs.string(doc = "The target operating system"),
        "_cxx_toolchain": attrs.default_only(attrs.toolchain_dep(default = "toolchains//:cxx", providers = [CxxToolchainInfo])),
    },
    doc = "Defines a Conan 2 profile.",
)

# --- conan_update rule ---

def _conan_update_impl(ctx: AnalysisContext) -> list[Provider]:
    conan_update = ctx.attrs._conan_update[RunInfo]

    cmd = cmd_args(
        [conan_update] +
        ["--update-label", str(ctx.label.raw_target())] +
        ["--lockfile", ctx.attrs.lockfile] +
        ["--lock-targets", ctx.attrs.lock_generate] +
        ["--conan-targets", ctx.attrs.conan_generate] +
        ["--conanfile", ctx.attrs.conanfile] +
        ["--lockfile-out", ctx.attrs.lockfile_name] +
        ["--targets-out", ctx.attrs.targets_name],
    )

    return [
        DefaultInfo(default_outputs = []),
        RunInfo(args = [cmd]),
    ]

conan_update = rule(
    impl = _conan_update_impl,
    attrs = {
        "conan_generate": attrs.source(doc = "The targets generated by Buckler deployer."),
        "conanfile": attrs.source(doc = "The Conanfile."),
        "lock_generate": attrs.source(doc = "The targets generated from the Conan lockfile."),
        "lockfile": attrs.source(doc = "The generated Conan lockfile."),
        "lockfile_name": attrs.string(doc = "Generate a lockfile with this name next to the Conanfile."),
        "targets_name": attrs.string(doc = "Generate a TARGETS file with this name next to the Conanfile."),
        "_conan_update": attrs.dep(providers = [RunInfo], default = "prelude//toolchains/conan2:conan2_update"),
    },
    doc = "Defines a runnable target that will update the Conan lockfile and import targets.",
)

# --- lock_generate rule ---

def _lock_generate_impl(ctx: AnalysisContext) -> list[Provider]:
    lock_generate = ctx.attrs._lock_generate[RunInfo]

    targets_out = ctx.actions.declare_output(ctx.label.name + ".bzl", has_content_based_path = False)

    cmd = cmd_args(
        [lock_generate] +
        ["--lockfile", ctx.attrs.lockfile] +
        ["--lockfile-label", str(ctx.attrs.lockfile.owner.raw_target())] +
        ["--graph-info", ctx.attrs.graph_info] +
        ["--targets-out", targets_out.as_output()],
    )
    ctx.actions.run(cmd, category = "conan_generate")

    return [
        DefaultInfo(
            default_outputs = [targets_out],
        ),
    ]

lock_generate = rule(
    impl = _lock_generate_impl,
    attrs = {
        "graph_info": attrs.source(doc = "The dependency graph JSON from conan_graph."),
        "lockfile": attrs.source(doc = "The Conan lockfile defining the package and its dependencies."),
        "_lock_generate": attrs.dep(providers = [RunInfo], default = "prelude//toolchains/conan2:lock_generate"),
    },
    doc = "Generate targets to build individual Conan packages in dependency order based on a Conan lock-file and graph.",
)

# --- system_conan_toolchain rule ---

def _system_conan_toolchain_impl(ctx: AnalysisContext) -> list[Provider]:
    return [
        DefaultInfo(),
        ConanToolchainInfo(
            conan = RunInfo(args = [ctx.attrs.conan_path]),
        ),
    ]

system_conan_toolchain = rule(
    impl = _system_conan_toolchain_impl,
    attrs = {
        "conan_path": attrs.string(doc = "Path to the Conan 2 executable."),
    },
    is_toolchain_rule = True,
    doc = "Uses a globally installed Conan 2 executable.",
)
