"""Render a desktop walkthrough with actual application code and simulated I/O."""
from argparse import ArgumentParser
from pathlib import Path
import struct

from PIL import Image, ImageDraw

from controls import Controller
from host_play import Clock, PCM, Screen
from panel import ui, font, TEAL, INK
from playback import open_player
from radio import Tuner

SAMPLE = Path(__file__).resolve().parents[1]/'media/markers-5s.mp4'


class Bus:
    def __init__(self):
        self.sent = []
        self.channel = None
        self.error = ''
        self.reads = 0

    def write(self, address, data):
        if self.error=='absent':
            raise OSError('no ACK')
        if address!=0x10 or len(data) not in (2,8):
            raise ValueError('Bad sequential FM write')
        self.sent.append(data)
        if len(data)==8:
            self.channel = int.from_bytes(data[2:4],'big')>>6

    def read(self, address, size):
        if address!=0x10 or size!=4:
            raise ValueError('Wrong sequential read')
        self.reads += 1
        if self.error=='short':
            return bytes(3)
        a = (0 if self.error=='busy' else 0x4000) | 0x0400
        channel = self.channel+(1 if self.error=='channel' else 0)
        b = (45<<9) | 0x0100 | (0 if self.error=='power' else 0x80)
        return struct.pack('>HH',a|channel,b)


class Panel(Screen):
    def __init__(self, clock, pcm):
        super().__init__(clock,pcm,32_000_000)
        self.image = None

    def frame(self, payload):
        super().frame(payload)
        # Reconstruct exactly the RGB565 data sent to the simulated active window.
        import numpy as np
        values = np.frombuffer(payload,dtype='>u2').reshape(180,320)
        rgb = np.stack([(values>>11)*255//31,((values>>5)&63)*255//63,
                        (values&31)*255//31],axis=2)
        self.image = Image.new('RGB',(320,240))
        self.image.paste(Image.fromarray(rgb.astype('uint8')),(0,30))


def walkthrough():
    clock = Clock(False)
    tuner = Tuner(Bus(),now=clock.read,sleep=clock.wait)
    history = []
    def player(path, start):
        pcm = PCM(clock)
        return open_player(path,start,'software',lambda:pcm,Panel(clock,pcm))
    app = Controller(tuner,[SAMPLE],player,lambda view:history.append(ui(view)))
    try:
        app.boot()
        app.key('PLAY')
        while app.playback.shown<31:
            clock.wait(max(.00005,app.tick()))
        history.append(app.playback.screen.image)
        for key in ('PLAY','MODE','PLAY','PLAY'):
            app.key(key)
    finally:
        app.close()
    if len(history)!=6 or not tuner.muted:
        raise ValueError('Unexpected state sequence')
    return history


def sheet():
    image = Image.new('RGB',(1032,626),'#102735')
    pen = ImageDraw.Draw(image)
    pen.text((18,21),'MP4-FM-R1   /   DESKTOP SIMULATION',font=font(18),fill=INK,anchor='lm')
    pen.text((1014,21),'MOCK I/O   •   320 × 240',font=font(14),fill=TEAL,anchor='rm')
    labels = ['01   Confirm S1','02   Play video','03   Pause','04   Change source',
              '05   FM / simulated readback','06   Mute']
    for i,(name,frame) in enumerate(zip(labels,walkthrough(),strict=True)):
        x,y=18+i%3*338,48+i//3*284
        pen.text((x,y),name,font=font(14),fill=TEAL)
        image.paste(frame,(x,y+24))
    return image


if __name__=='__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('output',type=Path,help='New .png file')
    args = parser.parse_args()
    if args.output.suffix.lower()!='.png':
        parser.error('Use a new PNG path')
    image = sheet()
    with args.output.open('xb') as stream:
        image.save(stream,format='PNG')
    print('Simulated video / FM screenshots saved.')
