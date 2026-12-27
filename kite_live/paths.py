"""All mutable files are kept in a project-local, Git-ignored directory."""

import os
import subprocess
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
DATA = PROJECT / ".runtime"
ART = PROJECT / "assets"
DATA.mkdir(exist_ok=True)


def gpu_memory():
    try:
        value = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
            timeout=4,
            creationflags=subprocess.CREATE_NO_WINDOW,
            stderr=subprocess.DEVNULL,
        )
        return int(value.splitlines()[0])
    except (ValueError, IndexError, OSError, subprocess.SubprocessError):
        return 0


def private_env():
    os.environ.update(
        HF_HUB_OFFLINE="1",
        TRANSFORMERS_OFFLINE="1",
        OMP_NUM_THREADS="2",
        OPENBLAS_NUM_THREADS="1",
        HF_HUB_DISABLE_TELEMETRY="1",
    )
