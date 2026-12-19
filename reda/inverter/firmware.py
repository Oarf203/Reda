"""M-09. Portable reference code only. The caller owns timer setup and independent hardware trips."""
from math import sin, pi
from .control import parameters, intervals


def timing(s):
    """Host model: one tick domain, independent latched break, one ADC trigger per carrier."""
    n,dead = parameters(s)
    cfg = s['mcu']
    fields = {'clock_hz','period_ticks','dead_ticks','adc_tick','adc_ticks','guard_ticks',
              'break_ticks','max_trip_ns'}
    if not isinstance(cfg,dict) or set(cfg)!=fields|{'target','latched'} or type(cfg['latched'])!=bool:
        raise ValueError('MCU 配置字段或关断锁存标志无效')
    if not isinstance(cfg['target'],str) or not 1<=len(cfg['target'].strip())<=100:
        raise ValueError('需声明 MCU 目标')
    for key in fields:
        if type(cfg[key])!=int or not 1<=cfg[key]<=10**9:
            raise ValueError('MCU 时序需为正整数：'+key)
    ticks = s['ticks']
    failures = []
    if cfg['period_ticks']!=ticks or cfg['clock_hz']!=ticks*s['switch_hz']:
        failures.append('计数时钟或完整载波周期与控制模型不符')
    if cfg['dead_ticks']!=dead:
        failures.append('死区与参考固件不符')
    if not cfg['latched'] or cfg['break_ticks']*10**9>cfg['max_trip_ns']*cfg['clock_hz']:
        failures.append('故障关断超时或未锁存')
    # The earliest switching edge is monotone in |modulation|. Check both legs at the limit.
    start,end = cfg['adc_tick'],cfg['adc_tick']+cfg['adc_ticks']
    first = ticks
    for phase in range(n):
        ref = s['limit']*sin(2*pi*(phase+0.5)/n)
        for on,off,low_on,low_off in intervals(ticks,dead,ref):
            first = min(first,low_off)
    margin = min(start,first-end)-cfg['guard_ticks']
    if margin<0:
        failures.append('ADC 采样窗口未避开载波边界或最早开关沿')
    return dict(status='FAIL' if failures else 'PASS',failures=failures,target=cfg['target'],
                carriers=n,first_edge=first,adc_margin_ticks=margin,
                break_ns=cfg['break_ticks']*1e9/cfg['clock_hz'],latched=cfg['latched'],
                scope='主机按声明的计数时钟、采样窗口与硬件关断延迟核算，未测量目标板')


def render(s):
    n,dead = parameters(s)
    sine = ',\n'.join('    '+', '.join(f'{sin(2*pi*(i+0.5)/n):.12e}f'
                       for i in range(j,min(j+6,n))) for j in range(0,n,6))
    return f"""/* Reda offline reference. No GPIO mapping. Must use independent hardware interlocks. */
#include <math.h>
#include <stdint.h>
enum {{ PERIOD={s['ticks']}, DEAD={dead}, COUNT={n} }};
static const float sine[COUNT] = {{
{sine}
}};
typedef struct {{ float integral, modulation; unsigned phase; int trip; }} PI;
typedef struct {{ unsigned hi_on, hi_off, lo_on, lo_off; }} Leg;
typedef struct {{ Leg a,b; int enable; }} Frame;
static const float limit = {float(s['limit']):.12e}f;

/* Called once per complete fundamental with calibrated RMS and DC-link samples. */
void reda_rms(PI *p, float rms, float bus, int fault) {{
    if (p->trip || fault || !isfinite(rms) || !isfinite(bus) || rms<0 ||
        bus<{float(min(s['bus_v'])):.12e}f || bus>{float(max(s['bus_v'])):.12e}f) {{
        p->trip=1; p->modulation=0; p->integral=0; return;
    }}
    float e={float(s['output_v']):.12e}f-rms;
    float base={float(s['output_v']*2**0.5):.12e}f/bus+{float(s['kp']):.12e}f*e;
    float d={float(s['ki']/s['output_hz']):.12e}f*e;
    float u=base+p->integral;
    p->integral += d>0 ? fmaxf(0,fminf(d,limit-u)) : fminf(0,fmaxf(d,-u));
    p->modulation=fmaxf(0,fminf(limit,base+p->integral));
}}
static Leg pulse(unsigned w) {{
    unsigned x=(PERIOD-w)/2;
    return (Leg){{x+DEAD,x+w,x+w+DEAD,x}};
}}
/* lo_on..lo_off wraps at the carrier boundary. Trip is latched until explicit reset. */
Frame reda_pwm(PI *p, int fault) {{
    if (fault || p->trip || !isfinite(p->modulation) || p->modulation>limit ||
        p->modulation<0 || p->phase>=COUNT) {{
        p->trip=1; return (Frame){{0}};
    }}
    if (!p->modulation) return (Frame){{0}};
    unsigned w=(unsigned)(PERIOD*0.5f*(1+p->modulation*sine[p->phase])+0.5f);
    p->phase=(p->phase+1)%COUNT;
    return (Frame){{pulse(w),pulse(PERIOD-w),1}};
}}
"""
