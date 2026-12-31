import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from reda.engine.dashboard import dashboard
from reda.generation.catalog import observation, parameters
from reda.understanding import manual, semantics, service, sources
from reda.understanding.governance import Session, Review
from scripts.acceptance.z_acceptance import grade, smoke


class Understanding(TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ,REDA_PROJECTS=str(self.root/'projects'),
                                     REDA_CONFIG_HOME=str(self.root/'config')))

    def enet(self, name='main', net='3.3V_SW'):
        path=self.root/(name+'.enet.json')
        def part(ref, value, pins):
            return dict(props={'Designator':ref,'Value':value},pinInfoMap={
                str(i):dict(name=n,net=w) for i,(n,w) in enumerate(pins,1)})
        data=dict(components={'u':part('U1','LDO',[('VIN','VSYS'),('VOUT',net)]),
                              'c':part('C1','1uF',[('',net),('','GND')])})
        path.write_text(json.dumps(data),encoding='utf-8')
        return path

    def test_read_and_cache_isolation(self):
        path=self.enet()
        cache=Session()
        first=service.analyze([path],session=cache)
        self.assertFalse(first['authorized'])
        self.assertEqual(first['stats']['external_calls'],0)
        self.assertIn('LDO',[r['kind'] for r in first['blocks']])
        self.assertIn(33,[i['rules'][0] for i in first['semantic']['review']])
        first['pins'].clear()
        second=service.analyze([path],session=cache)
        self.assertEqual(len(second['pins']),4)
        self.assertGreater(second['stats']['reused'],0)
        self.enet(net='3.3V')
        third=service.analyze([path],session=cache)
        self.assertNotEqual(second['snapshot'],third['snapshot'])
        self.assertNotIn('3.3V_SW',[p['net'] for p in third['pins']])
        self.assertEqual(list(self.root.iterdir()),[path])

    def test_mismatch_kept_separate(self):
        a=self.enet()
        b=self.enet('other','VSYS')
        report=service.analyze([a,b],budget=0)
        self.assertFalse(report['release'])
        self.assertTrue(report['comparisons'][0]['pin_map']['merges'])
        self.assertTrue(report['conflicts']['hard_failures'])
        self.assertTrue(all(x['schedule']=='deferred' for x in report['experiments']))
        self.assertTrue(all(not x['authorized'] for x in report['experiments']))
        self.assertTrue(all(x['sources'] for x in report['claims']))
        self.assertEqual(len(report['pins']),4)
        self.assertEqual(report['observations']['s2']['pins'][1]['net'],'VSYS')
        json.dumps(report,allow_nan=False)

    def test_change_during_read(self):
        path=self.enet()
        original=sources.enet
        def change(p):
            data=original(p)
            self.enet(net='5V')
            return data
        with patch.object(sources,'enet',side_effect=change),self.assertRaisesRegex(ValueError,'变化'):
            service.analyze([path])

    def test_permissions_and_host_selection(self):
        with self.assertRaises(ValueError):
            dashboard('understand','','','{"path":"secret"}')
        with patch('reda.understanding.desktop.choose',return_value=[]):
            self.assertTrue(dashboard('understand','','','{}')['cancelled'])
        with patch('reda.understanding.desktop.choose',return_value=[self.enet()]):
            report=dashboard('understand','','','{}')
            self.assertFalse(report['authorized'])
            self.assertNotIn(str(self.root),json.dumps(report))
            self.assertEqual(len(report['parts']),2)

    def test_ambiguity(self):
        with self.assertRaises(ValueError):
            service.analyze([self.enet(),self.enet('same')])
        with self.assertRaises(ValueError):
            service.analyze([self.enet()],region=[0,0,2,2])
        with self.assertRaises(ValueError):
            service.analyze([self.enet()],budget=True)
        with self.assertRaises(ValueError):
            service.analyze([self.root/'unknown.exe'])

    def test_actions_not_design_operations(self):
        self.assertFalse(observation('resolve_junction','z3')['authorized'])
        with self.assertRaises(ValueError):
            parameters('resolve_junction',{})
        with self.assertRaises(ValueError):
            observation('resolve_junction','../../a')
        with self.assertRaises(ValueError):
            Review([]).add('x','semantic_inference',[],'x',status='supported')

    def test_no_leakage_from_same_design(self):
        seg=[dict(a=[0,1],b=[8,1],page='1',net='V',group='v'),
             dict(a=[3,0],b=[3,5],page='1',net='G',group='g')]
        observed={'segments':[dict(a=r['a'],b=r['b'],page='P') for r in seg],
                  'topology':{'candidates':[dict(unresolved=True,segments=[0,1])]}}
        fit=sources.alignment(seg,observed['segments'])
        self.assertTrue(fit['unique'])
        overlay=sources.witness(dict(segments=seg),observed,fit)
        self.assertEqual(overlay['junctions'][0]['reference'],'do_not_join')
        self.assertNotIn('net',observed['segments'][0])
        self.assertFalse(overlay['independent'])

    def test_path_local_increment(self):
        pins=[dict(ref=ref,pin=n,net=net,layer='top',x=x,y=y)
              for ref,x in [('USB1',0),('U1',3)] for n,net,y in [('1','D+',0),('2','D-',1)]]
        lines=[dict(layer='top',net=n,a=[0,y],b=[3,y]) for n,y in [('D+',0),('D-',1)]]
        session=Session()
        get=lambda:semantics.analyze([],pins,lines,compute=session.compute)['pairs'][0]
        self.assertEqual(get()['length_delta_mm'],0)
        pins.append(dict(ref='USB1',pin='3',net='D+',layer='top',x=2,y=0))
        changed=get()
        self.assertIsNone(changed['length_delta_mm'])
        self.assertEqual(session.reused,1)
        self.assertEqual(changed,semantics.analyze([],pins,lines)['pairs'][0])

    def test_manual_only_transcription(self):
        part=dict(ref='U1',mpn='TEST-5',footprint='QFN',width_mm=[3,3.1],supply_v=[2,4])
        spec=dict(sha256='a'*64,mpn='TEST-5',revision='A',page=3,pins={'1':'IN'},
                  supply_v=[3,5],width_mm=[2.9,3.1],footprint='BGA')
        result=manual.compare(part,[dict(ref='U1',pin='1',name='IN')],spec,spec['sha256'])
        self.assertFalse(result['authorized'])
        tests={t['field']:t['status'] for t in result['tests']}
        self.assertEqual(tests['pin.1'],'supported')
        self.assertEqual(tests['supply_v'],'refuted')
        self.assertEqual(tests['footprint'],'refuted')
        self.assertEqual(tests['width_mm'],'supported')
        self.assertEqual(tests['temperature_c'],'unknown')
        with self.assertRaises(ValueError):
            manual.compare(part,[],spec,'b'*64)

    def test_blind_scoring_abstention(self):
        actual=service.analyze([self.enet()])
        truth=actual['pins']
        actual['pins']=[]
        graded=grade(actual,dict(pins=truth))['pins']
        self.assertEqual(graded['abstention'],1)
        self.assertFalse(graded['exact'])
        self.assertEqual(graded['recall'],0)
        self.assertEqual(smoke()['count'],1)
