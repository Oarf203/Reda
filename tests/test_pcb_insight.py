"""iBOM, DFM pre-check and structured version diff on small LCEDA fixtures."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from importlib.util import find_spec

from reda.core.jsonio import store
from reda.hardware_ir import read
from reda.hardware_ir.service import execute
from reda.pipeline import stages
from test_pcb import fixture


@unittest.skipUnless(find_spec('shapely'),'requires requirements-pcb.txt')
class Insight(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root=Path(tmp.name).resolve()
        self.enterContext(patch.dict(os.environ,REDA_CONFIG_HOME=str(root/'cfg'),REDA_PROJECTS=str(root)))
        self.project=root/'demo'
        stages.init(self.project)
        self.parts=[('J1',40,100,'SIG'),('R1',350,100,'SIG'),('R2',200,160,'GND')]

    def board(self,name,parts,extra=()):
        source=f'engineering/{name}/{name}.eprj3'
        pcb=self.project/f'engineering/{name}/pcb/main.epcb2'
        pcb.parent.mkdir(parents=True,exist_ok=True)
        store(self.project/source,dict(format='folder'))
        pcb.write_text(fixture(parts,extra),encoding='utf8')
        return dict(source=source,snapshot=read(self.project,source)['snapshot'])

    def test_ibom_groups_parts_and_draws_pads(self):
        base=self.board('a',self.parts)
        result=execute(self.project,'pcb_ibom',dict(base,options={}))
        self.assertEqual(result['schema'],'reda.pcb.ibom.v1')
        self.assertEqual([p['ref'] for p in result['parts']],['J1','R1','R2'])
        self.assertEqual(result['summary']['top'],3)
        refs=sorted(ref for g in result['groups'] for ref in g['refs'])
        self.assertEqual(refs,['J1','R1','R2'])
        self.assertEqual(next(g for g in result['groups'] if 'R1' in g['refs'])['qty'],2)
        pad=next(p for p in result['geometry']['pads'] if p['ref']=='R1')
        self.assertEqual(pad['net'],'SIG')
        xs=[x for x,_ in pad['poly']]
        self.assertAlmostEqual(max(xs)-min(xs),10,places=3)
        self.assertEqual(result['status'],'UNVERIFIED')
        self.assertFalse(result['authorized'])

    def test_dfm_flags_thin_track_small_via_and_edge(self):
        thin=dict(startX=40,startY=100,endX=350,endY=100,width=3,layerId=1,netName='SIG')
        via=dict(centerX=200,centerY=60,holeDiameter=4,viaDiameter=8,viaType='NORMAL',netName='GND')
        edge=dict(startX=120,startY=5,endX=300,endY=5,width=6,layerId=1,netName='GND')
        out=dict(startX=120,startY=218,endX=300,endY=218,width=6,layerId=1,netName='GND')
        base=self.board('a',self.parts,[('LINE',thin),('VIA',via),('LINE',dict(edge,key='e')),('LINE',dict(out,key='o'))])
        result=execute(self.project,'pcb_dfm',dict(base,options={}))
        rules={f['rule'] for f in result['findings'] if f['level']=='fail'}
        self.assertTrue({'track_width','via_hole','via_diameter','edge','outside'}<=rules,result['findings'])
        self.assertEqual(result['status'],'FAIL')
        self.assertEqual(result['profile']['values']['track'],.10)
        track=next(f for f in result['findings'] if f['rule']=='track_width')
        self.assertAlmostEqual(track['measured_mm'],.0762,places=4)
        self.assertFalse(result['authorized'])
        heavy=execute(self.project,'pcb_dfm',dict(base,options={'copper_oz':2}))
        self.assertEqual(heavy['profile']['values']['track'],.16)
        with self.assertRaises(ValueError):
            execute(self.project,'pcb_dfm',dict(base,options={'profile':'other'}))

    def test_dfm_clean_board_passes(self):
        good=dict(startX=40,startY=100,endX=350,endY=100,width=8,layerId=1,netName='SIG')
        base=self.board('a',self.parts,[('LINE',good)])
        result=execute(self.project,'pcb_dfm',dict(base,options={}))
        self.assertEqual([f for f in result['findings'] if f['level']=='fail'],[])
        self.assertIn(result['status'],('PASS','WARN'))

    def test_compare_reports_structured_changes(self):
        line=dict(startX=40,startY=100,endX=350,endY=100,width=8,layerId=1,netName='SIG')
        a=self.board('a',self.parts,[('LINE',line)])
        moved=[('J1',40,100,'SIG'),('R1',330,120,'SIG'),('C1',200,60,'GND')]
        via=dict(centerX=100,centerY=180,holeDiameter=12,viaDiameter=24,viaType='NORMAL',netName='GND')
        b=self.board('b',moved,[('LINE',dict(line,endX=330,endY=120)),('VIA',via)])
        result=execute(self.project,'pcb_compare',dict(a,other=b,options={}))
        change=result['changes']
        self.assertEqual(change['components']['added'],['C1'])
        self.assertEqual(change['components']['removed'],['R2'])
        self.assertEqual([m['ref'] for m in change['components']['moved']],['R1'])
        self.assertEqual(change['counts']['traces_added'],1)
        self.assertEqual(change['counts']['traces_removed'],1)
        self.assertEqual(change['counts']['vias_added'],1)
        self.assertFalse(change['identical'])
        same=execute(self.project,'pcb_compare',dict(a,other=a,options={}))
        self.assertTrue(same['changes']['identical'])


if __name__=='__main__':
    unittest.main()
