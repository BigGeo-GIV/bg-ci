# bg-tasks

Shared [invoke](https://www.pyinvoke.org/) tasks for BigGeo's Conan + CMake repos (bg-core,
bg-search, BG-TIFF, earthquack). One implementation of `setup`, `deps`, `config`, `build`,
`fullbuild`, `test`, `tidy`, `clean`, `conanclean` and `cleanall`; each repo keeps a short `tasks.py` with
its settings and its own extra tasks.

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

### bg-core

```python
import bg_tasks
import pytasks
from bg_tasks import extras
from invoke import Collection

ns = bg_tasks.namespace(__file__)
ns.add_task(extras.docs)
ns.add_collection(Collection.from_module(pytasks, "py"))
```

`pytasks.py` stays in bg-core. Replace its `from cpptasks import deps` with
`from bg_tasks import cmake` and call `cmake.deps(c, buildtype="Release", profile=profile)`:
`Collection.from_module` collects every task a module imports by name, which is why it
currently lists a stray `py.deps`. Delete the empty, tracked `invoke.py` at the
repo root while at it: it hides the real package, so `python -m invoke` does nothing there.

### bg-search

```python
import bg_tasks
from bg_tasks import extras

ns = bg_tasks.namespace(__file__)
ns.add_task(extras.docs)
```

`cpptasks.py` can be deleted; `deps --force` is in the shared `deps`.

### earthquack

```python
import os

import bg_tasks
from invoke import task


@task(help={
    "preset": "Preset whose build to test (default: the only configured build)",
    "extended": "Also run tests tagged [slow]",
})
def test(c, preset=None, extended=False):
    """Run the extension's sqllogictests (everything but [slow] by default)."""
    runner = os.path.join(bg_tasks.build_dir(c, preset), "test", "unittest")
    tests = os.path.join(os.path.dirname(__file__), "test", "sql", "*")
    bg_tasks.run(c, f'{runner} "{tests}"' + ("" if extended else ' "~[slow]"'))


ns = bg_tasks.namespace(
    __file__,
    cmake_source_dir="duckdb",
    presets_file="DuckDBPresets.json",
    exclude=["test"],
)
ns.add_task(test)
```

The DuckDB test runner is earthquack's own; `bg_tasks.build_dir` finds the build it tests the
same way the shared `test` does, and `bg_tasks.run` runs it from the repo root.

### BG-TIFF

```python
import bg_tasks

ns = bg_tasks.namespace(
    __file__,
    conan_profile={"Linux": "conan-profile", "Darwin": "conan-profile-macos"},
    conan_output_folder="build/{preset}",
    conan_graph_file="build/{preset}/conan-install.json",
    conan_update=False,
    test_parallel=False,
    tidy_base="origin/main",
)
# publish, upload_deps and docker stay in BG-TIFF and are added with ns.add_task.
```

`CONAN_PROFILE`/`PRESET` environment variables become `INVOKE_BG_CONAN_PROFILE` and an
`invoke.yaml` `bg: presets:` entry (see Settings).

## Tasks

| Task | What it does |
|---|---|
| `setup [--ref]` | `conan config install` the bg-conan config, optionally a branch or tag of it |
| `deps [--preset] [--buildtype] [--profile] [--force]` | `conan install`; the build type comes from the preset's `CMAKE_BUILD_TYPE` unless `--buildtype` is given |
| `config [--preset] [--no-ninja] [--install-path]` | `cmake --preset` |
| `build [--preset] [--cpus] [--target]` | `cmake --build --preset` |
| `fullbuild [--preset] ...` | `deps`, `config` and `build` for one preset |
| `test [--preset] [--extended] [--regex] [--exclude]` | `ctest` on the pre-checkin suite (`-R pre`); `--regex` replaces that filter |
| `clean [--preset]` | Removes `build/` (or one preset's build) and stray `CMakeCache.txt`/`DartConfiguration.tcl` |
| `conanclean` | Removes `conan/` |
| `cleanall` | `clean` and `conanclean` |
| `tidy [--preset] [--base] [--fix]` | clang-tidy on the C++ lines changed since `--base` (default: merge-base with `tidy_base`, `origin/HEAD`) |
| `extras.docs` | `poxy docs` |

Without `--preset`, `test`, `tidy` and `bg_tasks.build_dir` use the only configured build under
`build/` (in CI that is `build/` itself); with several, the platform's default preset.

Every change to files, including `clean` and the presets staging, is a command run through
`c.run` (`cmake -E rm`, `cmake -E copy`, ...), so invoke's own `inv --dry <task>` prints all of
it and changes nothing. Keep it that way in new tasks: change files with commands, not Python.

bg-ci's shared workflow depends on `setup`, `deps --buildtype`, `config --no-ninja --preset`,
`build --preset`, `test [--extended]` without a preset, and (bg-core) `py.install py.test`. All
keep working.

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

## Changes from the per-repo tasks

These are the behaviour changes a repo picks up when it switches:

- **`deps` takes its build type from the preset.** The same preset names mean different build
  types across repos (`dev-unix` is Debug in BG-TIFF and RelWithDebInfo in bg-core), so
  reading the preset installs the right one everywhere. The presets are read from JSON, not
  with `cmake -N`, because `CMakeUserPresets.json` includes the Conan-generated presets that
  do not exist before the first `deps`.
- **`build --target` works.** The old tasks appended the target as a bare argument, which
  cmake ignores (`Unknown argument`), and earthquack passed the word `None` when no target was
  given.
- **`test --regex` replaces the `pre` filter** on purpose. bg-core and bg-search passed
  `-R pre -R <regex>`, which only worked because ctest keeps the last `-R`. `--exclude` can
  now be combined with `--extended`.
- **`test` points ctest at the preset's binary dir** (read from the preset), not at its `test/`
  subdirectory. ctest finds the tests in subdirectories either way.
- **earthquack:** the presets file staged into `duckdb/` is removed even when CMake fails, and
  restored if one was there. In the `test` above, `--extended` runs every test, as the old help
  said; the old task ran only the `[slow]` ones. The macOS default preset becomes `dev-unix` (it was
  `ci-macos`); keep the old one with `presets={"Darwin": "ci-macos"}`.
- **`fullbuild`** fails when a step fails, and `--buildtype` is no longer overwritten by the
  preset.
- **Errors** exit non-zero through invoke's `Exit` instead of printing and calling `exit(1)`
  or returning 0.
- **`clean`/`cleanall`** delete with `cmake -E rm -rf` instead of `rm -rf`, so they work on
  Windows too, and `clean --preset` removes just that build.
- **Commands run from the repo root** even when `inv` is started in a subdirectory.

## Development

From this directory:

```sh
uv sync
```
