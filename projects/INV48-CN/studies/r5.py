"""Run from Reda root with python -B -m projects.INV48-CN.studies.r5."""
from itertools import product
from pathlib import Path
import math
from unittest.mock import patch
from reda.core.jsonio import load_json, store
from reda.inverter import control, loss

HERE = Path(__file__).resolve().parent
BASE = load_json(HERE/"bridge-r4.json")


def corners():
    # Explicit corners, one fixed bus per run. No nested tolerance sweep.
    config = dict(BASE, cycles=80)
    config.pop("lc_tolerance_pct")
    for a,b,bus,fraction in product((.9,1.1),(.9,1.1),BASE["bus_v"],BASE["loads"]):
        case = dict(config, l_uh=BASE["l_uh"]*a, c_uf=BASE["c_uf"]*b, bus_v=[bus])
        p = control.run_point(case,bus,fraction)
        tail = [x["rms_v"] for x in p["history"][-20:]]
        yield dict(l=a,c=b,bus=bus,load=fraction,span=max(tail)-min(tail),settled=p["settled"],tail=tail)


def energy():
    w = BASE["output_w"]
    row = loss.compare(BASE)["rows"][0]
    max_in = w*100/BASE["efficiency_pct"]
    omega = 2*math.pi*BASE["output_hz"]
    min_bus = BASE["output_v"]*math.sqrt(2)/BASE["limit"]
    budget = []
    for eta,extra in product((.92,.93,.94,.95),(0,.3,.6)):
        dc = w+row["total_w"]+extra
        budget.append(dict(front_pct=100*eta,extra_w=extra,post_margin_w=max_in*eta-dc,
                           overall_pct=100*w*eta/dc,required_front_pct=100*dc/max_in,
                           input_a=[dc/(v*eta) for v in (20,24,30)]))
    ripple = []
    for bus,cap in product(BASE["bus_v"],(6.8,10,22,47)):
        delta = w/(omega*cap*1e-6)
        low,high = math.sqrt(bus**2-delta), math.sqrt(bus**2+delta)
        ripple.append(dict(bus=bus,effective_uf=cap,min_v=low,max_v=high,pp_v=high-low,
                           valley_margin_v=low-min_bus,peak_energy_j=.5*cap*1e-6*high**2))
    return dict(assumption="Constant mean input, 48 W sinusoidal resistive load, constant losses, no ESR or transients. Not component ratings.",
                min_ideal_v=min_bus,energy_pp_j=w/omega,post_w=row["total_w"],budget=budget,ripple=ripple)


def sensitivity():
    base = loss.compare(BASE)["rows"][0]["total_w"]
    for conduction, switching, aux in product((False,True),repeat=3):
        d = BASE["devices"][0].copy()
        if conduction:
            d["hot_mohm"] *= .75
        if switching:
            d["extra_uj"] = 3
        cfg = dict(BASE, devices=[d], aux_efficiency_pct=90 if aux else BASE["aux_efficiency_pct"])
        row = loss.compare(cfg)["rows"][0]
        dc = BASE["output_w"]+row["total_w"]
        yield dict(hot_mohm=d["hot_mohm"], extra_uj=d["extra_uj"], aux_pct=cfg["aux_efficiency_pct"],
                   post_w=row["total_w"],saving_w=base-row["total_w"],losses=row["losses_w"],
                   min_front_pct=dc*BASE["efficiency_pct"]/BASE["output_w"],
                   overall_pct={str(e):e*BASE["output_w"]/dc for e in (92,93,94,95)})


def diagnostics(rows):
    # Isolate two factors in a single-process simulation. Never emit firmware from these runs.
    edges, pi = control.intervals, control.update
    for x in rows:
        if x["span"] <= .022:
            continue
        s = dict(BASE,l_uh=x["l"]*BASE["l_uh"],c_uf=x["c"]*BASE["c_uf"],
                 cycles=80,bus_v=[x["bus"]])
        s.pop("lc_tolerance_pct")
        for ideal,hold in product((False,True),repeat=2):
            updates = []
            def pwm(ticks,dead,ref):
                pulses = edges(ticks,dead,ref)
                # Mathematical comparison only. Never request zero dead time from the gate API.
                return [(left,right,right,left) for _,right,_,left in pulses] if ideal else pulses
            def loop(*args):
                if hold and len(updates)>=40:
                    return updates[-1]
                updates.append(pi(*args))
                return updates[-1]
            with patch.object(control,"intervals",pwm), patch.object(control,"update",loop):
                p=control.run_point(s,x["bus"],x["load"])
            v=[r["rms_v"] for r in p["history"][-30:]]
            if not ideal and not hold:
                assert v[-20:]==x["tail"]
            yield dict(l=x["l"],c=x["c"],bus=x["bus"],load=x["load"],
                       ideal_switching=ideal,hold_after_40=hold,span_mv=1000*(max(v)-min(v)),
                       mean_v=sum(v)/len(v),last30_v=v)


if __name__=="__main__":
    store(HERE/"r5-energy.json", energy())
    rows = list(corners())
    assert len(rows)==60
    store(HERE/"r5-long-window.json",rows)
    store(HERE/"r5-factors.json",list(diagnostics(rows)))
    store(HERE/"r5-loss.json",list(sensitivity()))
    print([(x["l"],x["c"],x["bus"],x["load"],x["span"],x["settled"]) for x in rows if x["span"]>.022])
