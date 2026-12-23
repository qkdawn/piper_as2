"""Keep ARM64 OpenCV and its NumPy ABI in a separate wall detection process."""
import json
import math
import os
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
PYTHON = HERE.parent / "packages/as2-align-4.10.0.84/env/bin/python"


def estimate_rotation(grid):
    import numpy as np

    pixels = np.asarray(grid["pixels"], dtype=np.uint8).reshape(grid["height"], grid["width"])
    try:
        result = subprocess.run(
            [PYTHON, "-I", "-B", __file__, *map(str, pixels.shape)],
            input=pixels.tobytes(), stdout=subprocess.PIPE, timeout=30, check=True,
            env={"OPENBLAS_NUM_THREADS": "1", "PATH": os.defpath})
        angle = json.loads(result.stdout)
        if angle is None or (math.isfinite(angle) and abs(angle) <= 45):
            return angle
        raise ValueError("Unexpected grid rotation")
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        print(f"Automatic alignment unavailable, preserving grid orientation: {exc}", file=sys.stderr)
        return None


if __name__ == "__main__":
    import cv2
    import numpy as np

    sys.path.insert(0, str(HERE))
    from direction import estimate_rotation as detect

    cv2.setNumThreads(1)
    height, width = map(int, sys.argv[1:])
    pixels = np.frombuffer(sys.stdin.buffer.read(), dtype=np.uint8)
    print(json.dumps(detect(dict(height=height, width=width, pixels=pixels)), allow_nan=False))
