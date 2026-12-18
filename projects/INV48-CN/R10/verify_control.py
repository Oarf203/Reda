"""Compile the host fixture, cross-check PI and SPWM against Reda."""
import math,subprocess,tempfile
from pathlib import Path
from ..R9.audit import check,digest
from ..studies.rectifier import BASE,SINE,control,DEAD,TICKS
from reda.core.jsonio import store

HERE=Path(__file__).resolve().parent
def run():
    with tempfile.TemporaryDirectory(dir=HERE) as tmp:
        exe=Path(tmp)/'host.exe'
        subprocess.run(['gcc','-Wall','-Wextra','-Werror','-std=c11','-O2',
                        'control.c','test_control.c','-o',str(exe),'-lm'],cwd=HERE,check=True)
        trace=subprocess.check_output([str(exe)],text=True).splitlines()
    check(int(trace[0])==16380 and len(trace)==501,'test count')
    integral=0.
    error=0.
    for row in trace[1:]:
        rms,bus,acc,m,*widths=map(float,row.split())
        exp,integral=control.update(BASE,220-rms,integral,220*math.sqrt(2)/bus)
        error=max(error,abs(exp-m),abs(acc-integral))
        check(error<1e-12 and len(widths)==400,'PI')
        for w,s in zip(widths,SINE):
            check(abs(w-int(TICKS*(1+exp*s)*.5+.5))<=1,'SPWM')
            for a,b,c,d in control.intervals(TICKS,DEAD,2*w/TICKS-1):
                check(a-d==c-b==DEAD and d<a<b<c,'dead time')
    result=dict(injected_fault_masks=int(trace[0]),pi_cycles=500,carriers=200000,
                max_pi_error=error,dead_ticks=DEAD,hardware='UNVERIFIED',release='BLOCKED',
                scope='Host C fixture. Fault flags supplied externally. No ADC, TIM, GPIO or hardware response.',
                sha256={n:digest(HERE/n) for n in ('control.c','control.h','test_control.c','verify_control.py')})
    store(HERE/'control.json',result)
    print(result)
if __name__=='__main__':
    run()
