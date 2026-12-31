"""AC-15/16 offline only. All editor data below is synthetic and temporary."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from xml.etree import ElementTree

from reda.core import security
from reda.core.jsonio import load_json, store
from reda.ops import driver, workspace
from reda.pipeline import stages
from reda.schematic import draft, native, tools, workflow


class LocalProject(unittest.TestCase):
    def setUp(self):
        base=Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ,REDA_CONFIG_HOME=str(base/'config'),
                                     REDA_PROJECTS=str(base/'projects'),REDA_REFERENCE_ROOTS=''))
        self.enterContext(patch.object(driver,'call',side_effect=AssertionError('no CLI')))
        self.enterContext(patch('socket.socket.connect',side_effect=AssertionError('offline only')))
        self.root=base/'projects'/'example'
        stages.init(self.root,stages.IDS[:4])
        self.stage=(self.root/'.pipeline/P4.json').read_bytes()

    def tearDown(self):
        self.assertEqual((self.root/'.pipeline/P4.json').read_bytes(),self.stage)
        self.assertFalse((self.root/'reviews').exists())
        self.assertFalse((self.root/'schematic.net').exists())

    def draw(self,**args):
        return tools.execute(self.root,'draw_draft',args)

    def assertLevel(self,result,level,status):
        self.assertEqual((result['level'],result['status']),(level,status),result)
        self.assertFalse(result['authorized'])
        self.assertEqual((result['release'],result['hardware']),('BLOCKED','UNVERIFIED'))
        self.assertTrue(result['missing'])


class Drafts(LocalProject):
    def test_blocks_svg_escaped_deterministic_and_read_only(self):
        label='A <script>alert(1)</script> & B'
        data=json.dumps(dict(blocks=['输入',label,'控制'],links=[['输入',label,'电源'],[label,'控制']]))
        result=self.draw(level='L0',data=data)
        self.assertLevel(result,'L0','UNVERIFIED')
        self.assertEqual(self.draw(data=data),result)
        path=self.root/result['file']
        self.assertEqual(driver.sha(path),result['sha256'])
        before={p:p.stat().st_mtime_ns for p in self.root.rglob('*')}
        view=tools.summary(self.root)
        self.assertEqual(before,{p:p.stat().st_mtime_ns for p in self.root.rglob('*')})
        self.assertEqual(view['svg'].encode(),path.read_bytes())
        doc=ElementTree.fromstring(view['svg'])
        self.assertIn(label,list(doc.itertext()))
        self.assertIn('未核验',view['svg'])
        self.assertTrue(doc.findall('{*}path'))
        self.assertFalse(doc.findall('.//{*}script'))
        self.assertFalse((self.root/'engineering').exists())
        self.assertFalse((self.root/'design.json').exists())
        self.assertFalse((self.root/'intent.json').exists())

    def test_pin_rails_nc_and_singletons_are_not_a_netlist(self):
        pins={'R10.1':'S','R2.1':'S','U1.1':'S','U1.2':'','U1.3':'VDD'}
        result=self.draw(level='L1',data=json.dumps(dict(pins=pins)))
        self.assertLevel(result,'L1','UNVERIFIED')
        self.assertEqual(result,self.draw(data=json.dumps(dict(pins=dict(reversed(pins.items()))))))
        self.assertEqual((result['pins'],result['nets'],result['dangling'],result['nc']),(5,2,1,1))
        self.assertIn('VDD',str(result['missing']))
        text=tools.summary(self.root)['svg']
        self.assertLess(text.index('R2.1'),text.index('R10.1'))
        self.assertIn('× NC',text)
        self.assertEqual(text.count('>S</text>'),3)
        self.assertFalse((self.root/workflow.POINTER).exists())

    def test_auto_and_blocked_preflight(self):
        self.assertLevel(self.draw(),None,'BLOCKED')
        (self.root/'arch.md').write_text('电池 → 稳压 → 控制',encoding='utf8')
        result=self.draw(level='L1')
        self.assertLevel(result,'L0','UNVERIFIED')
        self.assertEqual((result['blocks'],result['links']),(3,2))
        with patch.object(native,'editor') as editor:
            failed=tools.execute(self.root,'draw_native',{})
            self.assertLevel(failed,'L0','BLOCKED')
            self.assertIn('record_intent',str(failed['missing']))
            self.assertIn('prepare_design',str(failed['missing']))
            editor.assert_not_called()
        store(self.root/'intent.json',{'R1.1':'GND','R2.1':'GND'})
        self.assertLevel(self.draw(),'L1','UNVERIFIED')
        store(self.root/'intent.json',{'R1.1':'VIN'})
        self.assertLevel(tools.summary(self.root),None,'BLOCKED')
        self.assertFalse((self.root/'engineering-intent.json').exists())

    def test_preview_never_relays_imported_svg_or_promotes_a_flag(self):
        result=self.draw(data=json.dumps(dict(blocks=['供电'])))
        store(self.root/'.pipeline/drawing.json',dict(phase='verified',level='L3',status='pass'))
        self.assertLevel(tools.summary(self.root),'L0','UNVERIFIED')
        path=self.root/result['file']
        path.write_text('<svg onload="alert(1)"/>')
        self.assertNotIn('svg',tools.summary(self.root))
        with self.assertRaises(ValueError):
            self.draw(data=json.dumps(dict(blocks=['供电'])))
        self.assertIn('onload',path.read_text())

    def test_no_guessed_connections_or_arbitrary_output(self):
        for obj in ({'blocks':['a'],'links':[['a','b']]},{'blocks':['a','a']},
                    {'blocks':['a'],'level':'L3'},{'blocks':['a'],'approved':True},
                    {'pins':{'../x.1':'U'}},{'pins':{'R1.1':None}},{'text':'\0'},
                    {'blocks':['a'],'file':'../escaped.svg'}):
            with self.subTest(data=obj),self.assertRaises(ValueError):
                self.draw(data=json.dumps(obj))
        with self.assertRaises(ValueError):
            self.draw(level='L3')
        with self.assertRaises(ValueError):
            self.draw(data='{"pins":{"R1.1":"A","R1.1":"B"}}')
        self.assertFalse((self.root/draft.MARKER).exists())

    def test_auto_reads_shared_draft_content_and_rechecks_source(self):
        path=self.root/'stages/P2/arch.draft.md'
        path.parent.mkdir(parents=True)
        path.write_text('# P2\n- 内容：电池 → 主控\n- 依据：旧方案 → 负载',encoding='utf8')
        view=tools.summary(self.root)
        self.assertLevel(view,'L0','UNVERIFIED')
        self.assertNotIn('file',view)
        self.assertNotIn('旧方案',view['svg'])
        self.assertEqual((view['blocks'],view['links']),(2,1))
        saved=self.draw()
        self.assertEqual(view['sha256'],saved['sha256'])
        row=load_json(self.root/draft.MARKER)
        row['graph']=dict(blocks=['替换'],links=[])
        store(self.root/draft.MARKER,row)
        self.assertLevel(tools.summary(self.root),None,'BLOCKED')

    def test_without_candidates_flat_design_still_yields_logic(self):
        store(self.root/'design.json',{'parts':dict(R1=dict(nets={'1':'NET','2':''}),
                                                    R2=dict(nets={'1':'NET'}))})
        store(self.root/'intent.json',{'R1.1':'NET','R1.2':'','R2.1':'NET'})
        view=self.draw()
        self.assertLevel(view,'L1','UNVERIFIED')
        self.assertFalse(view['can_draw'])
        self.assertEqual(view['next'],'prepare_design')
        self.assertLevel(tools.execute(self.root,'audit_native',{}),'L1','BLOCKED')


def record(kind,ident,**body):
    return json.dumps(dict(type=kind,id=ident))+'||'+json.dumps(body)+'|\n'


class Native(LocalProject):
    def setUp(self):
        super().setUp()
        self.events=[]
        self.error=''
        pins={'1':'1','2':'2'}
        offer=dict(code='C123',mpn='fixture',source='synthetic',package='0805',pins=pins)
        self.device=dict(offer,device='dev',symbol='sym',footprint='fp',library='lib',
                         box=dict(minX=-20,minY=-10,maxX=20,maxY=10))
        spec=dict(pins=pins,candidates=[offer],nets={'1':'VIN','2':'GND'})
        store(self.root/'design.json',dict(parts=dict(R1=spec,R2=spec)))
        store(self.root/'engineering-intent.json',{'R1.1':'VIN','R1.2':'GND','R2.1':'VIN','R2.2':'GND'})
        self.enterContext(patch.object(native,'editor',self.editor))
        self.enterContext(patch.object(driver,'validate',return_value={'ok':True}))

    def props(self,ref):
        return {'Designator':ref,'Device':'dev','Symbol':'sym','Footprint':'fp','Unique ID':ref,
                'Supplier Part':'C123','Manufacturer Part':'fixture','Supplier Footprint':'0805'}

    def persist(self,path,parts,routes,pcb=False):
        lines=[record('DOCHEAD','f',docType='FOOTPRINT',uuid='fp'),record('META','fm',title='fixture')]
        if not pcb:
            lines.append(record('DOCHEAD','s',docType='SYMBOL',uuid='sym'))
            for n,x,angle in [('1',-20,0),('2',20,180)]:
                lines.append(record('PIN','p'+n,partId='R',x=x,y=0,rotation=angle))
                lines.append(record('ATTR','n'+n,parentId='p'+n,key='Pin Number',value=n))
        lines.append(path.read_text(encoding='utf8'))
        for ref,_,x,y,_ in parts:
            lines.append(record('COMPONENT',ref,x=x,y=y,angle=0,layerId=1,partId='R'))
            props=self.props(ref)
            if not pcb and self.error=='wrong_device':
                props['Device']='other'
            for i,(k,v) in enumerate(props.items()):
                lines.append(record('ATTR',ref+'a'+str(i),parentId=ref,key=k,value=v))
            if pcb:
                for n,net in [('1','VIN'),('2','GND')]:
                    tag=json.dumps(['PAD_NET',ref,n,'pad'+n])
                    lines.append(record('PAD_NET',tag,padNet='BAD' if self.error=='pad' else net))
        for i,(net,line,visible) in enumerate(routes):
            wire='w'+str(i)
            lines.append(record('WIRE',wire))
            lines.append(record('ATTR',wire+'a',parentId=wire,value=net,valueVisible=visible,
                                x=line[1][0],y=line[1][1],key='NET'))
            for j,(a,b) in enumerate(zip(line,line[1:])):
                lines.append(record('LINE',wire+'l'+str(j),lineGroup=wire,startX=a[0],startY=a[1],
                                    endX=b[0],endY=b[1]))
        path.write_text(''.join(lines),encoding='utf8')

    @contextmanager
    def editor(self,manifest,visible=False):
        self.events.append('open')
        folder=manifest.parent
        def go(action,**params):
            self.events.append(action)
            if action=='devices':
                return dict(board=True,devices={} if self.error=='library' else {'C123':self.device},
                            missing={k:[] for k in ('library','source','export','pcb')})
            if action=='check_devices':
                return dict(drc=[])
            if action=='place':
                self.parts=params['parts']
                return dict(geometry={r:dict(primitiveId=r,pins=[
                    dict(pinId=n,pinNumber=n,pinName=n,x=x+dx,y=y,side=side)
                    for n,dx,side in [('1',-20,'left'),('2',20,'right')]]) for r,_,x,y,_ in self.parts})
            if action=='wire':
                self.persist(folder/'sch/Schematic1/P5.esch2',self.parts,params['routes'])
                return {}
            if action=='export':
                if self.error=='reopen':
                    raise ValueError('重开失败')
                components={}
                for ref in ('R1','R2'):
                    pins={'1':dict(net='BAD' if self.error=='net' else 'VIN'),'2':dict(net='GND')}
                    props=dict(self.props(ref),FootprintName='fixture')
                    if self.error=='symbol':
                        props['Symbol']='other'
                    components[ref]=dict(props=props,pinInfoMap=pins)
                reply=dict(enet=json.dumps(dict(components=components)))
                if self.error!='missing_drc':
                    reply['drc']=['fixture conflict'] if self.error=='drc' else []
                return reply
            if action=='sync':
                self.persist(folder/'pcb/PCB1.epcb2',self.parts,[],True)
                return dict(refs=['R1','R2'])
            self.fail(action)
        try:
            yield go
        finally:
            self.events.append('close')

    def build(self,**args):
        return tools.execute(self.root,'draw_native',args)

    def test_reopen_verify_real_parsers_and_never_sign(self):
        result=self.build()
        self.assertLevel(result,'L3','pass')
        self.assertEqual(self.events,['open','devices','place','check_devices','wire','close','open','export','sync','close'])
        self.assertEqual((result['parts'],result['pins'],result['pads']),(2,4,4))
        self.assertEqual(result['next'],'check_netlist')
        self.assertEqual(tools.execute(self.root,'audit_native',{})['revision'],result['revision'])
        self.assertLevel(tools.summary(self.root),'L3','pass')
        self.assertEqual(self.events.count('open'),2)
        folder=(self.root/result['manifest']).parent
        report=load_json(folder/'report.json')
        self.assertEqual(report['reopen']['enet_sha256'],driver.sha(folder/'actual.json'))
        (folder/'actual.json').write_text('{}')
        with self.assertRaises(ValueError):
            workflow.inspect(self.root)
        self.assertLevel(tools.summary(self.root),'L1','BLOCKED')

    def test_missing_or_bad_drc_netlist_reopen_and_pad_are_only_l2(self):
        for error in ('missing_drc','drc','net','symbol','reopen','pad'):
            with self.subTest(error=error):
                self.events.clear()
                self.error=error
                result=self.build()
                self.assertLevel(result,'L2','BLOCKED')
                self.assertEqual(len(result['attempts']),2 if error=='net' else 1)
                self.assertEqual('sync' in self.events,error=='pad')
                self.assertEqual(result['checks'],['devices'])
                self.assertLevel(tools.summary(self.root),'L2','BLOCKED')
                self.assertFalse((self.root/workflow.POINTER).exists())
                self.assertFalse(workspace.EngineeringSnapshot(self.root).board_files())
        folder=self.root/'.pipeline/native-attempts'/result['candidate']
        (folder/'report.json').write_text('{}')
        self.assertEqual(tools.summary(self.root)['level'],'L1')

    def test_library_or_saved_identity_failure_downgrades_to_logic(self):
        for error in ('wrong_device','library'):
            self.error=error
            result=self.build()
            self.assertLevel(result,'L1','BLOCKED')
            self.assertNotIn('candidate',result)
            self.assertNotIn('manifest',result)
            self.assertFalse((self.root/workflow.POINTER).exists())

    def test_unbound_reopen_cannot_be_restored_by_a_status_or_new_inventory(self):
        result=self.build()
        pointer=self.root/workflow.POINTER
        folder=(self.root/result['manifest']).parent
        report=load_json(folder/'report.json')
        del report['reopen']
        store(folder/'report.json',dict(report,level='L3',status='pass'))
        row=load_json(pointer)
        row['files']['report.json']=driver.sha(folder/'report.json')
        store(pointer,row)
        self.assertLevel(tools.execute(self.root,'audit_native',{}),'L2','BLOCKED')
        with self.assertRaisesRegex(ValueError,'重开网表证据'):
            workflow.inspect(self.root)

    def test_bad_or_missing_intent_cannot_enter_editor(self):
        intent=self.root/'engineering-intent.json'
        store(intent,{'R1.1':'VIN'})
        self.assertLevel(self.build(),'L1','BLOCKED')
        intent.unlink()
        self.assertEqual(self.build()['next'],'record_intent')
        self.assertEqual(self.events,[])
        self.assertFalse(intent.exists())

    def test_failed_regeneration_keeps_prior_revision_and_blocks_stale_writes(self):
        result=self.build()
        self.error='drc'
        with self.assertRaisesRegex(ValueError,'previous'):
            self.build()
        self.assertLevel(self.build(previous=result['revision']),'L2','BLOCKED')
        view=tools.summary(self.root)
        self.assertLevel(view,'L3','pass')
        self.assertIn('DRC',view['last_failure'])
        self.assertEqual(result['revision'],driver.sha(self.root/workflow.POINTER))

    def test_security_failures_propagate(self):
        for error in (security.ApprovalRequired,security.AccessDenied):
            with patch.object(native,'editor',side_effect=error('stop')),self.assertRaises(error):
                self.build()
        self.assertFalse((self.root/workflow.POINTER).exists())
