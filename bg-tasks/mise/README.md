# bg-tasks for mise (prototype)

The shared bg-tasks as [mise](https://mise.jdx.dev/tasks/) tasks, as an alternative to the invoke
package in `../src`. These are the same tasks (`setup`, `deps`, `config`, `build`, `fullbuild`,
`test`, `tidy`, `clean`, `conanclean`, `cleanall`), with the same arguments and settings.

The tasks are declared in `tasks.toml` (and the opt-in ones in `extras.toml`): each has a
description, a `usage` spec for its arguments, and a `run` line that starts `run.py <task>`.
mise parses the arguments and hands them to `run.py` as `usage_*` environment variables, never
through the shell; `run.py` calls the matching function in `bgtasks/cmake.py`. That code runs
every command as a list of arguments, never through a shell, so nothing is ever quoted and the
tasks behave the same on Linux, macOS and Windows. Files are changed from Python.

The `run` lines find `run.py` through `MISE_TASK_DIR`, the directory of the TOML file that
defines the task: in a repo that includes the tasks, mise's cached copy of bg-ci.

## Using it in a repo

The repo's `mise.toml` includes the tasks from bg-ci, pinned to a tag or commit:

```toml
[settings]
# Including tasks from a git:: source is experimental in mise.
experimental = true

[task_config]
includes = [
  "git::https://github.com/BigGeo-GIV/bg-ci.git//bg-tasks/mise/tasks.toml?ref=<tag>",
  # Opt-in tasks (docs):
  # "git::https://github.com/BigGeo-GIV/bg-ci.git//bg-tasks/mise/extras.toml?ref=<tag>",
  # The repo's own tasks; listed last, so they replace shared tasks of the same name.
  ".mise/tasks",
]
```

Then `mise tasks` lists the tasks and `mise run <task> --help` shows each one's options:

```sh
mise run fullbuild
mise run test --extended
mise run deps --preset dev-unix --force 'c-ares/*'
```

mise clones the repo once into its cache. A branch `ref` does not pick up new commits until
`mise cache clear`, so pin a tag or a full commit hash (mise does not accept a short one). The tasks need Python 3.11 or newer on `PATH` as
`python`; a repo can have mise provide it with `[tools] python = "3.12"`.

### The repo's own tasks

A task with the name of a shared task replaces it: a `[tasks.<name>]` table in the repo's
`mise.toml`, or a file task in `.mise/tasks/`. Tasks in any language can find the build the
shared `test` would use with `mise run -q build-dir`. For example, as `.mise/tasks/test`:

```python
#!/usr/bin/env python
#MISE description="Run the repo's own test runner"
#USAGE flag "--preset <preset>" help="Preset whose build to test"
import os
import subprocess
import sys

preset = os.environ.get("usage_preset")
cmd = ["mise", "run", "-q", "build-dir", *(["--preset", preset] if preset else [])]
build = subprocess.run(cmd, capture_output=True, text=True, check=True).stdout.strip()
sys.exit(subprocess.run([os.path.join(build, "test", "unittest")]).returncode)
```

## Settings

Set per repo in `bg-tasks.toml` at the repo root, or per machine through `BG_<NAME>`
environment variables, for example in `mise.local.toml`:

```toml
# bg-tasks.toml
conan_output_folder = "conan"
test_parallel = false

[conan_profile]
Linux = "conan-profile"
Darwin = "conan-profile-macos"
```

```toml
# mise.local.toml
[env]
BG_TEST_TIMEOUT = "600"
BG_PRESETS = '{"Linux": "dev-clang"}'
```

An environment value is read as JSON if it parses, else as a string. A table (`presets`,
`conan_profile` when a table) overrides only the platforms it names. The settings and their
defaults are the fields of `Settings` in `bgtasks/__init__.py`, each with a comment.

## In CI

The shared workflow's invoke calls map one to one:

| invoke | mise |
|---|---|
| `invoke setup` | `mise run setup` |
| `invoke deps --buildtype Release` | `mise run deps --buildtype Release` |
| `invoke config --no-ninja --preset ci-<os>` | `mise run config --no-ninja --preset ci-<os>` |
| `invoke build --preset ci-<os>` | `mise run build --preset ci-<os>` |
| `invoke test [--extended]` | `mise run test [--extended]` |

## Differences from the invoke tasks

- No `--dry`. `mise run --dry-run` only lists the tasks it would run.
- Settings move from `tasks.py` keyword arguments and `invoke.yaml` to `bg-tasks.toml`, and
  `INVOKE_BG_<NAME>` becomes `BG_<NAME>`.
- `exclude=` and `ns.add_task` become a task of the same name in the repo's `mise.toml` or
  `.mise/tasks/`.
- `bg_tasks.build_dir` and `bg_tasks.run` become `mise run -q build-dir` and the repo's own
  `subprocess.run`.
