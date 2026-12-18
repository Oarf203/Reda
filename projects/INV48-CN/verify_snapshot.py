"""Verify published bytes without accessing the local Reda conversation database."""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def main():
    r10 = ROOT / "R10"
    final = r10 / "route-06"
    manifest = load(ROOT / "native-schematic.json")
    receipts = load(r10 / "receipts.json")
    checks = [
        (ROOT, manifest["inputs"]),
        (ROOT / "engineering" / manifest["name"], manifest["files"]),
        (ROOT, load(ROOT / "R9/receipts.json")["sha256"]),
        (r10, receipts["sha256"]),
        (r10, load(r10 / "control.json")["sha256"]),
    ]
    paths = set()
    for folder, files in checks:
        for name, expected in files.items():
            path = (folder / name).resolve()
            if not path.is_relative_to(ROOT) or not path.is_file():
                raise ValueError(f"Missing or invalid project file: {name}")
            if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
                raise ValueError(f"Snapshot mismatch: {name}")
            paths.add(path)
    native = load(final / "native.json")
    geometry = load(final / "geometry.json")
    board, = final.rglob("*.epcb2")
    if not (hashlib.sha256(board.read_bytes()).hexdigest() == native["pcb_sha256"]
            == geometry["sha256"] == receipts["summary"]["pcb"]):
        raise ValueError("PCB and saved reports identify different revisions")
    if not (native["drc"]["totalCount"] == 0 and native["drc"]["state"] == "passed"
            and len(geometry["nets"]) == 53 and not geometry["open"]
            and all(row["islands"] == 1 for row in geometry["nets"].values())
            and receipts["summary"]["release"] == "BLOCKED"
            and receipts["summary"]["hardware"] == "UNVERIFIED"):
        raise ValueError("Unexpected saved verification state")
    print(f"{len(paths)} files verified against published hashes. Hardware UNVERIFIED. Release BLOCKED.")


if __name__ == "__main__":
    main()
