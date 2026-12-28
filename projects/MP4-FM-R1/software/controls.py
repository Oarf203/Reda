"""Physical keys and mode interlock. There is no readback of the mechanical S1 switch."""
from dataclasses import dataclass

from radio import step

KEYS = {'MODE': 5, 'PLAY': 6, 'PREV': 16, 'NEXT': 26}


class Keys:
    def __init__(self):
        self.last = self.stable = None
        self.changed = 0.
        self.released = False

    def update(self, pressed, now):
        raw = frozenset(pressed)
        if raw != self.last:
            self.last = raw
            self.changed = now
        if raw == self.stable or now-self.changed < .030:
            return
        self.stable = raw
        if not raw:
            self.released = True
            return
        armed = self.released
        self.released = False
        if armed and len(raw)==1 and raw<=KEYS.keys():
            return next(iter(raw))


@dataclass(frozen=True)
class View:
    mode: str
    waiting: bool
    active: bool
    channel: int
    current: int
    count: int
    title: str
    position: int
    reception: object


class Controller:
    def __init__(self, tuner, files, player, show, channel=975):
        self.tuner = tuner
        self.files = files
        self.player = player
        self.show = show
        self.mode = 'MP4'
        self.waiting = True
        self.channel = channel
        self.number = self.position = 0
        self.playback = None

    def boot(self):
        self.tuner.initialize()
        self.refresh()

    def refresh(self):
        title = self.files[self.number].name if self.files else 'No media'
        self.show(View(self.mode, self.waiting, self.playback is not None or self.tuner.muted is False,
                       self.channel,self.number,len(self.files),title,self.position,self.tuner.reception))

    def _stop_video(self, fade=True):
        if self.playback is not None:
            current, self.playback = self.playback, None
            current.close(fade=fade)
            self.position = current.position if current.position < current.duration else 0

    def _start_video(self):
        self.tuner.mute()
        if self.files:
            self.playback = self.player(self.files[self.number],self.position)
        else:
            self.refresh()

    def key(self, key):
        if key == 'MODE':
            # Never prompt to move S1 until both paths have been silenced.
            self._stop_video()
            self.tuner.mute()
            self.mode = 'FM' if self.mode=='MP4' else 'MP4'
            self.waiting = True
            self.refresh()
            return
        if self.waiting:
            if key != 'PLAY':
                return
            self.waiting = False
            if self.mode == 'FM':
                self.tuner.tune(self.channel,audible=True)
                self.refresh()
            else:
                self._start_video()
            return
        if key == 'PLAY':
            if self.mode=='FM':
                self.tuner.mute(not self.tuner.muted)
            elif self.playback is not None:
                self._stop_video()
            else:
                self._start_video()
                return
        elif key in ('PREV','NEXT'):
            direction = -1 if key=='PREV' else 1
            if self.mode == 'FM':
                channel = step(self.channel,direction)
                self.tuner.tune(channel,audible=self.tuner.muted is False)
                self.channel = channel
            elif self.files:
                playing = self.playback is not None
                self._stop_video()
                self.number = (self.number+direction)%len(self.files)
                self.position = 0
                if playing:
                    self._start_video()
                    return
        self.refresh()

    def tick(self):
        if self.playback is None:
            return .008
        wait = self.playback.tick()
        if wait is None:
            self._stop_video(False)
            self.position = 0
            self.refresh()
            return .008
        return wait

    def close(self):
        try:
            self._stop_video(False)
        finally:
            self.tuner.mute()
