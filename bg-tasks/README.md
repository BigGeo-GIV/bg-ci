# bg-tasks

Shared [invoke](https://www.pyinvoke.org/) tasks for BigGeo's Conan + CMake repos. One
implementation of `setup`, `deps`, `config`, `build`, `fullbuild`, `test`, `tidy`, `clean`,
`conanclean` and `cleanall`; each repo keeps a short `tasks.py` with its settings and its own
extra tasks.

## Using it in a repo

The package lives in the `bg-tasks/` directory of bg-ci. Add it to the repo's dev group as a
git dependency (until it is published):

```toml
[tool.poetry.group.dev.dependencies]
bg-tasks = { git = "https://github.com/BigGeo-GIV/bg-ci.git", subdirectory = "bg-tasks", branch = "v4.x" }
```

Then `tasks.py` becomes:

```python
import bg_tasks

ns = bg_tasks.namespace(__file__)
```

Passing `__file__` makes every command run from the repo root, wherever `inv` is started.

### Customizing

`namespace` takes the repo's settings (see Settings) as keyword arguments. The result is an
ordinary invoke `Collection`, so a repo adds its own tasks and collections to it:

```python
import bg_tasks
from bg_tasks import extras

ns = bg_tasks.namespace(
    __file__,
    conan_profile={"Linux": "conan-profile", "Darwin": "conan-profile-macos"},
    test_parallel=False,
)
ns.add_task(extras.docs)
```

To replace a core task, leave it out with `exclude` and add the repo's own under the same name.
`bg_tasks.build_dir` finds the build the shared `test` would use, and `bg_tasks.run` runs a
command from the repo root the way the shared tasks do:

```python
import os

import bg_tasks
from invoke import task


@task(help={"preset": "Preset whose build to test (default: the only configured build)"})
def test(c, preset=None):
    """Run the repo's own test runner."""
    bg_tasks.run(c, os.path.join(bg_tasks.build_dir(c, preset), "test", "unittest"))


ns = bg_tasks.namespace(__file__, exclude=["test"])
ns.add_task(test)
```

A repo's own task that needs the Conan install can call `bg_tasks.cmake.deps(c, ...)` directly.

## Tasks

| Task | What it does |
|---|---|
| `setup [--ref]` | `conan config install` the bg-conan config, optionally a branch or tag of it |
| `deps [--preset] [--buildtype] [--profile] [--force]` | `conan install`; the build type comes from the preset's `CMAKE_BUILD_TYPE` unless `--buildtype` is given |
| `config [--preset] [--no-ninja] [--install-path]` | `cmake --preset` |
| `build [--preset] [--cpus] [--target]` | `cmake --build --preset` |
| `fullbuild [--preset] ...` | `deps`, `config` and `build` for one preset; stops at the first step that fails |
| `test [--preset] [--extended] [--regex] [--exclude]` | `ctest` on the pre-checkin suite (`-R pre`); `--regex` replaces that filter |
| `clean [--preset]` | Removes `build/` (or one preset's build) and stray `CMakeCache.txt`/`DartConfiguration.tcl` |
| `conanclean` | Removes `conan/` |
| `cleanall` | `clean` and `conanclean` |
| `tidy [--preset] [--base] [--fix]` | clang-tidy on the C++ lines changed since `--base` (default: merge-base with `tidy_base`, `origin/HEAD`) |
| `extras.docs` | `poxy docs` |

`test`, `tidy` and `bg_tasks.build_dir` use `build/<preset>`. Without `--preset` they use
`build/` itself if it is configured (CI presets build there), or else the only configured build
under it; with several, pass `--preset`.

Every change to files, including `clean` and the presets staging, is a command run through
`c.run` (`cmake -E rm`, `cmake -E copy`, ...), so invoke's own `inv --dry <task>` prints all of
it and changes nothing. Keep it that way in new tasks: change files with commands, not Python.

bg-ci's shared workflow runs `setup`, `deps --buildtype`, `config --no-ninja --preset`,
`build --preset` and `test [--extended]` without a preset. Keep those working.

## Settings

Set per repo through `bg_tasks.namespace(**settings)`, or per machine through an `invoke.yaml`
`bg:` section or `INVOKE_BG_<NAME>` environment variables. The settings and their defaults
are the fields of the `bg_tasks.Settings` dataclass (`src/bg_tasks/_util.py`), each with a
comment. The most used:

| Setting | Default | |
|---|---|---|
| `presets` | `dev-unix` (Linux, macOS), `dev-win64` (Windows) | Default preset per `platform.system()`; a partial dict overrides only those platforms |
| `conan_profile` | `bg-profile` | Name or path, or a dict per platform |
| `conan_output_folder` | none | `conan install --output-folder`, may use `{preset}` |
| `conan_config_ref` | none | Pin `setup` to a branch or tag of bg-conan |
| `cmake_source_dir` / `presets_file` | `.` / none | Run CMake in a subdirectory, with a presets file staged into it while CMake runs |
| `test_parallel`, `test_timeout`, `test_pre_regex` | `True`, `3600`, `pre` | ctest options |

## Development

From this directory:

```sh
uv sync
```
