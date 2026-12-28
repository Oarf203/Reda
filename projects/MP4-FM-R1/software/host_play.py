"""Exercise real movie readers and the R1 scheduler with a timed null audio and SPI sink."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import time

from inspect_clip import read_marks
from media import RATE, SAMPLE_BYTES, STEP, FRAME_BYTES
from playback import open_player


class Clock:
    def __init__(self, realtime):
        self.now = 0.0
        if realtime:
            self.read = time.perf_counter
            self.wait = time.sleep

    def read(self):
        return self.now

    def wait(self, seconds):
        self.now += seconds


class PCM:
    def __init__(self, clock):
        self.clock = clock
        self.written = 0
        self.capacity = int(.18*RATE)
        self.origin = None
        self.closed = False

    def start(self):
        self.origin = self.clock.read()

    def played(self):
        elapsed = 0 if self.origin is None else int((self.clock.read()-self.origin)*RATE)
        if elapsed > self.written:
            raise RuntimeError('Simulated PCM underrun')
        return elapsed

    def push(self, block):
        if self.closed:
            raise RuntimeError('Closed sink')
        amount = min(self.capacity-self.written+self.played(), len(block)//SAMPLE_BYTES)
        self.written += amount
        return amount

    def close(self, *, fade=False):
        self.closed = True


class Screen:
    def __init__(self, clock, pcm, hz):
        self.clock, self.pcm, self.spi_hz = clock, pcm, hz
        self.events = []
        self.seen = 0
        self.previous = -1
        self.coded_frames = sha256()

    def clear(self):
        self.clock.wait(320*240*16/self.spi_hz)

    def frame(self, payload):
        if len(payload)!=FRAME_BYTES:
            raise ValueError('Incomplete picture')
        code, light, _ = read_marks(payload)
        if code <= self.previous:
            raise ValueError('Repeated or reversed picture')
        self.previous = code
        self.coded_frames.update(payload)
        self.clock.wait((len(payload)+11)*8/self.spi_hz)
        at = self.pcm.played()
        if light:
            self.events.append(at-code*STEP)
        self.seen += 1


def run(path, *, realtime, hz, decoder='auto'):
    clock = Clock(realtime)
    pcm = PCM(clock)
    screen = Screen(clock,pcm,hz)
    player = open_player(path,0,decoder,lambda:pcm,screen)
    expected = player.duration//STEP
    try:
        while (interval:=player.tick()) is not None:
            if interval>0:
                clock.wait(max(interval,.00005))
        elapsed = clock.read()-pcm.origin
        if player.shown+player.skipped!=expected or screen.seen!=player.shown:
            raise RuntimeError('Incomplete playback accounting')
        return dict(scope='Desktop timed null PCM + SPI transfer duration. No Pi or physical panel.',
                    wall_clock=realtime, clip=path.name,sha256=sha256(path.read_bytes()).hexdigest(),
                    decoder=player.movie.decoder,spi_hz=hz,payload_bytes=FRAME_BYTES,
                    clock_seconds=round(elapsed,4),source_frames=expected,
                    transmitted_frames=player.shown,dropped_frames=player.skipped,
                    submitted_frames_sha256=screen.coded_frames.hexdigest(),
                    transfer_fps=round(screen.seen/elapsed,4),pcm_underruns=0,
                    peak_abs_end_vs_pts_ms=round(player.worst_samples*1000/RATE,4),
                    flash_markers=len(screen.events),
                    peak_flash_end_vs_pts_ms=round(max(map(abs,screen.events))*1000/RATE,4) if screen.events else None,
                    physical_av_sync='unmeasured',physical_fps='unmeasured',production='blocked')
    finally:
        player.close()


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('file',type=Path)
    parser.add_argument('--real-time',action='store_true')
    parser.add_argument('--mhz',type=int,choices=range(8,41),default=32)
    parser.add_argument('--report',type=Path)
    args = parser.parse_args()
    data = run(args.file,realtime=args.real_time,hz=args.mhz*1_000_000)
    output = json.dumps(data,ensure_ascii=False,indent=2)
    if args.report:
        with args.report.open('x',encoding='utf8',newline='\n') as out:
            out.write(output+'\n')
    print(output)
