"""R1 landscape display. Only the active 320x180 area changes during playback."""
from functools import lru_cache
import struct
import time

from PIL import Image, ImageDraw, ImageFont

DC, RST, BL = 25, 27, 24
BG, PANEL, INK, DIM, TEAL, GOLD = '#0b1c29','#143244','#f2f6ed','#9db2bc','#49e4c2','#ffbf62'


@lru_cache(maxsize=24)
def font(size,bold=True):
    try:
        return ImageFont.truetype('DejaVuSans-Bold.ttf' if bold else 'DejaVuSans.ttf',size)
    except OSError:
        return ImageFont.load_default(size=size)


def ui(view=None, *, fault=False):
    image = Image.new('RGB',(320,240),BG)
    p = ImageDraw.Draw(image)
    def text(x,y,value,size=14,ink=INK,anchor='lm',bold=True):
        p.text((x,y),value,font=font(size,bold),fill=ink,anchor=anchor)
    text(16,21,'REDA',17,TEAL)
    text(303,21,'MP4 / FM     R1',12,DIM,'rm')
    p.line((16,40,304,40),fill='#305264')
    if fault:
        text(16,76,'OUTPUT UNKNOWN',21,GOLD)
        text(16,117,'Switch the amplifier off.',17)
        text(16,150,'Check power, wiring and logs.',14,DIM)
        text(16,212,'Restart after inspection',14,TEAL)
    elif view.waiting:
        source = 'FM' if view.mode=='FM' else 'DAC'
        text(16,65,'MUTED',12,GOLD)
        text(16,96,'Move S1 to '+source,25)
        p.rounded_rectangle((16,122,304,168),8,fill=PANEL)
        x = 162 if source=='FM' else 20
        p.rounded_rectangle((x,126,x+138,164),6,fill=TEAL)
        for label,center in [('DAC',89),('FM',231)]:
            text(center,145,label,18,BG if label==source else DIM,'mm')
        text(16,198,'PLAY    Confirm switch',16)
        text(16,221,'MODE   Change source',13,DIM)
    elif view.mode=='FM':
        state = view.reception
        text(16,62,'FM RADIO',13,TEAL)
        label = 'MUTED' if not view.active else ('STEREO' if state.stereo else 'MONO')
        text(304,62,label,13,TEAL if view.active else GOLD,'rm')
        text(14,105,f'{view.channel/10:.1f}',49)
        text(303,113,'MHz',19,DIM,'rm')
        for ch in range(875,1081,5):
            x = round(17+(ch-875)*286/205)
            p.line((x,158,x,142 if ch%10==0 else 150),fill=DIM)
        x = round(17+(view.channel-875)*286/205)
        p.line((x,136,x,164),fill=GOLD,width=3)
        text(16,180,'87.5',12,DIM)
        text(304,180,'108.0',12,DIM,'rm')
        if state:
            text(160,180,f'RSSI  {state.rssi}     '+('FM' if state.station else 'WEAK'),12,TEAL,'mm')
        text(16,220,'PREV / NEXT    0.1 MHz',14)
        text(304,220,'PLAY',13,GOLD,'rm')
    else:
        text(16,65,'LOCAL VIDEO',13,TEAL)
        text(304,65,f'{view.current+1} / {view.count}' if view.count else 'EMPTY',13,DIM,'rm')
        title = view.title
        while len(title)>1 and p.textlength(title,font=font(17))>265:
            title = title[:-1]
        text(16,110,title+('...' if len(title)<len(view.title) else ''),17)
        seconds = view.position//48000
        text(16,151,f'{seconds//60:02d}:{seconds%60:02d}',27)
        text(304,154,('PAUSED' if view.position else 'READY') if view.count else 'NO FILES',13,GOLD,'rm')
        text(16,204,'PREV / NEXT    Select video',14)
        text(16,223,'PLAY    Start / pause',13,DIM)
    return image


def rgb565(image):
    import numpy as np
    a = np.asarray(image,dtype=np.uint16)
    values = ((a[:,:,0]>>3)<<11) | ((a[:,:,1]>>2)<<5) | (a[:,:,2]>>3)
    return values.astype('>u2').tobytes()


class Display:
    def __init__(self, spi, dc, reset, light, hz, *, sleep=time.sleep):
        if not 8_000_000<=hz<=32_000_000:
            raise ValueError('SPI clock out of R1 test range')
        self.spi, self.dc, self.reset, self.light = spi,dc,reset,light
        self.sleep = sleep
        self.spi_hz = hz

    def command(self, code, data=b''):
        self.dc.off()
        self.spi.writebytes([code])
        if data:
            self.dc.on()
            self.spi.writebytes2(data)

    def initialize(self):
        self.light.off()
        self.spi.mode = 0
        self.spi.max_speed_hz = self.spi_hz
        self.reset.on()
        self.sleep(.02)
        self.reset.off()
        self.sleep(.02)
        self.reset.on()
        self.sleep(.15)
        self.command(0x11)
        self.sleep(.13)
        # ST7789, RGB order, MV and MX set for the Waveshare 2-inch landscape panel.
        self.command(0x36,bytes([0x70]))
        self.command(0x3A,bytes([0x05]))
        self.command(0x21)
        self.command(0x13)
        self.clear()
        self.command(0x29)
        self.sleep(.02)
        self.light.on()

    def window(self, y, rows, data):
        if y<0 or rows<=0 or y+rows>240 or len(data)!=640*rows:
            raise ValueError('Invalid LCD window')
        self.command(0x2A,struct.pack('>HH',0,319))
        self.command(0x2B,struct.pack('>HH',y,y+rows-1))
        self.command(0x2C,data)

    def clear(self):
        self.window(0,240,bytes(320*240*2))

    def frame(self, data):
        self.window(30,180,data)

    def show(self, view):
        self.window(0,240,rgb565(ui(view)))

    def fault(self):
        self.light.on()
        self.window(0,240,rgb565(ui(fault=True)))


FM_CONDITIONS = ('still','refresh','refresh-dark','still-dark')


class FMExercise:
    """Change backlight and bus traffic independently during audible FM only."""
    def __init__(self, display, condition, *, clock=time.monotonic):
        if condition not in FM_CONDITIONS:
            raise ValueError('Unknown FM display condition')
        self.display = display
        self.condition = condition
        self.clock = clock
        self.payload = None
        self.next_frame = 0

    def show(self, view):
        enabled = view.mode=='FM' and view.active and not view.waiting
        self.payload = None
        if not enabled or not self.condition.endswith('-dark'):
            self.display.light.on()
        else:
            self.display.light.off()
        self.display.show(view)
        if enabled and self.condition.startswith('refresh'):
            # Hold the same image. Vary bus activity without flashing the screen.
            self.payload = rgb565(ui(view).crop((0,30,320,210)))
            self.next_frame = self.clock()

    def tick(self):
        if self.payload is None or self.clock()<self.next_frame:
            return
        self.next_frame = self.clock()+1/24
        self.display.frame(self.payload)
