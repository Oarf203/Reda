"""Audio-master playback. No 10-minute frame/audio buffers and no free-running video timer."""
from media import FRAME_BYTES, Movie, RATE, SAMPLE_BYTES, STEP

TARGET = int(0.120 * RATE)
SILENCE = bytes(1024*SAMPLE_BYTES)


class Playback:
    def __init__(self, movie, pcm, screen):
        self.movie = movie
        self.pcm = pcm
        self.screen = screen
        self.duration = movie.info.samples
        self.start = movie.start
        self.frame = None
        self.position = self.start
        self.sent = self.start
        self.pending = b''
        self.shown = self.skipped = 0
        self.worst_samples = 0
        # Aim for the middle of a transfer at the picture's timestamp.
        self.lead = min(STEP//2,round(FRAME_BYTES*4*RATE/screen.spi_hz))
        self.started = self.closed = False

    def _played(self):
        played = self.start + self.pcm.played() if self.started else self.start
        if played < self.position-2 or played > self.sent:
            raise RuntimeError('Audio clock invalid')
        self.position = max(self.position, played)
        return self.position

    def _pump(self):
        while self.sent-self._played() < TARGET:
            if not self.pending:
                # The tail keeps the device running until the last picture is due.
                self.pending = next(self.movie.audio, SILENCE)
            frames = self.pcm.push(self.pending)
            if frames == 0:
                break
            if not 0 < frames*SAMPLE_BYTES <= len(self.pending):
                raise RuntimeError('Invalid PCM write')
            self.sent += frames
            self.pending = self.pending[frames*SAMPLE_BYTES:]

    def tick(self):
        """Return the allowed wait in seconds, or None at end of media."""
        if self.closed:
            raise RuntimeError('Playback already closed')
        if not self.started:
            self.frame = next(self.movie.video)
            self._pump()
            if self.sent-self.start < STEP:
                raise RuntimeError('PCM buffer too short')
            self.pcm.start()
            self.started = True
        self._pump()
        now = self._played()
        if now >= self.duration and self.frame is None:
            return None
        # A slow SPI link may require dropping a late picture, never stretching audio.
        while self.frame is not None and self.frame.sample+STEP <= now+self.lead:
            self.skipped += 1
            self.frame = next(self.movie.video,None)
            self._pump()
            now = self._played()
        if self.frame is not None and self.frame.sample <= now+self.lead:
            self.screen.frame(self.frame.pixels)
            self.shown += 1
            self.worst_samples = max(self.worst_samples,abs(self._played()-self.frame.sample))
            self._pump()
            self.frame = next(self.movie.video,None)
        if self.frame is None:
            return min(.005,max(0,(self.duration-self._played())/RATE))
        return min(.005,max(0,(self.frame.sample-self.lead-self._played())/RATE))

    def close(self, *, fade=False):
        if self.closed:
            return
        self.closed = True
        try:
            if self.started and fade:
                # Keep the next resume point at the end of the samples already queued.
                self.position = min(self.sent,self.duration)
            self.pcm.close(fade=self.started and fade)
        finally:
            self.movie.close()


def open_player(path, start, decoder, port, screen):
    movie = Movie(path, start=start, decoder=decoder)
    try:
        pcm = port()
        try:
            screen.clear()
            return Playback(movie,pcm,screen)
        except BaseException:
            pcm.close()
            raise
    except BaseException:
        movie.close()
        raise
