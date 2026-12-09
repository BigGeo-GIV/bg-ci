"""Run one bg-task: `python run.py <task>`, as the tasks in tasks.toml do.

mise parses each task's arguments from its `usage` spec and passes them as usage_*
environment variables, which the entries below read.
"""

import sys

import cmake_tasks
from common import arg, flag, settings

TASKS = {
    "setup": lambda s: cmake_tasks.setup(s, ref=arg("ref")),
    "deps": lambda s: cmake_tasks.deps(
        s,
        preset=arg("preset"),
        buildtype=arg("buildtype"),
        profile=arg("profile"),
        force=arg("force"),
    ),
    "config": lambda s: cmake_tasks.config(
        s,
        preset=arg("preset"),
        ninja=flag("ninja", True),
        install_path=arg("install-path"),
    ),
    "build": lambda s: cmake_tasks.build(
        s, preset=arg("preset"), cpus=arg("cpus"), target=arg("target")
    ),
    "fullbuild": lambda s: cmake_tasks.fullbuild(
        s,
        preset=arg("preset"),
        profile=arg("profile"),
        ninja=flag("ninja", True),
        cpus=arg("cpus"),
        target=arg("target"),
    ),
    "test": lambda s: cmake_tasks.test(
        s,
        preset=arg("preset"),
        extended=flag("extended"),
        regex=arg("regex"),
        exclude=arg("exclude"),
    ),
    "tidy": lambda s: cmake_tasks.tidy(
        s, preset=arg("preset"), base=arg("base"), fix=flag("fix")
    ),
    "format": lambda s: cmake_tasks.format(s, check=flag("check")),
    "clean": lambda s: cmake_tasks.clean(s, preset=arg("preset")),
    "conanclean": cmake_tasks.conanclean,
    "cleanall": cmake_tasks.cleanall,
    "build-dir": lambda s: print(cmake_tasks.find_build_dir(s, arg("preset"))),
}


def main():
    if len(sys.argv) != 2 or sys.argv[1] not in TASKS:
        sys.exit(f"usage: run.py {{{','.join(TASKS)}}}")
    TASKS[sys.argv[1]](settings())


if __name__ == "__main__":
    main()
