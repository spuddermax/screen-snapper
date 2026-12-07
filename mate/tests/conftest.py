"""Fail any test that runs over its time budget (2 s by default).

Uses pytest-timeout when it is installed; otherwise a SIGALRM fallback
does the same job. Mark a test with @pytest.mark.timeout(n) to change its
budget (only with Matthew's agreement).
"""
import signal
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

BUDGET = 2.0

try:
    import pytest_timeout  # noqa: F401
    HAVE_PLUGIN = True
except ImportError:
    HAVE_PLUGIN = False


def pytest_configure(config):
    if HAVE_PLUGIN:
        if not config.getoption("timeout", None):
            config.option.timeout = BUDGET
    else:
        config.addinivalue_line("markers", "timeout(seconds): per-test time budget")


if not HAVE_PLUGIN:
    @pytest.hookimpl(hookwrapper=True)
    def pytest_runtest_call(item):
        marker = item.get_closest_marker("timeout")
        budget = marker.args[0] if marker else BUDGET

        def over(signum, frame):
            pytest.fail(f"test ran over its {budget} s budget", pytrace=False)

        old = signal.signal(signal.SIGALRM, over)
        signal.setitimer(signal.ITIMER_REAL, budget)
        try:
            yield
        finally:
            signal.setitimer(signal.ITIMER_REAL, 0)
            signal.signal(signal.SIGALRM, old)
