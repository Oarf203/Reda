"""Executable interface specification. No HW access, no timing or safety certification."""
from itertools import product
from pathlib import Path
from reda.core.jsonio import store,load_json
from math import log
HERE=Path(__file__).resolve().parent
faults=['primary_current','ac_current','bus_overvoltage','overtemperature','invalid_sensor',
        'primary_overlap','leg_a_overlap','leg_b_overlap','watchdog','lost_bias','isolation_monitor']
def step(old,run,bus_ok,fault,reset):
    if fault or (old=='RUN' and not bus_ok):return 'TRIP'
    if old=='TRIP':return 'OFF' if reset and not run else 'TRIP'
    if not run:return 'OFF'
    if old=='OFF':return 'PRECHARGE'
    return 'RUN' if bus_ok else 'PRECHARGE'
def outputs(state):
    return dict(FEN=int(state in ('PRECHARGE','RUN')),KILL=int(state!='RUN'),READY=int(state=='RUN'))
cases=0
for start,run,ready,reset in product(['OFF','PRECHARGE','RUN','TRIP'],[False,True],[False,True],[False,True]):
    for mask in range(1<<len(faults)):
        new=step(start,run,ready,mask,reset)
        o=outputs(new)
        if mask or start=='RUN' and not ready:
            assert new=='TRIP' and o=={'FEN':0,'KILL':1,'READY':0}
        if start=='TRIP':
            assert new in ('TRIP','OFF') and (new!='OFF' or (not mask and not run and reset))
        if not o['KILL']:assert run and ready and start in ('PRECHARGE','RUN') and not mask
        if not run:assert not o['FEN'] and o['KILL']
        cases+=1
events=[(1,0,0,0),(1,1,0,0),(1,1,1,0),(1,1,0,1),(0,0,0,1),(1,0,0,0)]
state='OFF'
trace=[]
for event in events:
    state=step(state,*event)
    trace.append(dict(event=event,state=state,**outputs(state)))
assert [r['state'] for r in trace]==['PRECHARGE','RUN','TRIP','TRIP','OFF','PRECHARGE']
d=load_json(HERE/'link.json')
rated=[r['mean'] for r in d['nominal'] if r['target']==48]
aux=min(x['p']/.88-x['front']/.94 for x in rated)
assert .98<aux<1 and d['summary']['aux_stress']<88 and d['summary']['sense_stress_span']>.44
def screen(vin):
    # Idealized push-pull CCM only. 50 kHz per polarity and 20 mH are trial values.
    period=1/50000
    d=(380+3.8)/(2*22*vin)
    t_on=d*period
    ripple=(22*vin-383.8)*t_on/.020
    return dict(vin=vin,d=d,primary_volt_us=vin*t_on*1e6,ideal_vds=2*vin,
                rectified_peak=22*vin,output_choke_ripple_pp=ripple,ccm_min_current=ripple/2,
                rated_ccm=50.346/380>ripple/2,light_ccm=4.8/380>ripple/2)
store(HERE/'interface.json',dict(hardware='UNVERIFIED',release='BLOCKED',scope='Boolean, no reaction time or fault coverage proof. Faults treated as detectable.',
    faults=faults,cases=cases,trace=trace,aux_max_w=aux,aux_reserve_w=aux-.733,
    push_pull=[screen(v) for v in [20,24,30]],link_energy_j=.5*68.68e-6*380**2,
    ideal_decay_tau_s=1320000*68.68e-6,ideal_decay_to_60_s=1320000*68.68e-6*log(380/60)))
print(cases,aux)
