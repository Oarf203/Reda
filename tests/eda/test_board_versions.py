import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from reda.engine.versions import manage
from reda.ops import driver
from reda.pipeline import stages


class BoardVersions(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.project = root / 'sample'
        stages.init(self.project)
        self.manifest = self.project/'board/demo.eprj3'
        self.pcb = self.manifest.parent/'pcb/test.epcb2'
        self.pcb.parent.mkdir(parents=True)
        self.manifest.write_text('{"format":"folder"}')
        self.initial = self.board(10,'VCC')
        self.pcb.write_bytes(self.initial)
        self.enterContext(patch.object(tempfile,'tempdir',str(root)))

    def board(self,x,net):
        rows=[('DOCHEAD','',{'docType':'PCB'}),
              ('COMPONENT','a',dict(x=x,y=20,angle=0,layerId=1)),
              ('ATTR','d',dict(key='Designator',parentId='a',value='R1')),
              ('PAD_NET',json.dumps(['PAD_NET','a','1','pad']),dict(padNet=net))]
        return '\n'.join(json.dumps(dict(type=t,id=k))+'||'+json.dumps(v)+'|' for t,k,v in rows).encode()

    def move(self,fail=False,net='VCC'):
        def fake(action,*args,**kwargs):
            if action=='open':
                self.copy=Path(args[-1])
                return dict(sessionId='id',path=str(self.copy))
            if action=='invoke':
                (self.copy.parent/'pcb/test.epcb2').write_bytes(self.board(15,net))
                return dict(saved=not fail,count=1)
        with patch.object(driver,'call',side_effect=fake):
            return driver.move_copy(self.manifest,'R1',15,20)

    def test_failure_and_unexpected_network(self):
        for args in [dict(fail=True),dict(net='GND')]:
            with self.subTest(args=args), self.assertRaisesRegex(ValueError,'restored copy') as raised:
                self.move(**args)
            restored=Path(str(raised.exception).split('restored copy: ')[1])
            self.assertEqual((restored.parent/'pcb/test.epcb2').read_bytes(),self.initial)
            self.assertEqual(self.pcb.read_bytes(),self.initial)
        self.assertFalse((self.project/'.pipeline/versions.git').exists())

    def test_auto_snapshot_diff_and_restore(self):
        manage(self.project,'version_mode',{'mode':'full'})
        result=self.move()
        self.assertEqual(result['changes']['placements'][0]['ref'],'R1')
        self.assertEqual(result['changes']['connections'],[])
        first=result['snapshot']
        self.pcb.write_bytes(self.board(25,'VCC'))
        second=manage(self.project,'version_save',{})['history'][0]['id']
        self.assertEqual(manage(self.project,'version_diff',{'id':second}),[{'status':'M','path':'board/pcb/test.epcb2'}])
        manage(self.project,'version_mode',{'mode':'latest'})
        restored=Path(manage(self.project,'version_restore',{'id':first})['path'])
        self.assertEqual((restored/'board/pcb/test.epcb2').read_bytes(),self.initial)
        self.assertEqual(self.pcb.read_bytes(),self.board(25,'VCC'))
