"""All observations below are synthetic fixtures in a temporary directory."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from bench_metrics import compare


class Metrics(unittest.TestCase):
    def setUp(self):
        directory = Path(self.enterContext(TemporaryDirectory()))
        self.frames, self.edges = directory/'frames.csv',directory/'edges.csv'
        self.pictures()
        self.pulses()

    def pictures(self, count=24):
        data = ['frame,camera_ms']
        for number in range(14_400):
            if number%24<count:
                data.append(f'{number},{number*1000/24:.3f}')
        self.frames.write_text('\n'.join(data),encoding='utf-8-sig')

    def pulses(self, offsets=(+12,-20)):
        data = ['frame,light_ms,'+('left_ms,right_ms' if len(offsets)==2 else 'right_ms')]
        for sec in range(600):
            t = 250+sec*1000
            data.append(','.join(map(str,[sec*24+6,t,*(t+v for v in offsets)])))
        self.edges.write_text('\n'.join(data),encoding='utf8')

    def check(self, channels='both', uncertainty=1.):
        return compare(self.frames,self.edges,channels,uncertainty)

    def test_both_signs_and_completeness(self):
        data = self.check()
        self.assertFalse(data['authorized'])
        self.assertEqual(data['channels']['left']['peak_abs_ms'],12)
        self.assertEqual(data['channels']['right']['min_ms'],-20)
        self.assertEqual(data['unique_pictures'],14400)
        self.assertEqual(data['worst_second_pictures'],24)

    def test_exact_boundary_and_uncertainty(self):
        self.pictures(15)
        self.pulses((100,-102))
        data = self.check()
        self.assertTrue(data['mean_at_least_15'])
        self.assertEqual(data['channels']['left']['comparison'],'uncertain')
        self.assertEqual(data['channels']['right']['comparison'],'outside')
        self.assertEqual(self.check(uncertainty=0)['channels']['left']['comparison'],'within')
        self.pictures(14)
        self.assertFalse(self.check()['mean_at_least_15'])

    def test_single_channel_is_not_stereo(self):
        self.pulses((-4,))
        self.assertEqual(list(self.check('right')['channels']),['right'])
        for channel in ('both','left'):
            with self.assertRaises(ValueError):
                self.check(channel)

    def test_reject_mismatches(self):
        raw = self.edges.read_text('utf8')
        for replacement in ('','7,250,262,230','6,250,nan,230','6,175,262,230',
                            '6,250,262,230\n6,250,262,230','6,250,262'):
            with self.subTest(replacement=replacement), self.assertRaises(ValueError):
                self.edges.write_text(raw.replace('6,250,262,230',replacement,1),encoding='utf8')
                self.check()
        self.pulses()
        for value in (float('inf'),-1):
            with self.assertRaises(ValueError):
                self.check(uncertainty=value)
        self.pictures(6)
        with self.assertRaisesRegex(ValueError,'did not capture'):
            self.check()


if __name__=='__main__':
    unittest.main()
