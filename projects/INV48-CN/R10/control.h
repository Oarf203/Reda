/* Host-side control model only. No GPIO, timers, HAL or hardware enable. */
#ifndef INV48_CONTROL_H
#define INV48_CONTROL_H
#include <stdbool.h>
#include <stdint.h>
enum mode {OFF, PRECHARGE, RUN, TRIP};
enum fault {BAD_ADC=1, STALE=2, LOST_BUS=4, TIMEOUT=8, BAD_STATE=16,
            HARD_TRIP=32, WATCHDOG=64, OVERVOLTAGE=128, OVERLOAD=256,
            HOT=512, BIAS=1024, FEEDBACK=2048};
struct input {
    bool request,ready,reset;
    uint32_t faults,sequence;
    double rms,bus;
};
struct controller {
    enum mode state;
    uint32_t latched,last;
    unsigned age;
    bool seen,armed;
    double integral,modulation;
};
struct command {
    bool fen,kill;
    int width_a,width_b;
};
struct command tick(struct controller *,struct input);
struct command carrier(const struct controller *,unsigned index);
#endif
