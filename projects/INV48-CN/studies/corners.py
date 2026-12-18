"""Replay the 60 LC tolerance cases. Run from the Reda source root."""
import json
from pathlib import Path

from reda.core.digest import fingerprint, sha
from reda.inverter import control, firmware


def sweep(spec):
    for l in (.9, 1.1):
        for c in (.9, 1.1):
            cfg = dict(spec, l_uh=l*spec["l_uh"], c_uf=c*spec["c_uf"])
            for bus in spec["bus_v"]:
                for fraction in spec["loads"]:
                    point = control.run_point(cfg, bus, fraction)
                    tail = [i["rms_v"] for i in point["history"][-10:]]
                    yield dict(l_factor=l, c_factor=c, bus_v=bus, load=fraction,
                               rms_v=point["rms_v"], settled=point["settled"],
                               thd_2_15_pct=point["thd_2_15_pct"], span_v=max(tail)-min(tail))


if __name__ == "__main__":
    here = Path(__file__).resolve().parent
    spec = json.loads((here / "bridge-r4.json").read_text(encoding="utf-8"))
    revision = fingerprint(dict(config=spec, controller=sha(firmware.render(spec).encode())))
    saved = json.loads((here / "r4-extended-corners.json").read_text(encoding="utf-8"))
    if saved["revision"] != revision:
        raise ValueError("Model or firmware changed. Regenerate the reference study.")
    rows = list(sweep(spec))
    if rows != saved["points"]:
        raise ValueError("Corner results changed. Review differences before updating the baseline.")
    print(json.dumps(dict(total=len(rows), unsettled=[r for r in rows if not r["settled"]]), indent=2))
