import py_compile
from pathlib import Path

target = Path(r"C:\Users\Shamim\ShamimStack\hud_engine.py")
src = target.read_text(encoding="utf-8")

old_snap = """        with self.lock:
            snap = json.dumps(self.state)"""

new_snap = """        with self.lock:
            st_copy = dict(self.state)
        st_copy["active_route"] = active_route
        st_copy["port_1339_owner"] = "ACTIVE" if p1339_ok else "FREE"
        st_copy["port_1340_owner"] = "ACTIVE" if p1340_ok else "FREE"
        snap = json.dumps(st_copy)"""

if old_snap in src:
    src = src.replace(old_snap, new_snap, 1)
    compile(src, str(target), "exec")
    target.write_text(src, encoding="utf-8")
    py_compile.compile(str(target), doraise=True)
    print("[PASS] Injected active_route into chat telemetry snapshot")