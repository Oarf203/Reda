"""R9 DC link + R8 switched inverter. Numerical screening only. No hardware I/O."""
from ..studies.rectifier import BASE,D,N,TICKS,F,SINE,schedule,control
from reda.core.jsonio import store
from pathlib import Path
from itertools import product
import math,ctypes as ct,tempfile,subprocess,_ctypes
from statistics import mean
HERE=Path(__file__).resolve().parent
def run(period,vin,w,bulk,cap=68.68,step=1.,sense=1.,aux=.733):
    # Constant power regulating source, outer energy correction once per mains cycle.
    # 3 A input and 180 mA DC-link limits are test scenarios, not protection settings.
    v0=380.
    ff=math.sqrt(2)*220/v0
    m,integ=ff,0.
    state=(D*5)(0,0,290,0,v0)
    params=(D*15)(0,.006,.68e-6,6,bulk*1e-6,5,1.6,w/290**2,1/(F*TICKS),step*1e-6,1/F,cap*1e-6,w+2,.18,1.25)
    def cycle():
        nonlocal m,integ
        events=schedule(tuple(int(TICKS*(1+m*s)*.5+.5) for s in SINE))
        stats,samples=(D*18)(),(D*N)()
        stats[16]=state[4]
        def energy():
            return sum(params[k]*state[j]**2 for j,k in [(0,1),(1,2),(4,11)])*.5
        before=energy()
        period(params,events,len(events)//4,state,stats,samples)
        assert state[4]>0
        t=stats[10]
        residual=abs((before+stats[12]-stats[13]-stats[8]-stats[7]-energy())/t-params[14])
        assert abs(t-.02)<1e-9 and residual<1e-5,(t,residual)
        v=math.sqrt(stats[0]/t)
        bus=stats[15]/t
        old=m
        m,integ=control.update(BASE,220-v*sense,integ,math.sqrt(2)*220/bus)
        row=dict(v=v,p=stats[2]/t,bus=bus,front=stats[12]/t,loss_other=params[14],
                 resistive=stats[7]/t,bleed=stats[13]/t,m=old,imin_bus=stats[16],imax_bus=stats[17],
                 i_peak=stats[5],cap_rms=math.sqrt(stats[14]/t),balance=residual,
                 output_peak=stats[3],cap_energy=.5*params[11]*(stats[17]**2-stats[16]**2))
        avg=stats[11]/t
        params[14]=4*F*(.5*bus*avg*28e-9+3e-6+300e-9*avg*1.6)+.55+.25
        load_w=(stats[6]+stats[13])/t+params[14]
        delta=.5*params[11]*(v0**2-state[4]**2)
        params[12]=max(0,min((3*vin-aux)*.94,0.78*params[12]+0.22*load_w+.12*delta/t))
        return row,samples
    for k in range(12):
        pts=[cycle()[0] for _ in range(32)]
        actual=mean(q['p'] for q in pts[-12:])
        if k>=2 and abs(actual/w-1)<.00025:break
        if k<11:params[7]*=max(.6,min(1.5,(w/actual)**1.0))
    rows=[]
    for j in range(60):
        row,samples=cycle()
        if j>=30:rows.append(row)
    av={k:mean(r[k] for r in rows) for k in row}
    amps=[]
    for h in range(1,41):
        a=2*math.pi*h/N
        amps.append(math.hypot(sum(u*math.sin(j*a) for j,u in enumerate(samples)),sum(u*math.cos(j*a) for j,u in enumerate(samples))))
    eta={str(e):100*av['p']/(av['front']*100/e+aux) for e in (92,94,95)}
    return dict(vin=vin,target=w,bulk=bulk,cap=cap,step_us=step,sense=sense,aux=aux,
        mean=av,min_bus=min(r['imin_bus'] for r in rows),max_bus=max(r['imax_bus'] for r in rows),
        peak_a=max(r['i_peak'] for r in rows),max_cap_rms=max(r['cap_rms'] for r in rows),
        thd=100*math.hypot(*amps[1:])/amps[0],estimated_efficiency_pct=eta,
        max_residual=max(r['balance'] for r in rows),matched=abs(av['p']/w-1)<=.001,
        min_front_pct=100*av['front']/(av['p']/.88-aux),span=max(r['v'] for r in rows)-min(r['v'] for r in rows))
def main(period):
    nominal=[run(period,v,w,b) for v,b,w in product((20,24,30),(22,47,100),(4.8,12,24,36,48))]
    rated=[r for r in nominal if r['target']==48]
    groups=[]
    for v,b in product((20,24,30),(22,47,100)):
        vs=[r['mean']['v'] for r in nominal if (r['vin'],r['bulk'])==(v,b)]
        groups.append(dict(vin=v,bulk=b,span_v=max(vs)-min(vs),reg_pct=(max(vs)-min(vs))/2.2))
    cases=[run(period,20,48,100,cap=c,step=s) for c,s in product((55.012,68.68,82.348),(1.,.5,.25))]
    adverse=[run(period,20,48,100,aux=1.5),run(period,20,48,100,sense=1.0025)]
    summary=dict(count=len(nominal),matched=sum(r['matched'] for r in nominal),min_bus=min(r['min_bus'] for r in nominal),
        max_bus=max(r['max_bus'] for r in nominal),peak_a=max(r['peak_a'] for r in nominal),
        cap_rms=max(r['max_cap_rms'] for r in nominal),thd=max(r['thd'] for r in nominal),
        reg_pct=max(r['reg_pct'] for r in groups),temporal_span=max(r['span'] for r in nominal),
        max_residual=max(r['max_residual'] for r in nominal),
        worst_eta={e:min(r['estimated_efficiency_pct'][e] for r in rated) for e in ['92','94','95']},
        required_front=max(r['min_front_pct'] for r in rated),aux_stress=adverse[0]['estimated_efficiency_pct']['94'],
        sense_stress_span=abs(adverse[1]['mean']['v']-next(r['mean']['v'] for r in nominal if (r['vin'],r['bulk'],r['target'])==(20,100,4.8))))
    print(summary,flush=True)
    store(HERE/'link.json',dict(status='UNVERIFIED',release='BLOCKED',scope='Precharged synthetic rectifier, surrogate front end. No bench measurements.',summary=summary,groups=groups,nominal=nominal,corners=cases,adverse=adverse))
if __name__=='__main__':
    with tempfile.TemporaryDirectory() as tmp:
        dll=Path(tmp)/'link.dll'
        subprocess.run(['gcc','-O3','-Wall','-Wextra','-shared',str(HERE/'link.c'),'-o',str(dll),'-lm'],check=True)
        lib=ct.CDLL(str(dll))
        lib.period.argtypes=[ct.POINTER(D),ct.POINTER(ct.c_int),ct.c_int]+[ct.POINTER(D)]*3
        lib.period.restype=None
        try:main(lib.period)
        finally:_ctypes.FreeLibrary(lib._handle)


