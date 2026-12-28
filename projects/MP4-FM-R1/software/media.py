"""R1 local media profile. The time unit for both streams is one 48 kHz sample."""
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
import sys

import av

RATE = 48_000
FPS = 24
STEP = RATE // FPS
WIDTH, HEIGHT = 320, 180
FRAME_BYTES = WIDTH * HEIGHT * 2
SAMPLE_BYTES = 4


class MediaError(ValueError):
    pass


@dataclass(frozen=True)
class Video:
    sample: int
    pixels: bytes


@dataclass(frozen=True)
class Profile:
    path: Path
    rate: int
    samples: int
    video: str
    audio: str


def inspect(path):
    path = Path(path).resolve(strict=True)
    if not path.is_file() or path.suffix.casefold() != '.mp4':
        raise MediaError('Select a local MP4 file')
    with av.open(str(path), format='mp4') as container:
        if len(container.streams.video) != 1 or len(container.streams.audio) != 1:
            raise MediaError('Expected one video and one audio stream')
        v, a = container.streams.video[0], container.streams.audio[0]
        vc, ac = v.codec_context, a.codec_context
        if (vc.name != 'h264' or vc.profile not in ('Constrained Baseline', 'Baseline')
                or (vc.width, vc.height) != (640, 360) or v.average_rate != FPS
                or v.sample_aspect_ratio not in (None, 0, 1)):
            raise MediaError('Use square-pixel 640x360 H.264 Baseline at 24 fps')
        if ac.name != 'aac' or ac.profile != 'LC' or ac.channels != 2 or ac.sample_rate not in (44100, RATE):
            raise MediaError('Use AAC-LC stereo at 44.1 or 48 kHz')
        if any(s.start_time not in (None, 0) or not s.duration for s in (v, a)):
            raise MediaError('R1 files must start together at zero and have a known length')
        duration = round(v.duration * v.time_base * RATE)
        if duration < STEP or abs(round(a.duration*a.time_base*RATE)-duration) > STEP:
            raise MediaError('Stream duration mismatch')
        return Profile(path, ac.sample_rate, duration, vc.profile, ac.profile)


def _time(frame):
    if frame.pts is None or not frame.time_base:
        raise MediaError('Missing presentation timestamp')
    return round(frame.pts*frame.time_base*RATE)


def _seek(container, stream, start):
    # Pre-roll also lets the AAC decoder fill its overlap buffer after pause.
    if start > RATE:
        container.seek(int(Fraction(start-RATE, RATE)/stream.time_base), stream=stream, backward=True)


def audio_chunks(profile, start=0):
    """Interleaved S16_LE, with priming, padding and seek pre-roll removed."""
    if sys.byteorder != 'little':
        raise MediaError('R1 runs on a little-endian host')
    with av.open(str(profile.path), format='mp4') as container:
        stream = container.streams.audio[0]
        _seek(container, stream, start)
        resampler = av.AudioResampler(format='s16', layout='stereo', rate=RATE)
        cursor = start

        def blocks():
            for original in container.decode(stream):
                yield from resampler.resample(original)
            yield from resampler.resample(None)

        for frame in blocks():
            pos = _time(frame)
            if pos + frame.samples <= cursor:
                continue
            if pos > cursor + 1 or (cursor > start and pos < cursor-1):
                raise MediaError('Discontinuous audio timestamps')
            offset = max(0, cursor-pos)
            count = min(frame.samples-offset, profile.samples-cursor)
            if count > 0:
                # Audio planes may include alignment bytes beyond the PCM samples.
                data = bytes(frame.planes[0])[offset*SAMPLE_BYTES:(offset+count)*SAMPLE_BYTES]
                if len(data) != count*SAMPLE_BYTES:
                    raise MediaError('Short PCM buffer')
                yield data
                cursor += count
            if cursor == profile.samples:
                return
        if profile.samples-cursor > STEP:
            raise MediaError('Audio stream ended early')
        if cursor < profile.samples:
            yield bytes((profile.samples-cursor)*SAMPLE_BYTES)


def _video_stream(profile, start, hardware):
    with av.open(str(profile.path), format='mp4') as container:
        stream = container.streams.video[0]
        _seek(container, stream, start)
        if hardware:
            # Use the Linux mem2mem decoder only if this FFmpeg build exposes it.
            decoder = av.CodecContext.create('h264_v4l2m2m','r')
            decoder.width, decoder.height = 640, 360
            decoder.extradata = stream.codec_context.extradata
            decoder.open()

            def decoded():
                for packet in container.demux(stream):
                    if packet.size:
                        yield from decoder.decode(packet)
                yield from decoder.decode(None)
            frames = decoded()
        else:
            stream.codec_context.thread_count = 2
            frames = container.decode(stream)
        idx = start // STEP
        for frame in frames:
            if frame.time_base is None and hardware:
                frame.time_base = stream.time_base
            pos = _time(frame)
            if pos < idx*STEP and idx == start//STEP:
                continue
            if abs(pos-idx*STEP) > 1:
                raise MediaError('R1 requires consecutive 24 fps picture timestamps')
            if (frame.width, frame.height) != (640, 360) or getattr(frame, 'rotation', 0):
                raise MediaError('Unexpected rotated or resized video')
            plane = frame.reformat(width=WIDTH,height=HEIGHT,format='rgb565be').planes[0]
            stride = plane.line_size
            raw = bytes(plane)
            if stride != WIDTH*2:
                raw = b''.join(raw[i*stride:i*stride+WIDTH*2] for i in range(HEIGHT))
            if len(raw) != FRAME_BYTES:
                raise MediaError('Bad RGB565 stride')
            yield Video(pos, raw)
            idx += 1
        if abs(profile.samples-idx*STEP) > 1:
            raise MediaError('Video ended early')


class Movie:
    """Separate bounded audio and video iterators over one file. No whole-file buffer."""
    def __init__(self, path, start=0, decoder='auto'):
        self.info = inspect(path)
        if not 0 <= start < self.info.samples:
            raise MediaError('Resume point outside clip')
        if decoder not in ('auto', 'software', 'v4l2'):
            raise MediaError('Unknown decoder')
        self.start = start
        self.decoder = 'unopened'
        self.fallback = None
        self.audio = audio_chunks(self.info,start)
        self.video = self._decode(decoder)

    def _decode(self, mode):
        if mode == 'v4l2' or (mode == 'auto' and sys.platform.startswith('linux')
                             and 'h264_v4l2m2m' in av.codecs_available):
            candidate = _video_stream(self.info,self.start,True)
            try:
                first = next(candidate)
            except Exception as exc:
                candidate.close()
                if mode == 'v4l2':
                    raise MediaError('No usable h264_v4l2m2m decoder') from exc
                self.fallback = type(exc).__name__
            else:
                self.decoder = 'h264_v4l2m2m'
                try:
                    yield first
                    yield from candidate
                finally:
                    candidate.close()
                return
        self.decoder = 'h264'
        yield from _video_stream(self.info,self.start,False)

    def close(self):
        self.video.close()
        self.audio.close()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()
