"""Shared invoke tasks for BigGeo C++ repos.

A repo's tasks.py:

    import bg_tasks

    ns = bg_tasks.namespace(__file__)

`ns` is the collection invoke looks for; repo-specific tasks are added to it with ns.add_task.
"""

import os
from dataclasses import asdict

from invoke import Collection

from . import _util, cmake, extras, presets
from ._util import Settings

__all__ = ["CORE_TASKS", "Settings", "build_dir", "cmake", "extras", "namespace", "presets", "run"]

CORE_TASKS = (
    cmake.setup,
    cmake.deps,
    cmake.config,
    cmake.build,
    cmake.fullbuild,
    cmake.test,
    cmake.tidy,
    cmake.clean,
    cmake.conanclean,
    cmake.cleanall,
)


def namespace(tasks_file=None, *, exclude=(), **settings):
    """A Collection with the core tasks, configured with the repo's settings.

    tasks_file: pass __file__ from tasks.py so commands run from the repo root wherever
        `inv` is started.
    exclude: names of core tasks to leave out, e.g. to add a replacement with the same name.
    settings: overrides for the fields of bg_tasks.Settings.
    """
    unknown = set(settings) - Settings.names()
    if unknown:
        raise TypeError(f"Unknown bg_tasks settings: {', '.join(sorted(unknown))}")
    not_core = set(exclude) - {t.name for t in CORE_TASKS}
    if not_core:
        raise TypeError(f"Not core tasks: {', '.join(sorted(not_core))}")
    if tasks_file is not None:
        settings["root"] = os.path.dirname(os.path.abspath(tasks_file))

    ns = Collection()
    for t in CORE_TASKS:
        if t.name not in exclude:
            ns.add_task(t)
    # Register every setting, not just the overrides: invoke only reads INVOKE_BG_<NAME>
    # environment variables for keys the config already has.
    ns.configure({"bg": {**asdict(Settings()), **settings}})
    return ns


def build_dir(c, preset=None):
    """The CMake binary dir `inv test` would use: the preset's, or the only configured build.

    For a repo's own tasks, e.g. a test runner that is not CTest.
    """
    return cmake.find_build_dir(_util.settings(c), preset)


def run(c, command, cwd=None, **kwargs):
    """c.run from the repo root (or cwd, relative to the root), with a pty off Windows: how the
    shared tasks run."""
    return _util.run(c, _util.settings(c), command, cwd=cwd, **kwargs)
