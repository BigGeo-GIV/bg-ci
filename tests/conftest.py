import json
import os
from contextlib import contextmanager

import pytest
from invoke import Config, Context, Result
from invoke.exceptions import UnexpectedExit


class Recorder(Context):
    """A Context that records the commands our tasks run, and the directory they pass to c.cd,
    instead of running them. Only our side of the invoke API is exercised: what we pass to
    c.cd and c.run, and what we do with the Result or UnexpectedExit we get back."""

    def __init__(self, bg=None, fail=()):
        super().__init__(config=Config(overrides={"bg": bg or {}}))
        self.calls = []
        self.fail = fail
        self.stdout = {}
        self._dirs = []

    @contextmanager
    def cd(self, path):
        self._dirs.append(path)
        try:
            yield
        finally:
            self._dirs.pop()

    def run(self, command, **kwargs):
        cwd = self._dirs[-1] if self._dirs else None
        self.calls.append((cwd, command, kwargs))
        result = Result(
            command=command,
            stdout=next((out for key, out in self.stdout.items() if key in command), ""),
            exited=1 if any(f in command for f in self.fail) else 0,
        )
        if result.failed and not kwargs.get("warn"):
            raise UnexpectedExit(result)
        return result

    @property
    def commands(self):
        return [command for _, command, _ in self.calls]


def write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(data, f)


@pytest.fixture
def repo(tmp_path):
    """A bg-core-like repo: hidden base presets, a user presets file including a missing
    Conan-generated file, and build/<preset> binary dirs."""
    write_json(
        tmp_path / "CMakePresets.json",
        {
            "version": 4,
            "configurePresets": [
                {"name": "common", "hidden": True, "binaryDir": "${sourceDir}/build/${presetName}"},
                {"name": "rel", "hidden": True, "cacheVariables": {"CMAKE_BUILD_TYPE": "Release"}},
                {
                    "name": "dev-unix",
                    "inherits": ["common"],
                    "cacheVariables": {"CMAKE_BUILD_TYPE": {"type": "STRING", "value": "Debug"}},
                },
                {"name": "rel-unix", "inherits": ["common", "rel"]},
                {"name": "ci-ubuntu", "inherits": "rel", "binaryDir": "${sourceDir}/build"},
                {"name": "plain", "binaryDir": "out/plain"},
                {"name": "coverage", "inherits": "rel", "binaryDir": "${sourceDir}/build/cov"},
            ],
            "buildPresets": [{"name": "rel-build", "configurePreset": "rel-unix"}],
        },
    )
    write_json(tmp_path / "CMakeUserPresets.json", {"version": 4, "include": ["conan/CMakePresets.json"]})
    return tmp_path


def configure_dir(path):
    """Make path look like a configured CMake binary dir."""
    os.makedirs(path, exist_ok=True)
    (path / "CMakeCache.txt").write_text("")


@pytest.fixture
def ctx(repo):
    return lambda fail=(), **bg: Recorder(bg={"root": str(repo), **bg}, fail=fail)
