"""The standard Conan + CMake tasks: setup, deps, config, build, fullbuild, test, tidy, clean."""

import multiprocessing
import os

from invoke import task
from invoke.exceptions import Exit

from . import _util, presets
from ._util import quote


def _preset_dir(s, preset):
    """The preset's binaryDir, or build_dir/<preset> when the preset does not give one."""
    return presets.binary_dir(s, preset) or _util.path(s, s.build_dir, preset)


def _run_cmake(c, s, command):
    """Run a cmake command in cmake_source_dir, with presets_file staged."""
    with presets.staged(c, s):
        _util.run(c, s, command, cwd=_util.path(s, s.cmake_source_dir))


def find_build_dir(s, preset=None):
    """The CMake binary dir to test: the preset's, or the only configured one under build_dir.

    CI presets put the binary dir straight at build_dir; locally each preset has its own
    subdirectory. With several configured and no --preset, the default preset's dir wins.
    """
    if preset:
        found = _preset_dir(s, preset)
        if not os.path.isdir(found):
            raise Exit(f"{found} does not exist; build preset {preset} first.")
        return found

    base = _util.path(s, s.build_dir)
    if os.path.isfile(os.path.join(base, "CMakeCache.txt")):
        return base
    configured = sorted(
        entry.path
        for entry in (os.scandir(base) if os.path.isdir(base) else [])
        if entry.is_dir() and os.path.isfile(os.path.join(entry.path, "CMakeCache.txt"))
    )
    if len(configured) == 1:
        return configured[0]
    if not configured:
        raise Exit(f"No configured build under {base}; run 'inv config' and 'inv build' first.")
    default = s.default_preset and _preset_dir(s, s.default_preset)
    if default in configured:
        return default
    names = ", ".join(os.path.basename(d) for d in configured)
    raise Exit(f"Several builds under {base} ({names}); pass --preset.")


@task(help={"ref": "Branch or tag of the bg-conan config to install (default: its default branch)"})
def setup(c, ref=None):
    """Install the shared BigGeo Conan config, which defines the bg-conan remote and bg-profile."""
    s = _util.settings(c)
    ref = ref or s.conan_config_ref
    command = f"conan config install {quote(s.conan_config_url)} -t git"
    if ref:
        command += " --args " + quote(f"-b {ref}")
    _util.run(c, s, command)


@task(
    help={
        "preset": "CMake preset whose CMAKE_BUILD_TYPE to install for (default: platform default)",
        "buildtype": "Conan build_type; overrides the preset's "
        "[Debug | Release | RelWithDebInfo | MinSizeRel]",
        "profile": "Conan profile (default: the repo's conan_profile setting)",
        "force": "Comma-separated reference patterns to always build from source (e.g. 'c-ares/*')",
    }
)
def deps(c, preset=None, buildtype=None, profile=None, force=None):
    """Install Conan dependencies for a preset's build type."""
    s = _util.settings(c)
    preset = _util.preset_or_default(s, preset)
    if buildtype is None:
        buildtype = presets.build_type(s, preset)
        if buildtype is None:
            buildtype = s.build_type
            print(f"Preset {preset} sets no CMAKE_BUILD_TYPE; installing {buildtype}.")
    profile = profile or s.conan_profile

    parts = ["conan install .", f"-s build_type={quote(buildtype)}", "-b missing"]
    patterns = (p.strip() for p in (force or "").split(","))
    parts += [f"-b {quote(p)}" for p in patterns if p]
    if s.conan_update:
        parts.append("--update")
    parts.append(f"-pr:a={quote(profile)}")
    if s.conan_output_folder:
        parts.append(f"--output-folder={quote(s.conan_output_folder.format(preset=preset))}")
    if s.conan_graph_file:
        graph = _util.path(s, s.conan_graph_file.format(preset=preset))
        _util.cmake_e(c, s, "make_directory", os.path.dirname(graph))
        # Conan writes the graph to stdout and its progress to stderr.
        parts.append(f"--format=json > {quote(graph)}")
    _util.run(c, s, " ".join(parts))


@task(
    help={
        "preset": "CMake configure preset (default: platform default)",
        "ninja": "Pass -G Ninja (default: True; --no-ninja to let the preset choose)",
        "install-path": "CMAKE_INSTALL_PREFIX to configure",
    }
)
def config(c, preset=None, ninja=True, install_path=None):
    """Configure the project with CMake."""
    s = _util.settings(c)
    command = f"cmake --preset={quote(_util.preset_or_default(s, preset))}"
    if ninja:
        command += " -G Ninja"
    if install_path:
        command += f" -DCMAKE_INSTALL_PREFIX={quote(os.path.abspath(install_path))}"
    _run_cmake(c, s, command)


@task(
    help={
        "preset": "CMake build preset (default: platform default)",
        "cpus": "Parallel build jobs (default: all cores)",
        "target": "Build only this target",
    }
)
def build(c, preset=None, cpus=None, target=None):
    """Build the configured project."""
    s = _util.settings(c)
    cpus = int(cpus) if cpus else multiprocessing.cpu_count()
    command = f"cmake --build --preset={quote(_util.preset_or_default(s, preset))} --parallel {cpus}"
    if target:
        command += f" --target {quote(target)}"
    _run_cmake(c, s, command)


@task(
    help={
        "preset": "CMake preset (default: platform default)",
        "buildtype": "Conan build_type; overrides the preset's",
        "profile": "Conan profile",
        "ninja": "Pass -G Ninja (default: True)",
        "cpus": "Parallel build jobs (default: all cores)",
        "target": "Build only this target",
    }
)
def fullbuild(c, preset=None, buildtype=None, profile=None, ninja=True, cpus=None, target=None):
    """Full build: deps, config and build for one preset."""
    deps(c, preset=preset, buildtype=buildtype, profile=profile)
    config(c, preset=preset, ninja=ninja)
    build(c, preset=preset, cpus=cpus, target=target)


@task(
    help={
        "preset": "Preset whose build to test (default: the only configured build)",
        "extended": "Run every test instead of the pre-checkin suite",
        "regex": "Run only tests matching this regex (ctest -R); replaces the pre-checkin filter",
        "exclude": "Skip tests matching this regex (ctest -E)",
    }
)
def test(c, preset=None, extended=False, regex=None, exclude=None):
    """Run the tests with CTest (the pre-checkin suite by default)."""
    if extended and regex is not None:
        raise Exit("--extended runs every test; it cannot be combined with --regex.")
    s = _util.settings(c)
    command = (
        f"ctest --test-dir {quote(find_build_dir(s, preset))} "
        f"--output-on-failure --timeout {s.test_timeout}"
    )
    if s.test_parallel:
        command += f" -j {multiprocessing.cpu_count()}"
    if regex is not None:
        command += f" -R {quote(regex)}"
    elif not extended and s.test_pre_regex:
        command += f" -R {quote(s.test_pre_regex)}"
    if exclude is not None:
        command += f" -E {quote(exclude)}"
    _util.run(c, s, command)


@task(
    help={
        "preset": "Preset whose compile_commands.json to use (default: the only configured build)",
        "base": "Commit to diff against (default: merge-base of HEAD and the tidy_base setting)",
        "fix": "Apply clang-tidy's fixes in place, then clang-format the changed files",
    }
)
def tidy(c, preset=None, base=None, fix=False):
    """Run clang-tidy on the C++ lines changed since base, failing on any diagnostic in them."""
    s = _util.settings(c)
    build_dir = find_build_dir(s, preset)
    if not os.path.isfile(os.path.join(build_dir, "compile_commands.json")):
        raise Exit(f"{build_dir}/compile_commands.json not found; run 'inv config' first.")
    if base is None:
        base = _util.run(
            c, s, f"git merge-base HEAD {quote(s.tidy_base)}", hide="out", pty=False
        ).stdout.strip()
    globs = " ".join(quote(g) for g in s.tidy_globs)
    # Diff the working tree, not HEAD: clang-tidy reads the working tree, so uncommitted edits
    # would otherwise shift the line numbers.
    diff_args = f"--no-color --no-ext-diff --diff-filter=d {quote(base)} -- {globs}"
    # Some checks fix a header while checking a .cpp, so parallel runs could race on the same
    # header; fixes run serially.
    mode = "-fix -j 1" if fix else "-j 0"
    result = _util.run(
        c,
        s,
        f"git diff -U0 {diff_args} "
        f"| clang-tidy-diff -p1 -path {quote(build_dir)} {mode} -quiet -warnings-as-errors='*'",
        warn=fix,
    )
    if fix:
        files = _util.run(
            c, s, f"git diff --name-only {diff_args}", hide="out", pty=False
        ).stdout.split()
        if files:
            _util.run(c, s, "clang-format -i " + " ".join(quote(f) for f in files))
        if result.failed:
            raise Exit(
                "clang-tidy reported diagnostics; review the applied fixes and rerun "
                "'inv tidy' for any it could not fix."
            )


@task(help={"preset": "Remove only this preset's build (default: the whole build dir)"})
def clean(c, preset=None):
    """Remove the build directory and stray CMake files."""
    s = _util.settings(c)
    if preset:
        targets = [_preset_dir(s, preset)]
    else:
        names = (s.build_dir, "CMakeCache.txt", "DartConfiguration.tcl")
        targets = [_util.path(s, name) for name in names]
    _util.cmake_e(c, s, "rm", "-rf", *targets)


@task
def conanclean(c):
    """Remove the local Conan folder."""
    s = _util.settings(c)
    _util.cmake_e(c, s, "rm", "-rf", _util.path(s, s.conan_dir))


@task
def cleanall(c):
    """Remove the build directory, stray CMake files and the local Conan folder."""
    clean(c)
    conanclean(c)
