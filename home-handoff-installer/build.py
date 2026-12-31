"""Build a deterministic zipapp. Only these templates and programs may ship."""
import hashlib
import importlib.util
import json
from pathlib import Path
import zipfile

ROOT = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("manager", ROOT / "__main__.py")
manager = importlib.util.module_from_spec(spec)
spec.loader.exec_module(manager)
MEMBERS = ("__main__.py", "README.md", "payload/SOUL.md.in", "payload/SKILL.md.in",
           "payload/handoff.py.in", "payload/test_handoff.py.in")


def build(dest):
    data = {n:(ROOT/n).read_bytes().replace(b"\r\n", b"\n") for n in MEMBERS}
    compile(data["__main__.py"], "__main__.py", "exec")
    manifest = {"version": manager.VERSION, "files": {k:manager.digest(v) for k,v in data.items()}}
    data["manifest.json"] = manager.encode(manifest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(dest, "w") as z:
        for name in sorted(data):
            entry = zipfile.ZipInfo(name, (2024, 1, 1, 0, 0, 0))
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            z.writestr(entry, data[name], compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    with zipfile.ZipFile(dest) as z:
        assert z.testzip() is None and set(z.namelist()) == set(data)
        assert all(z.read(k) == data[k] for k in data)
    return dest


if __name__ == "__main__":
    path = build(ROOT/"dist"/f"home-handoff-{manager.VERSION}.zip")
    print(json.dumps({"file":path.name,"bytes":path.stat().st_size,
                      "sha256":hashlib.sha256(path.read_bytes()).hexdigest()}))
