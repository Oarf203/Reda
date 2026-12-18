"""Run from Reda root via python -B -m projects.INV48-CN.studies.harmonics r4."""
import cmath
import json
import math
import argparse
from pathlib import Path

from reda.inverter import control
from reda.inverter.firmware import render
from reda.core.digest import fingerprint, sha


HERE = Path(__file__).resolve().parent


def output_harmonics(spec, point):
    # Integrate the actual piecewise-constant bridge waveform. No downsampled plots.
    drive = point["drive"]
    period = 1 / spec["output_hz"]
    conductance = spec["output_w"] * point["load"] / spec["output_v"]**2
    edges = [(t, v - drive[i-1][1]) for i, (t, v) in enumerate(drive) if v != drive[i-1][1]]
    result = []
    for k in range(1, 41):
        jw = 2j * math.pi * k / period
        bridge = sum(dv * cmath.exp(-jw*t) for t, dv in edges) / (jw * period)
        z_series = spec["series_ohm"] + jw * spec["l_uh"] * 1e-6
        y_shunt = conductance + jw * spec["c_uf"] * 1e-6
        result.append(math.sqrt(2) * abs(bridge / (1 + z_series*y_shunt)))
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("revision", choices=("r3", "r4"))
    name = "bridge-" + parser.parse_args().revision
    spec = json.loads((HERE / (name+".json")).read_text(encoding="utf-8"))
    report = json.loads((HERE / (name+".report.json")).read_text(encoding="utf-8"))
    assert fingerprint(dict(config=spec,controller=sha(render(spec).encode()))) == report["revision"]
    cases = report["checks"]["sweep"]["points"]
    assert len(cases) == 15
    rows = []
    for case in cases:
        bus, load = case["bus_v"], case["load"]
        point = control.run_point(spec, bus, load, capture=True)
        assert point["settled"] and abs(point["rms_v"] - case["rms_v"]) < 1e-6
        volts = output_harmonics(spec, point)
        tail = [x["rms_v"] for x in point["history"][-10:]]
        rows.append(dict(bus_v=bus, load=load, rms_v=point["rms_v"],
                         last_10_span_v=max(tail)-min(tail), harmonics_rms_v=volts,
                         thd_2_40_pct=100*math.hypot(*volts[1:])/volts[0],
                         thd_2_15_pct=100*math.hypot(*volts[1:15])/volts[0],
                         reda_2_15_pct=case["thd_2_15_pct"]))
    print(json.dumps(dict(revision=report["revision"], points=rows,
                          scope="Periodic replay of last bridge cycle into linear LC and R. Simulation only."),
                     allow_nan=False, indent=2))


if __name__ == "__main__":
    main()
