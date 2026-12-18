"""INV48-CN nonlinear screening. Run from Reda root, needs GCC and Python."""
import ctypes as ct
import math
import subprocess
import tempfile
from pathlib import Path
from functools import lru_cache
from itertools import product
from reda.inverter import control
from reda.core.jsonio import load_json, store

HERE=Path(__file__).resolve().parent
BASE=load_json(HERE/"bridge-r4.json")
N,DEAD=control.parameters(BASE)
SINE=[math.sin((j+.5)*2*math.pi/N) for j in range(N)]
TICKS=BASE["ticks"]
F=BASE["switch_hz"]
D=ct.c_double


@lru_cache(maxsize=256)
def schedule(widths):
    events=[]
    for j,width in enumerate(widths):
        edges=control.intervals(TICKS,DEAD,2*width/TICKS-1)
        for t0,t1,(a,b) in control.segments(edges,TICKS):
            events.extend((j,t1-t0,a,b))
    return (ct.c_int*len(events))(*events)


def evaluate(period,bus,target,bulk,step_us=1.0,rs=5.,l_mh=18.,c_uf=.33,r=14.):
    # Precharged bulk. Fit a DC resistor to AC real power, then hold it fixed.
    ff=math.sqrt(2)*BASE["output_v"]/bus
    m,integral,g=ff,0.,target/290**2
    state=(D*4)(0,0,290,0)
    params=(D*11)(bus,l_mh*1e-3,c_uf*1e-6,r,bulk*1e-6,rs,1.6,g,1/(F*TICKS),step_us*1e-6,1/F)
    def stored():
        return .5*(params[1]*state[0]**2+params[2]*state[1]**2)
    def cycle():
        nonlocal m,integral
        events=schedule(tuple(int(TICKS*(1+m*s)*.5+.5) for s in SINE))
        stats,samples=(D*12)(),(D*N)()
        initial=stored()
        period(params,events,len(events)//4,state,stats,samples)
        duration=stats[10]
        assert abs(duration-1/BASE["output_hz"])<1e-10
        residual=abs(stats[6]-stats[7]-stats[8]-stored()+initial)/duration
        assert residual<1e-6 and state[2]>=0
        v=math.sqrt(stats[0]/duration)
        irms=math.sqrt(stats[1]/duration)
        p=stats[2]/duration
        old=m
        m,integral=control.update(BASE,BASE["output_v"]-v,integral,ff)
        return dict(v=v,w=p,ac_rms_a=irms,peak_a=stats[3],l_rms_a=math.sqrt(stats[4]/duration),l_abs_a=stats[11]/duration,
                    l_peak_a=stats[5],series_w=stats[7]/duration,peak_v=stats[9],m=old,
                    power_residual_w=residual,quadrature_difference_w=abs(stats[2]-stats[8])/duration),samples
    for k in range(10):
        points=[cycle()[0] for _ in range(10)]
        w=sum(x["w"] for x in points[-4:])/4
        if k>=2 and abs(w-target)<target*.00025:
            break
        if not w>0:
            raise ValueError("No real output")
        params[7]*=max(.6,min(1.5,(target/w)**1.15))
    tail=[]
    for _ in range(30):
        row,samples=cycle()
        tail.append(row)
    avg={key:sum(x[key] for x in tail)/len(tail) for key in tail[0]}
    # Carrier averages, order 2-40 only. This is not an instrument THD measurement.
    amps=[]
    for h in range(1,41):
        angle=2*math.pi*h/N
        amps.append(math.hypot(sum(u*math.sin(j*angle) for j,u in enumerate(samples)),
                               sum(u*math.cos(j*angle) for j,u in enumerate(samples)))*math.sqrt(2)/N)
    def peak(key):return max(t[key] for t in tail)
    def span(key):return peak(key)-min(t[key] for t in tail)
    return dict(bus_v=bus,target_w=target,bulk_uf=bulk,input_ohm=rs,load_ohm=1/params[7],step_us=step_us,
                l_mh=l_mh,c_uf=c_uf,series_ohm=r,mean=avg,tail_span_v=span("v"),tail_span_w=span("w"),
                peak_a=peak("peak_a"),l_peak_a=peak("l_peak_a"),peak_v=peak("peak_v"),
                m_max=peak("m"),pf=avg["w"]/(avg["v"]*avg["ac_rms_a"]),
                thd_2_40_pct=100*math.hypot(*amps[1:])/amps[0],
                target_matched=abs(avg["w"]/target-1)<=.001,
                tail_v=[x["v"] for x in tail],last_cycle_carrier_v=list(samples))


def screen(period):
    rows=[]
    for l in (6,9,12,18):
        for c in (.33,.68,1.0):
            for r in (4,8,14):
                x=evaluate(period,380,48,47,l_mh=l,c_uf=c,r=r)
                x.pop("last_cycle_carrier_v")
                rows.append(x)
    store(HERE/"r7-screen.json",rows)
    for x in sorted(rows,key=lambda x:x["thd_2_40_pct"]):
        print(*(round(v,4) for v in (x["l_mh"],x["c_uf"],x["series_ohm"],x["thd_2_40_pct"],
                             x["peak_v"],x["mean"]["series_w"],x["l_peak_a"],x["tail_span_v"])))


def expanded(period,resistances=(4,8),file="r7-expanded.json"):
    # Series term replaces all resistive path losses. Residual magnetics are a reserve.
    rows=[]
    for r,bus,bulk in product(resistances,BASE["bus_v"],(22,47,100)):
        for l,c,w in ([(6,.68,p) for p in (4.8,12,24,36,48)]+
                      list(product((5.4,6.6),(.612,.748),(4.8,48)))):
            x=evaluate(period,bus,w,bulk,l_mh=l,c_uf=c,r=r)
            x.pop("last_cycle_carrier_v")
            y=x["mean"]
            sw=4*F*(.5*bus*y["l_abs_a"]*28e-9+3e-6)
            dead=4*F*300e-9*y["l_abs_a"]*1.6
            aux=(.65+4*F*11.8e-9*10)/.9
            losses=y["series_w"]+sw+dead+aux+.55+.25
            x.update(post_w=losses,min_front_pct=88*(1+losses/y["w"]),
                     overall_at_94_pct=94*y["w"]/(y["w"]+losses))
            rows.append(x)
        print("Expanded",r,bus,bulk,len(rows),flush=True)
    store(HERE/file,dict(status="UNVERIFIED",release="BLOCKED",
          scope="Synthetic, precharged. 94% front end assumed only for rated-power estimates.",points=rows))


def main():
    with tempfile.TemporaryDirectory() as tmp:
        dll=Path(tmp)/"rectifier.dll"
        subprocess.run(["gcc","-O3","-Wall","-Wextra","-shared",str(HERE/"rectifier.c"),"-o",str(dll),"-lm"],check=True)
        lib=ct.CDLL(str(dll))
        lib.period.argtypes=[ct.POINTER(D),ct.POINTER(ct.c_int),ct.c_int]+[ct.POINTER(D)]*3
        lib.period.restype=None
        try:
            import sys
            if "--balance" in sys.argv:
                expanded(lib.period,(6,),"r8-balance.json")
                return
            cases=[(bus,w,47) for bus in BASE["bus_v"] for w in (4.8,12,24,36,48)]
            cases.extend([(380,48,22),(380,48,100),(380,48,47,.5),(380,48,47,.25)])
            rows=[]
            for case in cases:
                x=evaluate(lib.period,*case)
                print(case,*(round(k,5) for k in [x["mean"]["v"],x["mean"]["w"],x["pf"],x["thd_2_40_pct"],
                      x["l_peak_a"],x["mean"]["series_w"],x["tail_span_v"],x["m_max"]]),flush=True)
                rows.append(x)
            store(HERE/"r6-rectifier.json",dict(scope="Synthetic, precharged, no active PFC or isolated front end",
                  status="UNVERIFIED",release="BLOCKED",points=rows))
            screen(lib.period)
            expanded(lib.period)
        finally:
            import _ctypes
            _ctypes.FreeLibrary(lib._handle)


if __name__=="__main__":
    main()
