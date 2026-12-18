"""Offline bounds for external blocks. Synthetic stress cases, no supplier ratings."""
from pathlib import Path
from math import sqrt,isclose
from itertools import product
from reda.core.jsonio import load_json,store
from ..R9.audit import check

HERE=Path(__file__).resolve().parent
BUS=380.
T=1/100000
N=22
L=.020
DROP=3.8

def wave(vin,load_a,loss_v):
    # One rectified interval, constant Vbus, constant equivalent primary drop.
    applied=(vin-loss_v)*N
    duty=(BUS+DROP)/applied
    up=(applied-BUS-DROP)/L
    down=(BUS+DROP)/L
    delta=up*duty*T
    if load_a>=delta/2:
        mode='CCM'
        floor=load_a-delta/2
        falling=1-duty
    else:
        mode='DCM'
        floor=0.
        duty=sqrt(2*load_a/(T*up*(1+up/down)))
        falling=duty*up/down
    peak=floor+up*duty*T
    mean=(floor+peak)/2
    second=(floor**2+peak**2+floor*peak)/3
    iin=mean*N*duty
    check(isclose(peak-down*falling*T,floor,abs_tol=1e-9),'volt seconds')
    check(isclose(mean*(duty+falling),load_a,abs_tol=1e-9),'current')
    check(isclose(iin*(vin-loss_v),load_a*(BUS+DROP),abs_tol=1e-8),'energy')
    return dict(mode=mode,duty_leg=duty/2,duty_budget_ok=duty<=.9,peak_a=peak,
                idle_fraction=max(0,1-duty-falling),choke_rms_a=sqrt((duty+falling)*second),
                primary_peak_a=N*peak,leg_rms_a=N*sqrt(duty*second/2),iin_a=iin,
                pulse_volt_us=(vin-loss_v)*duty*T*1e6)

def evaluate():
    data=load_json(HERE.parent/'R9/link.json')
    grid=[]
    for row,drop in product(data['nominal'],(0,.25,.5,1.)):
        vin=row['vin']
        p=row['mean']['p']
        front=row['mean']['front']
        w=wave(vin,front/BUS,drop)
        # No duplicate MOS loss beyond the equivalent primary voltage loss.
        headroom=p/.88-row['aux']-vin*w['iin_a'] if row['target']==48 else None
        grid.append(dict(vin=vin,load_w=row['target'],bulk_uf=row['bulk'],drop_v=drop,
                         remaining_loss_w=headroom,**w))
    rated=[v for v in grid if v['load_w']==48]
    summary=[]
    for vin,drop in product((20,24,30),(0,.25,.5,1.)):
        group=[v for v in rated if v['vin']==vin and v['drop_v']==drop]
        summary.append(dict(vin=vin,drop_v=drop,duty_leg=max(v['duty_leg'] for v in group),
             additional_loss_budget_w=min(v['remaining_loss_w'] for v in group),
             peak_primary_a=max(v['primary_peak_a'] for v in group)))
    # Combined, input-referred auxiliary consumption, including conversion losses.
    budgets={'controller_and_reference':.26,'isolated_gate_bias':.28,
             'feedback':.12,'interlock_and_front_control':.13,'reserve_for_bias_losses':.08}
    aux=sum(budgets.values())
    limits=[]
    for rate in (.92,.94,.95):
        for a in (.733,aux,1.5):
            values=[r['mean']['p']/(r['mean']['front']/rate+a) for r in data['nominal'] if r['target']==48]
            limits.append(dict(front_eta=rate,aux_w=a,min_eta_pct=min(values)*100,
                               target_met_in_model=min(values)>=.88))
    spans=[]
    for error in (0,.0005,.0009,.001,.00125,.0025):
        # Opposite gain errors at the two extremes, no offset or quantisation.
        bound=max((max(r['mean']['v'] for r in data['nominal'] if r['vin']==v and r['bulk']==b)/(1-error)
                  -min(r['mean']['v'] for r in data['nominal'] if r['vin']==v and r['bulk']==b)/(1+error))
                  for v,b in product((20,24,30),(22,47,100)))
        spans.append(dict(gain_plus_minus=error,bound_v=bound,margin_v=.44-bound))
    check(len(grid)==180 and {r['mode'] for r in grid}=={'CCM','DCM'},'coverage')
    # The duty constraint fails even though the idealised power budget is positive.
    check(summary[3]['duty_leg']>.45 and 0<summary[3]['additional_loss_budget_w']<.30,
          'low-line counterexample')
    check(spans[2]['margin_v']>0>spans[3]['margin_v'],'gain counterexample')
    return dict(hardware='UNVERIFIED',release='BLOCKED',
       assumptions=dict(turns_ratio=N,choke_h=L,rectified_period_s=T,bus_v=BUS,diode_pair_v=DROP,
           scope='Steady piecewise-linear choke. No core, parasitics, transient or actual converter efficiency.'),
       input_referred_aux_targets_w=budgets,auxiliary_cases=limits,sense_envelope=spans,
       at_48w=summary,grid=grid)

if __name__=='__main__':
    result=evaluate()
    store(HERE/'system.json',result)
    for k in ('at_48w','auxiliary_cases','sense_envelope'):
        print(result[k][:6])
