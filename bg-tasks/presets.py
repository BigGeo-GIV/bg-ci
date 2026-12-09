"""Read CMake presets without running CMake.

`cmake --preset X -N` fails until every included file exists, and repos include the presets
Conan generates (conan/CMakePresets.json), so it cannot tell `deps` which build type to install.
This reads the JSON directly and skips includes that do not exist yet.
"""

import json
import os
import shutil
from contextlib import contextmanager

from common import path


def _source_dir(s):
    return path(s, s.cmake_source_dir)


def _entry_files(s):
    """(path to read, directory it is resolved from) for the top-level presets files."""
    src = _source_dir(s)
    main = (
        path(s, s.presets_file)
        if s.presets_file
        else os.path.join(src, "CMakePresets.json")
    )
    return [(main, src), (os.path.join(src, "CMakeUserPresets.json"), src)]


def load(s):
    """{"configure": {name: preset}, "build": {name: preset}} from every readable presets file."""
    found = {"configure": {}, "build": {}}
    seen = set()

    def visit(file, base_dir):
        real = os.path.realpath(file)
        if real in seen or not os.path.isfile(file):
            return
        seen.add(real)
        with open(file) as f:
            data = json.load(f)
        for include in data.get("include", []):
            include_path = os.path.join(base_dir, include)
            visit(include_path, os.path.dirname(include_path))
        for kind, by_name in found.items():
            for preset in data.get(f"{kind}Presets", []):
                by_name.setdefault(preset["name"], preset)

    for file, base_dir in _entry_files(s):
        visit(file, base_dir)
    return found


def _configure_preset(presets, name):
    """The configure preset `name` is, or the one build preset `name` points at."""
    if name in presets["configure"]:
        return name
    return _lookup(presets["build"], name, lambda p: p.get("configurePreset"))


def _lookup(by_name, name, getter, _seen=None):
    """First value getter finds on preset `name`, then its inherits in order, depth-first."""
    if _seen is None:
        _seen = set()
    preset = by_name.get(name)
    if preset is None or name in _seen:
        return None
    _seen.add(name)
    value = getter(preset)
    if value is not None:
        return value
    inherits = preset.get("inherits", [])
    for parent in [inherits] if isinstance(inherits, str) else inherits:
        value = _lookup(by_name, parent, getter, _seen)
        if value is not None:
            return value
    return None


def build_type(s, preset):
    """CMAKE_BUILD_TYPE of a configure (or build) preset, or None if it sets none."""
    presets = load(s)
    name = _configure_preset(presets, preset)

    def get(p):
        value = p.get("cacheVariables", {}).get("CMAKE_BUILD_TYPE")
        return value.get("value") if isinstance(value, dict) else value

    return _lookup(presets["configure"], name, get) if name else None


@contextmanager
def staged(s):
    """Put presets_file in place as <cmake_source_dir>/CMakePresets.json while CMake runs.

    Removed again even when CMake fails; a CMakePresets.json already there is restored.
    """
    if not s.presets_file:
        yield
        return
    target = os.path.join(_source_dir(s), "CMakePresets.json")
    backup = target + ".bg-tasks-backup"
    had_target = os.path.exists(target)
    if had_target:
        os.replace(target, backup)
    try:
        shutil.copyfile(path(s, s.presets_file), target)
        yield
    finally:
        if os.path.exists(target):
            os.remove(target)
        if had_target:
            os.replace(backup, target)
