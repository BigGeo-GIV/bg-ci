import multiprocessing
import os

import pytest
from invoke import Collection
from invoke.exceptions import Exit, UnexpectedExit

import bg_tasks
from bg_tasks import cmake, extras
from conftest import Recorder, configure_dir, write_json

CPUS = multiprocessing.cpu_count()


# setup -----------------------------------------------------------------------------------------


def test_setup_unpinned_and_pinned(ctx):
    c = ctx()
    cmake.setup(c)
    cmake.setup(c, ref="v2")
    assert c.commands == [
        "conan config install https://github.com/BigGeo-GIV/bg-conan.git -t git",
        "conan config install https://github.com/BigGeo-GIV/bg-conan.git -t git --args '-b v2'",
    ]


def test_setup_uses_configured_ref(ctx):
    c = ctx(conan_config_ref="v1")
    cmake.setup(c)
    assert c.commands[0].endswith("--args '-b v1'")


# deps ------------------------------------------------------------------------------------------


def test_deps_reads_build_type_from_default_preset(ctx, repo):
    c = ctx()
    cmake.deps(c)
    cwd, command, kwargs = c.calls[0]
    assert cwd == str(repo)
    assert command == "conan install . -s build_type=Debug -b missing --update -pr:a=bg-profile"
    assert kwargs["pty"] is True


def test_deps_ci_contract_explicit_buildtype(ctx):
    # bg-ci runs `invoke deps --buildtype Release`.
    c = ctx()
    cmake.deps(c, buildtype="Release")
    assert "-s build_type=Release " in c.commands[0]


def test_deps_falls_back_when_preset_has_no_build_type(ctx, capsys):
    c = ctx()
    cmake.deps(c, preset="plain")
    assert "-s build_type=RelWithDebInfo " in c.commands[0]
    assert "sets no CMAKE_BUILD_TYPE" in capsys.readouterr().out


def test_deps_force_patterns(ctx):
    c = ctx()
    cmake.deps(c, buildtype="Release", force="c-ares/*, grpc/*,")
    assert "-b missing -b 'c-ares/*' -b 'grpc/*' --update" in c.commands[0]


def test_deps_bg_tiff_layout(ctx, repo):
    c = ctx(
        conan_profile={"Linux": "conan-profile", "Darwin": "conan-profile-macos"},
        conan_output_folder="build/{preset}",
        conan_graph_file="build/{preset}/conan-install.json",
        conan_update=False,
    )
    cmake.deps(c, preset="rel-unix")
    graph = repo / "build" / "rel-unix" / "conan-install.json"
    assert c.commands == [
        # The shell redirect needs the graph's directory before conan creates the output folder.
        f"cmake -E make_directory {graph.parent}",
        "conan install . -s build_type=Release -b missing -pr:a=conan-profile "
        f"--output-folder=build/rel-unix --format=json > {graph}",
    ]


def test_no_default_preset_on_platform(ctx):
    c = ctx(presets={"Linux": None, "Darwin": None, "Windows": None})
    with pytest.raises(Exit, match="No default preset"):
        cmake.deps(c)


# config / build --------------------------------------------------------------------------------


def test_config_and_build(ctx, repo):
    c = ctx()
    cmake.config(c, preset="rel-unix")
    cmake.config(c, preset="ci-ubuntu", ninja=False, install_path="/opt/x")
    cmake.build(c, preset="rel-unix", cpus="3", target="bgcore")
    cmake.build(c)
    assert c.commands == [
        "cmake --preset=rel-unix -G Ninja",
        "cmake --preset=ci-ubuntu -DCMAKE_INSTALL_PREFIX=/opt/x",
        "cmake --build --preset=rel-unix --parallel 3 --target bgcore",
        f"cmake --build --preset=dev-unix --parallel {CPUS}",
    ]
    assert {cwd for cwd, _, _ in c.calls} == {str(repo)}


@pytest.fixture
def duck_repo(tmp_path):
    (tmp_path / "DuckDBPresets.json").write_text('{"version": 4}')
    os.makedirs(tmp_path / "duckdb")
    return tmp_path


def duck(fail=(), **bg):
    return Recorder(
        bg={"cmake_source_dir": "duckdb", "presets_file": "DuckDBPresets.json", **bg}, fail=fail
    )


def test_config_stages_presets_file_in_source_dir(duck_repo):
    c = duck(root=str(duck_repo))
    cmake.config(c, preset="dev-unix")
    staged = duck_repo / "duckdb" / "CMakePresets.json"
    assert c.calls == [
        (str(duck_repo), f"cmake -E copy {duck_repo / 'DuckDBPresets.json'} {staged}", {"pty": True}),
        (str(duck_repo / "duckdb"), "cmake --preset=dev-unix -G Ninja", {"pty": True}),
        (str(duck_repo), f"cmake -E rm -f {staged}", {"pty": True}),
    ]


def test_staged_presets_removed_when_cmake_fails(duck_repo):
    c = duck(root=str(duck_repo), fail=("cmake --build",))
    with pytest.raises(UnexpectedExit):
        cmake.build(c, preset="dev-unix")
    assert c.commands[-1] == f"cmake -E rm -f {duck_repo / 'duckdb' / 'CMakePresets.json'}"


def test_existing_presets_file_is_restored_when_cmake_fails(duck_repo):
    staged = duck_repo / "duckdb" / "CMakePresets.json"
    staged.write_text("original")
    backup = f"{staged}.bg-tasks-backup"
    c = duck(root=str(duck_repo), fail=("cmake --build",))
    with pytest.raises(UnexpectedExit):
        cmake.build(c, preset="dev-unix")
    assert [cmd for cmd in c.commands if cmd.startswith("cmake -E")] == [
        f"cmake -E rename {staged} {backup}",
        f"cmake -E copy {duck_repo / 'DuckDBPresets.json'} {staged}",
        f"cmake -E rm -f {staged}",
        f"cmake -E rename {backup} {staged}",
    ]


def test_fullbuild_runs_deps_config_build_for_one_preset(ctx):
    c = ctx()
    cmake.fullbuild(c, preset="rel-unix", cpus=2)
    assert c.commands == [
        "conan install . -s build_type=Release -b missing --update -pr:a=bg-profile",
        "cmake --preset=rel-unix -G Ninja",
        "cmake --build --preset=rel-unix --parallel 2",
    ]


# test ------------------------------------------------------------------------------------------


def ctest(build_dir, *filters):
    return " ".join(
        [f"ctest --test-dir {build_dir} --output-on-failure --timeout 3600 -j {CPUS}", *filters]
    )


def test_test_ci_flat_build_dir(ctx, repo):
    # CI presets (ci-build) put the binary dir straight at build/.
    configure_dir(repo / "build")
    c = ctx()
    cmake.test(c)
    cmake.test(c, extended=True)
    assert c.commands == [ctest(repo / "build", "-R pre"), ctest(repo / "build")]


def test_test_single_configured_preset(ctx, repo):
    configure_dir(repo / "build" / "rel-unix")
    os.makedirs(repo / "build" / "not-configured")
    c = ctx()
    cmake.test(c, regex="foo|bar", exclude="slow")
    assert c.commands == [ctest(repo / "build" / "rel-unix", "-R 'foo|bar'", "-E slow")]


def test_test_several_builds_prefers_default_preset(ctx, repo):
    configure_dir(repo / "build" / "rel-unix")
    configure_dir(repo / "build" / "dev-unix")
    c = ctx()
    cmake.test(c)
    assert c.commands == [ctest(repo / "build" / "dev-unix", "-R pre")]


def test_test_several_builds_without_default_asks_for_preset(ctx, repo):
    configure_dir(repo / "build" / "rel-unix")
    configure_dir(repo / "build" / "deb-unix")
    with pytest.raises(Exit, match="deb-unix, rel-unix.*--preset"):
        cmake.test(ctx())


def test_test_no_build(ctx):
    with pytest.raises(Exit, match="No configured build"):
        cmake.test(ctx())


def test_test_preset_uses_its_binary_dir(ctx, repo):
    configure_dir(repo / "build" / "cov")
    c = ctx()
    cmake.test(c, preset="coverage")
    assert c.commands == [ctest(repo / "build" / "cov", "-R pre")]
    with pytest.raises(Exit, match="does not exist"):
        cmake.test(c, preset="rel-unix")


def test_test_settings(ctx, repo):
    configure_dir(repo / "build")
    c = ctx(test_parallel=False, test_timeout=60, test_pre_regex=None)
    cmake.test(c)
    assert c.commands == [f"ctest --test-dir {repo / 'build'} --output-on-failure --timeout 60"]


def test_test_extended_with_regex_is_an_error(ctx):
    with pytest.raises(Exit):
        cmake.test(ctx(), extended=True, regex="x")


# clean -----------------------------------------------------------------------------------------


def test_clean_and_cleanall(ctx, repo):
    c = ctx()
    cmake.clean(c)
    cmake.cleanall(c)
    clean = (
        f"cmake -E rm -rf {repo / 'build'} {repo / 'CMakeCache.txt'} {repo / 'DartConfiguration.tcl'}"
    )
    assert c.commands == [clean, clean, f"cmake -E rm -rf {repo / 'conan'}"]


def test_clean_one_preset_removes_its_binary_dir(ctx, repo):
    c = ctx()
    cmake.clean(c, preset="coverage")
    assert c.commands == [f"cmake -E rm -rf {repo / 'build' / 'cov'}"]


# helpers for repo tasks ------------------------------------------------------------------------


def test_build_dir_and_run(ctx, repo):
    configure_dir(repo / "build" / "dev-unix")
    c = ctx()
    assert bg_tasks.build_dir(c) == str(repo / "build" / "dev-unix")
    bg_tasks.run(c, "echo hi")
    assert c.calls == [(str(repo), "echo hi", {"pty": True})]


# extras ----------------------------------------------------------------------------------------


def test_tidy(ctx, repo):
    configure_dir(repo / "build" / "rel-unix")
    (repo / "build" / "rel-unix" / "compile_commands.json").write_text("[]")
    c = ctx(tidy_base="origin/main")
    c.stdout["merge-base"] = "abc123\n"
    cmake.tidy(c)
    assert c.commands == [
        "git merge-base HEAD origin/main",
        "git diff -U0 --no-color --no-ext-diff --diff-filter=d abc123 -- '*.cpp' '*.hpp' "
        f"| clang-tidy-diff -p1 -path {repo / 'build' / 'rel-unix'} -j 0 -quiet "
        "-warnings-as-errors='*'",
    ]


def test_tidy_fix_formats_changed_files_and_reports_leftovers(ctx, repo):
    configure_dir(repo / "build")
    (repo / "build" / "compile_commands.json").write_text("[]")
    c = ctx(fail=("clang-tidy-diff",))
    c.stdout["--name-only"] = "a.cpp\nb.hpp\n"
    with pytest.raises(Exit, match="clang-tidy reported diagnostics"):
        cmake.tidy(c, base="HEAD^1", fix=True)
    assert "-fix -j 1" in c.commands[0]
    assert c.commands[-1] == "clang-format -i a.cpp b.hpp"


def test_tidy_needs_compile_commands(ctx, repo):
    configure_dir(repo / "build")
    with pytest.raises(Exit, match="compile_commands.json not found"):
        cmake.tidy(ctx(), base="x")


def test_docs(ctx):
    c = ctx()
    extras.docs(c)
    assert c.commands == ["poxy docs"]


# namespace -------------------------------------------------------------------------------------


def configured(monkeypatch):
    """The settings namespace() passes to Collection.configure."""
    seen = {}
    monkeypatch.setattr(Collection, "configure", lambda self, options: seen.update(options))
    return seen


def test_namespace_core_tasks_and_root(tmp_path, monkeypatch):
    seen = configured(monkeypatch)
    ns = bg_tasks.namespace(str(tmp_path / "tasks.py"))
    assert set(ns.tasks.values()) == set(bg_tasks.CORE_TASKS)
    assert seen["bg"]["root"] == str(tmp_path)


def test_namespace_exclude_and_settings(monkeypatch):
    seen = configured(monkeypatch)
    ns = bg_tasks.namespace(exclude=["test"], cmake_source_dir="duckdb")
    assert set(ns.tasks.values()) == set(bg_tasks.CORE_TASKS) - {cmake.test}
    # Every default is registered (so INVOKE_BG_* env vars apply), overrides on top.
    assert seen["bg"] == {**bg_tasks.DEFAULTS, "cmake_source_dir": "duckdb"}


def test_namespace_rejects_typos():
    with pytest.raises(TypeError, match="cmake_src_dir"):
        bg_tasks.namespace(cmake_src_dir="duckdb")
    with pytest.raises(TypeError, match="tset"):
        bg_tasks.namespace(exclude=["tset"])


def test_partial_presets_override_keeps_other_platforms(ctx):
    s = bg_tasks._util.settings(Recorder(bg={"presets": {"Darwin": "ci-macos"}}))
    assert s.presets == {"Linux": "dev-unix", "Darwin": "ci-macos", "Windows": "dev-win64"}
