"""Settings lookup and command helpers shared by every task module."""

import os
import platform
import shlex
import subprocess
from dataclasses import asdict, dataclass, field, fields

from invoke.exceptions import Exit


@dataclass
class Settings:
    """Every setting a repo can override, through bg_tasks.namespace(**settings), an invoke.yaml
    `bg:` section, or INVOKE_BG_<NAME> environment variables. The defaults are the field values.
    """

    # Repo root that commands run in and relative paths resolve against. namespace(__file__)
    # sets it to the directory of tasks.py; unset, it is the current directory.
    root: str | None = None
    # Default CMake preset per platform.system().
    presets: dict[str, str] = field(
        default_factory=lambda: {"Linux": "dev-unix", "Darwin": "dev-unix", "Windows": "dev-win64"}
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
    # Conan profile name or path; a dict maps platform.system() to one.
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
    # tidy: ref whose merge-base with HEAD is the default --base, and the files it checks.
    tidy_base: str = "origin/HEAD"
    tidy_globs: list[str] = field(default_factory=lambda: ["*.cpp", "*.hpp"])
    docs_dir: str = "docs"

    @classmethod
    def names(cls):
        return {f.name for f in fields(cls)}

    @property
    def default_preset(self):
        return self.presets.get(platform.system())


IS_WINDOWS = platform.system() == "Windows"


def settings(c):
    """The Settings for this context: the defaults overlaid with the `bg` config section."""
    overrides = c.config.get("bg") or {}
    unknown = set(overrides) - Settings.names()
    if unknown:
        raise Exit(f"Unknown bg settings: {', '.join(sorted(unknown))}")
    merged = asdict(Settings())
    for key, value in overrides.items():
        if isinstance(merged[key], dict) and isinstance(value, dict):
            value = {**merged[key], **value}
        merged[key] = value
    s = Settings(**merged)
    s.root = os.path.abspath(s.root or os.getcwd())
    if isinstance(s.conan_profile, dict):
        s.conan_profile = s.conan_profile.get(platform.system())
    return s


def path(s, *parts):
    """An absolute path under the repo root."""
    return os.path.normpath(os.path.join(s.root, *parts))


def preset_or_default(s, preset):
    preset = preset or s.default_preset
    if not preset:
        raise Exit(f"No default preset for {platform.system()}; pass --preset.")
    return preset


def quote(arg):
    """Quote one argument for the shell invoke runs (cmd.exe on Windows, sh elsewhere)."""
    if not IS_WINDOWS:
        return shlex.quote(arg)
    # Always double-quote, so cmd.exe leaves operators such as | and & in the argument.
    quoted = subprocess.list2cmdline([arg])
    return quoted if quoted.startswith('"') else f'"{quoted}"'


def cmake_e(c, s, command, *args):
    """Change files with `cmake -E <command> <args>`, which works the same under sh and cmd.exe.

    Every filesystem change goes through c.run like this, so `inv --dry` echoes it instead of
    making it; no task checks for --dry itself.
    """
    return run(c, s, " ".join(["cmake -E", command, *(quote(a) for a in args)]))


def run(c, s, cmd, cwd=None, **kwargs):
    """Run cmd in cwd (default: the repo root; a relative cwd is under it); with a pty off
    Windows unless told otherwise."""
    kwargs.setdefault("pty", not IS_WINDOWS)
    # Not c.cd: it backslash-escapes spaces, which cmd.exe does not understand.
    cd = "cd /d" if IS_WINDOWS else "cd"
    return c.run(f"{cd} {quote(path(s, cwd) if cwd else s.root)} && {cmd}", **kwargs)
