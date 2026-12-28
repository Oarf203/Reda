"""RDA5807M Rev 1.8 sequential address. Frequencies in 100 kHz units."""
from dataclasses import dataclass
import struct
import time

ADDRESS = 0x10
LOW, HIGH = 875, 1080
BASE = 870
PWR = 0x8001           # audio output enabled, crystal at 32.768 kHz, muted
DMUTE = 0x4000
TUNE = 0x0010
STC, FM_READY = 0x4000, 0x0080


@dataclass(frozen=True)
class Reception:
    frequency: int
    stereo: bool
    rssi: int
    station: bool


def step(frequency, direction):
    if not LOW <= frequency <= HIGH or direction not in (-1,1):
        raise ValueError('Invalid dial input')
    return LOW+(frequency-LOW+direction)%(HIGH-LOW+1)


class Tuner:
    def __init__(self, bus, *, deemphasis=50, level=8, now=time.monotonic, sleep=time.sleep):
        if deemphasis not in (50,75) or type(level) is not int or not 1 <= level <= 15:
            raise ValueError('Invalid FM settings')
        self.reg4 = 0x0800 if deemphasis == 50 else 0
        self.reg5 = 0x8880 | level
        self.bus = bus
        self.now, self.sleep = now, sleep
        self.muted = None
        self.reception = None

    def _write(self, *words):
        # No register byte on 0x10. First high byte is always register 0x02.
        self.bus.write(ADDRESS,struct.pack('>'+str(len(words))+'H',*words))

    def initialize(self):
        self.reception = None
        self.muted = None
        self._write(PWR | 2)
        self.sleep(.05)
        self.mute(True)
        self.sleep(.10)

    def mute(self, enabled=True):
        if not enabled and self.reception is None:
            raise RuntimeError('Tune has not completed')
        self.muted = None
        self._write(PWR if enabled else (PWR|DMUTE))
        self.muted = enabled

    def tune(self, frequency, *, audible=False):
        if type(frequency) is not int or not LOW <= frequency <= HIGH:
            raise ValueError('Expected 87.5 to 108.0 MHz')
        self.mute()
        self.reception = None
        channel = frequency-BASE
        try:
            # BAND=00 (87 MHz base), SPACE=00 (100 kHz), no seek or RDS.
            self._write(PWR,(channel<<6)|TUNE,self.reg4,self.reg5)
            limit = self.now()+1.5
            while self.now()<limit:
                self.sleep(.015)
                raw = self.bus.read(ADDRESS,4)
                if len(raw)!=4:
                    raise OSError('Short RDA5807M status read')
                a,b = struct.unpack('>HH',raw)
                if (a&STC) and (a&0x3ff)==channel and (b&FM_READY):
                    self.reception = Reception(frequency,bool(a&0x400),b>>9,bool(b&0x100))
                    if audible:
                        self.mute(False)
                    return self.reception
            raise TimeoutError('RDA5807M timed out or returned another channel')
        except Exception:
            self.reception = None
            self.mute()
            raise


class PiBus:
    def __init__(self):
        from smbus2 import SMBus, i2c_msg
        self.message = i2c_msg
        self.device = SMBus(1)

    def write(self, address, data):
        self.device.i2c_rdwr(self.message.write(address,data))

    def read(self, address, length):
        block = self.message.read(address,length)
        self.device.i2c_rdwr(block)
        return bytes(block)

    def close(self):
        self.device.close()
