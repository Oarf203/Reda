"""Offline end-to-end tests across the desktop boundary and the two observation channels."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from tests.eda import test_ab_data as fixtures
from tests.pcb.test_pcb import fixture
from reda.core import security
from reda.core.jsonio import store
from reda.engine.dashboard import dashboard
from reda.hardware_ir import read
from reda.integrations import live
from reda.ops import driver, workspace
from reda.pipeline import stages


class Live(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ,REDA_PROJECTS=str(self.root),
                                     REDA_CONFIG_HOME=str(self.root/'settings'),
                                     REDA_GATEWAY_TOKEN='temporary-test-value'))
        self.context = dict(runtime='desktop',eda=dict(version='4.1.128',
                            capabilities=dict(systemApi=True,saveFile=True)))
        self.status = fixtures.reply('get_status',project=dict(uuid='p1',name='private-name'),
              documents=[dict(uuid='board',tabId='t',type='pcb',active=True)])
        self.data = dict(fixtures.board(),activeDocument={'uuid':'board'})
        self.calls = []
        def observe(tool,args):
            self.calls.append((tool,args))
            if tool=='eda_context':
                return self.context
            if tool=='eda_project':
                return self.status
            return self.data
        self.client = self.enterContext(patch.object(live.Gateway,'call',side_effect=observe))
        self.connect()

    def invoke(self,**payload):
        return dashboard('gateway','','',json.dumps(dict({'port':49800},**payload)))

    def connect(self):
        result=self.invoke(action='connect',consent=True)
        self.assertNotIn('private-name',json.dumps(result))
        self.binding=result['binding']
        self.calls.clear()

    def call(self,action='pcb',**overrides):
        result=self.invoke(action=action,**dict({'binding':self.binding},**overrides))
        self.assertIs(result['authorized'],False)
        self.assertIs(result['release'],False)
        self.assertFalse(result['caba']['release'])
        self.assertFalse(result['caba']['authorized'])
        self.assertEqual(result['proof_level'],'gateway_observation')
        self.assertEqual(result['binding'],self.binding)
        self.assertNotIn('temporary-test-value',json.dumps(result))
        return result

    def test_guard_and_strict_inputs_before_network(self):
        for req in (dict(action='connect'),dict(action='connect',consent=1),
                    dict(action='connect',consent=True,url='remote'),
                    dict(action='connect',consent=True,port=49810),
                    dict(action='pcb',binding='stale'),dict(action='pcb',binding=self.binding,port=49801),
                    dict(action='eda_script'),dict(action='save'),dict(action='screenshot',binding=self.binding),
                    dict(action='devices',query='../x',binding=self.binding),
                    dict(action='screenshot',binding=self.binding,viewConsent=True,region=[90,90,50,50])):
            with self.subTest(req=req), self.assertRaises(ValueError):
                self.invoke(**req)
        with self.assertRaises(ValueError):
            dashboard('gateway','test','','{}')
        with self.assertRaises(ValueError):
            dashboard('gateway','','','{"action":"connect","action":"pcb"}')
        with patch('reda.integrations.live.time.time',return_value=int(self.binding.split('.')[0])+601):
            with self.assertRaises(ValueError):
                self.call()
        self.assertFalse(self.calls)

    def test_stopped_or_epoch_changed(self):
        security.manage(self.root,'project','security_stop',{})
        with self.assertRaises(ValueError):
            self.call()
        security.manage(self.root,'project','security_resume',{})
        with self.assertRaises(ValueError):
            self.call()
        self.assertFalse(self.calls)

    def test_snapshot_and_switch(self):
        result=self.call()
        self.assertTrue(result['complete'])
        self.assertEqual(result['items'][0]['ref'],'R1')
        self.assertEqual([c[0] for c in self.calls],
                         ['eda_context','eda_project','eda_pcb','eda_context','eda_project'])
        self.assertNotIn('omit-this',json.dumps(result))
        self.status['documents'][0]['tabId']='another'
        with self.assertRaisesRegex(ValueError,'失效'):
            self.call()
        self.assertEqual(self.calls[-1][0],'eda_project')

    def test_after_read_switch_and_mismatched_payload(self):
        self.data['activeDocument']['uuid']='other'
        with self.assertRaises(ValueError):
            self.call()
        self.data['activeDocument']['uuid']='board'
        alternate=dict(self.status,project=dict(uuid='p2'))
        self.client.side_effect=[self.context,self.status,self.data,self.context,alternate]
        with self.assertRaisesRegex(ValueError,'失效'):
            self.call()

    def test_partial_is_not_clean(self):
        self.data['componentTotal']=300
        result=self.call()
        self.assertEqual(result['status'],'UNVERIFIED')
        self.assertTrue(result['caba']['conflicts']['blockers'])
        self.data=fixtures.check(count=1)
        drc=self.call('drc')
        self.assertEqual(drc['status'],'CONFLICT')
        self.assertTrue(drc['caba']['conflicts']['repair'])
        self.data=fixtures.check()
        self.data['warnings']=['copper rebuild hint']
        observed=self.call('drc')
        self.assertIsNone(observed['summary']['passed'])
        self.assertNotIn('copper rebuild hint',json.dumps(observed))
        self.assertIn('覆铜',observed['next'])

    def test_legacy_browser_gating(self):
        self.context = dict(runtime='browser',eda=dict(version='3.2.217',
                             capabilities=dict(systemApi=False,saveFile=False)))
        self.connect()
        self.assertFalse(self.call('drc')['complete'])
        self.assertTrue(all(c[0] in ('eda_project','eda_context') for c in self.calls))

    def test_library_and_image_consent(self):
        self.data=fixtures.library()
        result=self.call('devices',query='C1234')
        self.assertTrue(result['complete'])
        self.assertEqual(self.calls[2][1]['lcsc'],'C1234')
        self.data=dict(ok=True,dialog=True,saved=True,fileName='secret-image')
        response=self.call('screenshot',viewConsent=True)
        self.assertNotIn('secret-image',json.dumps(response))
        self.assertNotIn('image',response)
        self.assertFalse(response['complete'])
        self.assertEqual(self.calls[-3],('eda_view',{'action':'take_screenshot'}))

    def test_schematic_and_document_guard(self):
        self.status['documents'][0]['type']='sch'
        self.connect()
        with self.assertRaises(ValueError):
            self.call('drc')
        self.data=fixtures.sheet()
        result=self.call('schematic')
        self.assertTrue(result['complete'])
        self.assertEqual(self.calls[-3],('eda_schematic',{'action':'get_snapshot','includePins':True}))
        self.data=fixtures.check('schematic')
        self.assertTrue(self.call('erc')['complete'])

    def setup_cross(self):
        project=self.root/'demo'
        stages.init(project)
        source='engineering/test/test.eprj3'
        pcb=project/'engineering/test/pcb/main.epcb2'
        pcb.parent.mkdir(parents=True)
        store(project/source,dict(format='folder'))
        pcb.write_text(fixture([('R1',30,40,'SIG')]),encoding='utf8')
        snapshot=read(project,source)['snapshot']
        self.data['components']=[dict(designator='R1',primitiveId='R1',x=30,y=40,rotation=0)]
        self.params=dict(project='demo',source=source,snapshot=snapshot)
        self.project,self.pcb=project,pcb
        self.enterContext(patch.object(driver,'cli_path',return_value='synthetic-cli'))
        self.native=[dict(ref='R1',primitiveId='R1',x=30,y=40,rotation=0)]
        def cli(cmd,*args,**kwargs):
            if cmd=='open':
                self.assertNotEqual(Path(args[-1]),project/source)
                return dict(path=str(args[-1]),sessionId='copy')
            if cmd=='invoke':
                self.assertEqual(args[1],'copy')
                return dict(uuid='board',components=self.native)
            self.assertEqual((cmd,*args),('session','close','--session','copy','--destroy'))
        self.cli=self.enterContext(patch.object(driver,'call',side_effect=cli))

    def test_isolated_crosscheck_both_snapshot_formats(self):
        self.setup_cross()
        before=self.pcb.read_bytes()
        result=self.call('crosscheck',**self.params)
        self.assertTrue(result['complete'])
        self.assertEqual(result['summary']['cliDifferences'],0)
        self.assertEqual(self.cli.call_count,3)
        self.assertEqual(self.pcb.read_bytes(),before)
        board=workspace.EngineeringSnapshot(self.project).query()['boards'][0]
        self.native[0]['rotation']=180
        result=self.call('crosscheck',project='demo',source=board['file'],snapshot=board['snapshot'])
        self.assertEqual(result['status'],'CONFLICT')
        self.assertEqual(result['summary']['cliDifferences'],1)

    def test_local_contradiction_skips_cli(self):
        self.setup_cross()
        self.data['components'][0]['x']=50
        result=self.call('crosscheck',**self.params)
        self.assertEqual(result['status'],'CONFLICT')
        self.assertEqual(result['summary']['fileDifferences'],1)
        self.cli.assert_not_called()

    def test_wrong_snapshot_or_project_cannot_start_cli(self):
        self.setup_cross()
        for bad in (dict(project='..'),dict(source='engineering/../outside.eprj3'),
                    dict(snapshot='0'*64),dict(source='test.eprj3')):
            with self.assertRaises(ValueError):
                self.call('crosscheck',**dict(self.params,**bad))
        self.cli.assert_not_called()

    def test_live_change_during_cli_is_discarded(self):
        self.setup_cross()
        changed=dict(self.data,components=[dict(self.data['components'][0],x=99)])
        self.client.side_effect=[self.context,self.status,self.data,changed]
        with self.assertRaisesRegex(ValueError,'失效'):
            self.call('crosscheck',**self.params)
