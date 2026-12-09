"""The standard Conan + CMake tasks: setup, deps, config, build, fullbuild, test, tidy, clean.

When changing them:

- Change files only with commands run through c.run (_util.cmake_e: `cmake -E rm`,
  `cmake -E copy`, ...), never from Python, so `inv --dry <task>` prints every change and
  makes none.
- bg-ci's shared workflow runs `setup`, `deps --buildtype`, `config --no-ninja --preset`,
  `build --preset` and `test [--extended]` without a preset. Keep those working.
"""

import multiprocessing
import os

from invoke import task
from invoke.exceptions import Exit

from . import _util, presets
from ._util import quote


def _run_cmake(c, s, command):
    """Run a cmake command in cmake_source_dir, with presets_file staged."""
    with presets.staged(c, s):
        _util.run(c, s, command, cwd=_util.path(s, s.cmake_source_dir))


def _configured(path):
    return os.path.isfile(os.path.join(path, "CMakeCache.txt"))


def find_build_dir(s, preset=None):
    """The CMake binary dir to test: build_dir/<preset>, build_dir itself (CI presets build
    there), or the only configured build under it."""
    base = _util.path(s, s.build_dir)
    if preset:
        found = os.path.join(base, preset)
        if not _configured(found):
            raise Exit(f"{found} is not configured; run 'inv config --preset {preset}' first.")
        return found
    if _configured(base):
        return base
    entries = os.scandir(base) if os.path.isdir(base) else []
    configured = [e.path for e in entries if _configured(e.path)]
    if not configured:
        raise Exit(f"No configured build under {base}; run 'inv config' first.")
    if len(configured) > 1:
        raise Exit(f"More than one configured build under {base}; pass --preset.")
    return configured[0]


@task(help={"ref": "Branch or tag of the bg-conan config to install (default: its default branch)"})
def setup(c, ref=None):
    """Install the shared BigGeo Conan config, which defines the bg-conan remote and bg-profile.

    Runs `conan config install` on the bg-conan repo (the conan_config_url setting), at --ref or
    the conan_config_ref setting if either is given.
    """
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
    """Install Conan dependencies for a preset's build type.

    Runs `conan install`. The build type is --buildtype if given, else the preset's
    CMAKE_BUILD_TYPE, else the build_type setting.
    """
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
    if profile:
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
    """Configure the project with CMake (`cmake --preset`)."""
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
    """Build the configured project (`cmake --build --preset`)."""
    s = _util.settings(c)
    cpus = int(cpus) if cpus else multiprocessing.cpu_count()
    command = f"cmake --build --preset={quote(_util.preset_or_default(s, preset))} --parallel {cpus}"
    if target:
        command += f" --target {quote(target)}"
    _run_cmake(c, s, command)


@task(
    help={
        "preset": "CMake preset (default: platform default)",
        "profile": "Conan profile",
        "ninja": "Pass -G Ninja (default: True)",
        "cpus": "Parallel build jobs (default: all cores)",
        "target": "Build only this target",
    }
)
def fullbuild(c, preset=None, profile=None, ninja=True, cpus=None, target=None):
    """Full build: deps, config and build for one preset, stopping at the first that fails."""
    deps(c, preset=preset, profile=profile)
    config(c, preset=preset, ninja=ninja)
    build(c, preset=preset, cpus=cpus, target=target)


@task(
    help={
        "preset": "Test build/<preset> (default: build/ if it is configured, as in CI, else "
        "the only configured build under it)",
        "extended": "Run every test instead of the pre-checkin suite",
        "regex": "Run only tests matching this regex (ctest -R); replaces the pre-checkin filter",
        "exclude": "Skip tests matching this regex (ctest -E)",
    }
)
def test(c, preset=None, extended=False, regex=None, exclude=None):
    """Run the tests with CTest (the pre-checkin suite by default).

    The pre-checkin suite is the tests whose names match the test_pre_regex setting (`pre`).
    """
    if extended and regex is not None:
        raise Exit("--extended runs every test; it cannot be combined with --regex.")
    s = _util.settings(c)
    test_dir = find_build_dir(s, preset)
    # A project that calls include(CTest) only in test/ has no CTestTestfile.cmake at the top.
    if not os.path.isfile(os.path.join(test_dir, "CTestTestfile.cmake")):
        nested = os.path.join(test_dir, "test")
        if os.path.isfile(os.path.join(nested, "CTestTestfile.cmake")):
            test_dir = nested
    command = (
        f"ctest --test-dir {quote(test_dir)} "
        f"--output-on-failure --no-tests=error --timeout {s.test_timeout}"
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
        "preset": "Use build/<preset>'s compile_commands.json (default: build/ if it is "
        "configured, else the only configured build under it)",
        "base": "Commit to diff against (default: merge-base of HEAD and the tidy_base "
        "setting, origin/HEAD)",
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
    # Not a pipe: its status would be clang-tidy-diff's alone, hiding a failed git diff. Not
    # in_stream either: invoke feeds that one byte per 10 ms, minutes for a large diff.
    diff_file = quote(os.path.join(build_dir, "tidy.diff"))
    result = _util.run(
        c,
        s,
        f"git diff -U0 {diff_args} > {diff_file} && "
        f"clang-tidy-diff -p1 -path {quote(build_dir)} {mode} -quiet "
        f"-warnings-as-errors={quote('*')} < {diff_file}",
        warn=fix,
        pty=False,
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
    """Remove the build directory and any stray CMakeCache.txt or DartConfiguration.tcl."""
    s = _util.settings(c)
    if preset:
        targets = [_util.path(s, s.build_dir, preset)]
    else:
        names = (s.build_dir, "CMakeCache.txt", "DartConfiguration.tcl")
        targets = [_util.path(s, name) for name in names]
    _util.cmake_e(c, s, "rm", "-rf", *targets)


@task
def conanclean(c):
    """Remove the local Conan folder (the conan_dir setting, conan/)."""
    s = _util.settings(c)
    _util.cmake_e(c, s, "rm", "-rf", _util.path(s, s.conan_dir))


@task
def cleanall(c):
    """Remove the build directory, stray CMake files and the local Conan folder."""
    clean(c)
    conanclean(c)
