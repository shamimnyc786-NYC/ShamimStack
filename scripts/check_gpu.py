#!/usr/bin/env python3
"""Report which accelerator heretic will use and run a short speed test.

Usage:   uv run python scripts/check_gpu.py [--size 2048] [--iters 10]

Heretic uses torch.cuda for NVIDIA and for AMD ROCm builds alike (ROCm torch
reports itself through the cuda API). On a laptop with an integrated Radeon
(for example the 780M) the GPU shares system RAM, so the "memory" figure is a
slice of RAM, not dedicated VRAM. This script shows what torch actually sees,
so you can tell a working ROCm setup from a silent CPU fallback.
"""

from __future__ import annotations

import argparse
import sys
import time


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--size", type=int, default=2048, help="matmul size")
    parser.add_argument("--iters", type=int, default=10, help="timed iterations")
    args = parser.parse_args()

    try:
        import torch
    except ImportError:
        print("torch is not installed. Run `uv sync` first.")
        return 1

    hip = getattr(torch.version, "hip", None)
    print(f"torch {torch.__version__}  (hip: {hip or 'none'}, cuda: {torch.version.cuda or 'none'})")

    if not torch.cuda.is_available():
        print("No GPU visible to torch: heretic will run on CPU.")
        if "+rocm" not in torch.__version__:
            print("This is a CPU torch build. Run `uv run python scripts/setup_rocm.py`.")
        else:
            print("ROCm torch is installed but sees no device. Update the Adrenalin")
            print("driver and check that the iGPU is enabled in BIOS/UEFI.")
        device = torch.device("cpu")
    else:
        device = torch.device("cuda:0")
        for i in range(torch.cuda.device_count()):
            free, total = torch.cuda.mem_get_info(i)
            props = torch.cuda.get_device_properties(i)
            integrated = bool(getattr(props, "is_integrated", False))
            print(
                f"device {i}: {torch.cuda.get_device_name(i)}  "
                f"mem {free / 2**30:.1f}/{total / 2**30:.1f} GiB free"
                f"{'  (integrated: shares system RAM)' if integrated else ''}"
            )

    dtype = torch.float16 if device.type == "cuda" else torch.float32
    n = args.size
    a = torch.randn(n, n, device=device, dtype=dtype)
    b = torch.randn(n, n, device=device, dtype=dtype)
    for _ in range(2):
        a @ b
    if device.type == "cuda":
        torch.cuda.synchronize()
    start = time.perf_counter()
    for _ in range(args.iters):
        a @ b
    if device.type == "cuda":
        torch.cuda.synchronize()
    elapsed = time.perf_counter() - start
    tflops = 2 * n**3 * args.iters / elapsed / 1e12
    print(f"{device.type} matmul {n}x{n} {dtype}: {tflops:.2f} TFLOPS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
