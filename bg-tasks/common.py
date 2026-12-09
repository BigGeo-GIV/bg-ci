"""Shared code for the bg-tasks mise tasks: settings, paths and running commands.

Commands run as argument lists, never through a shell, so no argument is ever quoted and
the same code runs on Linux, macOS and Windows. Files are changed from Python.
"""

import json
import os
import platform
import shlex
import shutil
import subprocess
import sys
import tomllib
from dataclasses import asdict, dataclass, field, fields

SETTINGS_FILE = "bg-tasks.toml"
ENV_PREFIX = "BG_"


@dataclass
class Settings:
    """Every setting a repo can change: in bg-tasks.toml at the repo root, or per machine
    through BG_<NAME> environment variables (for example in mise.local.toml's [env]), which
    win. The defaults are the field values.
    """

    # Repo root that commands run in and relative paths resolve against. Set from mise's
    # project root; not read from bg-tasks.toml.
    root: str = ""
    # Default CMake preset per platform.system(); a partial table overrides only those
    # platforms.
    presets: dict[str, str] = field(
        default_factory=lambda: {
            "Linux": "dev-unix",
            "Darwin": "dev-unix",
            "Windows": "dev-win64",
        }
    )
    # Directory holding the CMake binary dirs (build/<preset>, or the binary dir itself in CI).
    build_dir: str = "build"
    # Conan build_type when neither --buildtype nor the preset's CMAKE_BUILD_TYPE give one.
    build_type: str = "RelWithDebInfo"
    # Directory CMake is run in, for a repo whose CMake project is in a subdirectory.
    cmake_source_dir: str = "."
    # Presets file to stage as <cmake_source_dir>/CMakePresets.json while CMake runs
    # (when the repo keeps its presets under another name).
    presets_file: str | None = None
    conan_config_url: str = "https://github.com/BigGeo-GIV/bg-conan.git"
    # Branch or tag of conan_config_url to install; None installs its default branch.
    conan_config_ref: str | None = None
    # Conan profile name or path; a table maps platform.system() to one.
    conan_profile: str | dict[str, str] | None = "bg-profile"
    # conan install --output-folder; may use {preset}. None keeps the conanfile layout.
    conan_output_folder: str | None = None
    # File to write conan install's JSON graph to; may use {preset}. None writes none.
    conan_graph_file: str | None = None
    conan_update: bool = True
    # Local Conan folder removed by conanclean.
    conan_dir: str = "conan"
    # ctest -R filter for the default (pre-checkin) suite.
    test_pre_regex: str = "pre"
    test_timeout: int = 3600
    test_parallel: bool = True
    # Directory under the build dir that ctest runs in, for a repo that enables testing only in
    # a subdirectory (bg-core's include(CTest) is in test/).
    test_dir: str = "."
    # tidy: ref whose merge-base with HEAD is the default --base, and the files it checks.
    tidy_base: str = "origin/HEAD"
    tidy_globs: list[str] = field(default_factory=lambda: ["*.cpp", "*.hpp"])
    # format: the repo's CMake script that runs clang-format (cmake/lint.cmake, as bg-ci's
    # lint workflow calls it).
    format_script: str = "cmake/lint.cmake"

    @property
    def default_preset(self):
        return self.presets.get(platform.system())


def project_root():
    """The consumer repo's root: mise's project root, which is also where tasks start."""
    return (
        os.environ.get("MISE_PROJECT_ROOT")
        or os.environ.get("MISE_CONFIG_ROOT")
        or os.getcwd()
    )


def _env_value(raw):
    """A BG_<NAME> value: JSON if it parses (true, 3600, {"Linux": "x"}), else the string."""
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return raw


def settings():
    """The Settings for this repo: defaults, then bg-tasks.toml, then BG_<NAME> variables."""
    root = os.path.abspath(project_root())
    names = {f.name for f in fields(Settings)} - {"root"}
    overrides = {}
    file = os.path.join(root, SETTINGS_FILE)
    if os.path.isfile(file):
        with open(file, "rb") as f:
            overrides = tomllib.load(f)
        unknown = set(overrides) - names
        if unknown:
            raise SystemExit(
                f"Unknown settings in {file}: {', '.join(sorted(unknown))}"
            )
    for name in names:
        raw = os.environ.get(ENV_PREFIX + name.upper())
        if raw is not None:
            overrides[name] = _env_value(raw)

    merged = asdict(Settings())
    for key, value in overrides.items():
        if isinstance(merged[key], dict) and isinstance(value, dict):
            value = {**merged[key], **value}
        merged[key] = value
    s = Settings(**merged)
    s.root = root
    if isinstance(s.conan_profile, dict):
        s.conan_profile = s.conan_profile.get(platform.system())
    return s


def path(s, *parts):
    """An absolute path under the repo root."""
    return os.path.normpath(os.path.join(s.root, *parts))


def preset_or_default(s, preset):
    preset = preset or s.default_preset
    if not preset:
        raise SystemExit(f"No default preset for {platform.system()}; pass --preset.")
    return preset


def run(s, args, cwd=None, check=True, capture=False, **kwargs):
    """Run a command, given as a list of arguments, in cwd (default: the repo root; a
    relative cwd is under it).

    The command is echoed first. With capture, its stdout is returned as text instead of
    shown. A failing command stops the task with its exit status unless check is False.
    Other keyword arguments go to subprocess.run (input=, stdout=).
    """
    args = [str(a) for a in args]
    program = shutil.which(args[0])
    if program is None:
        raise SystemExit(f"{args[0]} not found on PATH.")
    workdir = path(s, cwd) if cwd else s.root
    print(f"$ {shlex.join(args)}", file=sys.stderr, flush=True)
    if capture:
        kwargs.update(stdout=subprocess.PIPE, text=True)
    result = subprocess.run([program, *args[1:]], cwd=workdir, check=False, **kwargs)
    if check and result.returncode != 0:
        print(
            f"error: {args[0]} exited with status {result.returncode}", file=sys.stderr
        )
        raise SystemExit(result.returncode)
    return result


def remove(*targets):
    """Remove files and directory trees; missing ones are skipped."""
    for target in targets:
        if os.path.isdir(target) and not os.path.islink(target):
            print(f"Removing {target}", file=sys.stderr)
            shutil.rmtree(target)
        elif os.path.lexists(target):
            print(f"Removing {target}", file=sys.stderr)
            os.remove(target)


def arg(name):
    """A task argument mise parsed from the task's #USAGE spec, or None if not given."""
    return os.environ.get("usage_" + name.replace("-", "_"))


def flag(name, default=False):
    """A boolean flag from the #USAGE spec (mise passes "true" or "false")."""
    value = arg(name)
    return default if value is None else value == "true"
