from __future__ import annotations

import pytest
from Home.Guidance.GraphFile import Graph
from Home.Guidance.WayPointFile import WayPoint

pytest_plugins = ["pytester"]

SCIENTIFIC_PATH_MARKERS = {
    "tests/physics/": ("formula", "invariant"),
    "tests/acceptance/": ("golden",),
}


def pytest_addoption(parser):
    parser.addoption(
        "--scientific-no-skip",
        action="store_true",
        help="fail when a selected scientific-gate test is skipped",
    )


def pytest_collection_modifyitems(items):
    """Apply broad taxonomy by path while preserving explicit test markers."""
    for item in items:
        nodeid = item.nodeid.replace("\\", "/")
        requires_local_bada = "local_bada" in item.keywords or "licensed_data" in item.keywords
        for prefix, markers in SCIENTIFIC_PATH_MARKERS.items():
            if nodeid.startswith(prefix) and not requires_local_bada:
                for marker in markers:
                    item.add_marker(getattr(pytest.mark, marker))
        if "convergence" in nodeid or "refinement" in nodeid:
            item.add_marker(pytest.mark.convergence)
        if "test_pybada_reference.py" in nodeid:
            item.add_marker(pytest.mark.cross_reference)
            item.add_marker(pytest.mark.external_oracle)
        if "test_performance_reference.py" in nodeid or "test_bluesky_reference.py" in nodeid:
            item.add_marker(pytest.mark.cross_reference)
        if "optional_local_pybada" in nodeid:
            item.add_marker(pytest.mark.local_bada)
            item.add_marker(pytest.mark.licensed_data)


def _record_scientific_skip(config, nodeid):
    skipped = getattr(config, "_scientific_skips", [])
    config._scientific_skips = [*skipped, nodeid]


@pytest.hookimpl(hookwrapper=True)
def pytest_make_collect_report(collector):
    outcome = yield
    report = outcome.get_result()
    if report.skipped:
        _record_scientific_skip(collector.config, report.nodeid)


def pytest_runtest_makereport(item, call):
    if call.excinfo is not None and call.excinfo.errisinstance(pytest.skip.Exception):
        _record_scientific_skip(item.config, item.nodeid)


def pytest_sessionfinish(session, exitstatus):
    skipped = getattr(session.config, "_scientific_skips", [])
    no_skip = session.config.getoption("--scientific-no-skip")
    zero_collected = session.testscollected == 0
    if no_skip and (skipped or zero_collected):
        reporter = session.config.pluginmanager.get_plugin("terminalreporter")
        if reporter is not None:
            reporter.write_sep("=", "unexpected scientific skips")
            for nodeid in skipped:
                reporter.write_line(nodeid)
            if zero_collected:
                reporter.write_line("no tests were collected")
        session.exitstatus = pytest.ExitCode.TESTS_FAILED


@pytest.fixture
def synthetic_trajectory() -> Graph:
    """Small trajectory fixture with no dependency on redistributable BADA data."""
    graph = Graph()
    points = [
        WayPoint("DEPARTURE", 43.60, 1.40, 150.0),
        WayPoint("TOP-OF-CLIMB", 44.00, 2.00, 3_000.0),
        WayPoint("ARRIVAL", 44.40, 2.60, 180.0),
    ]
    for elapsed, point in zip((0.0, 300.0, 620.0), points):
        point.setElapsedTimeSeconds(elapsed)
        graph.addVertex(point)
    return graph
