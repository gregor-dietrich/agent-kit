"""Says in a run's skip summary when the bash 3.2 leg did not run.

``conftest.py`` generates the ``bash-3.2`` leg of the bridge tests only
where ``/bin/bash`` is a real bash 3.2. Without this test a run elsewhere
would look the same as one that had the leg.
"""

import pytest


def test_the_bridge_tests_also_ran_under_bash_3_2(
    no_bash_32: str | None,
) -> None:
    if no_bash_32:
        pytest.skip(
            f"{no_bash_32}: bridge tests ran under the PATH's bash only"
        )
