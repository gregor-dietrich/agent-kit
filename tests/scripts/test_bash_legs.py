"""Says in a run's skip summary when the bash 3.2 leg is not generated.

``conftest.py`` generates the ``bash-3.2`` leg of the bridge tests only
where ``/bin/bash`` is a real bash 3.2. Without this test a run elsewhere
would look the same as one that had the leg.
"""

import pytest


def test_the_bash_3_2_leg_is_generated(no_bash_32: str | None) -> None:
    if no_bash_32:
        pytest.skip(f"{no_bash_32}: bridge tests get no bash-3.2 leg")
