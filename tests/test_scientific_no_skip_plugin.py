from __future__ import annotations

from pathlib import Path


def _install_project_conftest(pytester):
    project_conftest = Path(__file__).with_name("conftest.py")
    pytester.makeconftest(project_conftest.read_text(encoding="utf-8"))


def test_scientific_no_skip_rejects_collection_time_skip(pytester):
    _install_project_conftest(pytester)
    pytester.makepyfile(
        test_collection_skip="""import pytest
pytest.skip("missing scientific input", allow_module_level=True)
"""
    )

    result = pytester.runpytest("--scientific-no-skip")

    result.assert_outcomes(skipped=1)
    assert result.ret == 1
    result.stdout.fnmatch_lines(["*unexpected scientific skips*", "*test_collection_skip.py*"])


def test_scientific_no_skip_rejects_runtime_skip(pytester):
    _install_project_conftest(pytester)
    pytester.makepyfile(
        test_runtime_skip="""import pytest

def test_requires_input():
    pytest.skip("missing scientific input")
"""
    )

    result = pytester.runpytest("--scientific-no-skip")

    result.assert_outcomes(skipped=1)
    assert result.ret == 1
    result.stdout.fnmatch_lines(["*unexpected scientific skips*", "*test_requires_input*"])


def test_scientific_no_skip_rejects_zero_collection(pytester):
    _install_project_conftest(pytester)
    pytester.makepyfile(test_empty="VALUE = 1\n")

    result = pytester.runpytest("--scientific-no-skip")

    assert result.ret == 1
    result.stdout.fnmatch_lines(["*unexpected scientific skips*", "no tests were collected"])


def test_marker_deselection_is_not_a_skip(pytester):
    _install_project_conftest(pytester)
    pytester.makeini("[pytest]\nmarkers = selected: selected test\n")
    pytester.makepyfile(
        test_selection="""import pytest

@pytest.mark.selected
def test_selected():
    pass

def test_deselected():
    pass
"""
    )

    result = pytester.runpytest("-m", "selected", "--scientific-no-skip")

    result.assert_outcomes(passed=1, deselected=1)
    assert result.ret == 0
