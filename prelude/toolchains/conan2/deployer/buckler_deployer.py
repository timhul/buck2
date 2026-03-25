# Copyright (c) Meta Platforms, Inc. and affiliates.
#
# This source code is dual-licensed under either the MIT license found in the
# LICENSE-MIT file in the root directory of this source tree or the Apache
# License, Version 2.0 found in the LICENSE-APACHE file in the root directory
# of this source tree. You may select, at your option, one of the
# above-listed licenses.

"""Buckler Deployer — Conan 2 deployer for Buck2.

This is a Conan 2 deployer script that generates Buck2 import targets for
Conan-built packages. It replaces the Conan 1 Generator class-based approach
(`buckler/conanfile.py`) with the Conan 2 deployer API.

Invoked via: conan install ... --deployer=/path/to/buckler_deployer.py

Key Conan 2 API:
- graph.ordered_iterate() -> yields Node objects (dep order)
- node.conanfile.ref -> ConanFileReference (has .name, .version)
- node.conanfile.package_folder -> absolute path to installed package
- node.conanfile.cpp_info -> CppInfo (includedirs, libdirs, libs, etc.)
- node.conanfile.cpp_info.components -> dict of component name -> CppInfo
- node.edges -> list of Edge objects (Edge.dst = dependency Node)
- graph.root -> root Node (consumer, ref is None)
- cpp_info.includedirs / libdirs -> ABSOLUTE paths in Conan 2
"""

import collections
import os
import re


# --- Library file discovery ---

_LibraryFiles = collections.namedtuple("_LibraryFiles", ["static", "shared"])


def _find_libs(lib_paths, lib_names):
    """Collect static and shared library files for the given library names.

    lib_paths should be absolute paths in Conan 2.
    Returns paths relative to the package root.
    """
    result = collections.OrderedDict(
        (name, _LibraryFiles([], [])) for name in lib_names
    )

    if not lib_names:
        return result

    name_pattern = "(?P<name>{})".format("|".join(re.escape(n) for n in lib_names))
    ext_pattern = (
        r"(?:(?P<static>a|lib)|(?P<shared>so(?:\.\d+(?:\.\d+)*)?|dylib|dll))"
    )
    regex = re.compile(r"lib{}\.{}".format(name_pattern, ext_pattern))

    for libdir in lib_paths:
        if not os.path.isdir(libdir):
            continue
        for filename in os.listdir(libdir):
            filepath = os.path.join(libdir, filename)
            if not os.path.isfile(filepath):
                continue
            m = regex.match(filename)
            if m:
                name = m.group("name")
                if m.group("static"):
                    result[name].static.append(filepath)
                elif m.group("shared"):
                    result[name].shared.append(filepath)

    return result


def _make_relative(rootpath, paths):
    """Make absolute paths relative to rootpath."""
    return [os.path.relpath(p, rootpath) for p in paths if p]


# --- Requirement parsing ---

class _Requirement:
    """Represents a Conan requirement (package or component reference)."""

    def __init__(self, package, component):
        self.package = package
        self.component = component

    @classmethod
    def parse(cls, requirement):
        """Parse a Conan requirement string."""
        if "::" in requirement:
            package, component = requirement.split("::", 1)
            if package == component:
                return cls(package, None)
            else:
                return cls(package, component)
        else:
            return cls(None, requirement)

    def to_name(self, current_package):
        package = self.package or current_package
        component = self.component or package
        return "_component_{}_{}".format(package, component)

    def to_label(self, current_package):
        if self.package and self.component:
            return ":{}[{}]".format(self.package, self.component)
        elif self.package:
            return ":{}".format(self.package)
        else:
            return ":{}".format(self.to_name(current_package))


# --- Component representation ---

class _BucklerDepCppComponent:
    """A Conan package component."""

    def __init__(self, package_name, component_name, cpp_info, rootpath):
        self.package_name = package_name
        self.component_name = component_name
        self.rootpath = rootpath

        self.defines = list(cpp_info.defines) if cpp_info.defines else []
        self.cflags = list(cpp_info.cflags) if cpp_info.cflags else []
        self.cxxflags = list(cpp_info.cxxflags) if cpp_info.cxxflags else []

        # In Conan 2, includedirs and libdirs are absolute paths
        raw_include_paths = list(cpp_info.includedirs) if cpp_info.includedirs else []
        self.include_paths = _make_relative(rootpath, raw_include_paths)

        raw_lib_paths = list(cpp_info.libdirs) if cpp_info.libdirs else []
        lib_names = list(cpp_info.libs) if cpp_info.libs else []

        # Find actual library files
        self.libs = _find_libs(raw_lib_paths, lib_names)
        # Make library paths relative to rootpath
        for lib_name in self.libs:
            files = self.libs[lib_name]
            self.libs[lib_name] = _LibraryFiles(
                _make_relative(rootpath, files.static),
                _make_relative(rootpath, files.shared),
            )

        self.system_libs = list(cpp_info.system_libs) if cpp_info.system_libs else []

        # Parse requires from component
        self.requires = []
        if hasattr(cpp_info, "requires") and cpp_info.requires:
            try:
                self.requires = [_Requirement.parse(req) for req in cpp_info.requires]
            except TypeError:
                pass

    def generate(self):
        """Generate Buck2 target definitions for the component."""
        name = _Requirement(None, self.component_name).to_name(self.package_name)
        deps = [req.to_label(self.package_name) for req in self.requires]
        return """\

conan_component(
    name = {name!r},
    defines = {defines!r},
    cflags = {cflags!r},
    cxxflags = {cxxflags!r},
    include_paths = {include_paths!r},
    libs = {libs!r},
    static_libs = {static_libs!r},
    shared_libs = {shared_libs!r},
    system_libs = {system_libs!r},
    deps = {deps!r},
    package = {package!r},
)
""".format(
            name=name,
            defines=self.defines,
            cflags=self.cflags,
            cxxflags=self.cxxflags,
            include_paths=self.include_paths,
            libs=list(self.libs.keys()),
            static_libs={
                name: sorted(libs.static)
                for name, libs in self.libs.items()
                if libs.static
            },
            shared_libs={
                name: sorted(libs.shared)
                for name, libs in self.libs.items()
                if libs.shared
            },
            system_libs=self.system_libs,
            deps=deps,
            package=":_package_" + self.package_name,
        )


# --- Package representation ---

class _BucklerDepCpp:
    """A Conan package."""

    def __init__(self, node, public=False):
        cf = node.conanfile
        self.name = cf.ref.name
        self.public = public
        self.rootpath = cf.package_folder

        cpp_info = cf.cpp_info

        if hasattr(cpp_info, "components") and cpp_info.components:
            self.components = collections.OrderedDict()
            for comp_name, comp_info in cpp_info.components.items():
                self.components[comp_name] = _BucklerDepCppComponent(
                    self.name, comp_name, comp_info, self.rootpath
                )
        else:
            # Package without components — treat the whole package as one component
            self.components = collections.OrderedDict()
            self.components[self.name] = _BucklerDepCppComponent(
                self.name, self.name, cpp_info, self.rootpath
            )

    def generate(self):
        """Generate Buck2 target definitions for the package and its components."""
        result = """\

conan_dep(
    name = {name!r},
    components = {components!r},
    visibility = {visibility!r},
)
""".format(
            name=self.name,
            components={
                name: _Requirement(None, name).to_label(self.name)
                for name in self.components.keys()
            },
            visibility=["PUBLIC"] if self.public else [],
        )

        for component in self.components.values():
            result += component.generate()

        return result


# --- Deployer entry point ---

def deploy(graph, output_folder, **kwargs):
    """Conan 2 deployer entry point.

    Called by `conan install --deployer=buckler_deployer`.
    Generates Buck2 import targets for all dependencies.
    """
    result = ""

    # Collect direct dependency names from root node edges
    direct_deps = set()
    root = graph.root
    for edge in root.edges:
        dst_ref = edge.dst.conanfile.ref
        if dst_ref:
            direct_deps.add(dst_ref.name)

    # Iterate all dependencies in dependency order
    for node in graph.ordered_iterate():
        cf = node.conanfile
        if cf.ref is None:
            # Skip the root/consumer node
            continue
        if cf.package_folder is None:
            # Skip nodes without a package (e.g., not yet built)
            continue

        is_direct = cf.ref.name in direct_deps
        buckler_dep = _BucklerDepCpp(node, public=is_direct)
        result += buckler_dep.generate()

    targets_path = os.path.join(output_folder, "conan-imports.bzl")
    with open(targets_path, "w") as f:
        f.write(result)
