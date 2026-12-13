"""Add the repository root to sys.path so the tests import the `expressnode` package
without an install step. (ExpressNode lives in the CodeNodes repository: the package is
expressnode/, its tests tests/expressnode/, docs docs/expressnode/, examples
examples/expressnode/ and tools tools/expressnode/.)

The IR (formerly sacred_geometry.ir) is vendored at expressnode._ir.
"""

import sys
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))
