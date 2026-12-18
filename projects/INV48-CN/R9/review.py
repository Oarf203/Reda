"""Independent static checks on the R9 EDA export and model. No hardware I/O."""
from pathlib import Path
from copy import deepcopy
from math import isclose

from reda.core.jsonio import load_json, store
from .audit import check, digest, scan

HERE = Path(__file__).resolve().parent
SOURCE = "https://www.st.com/resource/en/datasheet/stm32g431cb.pdf"
# ST DS12589 Rev 6, LQFP48 column, section 4, tables 12 and 13.
# These are candidate mux assignments, not a readback from an MCU.
MUX = {
    8: ("PA0", "VAC", "ADC1_IN1"),
    9: ("PA1", "IAC", "ADC1_IN2"),
    10: ("PA2", "VBUS", "ADC1_IN3"),
    11: ("PA3", "TEMP", "ADC1_IN4"),
    15: ("PA7", "RUN", "GPIO output"),
    16: ("PB0", "WD", "GPIO output"),
    17: ("PB1", "READY", "GPIO input"),
    26: ("PB12", "KILL", "AF6 TIM1_BKIN input"),
    27: ("PB13", "AL", "AF6 TIM1_CH1N"),
    28: ("PB14", "BL", "AF6 TIM1_CH2N"),
    30: ("PA8", "AH", "AF6 TIM1_CH1"),
    31: ("PA9", "BH", "AF6 TIM1_CH2"),
    37: ("PA13", "SWDIO", "AF0 SWDIO"),
    38: ("PA14", "SWCLK", "AF0 SWCLK"),
}
CONNECTIONS = {
    "U1": {1:"V33", 7:"NRST", 19:"RTN", 20:"V33", 21:"V33", 23:"RTN",
           24:"V33", 35:"RTN", 36:"V33", 45:"BOOT", 47:"RTN", 48:"V33"},
    "J13": dict(enumerate(["VAC","IAC","VBUS","TEMP","RTN","V33","RTN",""],1)),
    "J14": dict(enumerate("PPA PPB FEN KILL RUN WD READY RTN".split(),1)),
    "J15": dict(enumerate(["V33","SWDIO","SWCLK","NRST","RTN","","",""],1)),
    "U2": {1:"AH", 2:"AL", 5:"KILL", 6:"DTA", 9:"HVRET", 14:"SWA"},
    "U3": {1:"BH", 2:"BL", 5:"KILL", 6:"DTB", 9:"HVRET", 14:"SWB"},
    "U4": {1:"FEN", 2:"PPA", 3:"RTN", 4:"PPB", 8:"FEN"},
    "R13": {1:"DTA", 2:"RTN"}, "R14": {1:"DTB", 2:"RTN"},
    "R15": {1:"KILL", 2:"V33"}, "R16": {1:"FEN", 2:"RTN"},
}


def verify_nets(pins):
    for n, (name, net, _) in MUX.items():
        pad = pins["U1"][str(n)]
        check((pad["name"], pad["net"]) == (name, net), f"U1.{n}")
    for ref, expected in CONNECTIONS.items():
        for n, net in expected.items():
            check(pins[ref][str(n)]["net"] == net, f"{ref}.{n}")
    for n, pad in pins["U1"].items():
        if int(n) not in MUX and int(n) not in CONNECTIONS["U1"]:
            check(not pad["net"], "unexpected U1." + n)


def evaluate():
    audit = scan()
    check(audit == load_json(HERE/"receipts.json"), "baseline mismatch")
    actual = (HERE.parent/audit["summary"]["manifest"]).with_name("actual.json")
    components = {c["props"]["Designator"]: c for c in load_json(actual)["components"].values()}
    check(components["U1"]["props"]["Manufacturer Part"] == "STM32G431CBT6", "MCU")
    pins = {ref: c["pinInfoMap"] for ref,c in components.items()}
    verify_nets(pins)
    rejected = []
    for ref, n, bad in [("U1","27","BL"), ("J14","4","FEN"), ("U2","9","RTN"),
                        ("R16","2","V33"), ("U1","8","IAC")]:
        copy = deepcopy(pins)
        copy[ref][n]["net"] = bad
        try:
            verify_nets(copy)
        except ValueError as exc:
            check(str(exc) == ref + "." + n, "unexpected check failure")
            rejected.append(dict(pin=str(exc), injected=bad))
        else:
            raise ValueError("mutation escaped check")

    model = load_json(HERE/"link.json")
    rows = [r for r in model["nominal"] if r["target"] == 48]
    worst = min(rows, key=lambda r: r["estimated_efficiency_pct"]["94"])
    p, bus = worst["mean"]["p"], worst["mean"]["front"]
    aux_max = p/.88 - bus/.94
    check(isclose(aux_max,load_json(HERE/"interface.json")["aux_max_w"]), "aux budget")
    check(len(model["corners"]) == 9 and len(model["adverse"]) == 2, "simulation coverage")
    # CCM scenario only. Effective primary voltage loss is a stress variable.
    # 3.8 V is a trial combined diode drop, not a measured characteristic.
    limit = .45
    sweep = []
    for vin in (20,24,30):
        for requested in (380,model["summary"]["max_bus"]):
            for drop in (0,.25,.5,1):
                duty = (requested+3.8)/(2*22*(vin-drop))
                sweep.append(dict(vin=vin,requested_v=requested,loss_v=drop,
                                  duty=duty,within_trial_limit=duty <= limit))
    check(sweep[0]["within_trial_limit"] and not sweep[3]["within_trial_limit"],
          "low-line stress counterexample")
    return dict(revision=audit["summary"]["revision"],actual_sha256=digest(actual),
                hardware="UNVERIFIED",release="BLOCKED",source=SOURCE,
                reference="DS12589 Rev 6, section 4, LQFP48. Static mapping only.",
                mux=[dict(pin=n,name=name,net=net,option=option)
                     for n,(name,net,option) in MUX.items()],
                rejected_mutations=rejected,aux_max_w=aux_max,
                aux_reserve_w=aux_max-worst["aux"],min_effective_primary_v=383.8/(44*limit),
                ccm_assumptions=dict(ratio=22,diodes_v=3.8,limit_per_leg=limit),
                ccm_sweep=sweep)


if __name__ == "__main__":
    result = evaluate()
    out = HERE/"review.json"
    if out.exists():
        check(load_json(out) == result, "review snapshot changed")
    else:
        store(out,result)
    print("mux",len(result["mux"]),"rejected",len(result["rejected_mutations"]),
          "reserve", result["aux_reserve_w"],"primary min",result["min_effective_primary_v"])
