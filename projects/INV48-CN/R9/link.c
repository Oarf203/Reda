/* Simulation only. Trapezoidal L, C and bulk capacitor update, with an
   implicit piecewise-linear full-wave bridge. No gate or hardware I/O. */
#include <math.h>
#ifdef _WIN32
__declspec(dllexport)
#endif
void period(const double *p, const int *events, int count, double *state,
            double *stats, double *averages) {
    double bus=state[4], L=p[1], C=p[2], R=p[3], B=p[4], Rs=p[5], drop=p[6], g=p[7];
    double tick=p[8], max_step=p[9], T=p[10];
    double i=state[0],v=state[1],b=state[2],q=state[3];
    for(int n=0;n<count;n++) {
        int index=events[4*n], ticks=events[4*n+1], a=events[4*n+2], d=events[4*n+3];
        double polarity=((a>0 || (!a && i<0))-(d>0 || (!d && i>0)));
        int steps=(int)ceil(tick*ticks/max_step);
        double dt=tick*ticks/steps, h=dt/2, x=h/L, y=h/C, z=h/B;
        double k=x/(1+x*R), rv=y/(1+y*k), rb=z/(1+z*g);
        for(int j=0;j<steps;j++){
            double u=bus*polarity,io=i,vo=v,bo=b,qo=q;
            double ia=((1-x*R)*io+x*(2*u-vo))/(1+x*R);
            double vf=(vo+y*(io+ia-qo))/(1+y*k);
            double bf=((1-z*g)*bo+z*fabs(qo))/(1+z*g);
            double amp=fmax(0.,(fabs(vf)-drop-bf)/(Rs+rv+rb));
            q=copysign(amp,vf);
            v=vf-rv*q;
            b=bf+rb*amp;
            i=ia-k*v;
            double im=(i+io)*.5,vm=(v+vo)*.5,qm=(q+qo)*.5;
            /* Regulated, cycle-held current-limited power source at the DC link.
               Account for energy returned from the switching bridge. */
            double source=fmin(p[12],p[13]*bus);
            double bleed=bus*bus/1320000.;
            double delta=(source-bleed-p[14]-u*im)*dt;
            double icap=delta/(dt*bus);
            stats[12]+=source*dt;
            stats[13]+=bleed*dt;
            stats[14]+=icap*icap*dt;
            stats[15]+=bus*dt;
            bus=sqrt(bus*bus+2*delta/p[11]);
            if(!(bus>0)){state[4]=0;return;}
            stats[16]=fmin(stats[16],bus);
            stats[17]=fmax(stats[17],bus);
            averages[index]+=vm*dt/T;
            stats[0]+=h*(vo*vo+v*v);
            stats[1]+=h*(qo*qo+q*q);
            stats[2]+=h*(vo*qo+v*q);
            stats[3]=fmax(stats[3],amp);
            stats[4]+=h*(io*io+i*i);
            stats[5]=fmax(stats[5],fabs(i));
            stats[6]+=u*im*dt;
            stats[7]+=R*im*im*dt;
            stats[8]+=vm*qm*dt;
            stats[9]=fmax(stats[9],fabs(v));
            stats[10]+=dt;
            stats[11]+=h*(fabs(io)+fabs(i));
        }
    }
    state[0]=i; state[1]=v; state[2]=b; state[3]=q; state[4]=bus;
}
