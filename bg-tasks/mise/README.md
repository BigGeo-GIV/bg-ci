# bg-tasks

Shared [mise](https://mise.jdx.dev/tasks/) tasks for BigGeo's Conan + CMake repos: `setup`,
`deps`, `config`, `build`, `fullbuild`, `test`, `tidy`, `format`, `clean`, `conanclean` and
`cleanall`.
A repo includes them from its `mise.toml`, sets its settings in `bg-tasks.toml`, and adds its
own tasks next to them.

The tasks are declared in `tasks.toml`: each has a description, a `usage` spec for its
arguments, and a `run` line that starts `run.py <task>`. mise parses the arguments and hands
them to `run.py` as `usage_*` environment variables, never through the shell; `run.py` calls the
matching function in `bgtasks/cmake.py`. That code runs every command as a list of arguments,
never through a shell, so nothing is ever quoted and the tasks behave the same on Linux, macOS
and Windows. Files are changed from Python.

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

Chain tasks with `:::`, each with its own options:

```sh
mise run clean ::: fullbuild --preset rel-unix ::: test --preset rel-unix --extended
```

mise runs chained tasks in parallel unless one waits for another, so each shared task declares
the tasks it comes after with `wait_for`: clean (and cleanall, conanclean), then setup, deps,
config, build (or fullbuild), then test, tidy and build-dir. build, fullbuild, test and tidy
also come after format, which changes the sources. Chained, they run in that order whatever
order they are typed in, and a failure stops the tasks waiting on it. `wait_for` never
adds a task to the run: `mise run test` only tests.

A repo's own tasks join the order with their own `wait_for`, such as `wait_for = ["build"]`.
Tasks that nothing orders, and chains against the order (`test ::: clean`), run in parallel; a
repo that wants every chain run one task at a time, in the order typed, can set `jobs = 1`
under `[settings]` in its `mise.toml`.

mise clones the repo once into its cache. A branch `ref` does not pick up new commits until
`mise cache clear`, so pin a tag or a full commit hash (mise does not accept a short one, and
mise 2026.3.8 crashes on a commit hash). The tasks need Python 3.11 or newer on `PATH` as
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

bg-ci's shared workflow (`.github/workflows/ci.yml`) runs the tasks with invoke by default. A
repo on mise sets `task_runner: mise`:

```yaml
jobs:
  ci:
    uses: BigGeo-GIV/bg-ci/.github/workflows/ci.yml@v4.x
    with:
      task_runner: mise
```

The jobs then install mise with `jdx/mise-action` (the `mise_version` input pins it) and trust
the checkout through `MISE_TRUSTED_CONFIG_PATHS`, so no `mise trust` step is needed. The calls
map one to one:

| invoke | mise |
|---|---|
| `invoke setup` | `mise run setup` |
| `invoke deps --buildtype Release` | `mise run deps --buildtype Release` |
| `invoke config --no-ninja --preset ci-<os>` | `mise run config --no-ninja --preset ci-<os>` |
| `invoke build --preset ci-<os>` | `mise run build --preset ci-<os>` |
| `invoke test [--extended]` | `mise run test [--extended]` |
| `invoke py.install py.test` | `mise run py:install ::: py:test` |

The shared `lint.yml` takes the same `task_runner` input. With mise, its clang-format step runs
`mise run format`, which runs the repo's `cmake/lint.cmake` (the `format_script` setting) as the
invoke mode does; the clang-format version is still the one the workflow installs with pip.

The Python job expects the repo to define `py:install` and `py:test` tasks itself. The jobs still
install conan with Poetry from the repo's `pyproject.toml`, as they do for invoke.

## In Docker

`docker-setup.sh` sets up a Debian or Ubuntu image to run the tasks: mise, Python 3.12 (the
tasks need 3.11 or newer, newer than Ubuntu 22.04's) and Conan. A Dockerfile fetches it at the
same bg-ci ref as the repo's `mise.toml` includes, then puts mise's shims on `PATH` and trusts
the repo:

```dockerfile
ADD https://raw.githubusercontent.com/BigGeo-GIV/bg-ci/<tag>/bg-tasks/mise/docker-setup.sh /tmp/
RUN sh /tmp/docker-setup.sh
ENV PATH=/root/.local/share/mise/shims:$PATH \
    MISE_TRUSTED_CONFIG_PATHS=/repo
```

Later steps run `mise run <task>`, `python` and `conan` as usual. Its mise version matches the
`mise_version` default of the shared workflows; keep the two in step.

## Moving a repo from invoke

- Replace `tasks.py` with the include above, and move its settings to `bg-tasks.toml`.
- The repo's own tasks become `[tasks.<name>]` tables in `mise.toml` or files in
  `.mise/tasks/`; give them a `wait_for` to join the order.
- Choose a preset with `--preset`; a default other than the platform's goes in the `presets`
  setting.
- There is no `--dry`. `mise run --dry-run` only lists the tasks it would run.

## mise or invoke

What moving to mise gains:

- No shell. Commands run as argument lists. invoke's `c.run` passes every command through a
  shell, so shared invoke tasks need workarounds for sh and cmd.exe: quoting every argument,
  `cd /d` instead of `c.cd`, a pty switch, changing files only through `cmake -E`, and writing
  large input to a file because invoke's `in_stream` is slow.
- Checked arguments. mise rejects unknown flags and values outside a flag's `choices` before
  the task starts, and builds `--help` from the usage spec. invoke passes every argument as a
  string, so `--cpus` is converted by hand and a mistyped `--buildtype` reaches Conan.
- No Python package to install. A repo includes `tasks.toml` from bg-ci at a tag; it needs no
  dev dependency, lockfile entry or virtualenv just to run the tasks.
- Simpler overrides. A repo replaces a shared task by defining one with the same name, in TOML,
  Python or shell, instead of leaving it out of an invoke collection and adding its own.
- Room to grow. The same `mise.toml` can pin tool versions (Python, CMake, Ninja), and a repo's
  own tasks can be written in any language.

What moving to mise costs:

- Including tasks from a `git::` source is experimental in mise: every repo has to set
  `experimental = true`, and the feature may change. Pin the mise version in CI.
- One more tool on every developer machine and CI runner. invoke comes with the Python
  environment the repos already set up.
- mise changes quickly and deprecates features (the `arg()`/`option()`/`flag()` templates are
  due to be removed in 2027.5.0), so upgrades need watching.
- A repo's own Python tasks cannot import the shared code. They get the build dir from
  `mise run -q build-dir`; with a shared invoke package they could call its functions
  directly.
- Updating the tasks means bumping the include's `ref` in each repo (a tag or a full commit
  hash); a branch `ref` is cached until `mise cache clear`. With a shared invoke package it
  would be a lockfile update.
- Each task's run line still starts `run.py` through `sh` or `cmd`. Only a fixed, quoted path
  goes through it; the exception is a task with no arguments, where mise appends any given to
  the run line and `run.py` rejects them.
- No `--dry`.
- Still needs Python 3.11 or newer on `PATH` as `python`.
- Not yet tried on Windows or macOS, or in CI.
