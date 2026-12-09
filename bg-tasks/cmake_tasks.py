"""The standard Conan + CMake tasks: setup, deps, config, build, fullbuild, test, tidy,
format, clean.

Each function is one task; tasks.toml declares the arguments and run.py passes them.
bg-ci's shared workflow runs `setup`, `deps --buildtype`, `config --no-ninja --preset`,
`build --preset` and `test [--extended]` without a preset. Keep those working.
"""

import multiprocessing
import os

import presets
from common import path, preset_or_default, remove, run


def _run_cmake(s, args):
    """Run cmake (or ctest) in cmake_source_dir, with presets_file staged."""
    with presets.staged(s):
        run(s, args, cwd=s.cmake_source_dir)


def _configured(build):
    return os.path.isfile(os.path.join(build, "CMakeCache.txt"))


def find_build_dir(s, preset=None):
    """The CMake binary dir to test: build_dir/<preset>, build_dir itself (CI presets build
    there), or the only configured build under it."""
    base = path(s, s.build_dir)
    if preset:
        found = os.path.join(base, preset)
        if not _configured(found):
            raise SystemExit(
                f"{found} is not configured; run 'mise run config --preset {preset}' first."
            )
        return found
    if _configured(base):
        return base
    entries = os.scandir(base) if os.path.isdir(base) else []
    configured = [e.path for e in entries if _configured(e.path)]
    if not configured:
        raise SystemExit(
            f"No configured build under {base}; run 'mise run config' first."
        )
    if len(configured) > 1:
        raise SystemExit(f"More than one configured build under {base}; pass --preset.")
    return configured[0]


def setup(s, ref=None):
    ref = ref or s.conan_config_ref
    args = ["conan", "config", "install", s.conan_config_url, "-t", "git"]
    if ref:
        args += ["--args", f"-b {ref}"]
    run(s, args)


def deps(s, preset=None, buildtype=None, profile=None, force=None):
    preset = preset_or_default(s, preset)
    if buildtype is None:
        buildtype = presets.build_type(s, preset)
        if buildtype is None:
            buildtype = s.build_type
            print(f"Preset {preset} sets no CMAKE_BUILD_TYPE; installing {buildtype}.")
    profile = profile or s.conan_profile

    args = ["conan", "install", ".", "-s", f"build_type={buildtype}", "-b", "missing"]
    for pattern in (p.strip() for p in (force or "").split(",")):
        if pattern:
            args += ["-b", pattern]
    if s.conan_update:
        args.append("--update")
    if profile:
        args.append(f"-pr:a={profile}")
    if s.conan_output_folder:
        args.append(f"--output-folder={s.conan_output_folder.format(preset=preset)}")
    if not s.conan_graph_file:
        run(s, args)
        return
    # Conan writes the graph to stdout and its progress to stderr.
    graph = path(s, s.conan_graph_file.format(preset=preset))
    os.makedirs(os.path.dirname(graph), exist_ok=True)
    with open(graph, "w") as out:
        run(s, [*args, "--format=json"], stdout=out)


def config(s, preset=None, ninja=True, install_path=None):
    args = ["cmake", f"--preset={preset_or_default(s, preset)}"]
    if ninja:
        args += ["-G", "Ninja"]
    if install_path:
        # Relative to where mise was started, like any path typed on the command line.
        origin = os.environ.get("MISE_ORIGINAL_CWD") or os.getcwd()
        args.append(
            f"-DCMAKE_INSTALL_PREFIX={os.path.abspath(os.path.join(origin, install_path))}"
        )
    _run_cmake(s, args)


def build(s, preset=None, cpus=None, target=None):
    cpus = int(cpus) if cpus else multiprocessing.cpu_count()
    args = [
        "cmake",
        "--build",
        f"--preset={preset_or_default(s, preset)}",
        "--parallel",
        cpus,
    ]
    if target:
        args += ["--target", target]
    _run_cmake(s, args)


def fullbuild(s, preset=None, profile=None, ninja=True, cpus=None, target=None):
    deps(s, preset=preset, profile=profile)
    config(s, preset=preset, ninja=ninja)
    build(s, preset=preset, cpus=cpus, target=target)


def test(s, preset=None, extended=False, regex=None, exclude=None):
    if extended and regex is not None:
        raise SystemExit(
            "--extended runs every test; it cannot be combined with --regex."
        )
    test_dir = os.path.normpath(os.path.join(find_build_dir(s, preset), s.test_dir))
    args = [
        "ctest", "--test-dir", test_dir,
        "--output-on-failure", "--no-tests=error", "--timeout", s.test_timeout,
    ]  # fmt: skip
    if s.test_parallel:
        args += ["-j", multiprocessing.cpu_count()]
    if regex is not None:
        args += ["-R", regex]
    elif not extended and s.test_pre_regex:
        args += ["-R", s.test_pre_regex]
    if exclude is not None:
        args += ["-E", exclude]
    run(s, args)


def tidy(s, preset=None, base=None, fix=False):
    build_dir = find_build_dir(s, preset)
    if not os.path.isfile(os.path.join(build_dir, "compile_commands.json")):
        raise SystemExit(
            f"{build_dir}/compile_commands.json not found; run 'mise run config' first."
        )
    if base is None:
        base = run(
            s, ["git", "merge-base", "HEAD", s.tidy_base], capture=True
        ).stdout.strip()
    # Diff the working tree, not HEAD: clang-tidy reads the working tree, so uncommitted edits
    # would otherwise shift the line numbers.
    diff_args = [
        "--no-color",
        "--no-ext-diff",
        "--diff-filter=d",
        base,
        "--",
        *s.tidy_globs,
    ]
    diff = run(s, ["git", "diff", "-U0", *diff_args], capture=True).stdout
    # Some checks fix a header while checking a .cpp, so parallel runs could race on the same
    # header; fixes run serially.
    mode = ["-fix", "-j", "1"] if fix else ["-j", "0"]
    result = run(
        s,
        [
            "clang-tidy-diff",
            "-p1",
            "-path",
            build_dir,
            *mode,
            "-quiet",
            "-warnings-as-errors=*",
        ],
        input=diff,
        text=True,
        check=not fix,
    )
    if fix:
        files = run(
            s, ["git", "diff", "--name-only", *diff_args], capture=True
        ).stdout.split()
        if files:
            run(s, ["clang-format", "-i", *files])
        if result.returncode != 0:
            raise SystemExit(
                "clang-tidy reported diagnostics; review the applied fixes and rerun "
                "'mise run tidy' for any it could not fix."
            )


def format(s, check=False):
    """Run the repo's clang-format script (format_script) on the whole tree, as bg-ci's lint
    workflow does: fix in place, or with check only list the badly formatted files."""
    script = path(s, s.format_script)
    if not os.path.isfile(script):
        raise SystemExit(
            f"{s.format_script} not found; set format_script in bg-tasks.toml."
        )
    args = ["cmake", "-D", "FORMAT_COMMAND=clang-format"]
    if not check:
        args += ["-D", "FIX=YES"]
    run(s, [*args, "-P", script])


def clean(s, preset=None):
    if preset:
        remove(path(s, s.build_dir, preset))
    else:
        remove(
            *(
                path(s, name)
                for name in (s.build_dir, "CMakeCache.txt", "DartConfiguration.tcl")
            )
        )


def conanclean(s):
    remove(path(s, s.conan_dir))


def cleanall(s):
    clean(s)
    conanclean(s)
