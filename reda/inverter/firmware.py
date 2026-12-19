"""M-09. Portable reference code only. The caller owns timer setup and independent hardware trips."""
from math import sin, pi
from .control import parameters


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
