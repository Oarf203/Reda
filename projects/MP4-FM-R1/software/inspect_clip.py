"""Validate the generated optical markers and pulse times after decoding in R1 format."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
from time import perf_counter

import av
import numpy as np

from media import Movie, RATE, STEP, HEIGHT, WIDTH, FPS


def require(value, message):
    if not value:
        raise ValueError(message)


def read_marks(pixels):
    """Read white blocks through the 6-bit green channel of the actual SPI payload."""
    frame = np.frombuffer(pixels, dtype='>u2').reshape(HEIGHT, WIDTH)
    def white(y, x):
        intensity = int((frame[y, x] >> 5) & 63)
        require(intensity < 12 or intensity > 48, 'Ambiguous marker')
        return int(intensity > 48)
    gray = 0
    for i in range(16):
        gray = gray*2 + white(161,(42+37*i)//2)
    n = 0
    while gray:
        n ^= gray
        gray >>= 1
    return n, white(77,250), white(77,290)


def audio_seconds(blocks):
    pending = bytearray()
    for block in blocks:
        pending.extend(block)
        while len(pending) >= 4*RATE:
            yield np.frombuffer(pending[:4*RATE],dtype='<i2').reshape(RATE,2)
            del pending[:4*RATE]
    require(not pending, 'Fractional final second')


def verify(path, seconds, decoder='auto'):
    st = perf_counter()
    with Movie(path, decoder=decoder) as movie:
        info = movie.info
        require(info.samples == seconds*RATE and info.rate == RATE, 'Wrong duration or sample rate')
        video = []
        total = 0
        digest = sha256()
        for n, frame in enumerate(movie.video):
            code, light, flip = read_marks(frame.pixels)
            require(code == n and frame.sample == n*STEP, f'Gray code or PTS mismatch at {n}')
            require(flip == n%2 and light == (n%FPS==6), f'Optical pattern mismatch at {n}')
            if light:
                video.append(frame.sample)
            digest.update(frame.pixels)
            total += 1
        require(total == seconds*FPS and len(video)==seconds,'Lost pictures')
        dt = perf_counter()-st
        digest_audio = sha256()
        events = []
        for second, block in enumerate(audio_seconds(movie.audio)):
            digest_audio.update(block)
            magnitude = np.abs(block.astype(np.int32))
            peak = magnitude.max(axis=0)
            require(8200<=peak[0]<=9800 and 1.85<peak[0]/max(1,peak[1])<2.15,
                    f'Wrong levels or channels at {second}')
            indices = [np.where(magnitude[:,ch]>threshold)[0] for ch,threshold in enumerate((1200,600))]
            require(all(len(x)>140 and x[-1]-x[0]<200 for x in indices),f'Pulse missing or doubled at {second}')
            events.append([int(x[0])+second*RATE for x in indices])
        require(len(events)==seconds, 'Audio duration mismatch')
        delta = np.array(events)-np.array(video)[:,None]
        require(np.max(abs(delta))<48,'Encoded marker error over 1 ms')
        require(np.max(abs(delta[:,0]-delta[:,1]))<=1,'L/R timing mismatch')
        return dict(scope='Host file decoding and SPI payload only',file=path.name,
                    sha256=sha256(path.read_bytes()).hexdigest(),seconds=seconds,
                    pyav=av.__version__, decoder=movie.decoder, fallback=movie.fallback,
                    codec=['H.264 '+info.video,'AAC-'+info.audio],fps=FPS,
                    input_size=[640,360],video_size=[WIDTH,HEIGHT],spi_format='RGB565 BE',
                    frames=total,decoded_video_sha256=digest.hexdigest(),
                    video_decode_and_check_s=round(dt,3),host_check_fps=round(total/dt,2),
                    gray_code_errors=0,pts_errors=0,sample_rate=RATE,stereo_samples=info.samples,
                    pcm_sha256=digest_audio.hexdigest(),markers=len(events),
                    thresholds_s16=[1200,600],first_light_sample=video[0],first_audio_sample=events[0],
                    last_light_sample=video[-1],last_audio_sample=events[-1],
                    offset_min_samples=delta.min(axis=0).tolist(),offset_max_samples=delta.max(axis=0).tolist(),
                    peak_abs_offset_ms=round(float(np.max(abs(delta)))*1000/RATE,6),
                    physical_display='unmeasured',analog_audio='unmeasured',production='blocked')


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('file',type=Path)
    parser.add_argument('--seconds',type=int,default=600)
    parser.add_argument('--decoder',choices=['auto','software','v4l2'],default='auto')
    parser.add_argument('--report',type=Path)
    args = parser.parse_args()
    result = verify(args.file,args.seconds,args.decoder)
    output = json.dumps(result,indent=2,ensure_ascii=False)
    if args.report:
        with args.report.open('x',encoding='utf8',newline='\n') as out:
            out.write(output+'\n')
    print(output)
