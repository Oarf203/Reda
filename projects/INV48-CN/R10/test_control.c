#include "control.h"
#include <assert.h>
#include <math.h>
#include <stdio.h>
static struct command next(struct controller *s,struct input *in) {
    in->sequence++;
    return tick(s,*in);
}
static void tripped(struct controller *s,struct command c) {
    assert(s->state==TRIP && s->latched && !c.fen && c.kill && !c.width_a && !c.width_b);
}
int main(void) {
    struct controller s={0};
    struct input in={.request=true,.ready=true,.rms=220,.bus=380};
    assert(!next(&s,&in).fen && s.state==OFF);
    in.request=false;
    next(&s,&in);
    in.request=true;
    struct command c=next(&s,&in);
    assert(c.fen && c.kill && s.state==PRECHARGE);
    next(&s,&in);
    assert(s.state==RUN);
    struct controller normal=s;
    struct input live=in;
    unsigned trips=0;
    for (unsigned mode=0;mode<4;mode++) {
        for (unsigned mask=1;mask<4096;mask++) {
            s=normal;
            s.state=(enum mode)mode;
            in=live;
            in.faults=mask;
            tripped(&s,next(&s,&in));
            in.reset=true;
            in.request=false;
            tripped(&s,next(&s,&in));
            in.faults=0;
            in.request=true;
            tripped(&s,next(&s,&in));
            in.request=false;
            assert(!next(&s,&in).fen && s.state==OFF);
            in.request=true;
            in.reset=false;
            assert(!next(&s,&in).fen && s.state==OFF);
            trips++;
        }
    }
    for (int i=0;i<7;i++) {
        s=normal;
        in=live;
        if (i==0) in.bus=NAN;
        if (i==1) in.rms=INFINITY;
        if (i==2) in.sequence--;
        if (i==3) in.ready=false;
        if (i==4) in.bus=0;
        if (i==5) s.state=(enum mode)99;
        if (i==6) in.rms=-1;
        tripped(&s,next(&s,&in));
    }
    s=normal;
    in=live;
    s.state=PRECHARGE;
    in.ready=false;
    for(int k=0;k<49;k++) assert(next(&s,&in).kill && s.state==PRECHARGE);
    tripped(&s,next(&s,&in));
    s=normal;
    in=live;
    s.last=in.sequence=UINT32_MAX;
    assert(!next(&s,&in).kill);
    printf("%u\n",trips);
    for(int k=0;k<500;k++) {
        in.rms=k<100?80.:(k<200?350.:220.+sin(.11*k));
        in.bus=380.+8.*sin(.017*k);
        next(&s,&in);
        assert(s.state==RUN && s.modulation>=0 && s.modulation<=.9);
        printf("%.17g %.17g %.17g %.17g",in.rms,in.bus,s.integral,s.modulation);
        for(unsigned i=0;i<400;i++) {
            c=carrier(&s,i);
            assert(!c.kill && c.fen && c.width_a+c.width_b==8000);
            assert(c.width_a>=400 && c.width_b>=400);
            printf(" %d",c.width_a);
        }
        puts("");
    }
    return 0;
}
