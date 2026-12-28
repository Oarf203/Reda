"""R1 desktop integration and fault-injection tests. No board access or external media."""
import ctypes as c
import errno
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from alsa_out import Alsa
from controls import Controller, Keys, KEYS
from host_demo import Bus
from host_play import Clock, PCM, Screen, run
from inspect_clip import verify
from media import Movie, RATE, FRAME_BYTES, STEP
from panel import Display, FMExercise, FM_CONDITIONS, rgb565, ui
from playback import open_player
from radio import Tuner, step
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT/'media/markers-5s.mp4'


class RadioTests(unittest.TestCase):
    def setUp(self):
        self.bus = Bus()
        self.clock = Clock(False)
        self.tuner = Tuner(self.bus,now=self.clock.read,sleep=self.clock.wait)
        self.tuner.initialize()

    def test_all_channels_and_edges(self):
        self.assertEqual(self.bus.sent,[b'\x80\x03',b'\x80\x01'])
        for n in range(875,1081):
            status = self.tuner.tune(n,audible=True)
            self.assertEqual((status.frequency,status.stereo,status.rssi,status.station),(n,True,45,True))
            self.assertEqual(self.bus.sent[-3:], [b'\x80\x01',
                b'\x80\x01'+((n-870)*64+16).to_bytes(2,'big')+b'\x08\x00\x88\x88', b'\xc0\x01'])
            self.assertEqual(step(step(n,1),-1),n)
            self.assertEqual(step(step(n,-1),1),n)
        self.assertEqual((step(875,-1),step(1080,1)),(1080,875))
        for bad in (874,1081,97.5):
            with self.assertRaises(ValueError):
                self.tuner.tune(bad)
        self.assertEqual(self.bus.reads,206)

    def test_station_failure_does_not_unmute(self):
        for fault in ('short','busy','power','channel'):
            with self.subTest(fault=fault):
                self.bus.error = fault
                with self.assertRaises(OSError):
                    self.tuner.tune(975,audible=True)
                self.assertTrue(self.tuner.muted)
                self.assertIsNone(self.tuner.reception)
                self.assertNotIn(b'\xc0\x01',self.bus.sent)
                with self.assertRaises(RuntimeError):
                    self.tuner.mute(False)
        self.bus.error = 'absent'
        with self.assertRaises(OSError):
            self.tuner.mute()
        self.assertIsNone(self.tuner.muted)  # Cannot claim physical mute with no ACK.

    def test_regional_deemphasis_and_level(self):
        tuner = Tuner(self.bus,level=15,deemphasis=75,now=self.clock.read,sleep=self.clock.wait)
        tuner.tune(875)
        self.assertEqual(self.bus.sent[-1].hex(),'800101500000888f')
        self.assertTrue(tuner.muted)
        for opts in ({'level':0},{'level':16},{'deemphasis':0}):
            with self.assertRaises(ValueError):
                Tuner(self.bus,**opts)


class InterlockTests(unittest.TestCase):
    def setUp(self):
        self.clock = Clock(False)
        self.bus = Bus()
        self.radio = Tuner(self.bus,now=self.clock.read,sleep=self.clock.wait)
        self.views = []
        self.devices = []
        def factory(path,position):
            self.assertTrue(self.radio.muted)
            pcm = PCM(self.clock)
            self.devices.append(pcm)
            # A new run after pause starts at the first overlapping frame.
            return open_player(path,position,'software',lambda:pcm,Screen(self.clock,pcm,32_000_000))
        def render(view):
            if view.waiting:
                self.assertTrue(self.radio.muted)
                self.assertTrue(all(pcm.closed for pcm in self.devices))
            self.assertEqual(ui(view).size,(320,240))
            self.views.append(view)
        self.c = Controller(self.radio,[SAMPLE,SAMPLE],factory,render)
        self.addCleanup(self.c.close)
        self.c.boot()

    def advance(self,seconds):
        end = self.clock.read()+seconds
        while self.clock.read()<end:
            self.clock.wait(max(self.c.tick(),.00005))

    def test_four_fm_conditions_and_restore(self):
        for condition in FM_CONDITIONS:
            with self.subTest(condition=condition):
                screen = Mock()
                exercise = FMExercise(screen,condition,clock=self.clock.read)
                self.c.show = exercise.show
                self.c.key('MODE')
                screen.light.on.assert_called_once()
                self.c.key('PLAY')
                self.assertEqual(screen.light.off.called,condition.endswith('-dark'))
                exercise.tick()
                exercise.tick()
                self.clock.wait(.05)
                exercise.tick()
                traffic = condition.startswith('refresh')
                self.assertEqual(screen.frame.call_count,2 if traffic else 0)
                if traffic:
                    self.assertEqual(len(screen.frame.call_args.args[0]),FRAME_BYTES)
                screen.reset_mock()
                self.c.key('PLAY')
                self.clock.wait(.1)
                exercise.tick()
                screen.light.on.assert_called_once()
                screen.frame.assert_not_called()
                self.c.key('PLAY')
                self.c.key('MODE')
                self.assertTrue(self.c.waiting)
                self.assertEqual(self.c.mode,'MP4')
                self.assertIsNone(exercise.payload)

    def test_actual_movie_pause_resume_next_and_switch(self):
        self.assertTrue(self.views[-1].waiting)
        self.c.key('NEXT')
        self.assertEqual(self.c.number,0)
        self.c.key('PLAY')
        self.advance(.8)
        self.c.key('PLAY')
        self.assertIsNone(self.c.playback)
        self.assertGreater(self.c.position,0)
        saved = self.c.position
        self.c.key('PLAY')
        self.assertEqual(self.c.playback.start,saved)
        self.advance(.2)
        self.c.key('NEXT')
        self.assertEqual(self.c.number,1)
        self.assertEqual(self.c.playback.start,0)
        self.advance(.25)
        self.c.key('PREV')
        self.advance(.15)
        self.assertEqual(self.c.number,0)
        self.c.key('MODE')
        self.c.key('PREV')
        self.assertTrue(self.c.waiting)
        self.assertIsNone(self.c.playback)
        self.assertEqual(self.c.channel,975)
        self.assertTrue(self.radio.muted)
        self.c.key('PLAY')
        self.assertFalse(self.radio.muted)
        self.c.key('NEXT')
        self.assertEqual(self.c.channel,976)
        self.c.key('PLAY')
        self.c.key('PREV')
        self.assertTrue(self.radio.muted)
        self.assertEqual(self.c.channel,975)
        self.c.key('PLAY')
        self.c.key('MODE')
        self.assertTrue(self.radio.muted)
        self.assertTrue(self.c.waiting)
        self.assertIsNone(self.c.playback)
        self.c.key('PLAY')
        self.advance(5.5)
        self.assertIsNone(self.c.playback)
        self.assertTrue(all(p.closed for p in self.devices))
        self.assertEqual(self.c.position,0)

    def test_bounce_chords_and_held_on_boot(self):
        keys = Keys()
        self.assertEqual(KEYS,{'MODE':5,'PLAY':6,'PREV':16,'NEXT':26})
        events = []
        for tick,pressed in enumerate((['PLAY'],['PLAY'],[],[],['MODE','PLAY'],['MODE','PLAY'],
                                      ['MODE'],['MODE'],[],[],['NEXT'],['NEXT'],['NEXT'])):
            if key:=keys.update(pressed,tick*.045):
                events.append(key)
        self.assertEqual(events,['NEXT'])
        for i,pressed in enumerate(([],[],[],['PLAY'],[],['PLAY'],[],[])):
            self.assertIsNone(keys.update(pressed,.8+.003*i))

    def test_empty_storage_still_allows_radio(self):
        self.c.files = []
        self.c.key('PLAY')
        self.assertIsNone(self.c.playback)
        self.c.key('MODE')
        self.c.key('PLAY')
        self.assertFalse(self.radio.muted)


class LCDTests(unittest.TestCase):
    def test_window_commands_and_pixel_order(self):
        class Line:
            def on(self): self.value = True
            def off(self): self.value = False
        dc,rst,bl = Line(),Line(),Line()
        writes = []
        class Spi:
            def writebytes(self,data):
                writes.append((dc.value,bytes(data)))
            writebytes2 = writebytes
        d = Display(Spi(),dc,rst,bl,32_000_000,sleep=lambda _:None)
        d.initialize()
        self.assertTrue(bl.value)
        self.assertTrue(rst.value)
        self.assertIn((True,b'\x70'),writes)
        data = bytes(FRAME_BYTES)
        d.frame(data)
        self.assertEqual(writes[-6:],[(False,b'*'),(True,b'\0\0\x01\x3f'),(False,b'+'),
                                     (True,b'\0\x1e\0\xd1'),(False,b','),(True,data)])
        img = Image.new('RGB',(3,1))
        img.putdata([(255,0,0),(0,255,0),(0,0,255)])
        self.assertEqual(rgb565(img),bytes.fromhex('f80007e0001f'))
        with self.assertRaises(ValueError):
            d.frame(b'')
        self.assertEqual(len(rgb565(ui(fault=True))),153600)
        bl.off()
        d.fault()
        self.assertTrue(bl.value)


class MediaTests(unittest.TestCase):
    def test_reference_file_and_timed_sink(self):
        result = verify(SAMPLE,5,'software')
        self.assertEqual(result['frames'],120)
        self.assertLess(result['peak_abs_offset_ms'],1)
        at32 = run(SAMPLE,realtime=False,hz=32_000_000)
        self.assertEqual(at32['submitted_frames_sha256'],result['decoded_video_sha256'])
        self.assertEqual(at32['dropped_frames'],0)
        slow = run(SAMPLE,realtime=False,hz=16_000_000)
        self.assertGreater(slow['dropped_frames'],0)
        self.assertEqual(slow['transmitted_frames']+slow['dropped_frames'],120)
        self.assertAlmostEqual(slow['clock_seconds'],5,delta=.08)

    def test_random_resume_points_and_no_audio_padding(self):
        for start in (1,1023,STEP,53_473,239_999):
            with Movie(SAMPLE,start,'software') as movie:
                self.assertEqual(next(movie.video).sample,start//STEP*STEP)
                self.assertEqual(sum(map(len,movie.audio)),(RATE*5-start)*4)
        with self.assertRaises(ValueError):
            Movie(SAMPLE,5*RATE)
        with self.assertRaises(ValueError):
            Movie(Path(__file__))
        with self.assertRaises(ValueError):
            Movie(SAMPLE,decoder='invalid')

    def test_audio_underrun_fails_closed(self):
        clock = Clock(False)
        sink = PCM(clock)
        player = open_player(SAMPLE,0,'auto',lambda:sink,Screen(clock,sink,32_000_000))
        self.addCleanup(player.close)
        player.tick()
        clock.wait(.5)
        with self.assertRaisesRegex(RuntimeError,'underrun'):
            player.tick()
        player.close()
        self.assertTrue(sink.closed)


class AlsaTests(unittest.TestCase):
    def test_nonblocking_short_write_and_delay(self):
        class SampleApi:
            written = 0
            short = True
            mode = 2
            delay = 1
            closed = False
            def snd_pcm_open(self,pointer,dev,stream,mode):
                c.cast(pointer,c.POINTER(c.c_void_p))[0] = 1
                self.device = dev
                return 0
            def snd_pcm_format_value(self,fmt): return 2
            def snd_pcm_set_params(self,handle,*params):
                self.params = params
                return 0
            def snd_pcm_state(self,h): return self.mode
            def snd_pcm_start(self,h):
                self.mode = 3
                return 0
            def snd_pcm_writei(self,h,block,count):
                if self.short:
                    self.short = False
                    return -errno.EAGAIN
                n = min(20,count)
                self.written += n
                return n
            def snd_pcm_delay(self,h,result):
                c.cast(result,c.POINTER(c.c_long))[0] = self.delay
                return 0
            def snd_pcm_drop(self,h):
                self.mode = 1
                return 0
            def snd_pcm_close(self,h):
                self.closed = True
                return 0
            def snd_strerror(self,e): return b'error'
        a = SampleApi()
        with self.assertRaises(ValueError):
            Alsa('default',api=a)
        pcm = Alsa('hw:1,0',api=a)
        self.assertEqual(a.params,(2,3,2,48000,0,180000))
        self.assertEqual(pcm.push(bytes(256)),0)
        self.assertEqual(pcm.push(bytes(256)),20)
        pcm.start()
        self.assertEqual(pcm.played(),19)
        self.assertEqual(a.mode,3)
        a.delay=-1
        with self.assertRaises(OSError):
            pcm.played()
        a.delay=0
        with patch('alsa_out.time.sleep',lambda _:None):
            pcm.close(fade=True)
        self.assertEqual(a.written,20+240+1920)
        self.assertTrue(a.closed)
        self.assertEqual(a.mode,1)


if __name__ == '__main__':
    unittest.main(verbosity=2)
