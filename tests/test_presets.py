import os

from bg_tasks import _util, presets
from conftest import Recorder, write_json


def settings(root, **bg):
    return _util.settings(Recorder(bg={"root": str(root), **bg}))


def test_build_type_own_value_wins_over_inherits(repo):
    assert presets.build_type(settings(repo), "dev-unix") == "Debug"


def test_build_type_from_later_inherit(repo):
    # "common" sets no build type, so "rel" (second in inherits) supplies it.
    assert presets.build_type(settings(repo), "rel-unix") == "Release"


def test_build_type_of_build_preset_follows_configure_preset(repo):
    assert presets.build_type(settings(repo), "rel-build") == "Release"


def test_build_type_missing_or_unknown(repo):
    s = settings(repo)
    assert presets.build_type(s, "plain") is None
    assert presets.build_type(s, "nope") is None


def test_binary_dir_macros_and_relative_paths(repo):
    s = settings(repo)
    assert presets.binary_dir(s, "dev-unix") == str(repo / "build" / "dev-unix")
    assert presets.binary_dir(s, "ci-ubuntu") == str(repo / "build")
    assert presets.binary_dir(s, "plain") == str(repo / "out" / "plain")


def test_included_files_are_read_once_they_exist(repo):
    s = settings(repo)
    assert presets.build_type(s, "conan-release") is None
    write_json(
        repo / "conan" / "CMakePresets.json",
        {"version": 4, "configurePresets": [
            {"name": "conan-release", "cacheVariables": {"CMAKE_BUILD_TYPE": "Release"}}
        ]},
    )
    assert presets.build_type(s, "conan-release") == "Release"


def test_presets_file_is_read_as_if_staged_in_source_dir(tmp_path):
    # earthquack: DuckDBPresets.json lives at the root, is copied into duckdb/, and includes
    # ../MyPresets.json relative to duckdb/.
    write_json(tmp_path / "DuckDBPresets.json", {"version": 4, "include": ["../MyPresets.json"]})
    write_json(
        tmp_path / "MyPresets.json",
        {"version": 4, "configurePresets": [
            {"name": "dev-unix", "binaryDir": "${sourceDir}/../build/dev-unix",
             "cacheVariables": {"CMAKE_BUILD_TYPE": "RelWithDebInfo"}}
        ]},
    )
    os.makedirs(tmp_path / "duckdb")
    s = settings(tmp_path, cmake_source_dir="duckdb", presets_file="DuckDBPresets.json")
    assert presets.build_type(s, "dev-unix") == "RelWithDebInfo"
    assert presets.binary_dir(s, "dev-unix") == str(tmp_path / "build" / "dev-unix")


def test_inherit_cycle_does_not_hang(tmp_path):
    write_json(
        tmp_path / "CMakePresets.json",
        {"version": 4, "configurePresets": [
            {"name": "a", "inherits": "b"}, {"name": "b", "inherits": "a"}
        ]},
    )
    assert presets.build_type(settings(tmp_path), "a") is None
