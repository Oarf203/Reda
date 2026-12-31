"""AM-15. Failure on any page must precede the first wire, not just final export."""
from contextlib import contextmanager
import unittest
from unittest.mock import patch

from reda.core.jsonio import load_json
from reda.schematic import layout, native, workflow
from tests.eda import test_ac15_16_schematic as fixture


class PlacementPrecheck(unittest.TestCase):
    def setUp(self):
        self.c = c = fixture.Native()
        self.addCleanup(c.doCleanups)
        c.setUp()
        self.root = c.root
        self.change = None
        self.drc = []
        self.editor = c.editor
        self.enterContext(patch.object(native,'editor',self.probe))

    @contextmanager
    def probe(self,manifest,visible=False):
        with self.editor(manifest,visible) as invoke:
            def go(action,**args):
                if action=='check_devices':
                    self.c.events.append(action)
                    return dict(drc=self.drc)
                data = invoke(action,**args)
                if action=='place' and self.change:
                    for ref,instance in data['geometry'].items():
                        if ref=='R2':
                            self.change(instance)
                return data
            yield go

    def blocked(self):
        with patch.object(layout,'route',side_effect=AssertionError('no routes before every device is checked')):
            result = self.c.build()
        self.assertEqual((result['status'],result['next']),('BLOCKED','prepare_design'))
        self.assertFalse(result['authorized'])
        self.assertNotIn('wire',self.c.events)
        self.assertNotIn('sync',self.c.events)
        self.assertEqual(len(result['attempts']),1)
        self.assertFalse((self.root/'native-schematic.json').exists())
        self.assertEqual(result['device_check']['status'],'BLOCKED')
        self.assertNotIn(result.get('level'),('L2','L3'))
        self.assertFalse((self.root/'reviews').exists())
        return result

    def test_second_page_count_mismatch_prevents_wiring_first(self):
        self.change = lambda item:item['pins'].pop()
        with patch.object(layout,'groups',return_value=[['R1'],['R2']]):
            result = self.blocked()
        self.assertEqual(self.c.events.count('place'),2)
        check = result['device_check']
        self.assertEqual((check['ref'],check['code'],check['field']),('R2','C123','pin_count'))
        self.assertEqual((check['expected'],check['actual']),(2,1))
        self.assertIn('R2',result['reason'])

    def test_duplicated_pin_and_changed_function(self):
        for field,value in [('pinNumber','1'),('pinName','changed')]:
            with self.subTest(field=field):
                self.change=lambda item:item['pins'][-1].update({field:value})
                data=self.blocked()
                self.assertEqual(data['device_check']['field'],field)

    def test_actual_package_and_library_rechecked_without_substitution(self):
        self.change=lambda item:item.update(identity=dict(package='0603'))
        result=self.blocked()
        self.assertEqual(result['device_check']['actual'],'0603')
        self.assertEqual(result['device_check']['expected'],'0805')
        self.change=None
        self.c.events.clear()
        self.c.device['package']='0402'
        data=self.blocked()
        self.assertNotIn('place',self.c.events)
        self.assertEqual(data['device_check']['field'],'package')
        self.assertEqual(data['device_check']['source'],'library')

    def test_device_drc_prevents_routes_even_when_pin_count_matches(self):
        self.drc = [dict(rule='UNWIRED',primitives=[]),
                    dict(rule='ATTRMATCHCODE',primitives=[dict(name='R2(2)')])]
        data = self.blocked()
        self.assertEqual(data['device_check']['field'],'ATTRMATCHCODE')
        self.assertIn('R2',data['reason'])
        self.assertNotIn('UNWIRED',data['reason'])
        from reda.ops import canvas
        progress = canvas.handle(self.root,'P4','canvas_progress',{})
        self.assertEqual(progress['reason'],data['reason'])
        self.assertNotIn('attempts',progress)
        self.assertNotIn('device_check',progress)

    def test_preliminary_drc_is_not_a_final_check_or_an_approval(self):
        self.drc = [dict(rule='UNWIRED',primitives=[])]
        result = self.c.build()
        self.assertEqual(result['level'],'L3')
        check = result['device_check']
        self.assertEqual((check['parts'],check['pins'],check['status']),(2,4,'pass'))
        self.assertFalse(check['authorized'])
        self.assertLess(self.c.events.index('check_devices'),self.c.events.index('wire'))
        self.assertLess(self.c.events.index('wire'),self.c.events.index('export'))
        folder=(self.root/result['manifest']).parent
        self.assertEqual(load_json(folder/'report.json')['device_check'],check)
        self.assertEqual(workflow.inspect(self.root)['level'],'L3')
        self.assertFalse((self.root/'reviews').exists())

    def test_failed_replacement_preserves_the_verified_revision(self):
        saved = self.c.build()
        self.assertEqual(saved['status'],'pass')
        pointer = self.root/'native-schematic.json'
        previous = pointer.read_bytes()
        self.c.events.clear()
        self.change=lambda item:item['pins'].pop()
        attempted=self.c.build(previous=saved['revision'])
        self.assertEqual(attempted['status'],'BLOCKED')
        self.assertEqual(attempted['next'],'prepare_design')
        self.assertEqual(pointer.read_bytes(),previous)
        self.assertEqual(workflow.inspect(self.root)['manifest'],saved['manifest'])
        self.assertNotIn('wire',self.c.events)
        self.assertFalse((self.root/'reviews').exists())

    def test_missing_native_check_result_cannot_start_a_route(self):
        self.drc=None
        result=self.c.build()
        self.assertEqual(result['status'],'BLOCKED')
        self.assertIn('预检',result['reason'])
        self.assertNotIn('wire',self.c.events)
        self.assertFalse((self.root/'native-schematic.json').exists())

    def test_late_drc_still_blocks_after_successful_precheck(self):
        self.c.error='drc'
        result=self.c.build()
        self.assertEqual((result['status'],result['level']),('BLOCKED','L2'))
        self.assertIn('DRC',result['reason'])
        self.assertIn('check_devices',self.c.events)
        self.assertNotIn('sync',self.c.events)
        self.assertFalse((self.root/'native-schematic.json').exists())
