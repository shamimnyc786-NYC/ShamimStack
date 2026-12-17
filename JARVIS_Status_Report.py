#!/usr/bin/env python3
"""J.A.R.V.I.S. Executive Status Report"""
import subprocess, json, os, socket
from datetime import datetime

print('=' * 60)
print('J.A.R.V.I.S. EXECUTIVE STATUS REPORT')
print(f'Generated: {datetime.now().strftime("%Y-%m-%d %H:%M:%S")}')
print('=' * 60)

# Git status
print('\n--- WORKSPACE GIT STATUS ---')
for ws, path in [('ShamimStack', 'E:/Workspaces/ShamimStack'), ('ReMoni', 'E:/Workspaces/ReMoni')]:
    r = subprocess.run(['git', 'status', '--short'], capture_output=True, text=True, timeout=10, cwd=path)
    lines = [l for l in r.stdout.split('\n') if l.strip()]
    dirty = len(lines)
    
    b = subprocess.run(['git', 'rev-parse', '--abbrev-ref', 'HEAD'], capture_output=True, text=True, timeout=10, cwd=path)
    branch = b.stdout.strip()
    
    status = 'DIRTY' if dirty else 'CLEAN'
    print(f'  {ws}:')
    print(f'    Branch: {branch}')
    print(f'    Status: {status} ({dirty} files)')
    if lines:
        for line in lines[:5]:
            print(f'      {line}')
        if len(lines) > 5:
            print(f'      ... and {len(lines)-5} more')

# Fleet health
print('\n--- FLEET HEALTH ---')
adb = r'E:\Android\Sdk\platform-tools\adb.exe'
r = subprocess.run([adb, 'devices', '-l'], capture_output=True, text=True, timeout=5)
for line in r.stdout.strip().split('\n'):
    if 'device' in line:
        parts = line.split()
        ip_port = parts[0]
        model = parts[2] if len(parts) > 2 else 'unknown'
        print(f'  {ip_port}: {model}')

# FreeLLMAPI and JARVIS HUD
print('\n--- SERVICE STATUS ---')
hosts = [('127.0.0.1', 3001, 'FreeLLMAPI'), ('127.0.0.1', 8771, 'JARVIS HUD')]
for host, port, name in hosts:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(0.5)
    result = s.connect_ex((host, port))
    s.close()
    print(f'  {name} ({host}:{port}): {"UP" if result == 0 else "DOWN"}')

# Storage
print('\n--- STORAGE ---')
for drive in 'C D E'.split():
    s = os.statvfs(f'{drive}:')
    free_gb = round(s.f_bavail * s.f_frsize / (1024**3), 1)
    total_gb = round(s.f_blocks * s.f_frsize / (1024**3), 1)
    used_pct = round((1 - s.f_bavail / s.f_blocks) * 100, 1)
    print(f'  {drive}: {free_gb} GB free / {total_gb} GB total ({used_pct}% used)')

# Build system check
print('\n--- BUILD TOOLS ---')
print(f'  ReMoni gradlew.bat: {os.path.exists("E:/Workspaces/ReMoni/gradlew.bat")}')
print(f'  ShamimStack docker-compose.yml: {os.path.exists("E:/Workspaces/ShamimStack/docker-compose.yml")}')
print(f'  ShamimStack Dockerfile: {os.path.exists("E:/Workspaces/ShamimStack/Dockerfile")}')
print(f'  ShamimStack requirements.lock.txt: {os.path.exists("E:/Workspaces/ShamimStack/requirements.lock.txt")}')

print('\n' + '=' * 60)
print('END OF REPORT')
print('=' * 60)