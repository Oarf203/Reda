"""Launch the R1 player on a wired Pi. For desktop testing use test_player.py and host_play.py."""
import argparse
from contextlib import ExitStack
from pathlib import Path
import signal
import sys
import time

from alsa_out import Alsa
from controls import Controller, KEYS, Keys
from panel import DC, RST, BL, Display, FMExercise, FM_CONDITIONS
from playback import open_player
from radio import LOW, HIGH, PiBus, Tuner


def files_in(directory):
    root = directory.resolve(strict=True)
    return sorted((p for p in root.iterdir() if p.is_file() and not p.is_symlink()
                   and p.suffix.casefold()=='.mp4'),key=lambda p:p.name.casefold())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory',type=Path)
    parser.add_argument('--pcm',required=True,help='Exact device from aplay -l, e.g. plughw:CARD=...,DEV=0')
    parser.add_argument('--channel',type=int,default=975,help='FM frequency in 100 kHz units')
    parser.add_argument('--deemphasis',type=int,choices=(50,75),default=50)
    parser.add_argument('--level',type=int,choices=range(1,16),default=8)
    parser.add_argument('--mhz',type=int,choices=range(8,33),default=32)
    parser.add_argument('--decoder',choices=('auto','software','v4l2'),default='auto')
    parser.add_argument('--fm-panel',choices=FM_CONDITIONS,default='still',
                        help='Bench comparison while FM is audible. PLAY mutes and restores the screen.')
    args = parser.parse_args()
    if not LOW<=args.channel<=HIGH or not args.pcm.startswith(('hw:','plughw:')):
        parser.error('Use a channel from 875 to 1080 and a specific PCM hardware device')
    files = files_in(args.directory)
    import spidev
    from gpiozero import DigitalInputDevice, DigitalOutputDevice

    running = True
    def stop(*_):
        nonlocal running
        running = False

    for sig in (signal.SIGINT,signal.SIGTERM):
        signal.signal(sig,stop)

    with ExitStack() as stack:
        def use(obj):
            stack.callback(obj.close)
            return obj
        bus = use(PiBus())
        radio = Tuner(bus,deemphasis=args.deemphasis,level=args.level)
        # Try to silence FM even if a later SPI/GPIO operation fails.
        stack.callback(radio.mute)
        radio.mute()
        spi = use(spidev.SpiDev())
        spi.open(0,0)
        dc, reset, light = [use(DigitalOutputDevice(pin,initial_value=False)) for pin in (DC,RST,BL)]
        stack.callback(light.off)
        screen = Display(spi,dc,reset,light,args.mhz*1_000_000)
        screen.initialize()
        buttons = {name:use(DigitalInputDevice(pin,pull_up=True)) for name,pin in KEYS.items()}
        keys = Keys()

        def player(file, position):
            return open_player(file,position,args.decoder,lambda:Alsa(args.pcm),screen)

        exercise = FMExercise(screen,args.fm_panel)
        control = Controller(radio,files,player,exercise.show,args.channel)
        try:
            control.boot()
            last = None
            while running:
                pressed = {key for key,button in buttons.items() if button.is_active}
                if key:=keys.update(pressed,time.monotonic()):
                    control.key(key)
                current = control.playback
                wait = control.tick()
                exercise.tick()
                if current and current is not last:
                    print('Decoder',current.movie.decoder,'fallback',current.movie.fallback,flush=True)
                if current and control.playback is None:
                    print('Clip ended. Submitted',current.shown,'skipped',current.skipped,flush=True)
                last = current
                if wait>0:
                    time.sleep(wait)
        except Exception as exc:
            print('Output state uncertain. Turn off the amplifier.',str(exc),file=sys.stderr,flush=True)
            try:
                control.close()
            finally:
                screen.fault()
            until=time.monotonic()+5
            while running and time.monotonic()<until:
                time.sleep(.1)
            return 1
        finally:
            control.close()
    return 0


if __name__=='__main__':
    raise SystemExit(main())
