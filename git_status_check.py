#!/usr/bin/env python3
import subprocess
import os

# Change to the workspace directory
os.chdir(r"E:\Workspaces\ShamimStack")

# Run git status
result = subprocess.run(['git', 'status', '-s'], capture_output=True, text=True)
print("STDOUT:", result.stdout)
print("STDERR:", result.stderr)
print("Return code:", result.returncode)

# Try git status for ReMoni
os.chdir(r"E:\Workspaces\ReMoni")
result2 = subprocess.run(['git', 'status', '-s'], capture_output=True, text=True)
print("\n--- ReMoni ---")
print("STDOUT:", result2.stdout)
print("STDERR:", result2.stderr)
print("Return code:", result2.returncode)