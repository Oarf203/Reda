/* INV48 R10: one cycle per tick, 400 virtual carriers per cycle.
   All timing and trip inputs are synthetic. Do not program onto a board. */
#include "control.h"
#include <math.h>
static const double kp=.000459619407771256,ki=.0742462120245875;
static const struct command off={false,true,0,0};
struct command carrier(const struct controller *s,unsigned index) {
    if (s->latched || index>=400) return off;
    if (s->state==PRECHARGE) return (struct command){true,true,0,0};
    if (s->state!=RUN || !isfinite(s->modulation) ||
        s->modulation<0 || s->modulation>.9) return off;
    double theta=6.283185307179586*(index+.5)/400.;
    int a=(int)floor(4000.*(1.+s->modulation*sin(theta))+.5);
    return (struct command){true,false,a,8000-a};
}
struct command tick(struct controller *s,struct input in) {
    uint32_t cause=in.faults;
    if (!isfinite(in.rms) || !isfinite(in.bus) || in.rms<0 || in.bus<0)
        cause|=BAD_ADC;
    if (s->seen && in.sequence!=s->last+UINT32_C(1)) cause|=STALE;
    s->seen=true;
    s->last=in.sequence;
    if (s->state!=OFF && s->state!=PRECHARGE && s->state!=RUN && s->state!=TRIP)
        cause|=BAD_STATE;
    if ((s->state==RUN && !in.ready) || (in.ready && in.bus<=0)) cause|=LOST_BUS;
    if (s->state==PRECHARGE && in.request && !in.ready && ++s->age>=50)
        cause|=TIMEOUT; /* regression fixture, not a product time limit */
    if (cause || s->latched || s->state==TRIP) {
        s->latched|=cause;
        s->state=TRIP;
        s->armed=false;
        s->modulation=s->integral=0;
        if (!cause && !in.request && in.reset) {
            s->latched=0;
            s->state=OFF;
        }
        return off;
    }
    if (!in.request || in.reset) {
        s->state=OFF;
        s->armed=!in.reset && !in.request;
        s->modulation=s->integral=0;
        return off;
    }
    if (s->state==OFF) {
        if (!s->armed) return off;
        s->state=PRECHARGE;
        s->age=0;
    } else if (in.ready) {
        s->state=RUN;
        double e=220.-in.rms,delta=ki*e/50.;
        double u=220.*sqrt(2.)/in.bus+kp*e+s->integral;
        if (!isfinite(u) || !isfinite(delta)) {
            s->latched|=BAD_ADC;
            s->state=TRIP;
            return off;
        }
        double inc=delta>0?fmax(0,fmin(delta,.9-u)):fmin(0,fmax(delta,-u));
        s->integral+=inc;
        s->modulation=fmin(.9,fmax(0,u+inc));
    }
    return carrier(s,0);
}
