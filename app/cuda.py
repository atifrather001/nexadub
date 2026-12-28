"""Find an NVIDIA graphics card on Windows and load what faster-whisper needs for it.

A card and its driver are not enough: CUDA 12 and cuDNN 9 are a separate download.
The desktop app can fetch them (desktop/cuda_setup.py) into the folder named by
NEXADUB_CUDA. Copies already installed on the PC work too.
"""
from __future__ import annotations

import ctypes
import os
import sys
from pathlib import Path
from typing import Optional

# Loaded up front: a missing cuDNN can end the whole program in the middle of the work.
DLLS = ("cublas64_12.dll", "cudnn_ops64_9.dll", "cudnn_cnn64_9.dll")
READY = "ready"  # this file is in the folder once the card has passed its test


def folder() -> Optional[Path]:
    """Where the desktop app keeps its own copy, or None in the web version."""
    value = os.environ.get("NEXADUB_CUDA")
    return Path(value) if value else None


def graphics_card() -> Optional[dict]:
    """Return the first NVIDIA card as {"name", "memory", "cuda"}, or None.

    ``cuda`` is the newest CUDA version the driver supports, such as 12080 for 12.8.
    """
    if sys.platform != "win32":
        return None
    try:
        cuda = ctypes.WinDLL("nvcuda.dll")  # comes with the NVIDIA driver
        version, count, device = ctypes.c_int(), ctypes.c_int(), ctypes.c_int()
        memory, name = ctypes.c_size_t(), ctypes.create_string_buffer(256)
        if (cuda.cuInit(0) or cuda.cuDriverGetVersion(ctypes.byref(version))
                or cuda.cuDeviceGetCount(ctypes.byref(count)) or count.value < 1
                or cuda.cuDeviceGet(ctypes.byref(device), 0)
                or cuda.cuDeviceGetName(name, len(name), device)
                or cuda.cuDeviceTotalMem_v2(ctypes.byref(memory), device)):
            return None
    except (OSError, AttributeError):
        return None
    return {"name": name.value.decode(errors="replace"), "memory": memory.value, "cuda": version.value}


def load(own: Optional[Path] = None) -> bool:
    """Load the libraries, first from ``own`` if given. False when they aren't there."""
    if own:
        path = os.environ.get("PATH", "")
        if str(own) not in path.split(os.pathsep):
            os.environ["PATH"] = f"{own}{os.pathsep}{path}"
    try:
        for name in DLLS:
            ctypes.WinDLL(name, winmode=0)
    except OSError:
        return False
    return True


def available() -> bool:
    own = folder()
    return load(own if own and (own / READY).is_file() else None)
