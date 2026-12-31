"""AM-14. Register an interrupted local drawing only against its original version."""
import json
import unittest

from reda.core import security
from reda.core.jsonio import store
from reda.engine.dashboard import dashboard
from tests.eda import test_ac15_16_schematic as fixture


class DrawingRegistration(unittest.TestCase):
    def setUp(self):
        self.c = c = fixture.Native()
        self.addCleanup(c.doCleanups)
        c.setUp()
        self.root = c.root
        self.result = c.build()
        self.expected = dict(project=self.root.name,stage='P4',native_revision=self.result['revision'])
        self.path = self.root/'.pipeline/P4.json'
        self.before = self.path.read_bytes()

    def view(self):
        view = dashboard('view',self.root.name)
        return next(r for r in view['stages'] if r['id']=='P4')

    def check(self,**kwargs):
        return dashboard('run',self.root.name,'P4',json.dumps({**self.expected,**kwargs}))

    def test_saved_to_registered_without_a_second_draw(self):
        events = self.c.events.copy()
        state = self.view()
        reg = state['registration']
        self.assertEqual((reg['state'],reg['revision'],reg['parts']),('ready',self.result['revision'],2))
        self.assertEqual(self.path.read_bytes(),self.before)
        self.assertEqual(self.check()['status'],'passed')
        self.assertEqual(self.view()['registration']['state'],'registered')
        after = self.path.read_bytes()
        with self.assertRaisesRegex(ValueError,'已登记'):
            self.check()
        self.assertEqual(self.path.read_bytes(),after)
        self.assertEqual(self.c.events,events)
        self.assertFalse((self.root/'reviews').exists())

    def test_changed_inputs_do_not_even_start_an_old_registration(self):
        (self.root/'design.json').write_text('{}')
        self.assertEqual(self.view()['registration']['state'],'stale')
        with self.assertRaises(ValueError):
            self.check()
        self.assertEqual(self.path.read_bytes(),self.before)

    def test_wrong_identity_stage_revision_or_extra_fields_fail_closed(self):
        for args in (dict(project='another'),dict(stage='P5'),dict(native_revision='a'*64),
                     dict(native_revision=''),dict(native_revision=None),dict(action='approve')):
            with self.subTest(args=args), self.assertRaises(ValueError):
                self.check(**args)
        with self.assertRaises(ValueError):
            dashboard('run',self.root.name,'P5',json.dumps(self.expected))
        self.assertEqual(self.path.read_bytes(),self.before)

    def test_replacement_between_view_and_check_never_targets_the_new_copy(self):
        prior = self.view()['registration']['revision']
        newer = self.c.build(previous=prior)
        self.assertNotEqual(newer['revision'],prior)
        with self.assertRaises(ValueError):
            self.check()
        self.assertEqual(self.path.read_bytes(),self.before)
        self.assertEqual(self.check(native_revision=newer['revision'])['status'],'passed')

    def test_disabled_and_denied_checks_are_still_enforced(self):
        cfg = self.root/'.pipeline/extensions.json'
        store(cfg,dict(P4=dict(skills=[],disabled=['check_netlist'])))
        self.assertEqual(self.view()['registration']['state'],'disabled')
        with self.assertRaisesRegex(ValueError,'停用'):
            self.check()
        store(cfg,{})
        security.manage(self.root,'P4','security_policy',dict(mode='plan'))
        self.assertEqual(self.view()['registration']['state'],'disabled')
        with self.assertRaises(security.AccessDenied):
            self.check()
        self.assertEqual(self.path.read_bytes(),self.before)

    def test_tampered_file_behind_same_pointer_is_rejected(self):
        folder = (self.root/self.result['manifest']).parent
        (folder/'actual.json').write_text('{}')
        with self.assertRaises(ValueError):
            self.check()
        self.assertEqual(self.path.read_bytes(),self.before)
        self.assertEqual(self.view()['registration']['state'],'stale')
