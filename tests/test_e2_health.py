from concurrent.futures import ThreadPoolExecutor
from email.utils import formatdate
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from reda.model import health, providers


class HealthTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, REDA_CONFIG_HOME=str(self.root)))
        self.profile = providers.profile_fields(dict(base_url='http://localhost:12345/v1',
                                                     model='private-model', key_env='PRIVATE_TOKEN_VAR'))
        self.clock = self.enterContext(patch.object(health, 'time', return_value=1_800_000_000))

    def trip(self):
        for _ in range(3):
            health.failure(self.profile)

    def test_cooldown_half_open_and_recovery(self):
        p = self.profile
        health.failure(p)
        health.failure(p)
        self.assertTrue(health.allow(p))
        health.failure(p)
        self.assertFalse(health.allow(p))
        self.assertEqual(health.status(p), dict(failures=3, retry_in=60))
        self.clock.return_value += 60
        self.assertTrue(health.allow(p))
        self.assertFalse(health.allow(p))
        self.assertEqual(health.status(p)['retry_in'], 90)
        health.release(p)
        self.assertEqual(health.status(p), dict(failures=3, retry_in=0))
        self.assertTrue(health.allow(p))
        health.failure(p)
        self.assertEqual(health.status(p)['retry_in'], 60)
        self.clock.return_value += 60
        self.assertTrue(health.allow(p))
        health.success(p)
        self.assertEqual(health.status(p), dict(failures=0, retry_in=0))
        self.assertTrue(health.allow(p))
        self.assertTrue(health.allow(p))

    def test_one_half_open_per_process_group(self):
        self.trip()
        code = '''
import json, sys
from reda.model import health
health.time = lambda: 1800000060
print(health.allow(json.loads(sys.argv[1])))
'''
        def attempt(_):
            return subprocess.check_output([sys.executable, '-B', '-c', code, json.dumps(self.profile)],
                cwd=Path(__file__).resolve().parents[1], timeout=20, text=True).strip()
        with ThreadPoolExecutor(max_workers=4) as pool:
            self.assertCountEqual(pool.map(attempt, range(4)), ['True','False','False','False'])
        self.clock.return_value += 149
        health.release(self.profile)
        self.assertFalse(health.allow(self.profile))
        self.clock.return_value += 1
        self.assertTrue(health.allow(self.profile))
        health.success(self.profile)

    def test_retry_after_delta_date_and_limit(self):
        p = self.profile
        future = formatdate(self.clock.return_value + 120, usegmt=True)
        past = formatdate(self.clock.return_value - 60, usegmt=True)
        for header, seconds in [('10',10), (future,120), ('999999',600), ('invalid',0), (past,0), ('-1',0)]:
            with self.subTest(header=header):
                health.success(p)
                health.failure(p, header)
                self.assertEqual(health.status(p)['retry_in'], seconds)
        health.failure(p, '2')
        health.failure(p, '5')
        self.assertEqual(health.status(p)['retry_in'], 60)

    def test_fingerprint_is_private_and_independent_of_cost_and_scope(self):
        self.trip()
        for field, value in dict(model='other', base_url='http://localhost:12345/v2', key_env='OTHER',
                                 protocol='responses', tool_mode='native').items():
            with self.subTest(field=field):
                self.assertTrue(health.allow({**self.profile,field:value}))
        self.assertFalse(health.allow(dict(self.profile, data_scope='question', input_price=3)))
        raw = (self.root/'model-health.sqlite3').read_bytes()
        for key in ('model','base_url','key_env'):
            self.assertNotIn(self.profile[key].encode(), raw)

    def test_unavailable_storage_never_loses_response(self):
        (self.root/'model-health.sqlite3').mkdir()
        health.failure(self.profile)
        health.success(self.profile)
        self.assertTrue(health.allow(self.profile))
        self.assertEqual(health.status(self.profile),dict(failures=0,retry_in=0))
