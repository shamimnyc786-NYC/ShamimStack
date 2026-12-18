#!/usr/bin/env python3
"""Remove duplicate _probe_port_1339 and _start_port_1339_fallback methods from hud_engine.py"""

import datetime
import shutil
from pathlib import Path

TARGET = Path(__file__).resolve().parent / "hud_engine.py"
if not TARGET.exists():
    raise FileNotFoundError(f"Missing target file: {TARGET}")

stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
backup = TARGET.with_name(f"hud_engine.py.bak_fixdupes_{stamp}")
shutil.copy2(TARGET, backup)
print(f"[OK] Backed up hud_engine.py -> {backup}")

src = TARGET.read_text(encoding="utf-8")

# Find all occurrences of the duplicated methods
# We need to remove the first occurrence (lines ~706-750) and keep the second one

# Find the first _probe_port_1339
first_probe_start = src.find(
    "    def _probe_port_1339(self) -> tuple[bool, str | None]:"
)
print(f"First _probe_port_1339 at index: {first_probe_start}")

# Find the second _probe_port_1339
second_probe_start = src.find(
    "    def _probe_port_1339(self) -> tuple[bool, str | None]:", first_probe_start + 1
)
print(f"Second _probe_port_1339 at index: {second_probe_start}")

# Find the first _start_port_1339_fallback
first_start_start = src.find(
    "    def _start_port_1339_fallback(self, wait_sec: int = 25) -> tuple[bool, str | None, str]:"
)
print(f"First _start_port_1339_fallback at index: {first_start_start}")

# Find the second _start_port_1339_fallback
second_start_start = src.find(
    "    def _start_port_1339_fallback(self, wait_sec: int = 25) -> tuple[bool, str | None, str]:",
    first_start_start + 1,
)
print(f"Second _start_port_1339_fallback at index: {second_start_start}")

# Find the ask_jarvis method (which should come after the second set)
ask_jarvis_start = src.find(
    "    def ask_jarvis(self, prompt: str) -> str:", second_start_start
)
print(f"ask_jarvis at index: {ask_jarvis_start}")

# The first duplicated block goes from first_probe_start to second_probe_start (exclusive)
# Actually we need to remove from first_probe_start to second_start_start (start of second _start_port_1339_fallback)
# Wait, let me check the structure more carefully.

# The first block has:
# - _probe_port_1339 (first)
# - _start_port_1339_fallback (first)
# - _probe_port_1339 (second)
# - _start_port_1339_fallback (second)
# - ask_jarvis

# We want to keep from second _probe_port_1339 onward

# Find where the first duplicated block ends (just before second _probe_port_1339)
# We need to find what comes right before second_probe_start
# Let's check the exact content around second_probe_start

context_before_second = src[second_probe_start - 100 : second_probe_start]
print(f"Context before second _probe_port_1339:\n{context_before_second}")

# Let's find the line right before second_probe_start
# The first block ends right before the second _probe_port_1339
first_block_end = second_probe_start

# The first block starts at first_probe_start
# We want to remove from first_probe_start to first_block_end
new_src = src[:first_probe_start] + src[first_block_end:]

print(f"Removed {first_block_end - first_probe_start} characters of duplicated code")

# Verify syntax
import py_compile

try:
    py_compile.compile(str(TARGET), doraise=True)
    print("[OK] Original syntax validation passed")
except py_compile.PyCompileError as e:
    print(f"[INFO] Original has syntax issues (expected): {e}")

# Write the fixed version
TARGET.write_text(new_src, encoding="utf-8")
print(f"[OK] Wrote fixed hud_engine.py ({len(new_src)} chars)")

# Validate syntax
try:
    py_compile.compile(str(TARGET), doraise=True)
    print("[OK] Syntax validation passed")
except py_compile.PyCompileError as e:
    print(f"[ERROR] Syntax validation failed: {e}")
    shutil.copy2(backup, TARGET)
    print("[OK] Restored backup")
    raise

print("\nDuplicate removal successful!")
print(f"Backup saved at: {backup}")
