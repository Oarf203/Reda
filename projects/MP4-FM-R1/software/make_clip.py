"""Make an original local test signal. Requires Pillow >= 10.1 and ffmpeg with libx264."""
from argparse import ArgumentParser
from array import array
import math
from pathlib import Path
from subprocess import PIPE, Popen
import sys
from tempfile import TemporaryDirectory
import wave

from PIL import Image, ImageDraw, ImageFont

FPS = 24
RATE = 48_000
FLASH = 6  # frame 6 starts 250 ms into each second
SIZE = 640, 360
DARK, PAPER, MINT, ORANGE = '#0b1c29', '#eef7ef', '#49e4c2', '#ffb34d'


def base():
    canvas = Image.new('RGB', SIZE, DARK)
    pen = ImageDraw.Draw(canvas)
    def label(xy, title, size=17, color=PAPER, anchor='la'):
        pen.text(xy, title, fill=color, font=ImageFont.load_default(size=size), anchor=anchor)
    pen.rounded_rectangle((27, 24, 133, 57), radius=4, fill=MINT)
    label((80, 40), 'REDA  R1', 19, DARK, 'mm')
    label((151, 40), 'AV SYNC', 24, PAPER, 'lm')
    label((610, 40), '24 fps    /    48 kHz', 18, PAPER, 'rm')
    pen.line((28, 75, 612, 75), fill='#365163', width=2)
    label((28, 91), 'FRAME', 16, MINT)
    label((474, 91), '1 s', 16, ORANGE)
    label((551, 91), 'FLIP', 16, MINT)
    for i, color in enumerate(('#eff7f4', '#ffdd55', '#51dacf', '#30b989',
                               '#d871cd', '#ff6858', '#3f7dd2', '#232c42')):
        pen.rectangle((28+i*73, 223, 100+i*73, 261), fill=color)
    for i in range(FPS):
        x = 32 + 25*i
        pen.line((x, 270, x, 280 if i%6==0 else 276), fill='#8badb7', width=2)
    pen.line((28, 291, 612, 291), fill='#2b4654', width=4)
    return canvas


def test_frame(background, n, fonts):
    image = background.copy()
    pen = ImageDraw.Draw(image)
    secs, sub = divmod(n, FPS)
    mins, sec = divmod(secs, 60)
    pen.text((25, 116), f'{n:05d}', fill=PAPER, font=fonts[0])
    pen.text((240, 154), f'{mins:02d}:{sec:02d}.{sub:02d}', fill=MINT, font=fonts[1], anchor='lm')
    pen.rectangle((468, 122, 531, 185), fill='white' if sub == FLASH else 'black')
    pen.rectangle((548, 122, 611, 185), fill='white' if n%2 else 'black')
    # Gray code, MSB on the left. Read every frame even when frames were skipped.
    gray = n ^ (n >> 1)
    for i in range(16):
        x = 28+37*i
        pen.rectangle((x, 312, x+28, 334), fill=PAPER if (gray >> (15-i)) & 1 else 'black')
    x = 32+25*sub
    pen.ellipse((x-7, 284, x+7, 298), fill=ORANGE)
    return image


def audio_file(file, seconds):
    # Isolated bipolar measurement pulses, both channels in phase. Right is -6.02 dB.
    frames = array('h', [0]) * (RATE*2)
    start = FLASH * (RATE//FPS)
    for i in range(192):
        sample = round(9000*math.sin(math.tau*i/192))
        frames[2*(start+i)] = sample
        frames[2*(start+i)+1] = round(sample/2)
    if sys.byteorder != 'little':
        frames.byteswap()
    with wave.open(str(file), 'wb') as out:
        out.setparams((2, 2, RATE, 0, 'NONE', ''))
        for _ in range(seconds):
            out.writeframesraw(frames.tobytes())


def make(file, seconds):
    if not 1 <= seconds <= 2700:
        raise ValueError('Test duration must be 1 to 2700 seconds')
    background = base()
    fonts = ImageFont.load_default(size=66), ImageFont.load_default(size=36)
    with TemporaryDirectory() as tmp:
        wav = Path(tmp)/'marker.wav'
        audio_file(wav, seconds)
        cmd = ['ffmpeg', '-hide_banner', '-loglevel', 'error', '-n',
               '-f', 'rawvideo', '-s', '640x360', '-pix_fmt', 'rgb24', '-r', str(FPS), '-i', 'pipe:0',
               '-i', str(wav), '-map', '0:v', '-map', '1:a', '-c:v', 'libx264',
               '-pix_fmt', 'yuv420p', '-profile:v', 'baseline', '-level:v', '3.0',
               '-g', '24', '-keyint_min', '24', '-sc_threshold', '0', '-crf', '21',
               '-threads:v', '3', '-preset', 'veryfast', '-c:a', 'aac', '-profile:a', 'aac_low',
               '-ar', str(RATE), '-ac', '2', '-b:a', '160k', '-movflags', '+faststart', str(file)]
        with Popen(cmd, stdin=PIPE) as encoder:
            try:
                for n in range(FPS*seconds):
                    encoder.stdin.write(test_frame(background, n, fonts).tobytes())
            finally:
                encoder.stdin.close()
            if encoder.wait():
                raise RuntimeError('Encoding failed')
    print(f'{file.name} · {FPS*seconds} frames · {seconds} seconds · {file.stat().st_size} bytes')


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    parser.add_argument('--seconds', type=int, default=600)
    args = parser.parse_args()
    if args.output.exists() or args.output.suffix.lower() != '.mp4':
        parser.error('Use a new .mp4 file')
    make(args.output, args.seconds)
