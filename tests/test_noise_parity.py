"""CodeNodes' Code Shape noise and ExpressNode's reference noise are one definition.

    python tests/test_noise_parity.py          (no Blender needed)

Code Shapes (copied into codenodes/shapes) has its own value noise and Voronoi F1; ExpressNode's
expressnode/evaluator/noise.py defines the same two functions as its reference. They have to
stay equal, so a shape's noise matches a shader's. This is the one place both can be compared.
"""
import importlib.util
import os
import sys

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
pkg = importlib.util.module_from_spec(importlib.util.spec_from_loader("codenodes", loader=None, is_package=True))
pkg.__path__ = [os.path.join(ROOT, "codenodes")]
sys.modules["codenodes"] = pkg
from codenodes.shapes import expr  # noqa: E402

spec = importlib.util.spec_from_file_location("expressnode_noise", os.path.join(ROOT, "expressnode", "evaluator", "noise.py"))
reference = importlib.util.module_from_spec(spec)
spec.loader.exec_module(reference)

_checks = 0


def check(cond, msg):
    global _checks
    _checks += 1
    if not cond:
        print(f"FAIL: {msg}")
        raise SystemExit(1)
    print(f"  ok: {msg}")


def main():
    rng = np.random.default_rng(7)
    # ordinary points, negative ones, and points on and next to lattice planes
    p = np.concatenate([rng.uniform(-50, 50, (4000, 3)), rng.integers(-20, 20, (200, 3)).astype(float),
                        rng.integers(-20, 20, (200, 3)) + rng.choice([-1e-9, 1e-9], (200, 3))])
    ours = expr._noise(p[:, 0], p[:, 1], p[:, 2])
    theirs = reference.value_noise(p)
    check(np.max(np.abs(ours - theirs)) < 1e-12, f"noise(x, y, z) is ExpressNode's value noise (w = 0, seed 0) "
                                                  f"at {len(p)} points (largest difference {np.max(np.abs(ours - theirs)):.1e})")
    ours = expr._voronoi(p[:, 0], p[:, 1], p[:, 2])
    theirs = reference.voronoi_f1(p)
    check(np.max(np.abs(ours - theirs)) < 1e-12, "voronoi(x, y, z) is ExpressNode's Voronoi F1 (seed 0)")
    check(0.0 <= float(np.min(expr._noise(p[:, 0], p[:, 1], p[:, 2]))) and float(np.max(expr._noise(p[:, 0], p[:, 1], p[:, 2]))) <= 1.0,
          "noise stays in 0..1, as the reference says")
    print(f"All {_checks} checks passed.")


if __name__ == "__main__":
    main()
