"""Small, nonblocking ALSA PCM adapter for Raspberry Pi OS. No default-device fallback."""
import ctypes as c
import errno
import struct
import time

from media import RATE, SAMPLE_BYTES

HANDLE = c.c_void_p
FRAMES = c.c_long


def library():
    api = c.CDLL('libasound.so.2')

    def signature(name, *arguments, result=c.c_int):
        func = getattr(api,'snd_pcm_'+name)
        func.argtypes = list(arguments)
        func.restype = result

    signature('open',c.POINTER(HANDLE),c.c_char_p,c.c_int,c.c_int)
    signature('format_value',c.c_char_p)
    signature('set_params',HANDLE,c.c_int,c.c_int,c.c_uint,c.c_uint,c.c_int,c.c_uint)
    signature('delay',HANDLE,c.POINTER(FRAMES))
    signature('writei',HANDLE,c.c_void_p,c.c_ulong,result=FRAMES)
    for function in ('start','state','drop','close'):
        signature(function,HANDLE)
    api.snd_strerror.argtypes = [c.c_int]
    api.snd_strerror.restype = c.c_char_p
    return api


class Alsa:
    """AUDIO CLOCK = frames accepted minus pending frames in the selected PCM."""
    def __init__(self, device, *, api=None):
        self.api = api or library()
        self.handle = HANDLE()
        self.written = 0
        self.last = bytes(SAMPLE_BYTES)
        if not device.startswith(('hw:', 'plughw:')) or '\x00' in device:
            raise ValueError('Pass an explicit ALSA hw: or plughw: DAC')
        self._check(self.api.snd_pcm_open(c.byref(self.handle),device.encode('ascii'),0,1))
        try:
            fmt = self._check(self.api.snd_pcm_format_value(b'S16_LE'))
            # RW_INTERLEAVED, stereo, 48 kHz, no automatic rate conversion, 180 ms ring.
            self._check(self.api.snd_pcm_set_params(self.handle,fmt,3,2,RATE,0,180000))
        except BaseException:
            self.api.snd_pcm_close(self.handle)
            self.handle = None
            raise

    def _check(self, result):
        if result < 0:
            detail = self.api.snd_strerror(result).decode('utf8','replace')
            raise OSError(-result,'ALSA '+detail)
        return result

    def push(self, block):
        if len(block)%SAMPLE_BYTES:
            raise ValueError('Incomplete stereo sample')
        n = self.api.snd_pcm_writei(self.handle,block,len(block)//SAMPLE_BYTES)
        if n == -errno.EAGAIN:
            return 0
        self._check(n)
        if n:
            self.written += n
            self.last = block[(n-1)*SAMPLE_BYTES:n*SAMPLE_BYTES]
        return n

    def start(self):
        state = self._check(self.api.snd_pcm_state(self.handle))
        if state==2:  # PREPARED
            self._check(self.api.snd_pcm_start(self.handle))
        elif state!=3:  # RUNNING
            raise OSError('ALSA did not enter playback')

    def played(self):
        delay = FRAMES()
        self._check(self.api.snd_pcm_delay(self.handle,c.byref(delay)))
        if not 0<=delay.value<=self.written:
            raise OSError('ALSA reported invalid playback delay')
        return self.written-delay.value

    def _silence(self):
        left,right = struct.unpack('<hh',self.last)
        ramp = b''.join(struct.pack('<hh',left*i//240,right*i//240) for i in range(239,-1,-1))
        # Provide 40 ms of zero samples. Wait until the ramp has passed the DAC.
        marker = self.written + 240
        pending = ramp + bytes(SAMPLE_BYTES*1920)
        limit = time.monotonic()+.45
        while pending or self.played()<marker+240:
            if time.monotonic()>=limit:
                raise TimeoutError('ALSA fade timeout')
            if pending:
                pending = pending[self.push(pending)*SAMPLE_BYTES:]
            time.sleep(.002)

    def close(self, *, fade=False):
        if self.handle is None:
            return
        try:
            if fade:
                self._silence()
        finally:
            handle, self.handle = self.handle, None
            try:
                self._check(self.api.snd_pcm_drop(handle))
            finally:
                self._check(self.api.snd_pcm_close(handle))
