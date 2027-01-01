"""End-to-end checks using small, isolated LCEDA documents."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from importlib.util import find_spec

from reda.core import security
from reda.core.jsonio import load_json,store
from reda.engine.dashboard import dashboard
from reda.hardware_ir import read
from reda.hardware_ir.service import execute
from reda.pipeline import stages


def fixture(parts,extra=()):
    records=[]
    def item(kind,ident,**data):
        head=dict(type=kind,id=ident,ticket=len(records)+1)
        records.append(json.dumps(head)+'||'+json.dumps(data)+'|')
    item('DOCHEAD','fp',docType='FOOTPRINT',uuid='foot')
    item('PAD','a',num='1',layerId=1,centerX=0,centerY=0,
         defaultPad=dict(padType='RECT',width=10,height=10))
    item('DOCHEAD','pcb',docType='PCB',uuid='board')
    item('META','m',board='one')
    item('POLY','edge',layerId=11,path=[0,0,'L',400,0,400,220,0,220,0,0])
    for ref,x,y,net in parts:
        item('COMPONENT',ref,x=x,y=y,angle=0,layerId=1,locked=ref.startswith('J'))
        for k,v in [('Designator',ref),('Footprint','foot')]:
            item('ATTR',ref+k,key=k,value=v,parentId=ref)
        item('PAD_NET',json.dumps(['PAD_NET',ref,'1','a']),padNet=net)
    for i,(kind,fields) in enumerate(extra):
        item(kind,fields.get('key','extra'+str(i)),**{k:v for k,v in fields.items() if k!='key'})
    return '\n'.join(records)+'\n'


@unittest.skipUnless(find_spec('shapely'),'requires requirements-pcb.txt')
class PCB(unittest.TestCase):
    def test_bounds_and_locks_follow_current_pad_geometry(self):
        from shapely import Point, box
        from shapely.ops import unary_union
        from reda.pcb.geometry import Board, Copper, track
        from reda.pcb.rules import fixed_components

        pads = [Copper('pad',net,layers,shape,ref=ref,center=tuple(shape.centroid.coords[0]))
                for ref,net,layers,shape in [
                    ('U1','S',(1,),box(-3,0,1,2)),('U1','T',(1,),box(-1,1,2,3)),
                    ('U1','N',(1,),Point(17,2).buffer(4)),('A','Q',(1,2),box(0,0,1,1)),
                    ('B','G',(1,),box(0,1,1,2)),('C','W',(1,),box(0,2,1,3))]]
        board = Board(parts={'U1':(0,0)},copper=pads+[track('W',1,(2,2),(8,4),1)],
                      locked={'J'},locked_nets={'G'})
        rules = dict(fixed=['D'],strategy={'roles':{'F':'connector','U1':'critical'}})
        self.assertEqual(fixed_components(board,rules),{'A','B','C','D','F','J'})
        for dx,dy in [(0,0),(11,-2)]:
            board.move('U1',dx,dy)
            expected = unary_union([p.shape for p in board.pads() if p.ref=='U1']).envelope
            self.assertEqual(board.bounds()['U1'].wkb,expected.wkb)
            self.assertEqual(board.bounds()['U1'].bounds,(-3+dx,-2+dy,21+dx,6+dy))

    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root=Path(tmp.name).resolve()
        self.enterContext(patch.dict(os.environ,REDA_CONFIG_HOME=str(root/'cfg'),REDA_PROJECTS=str(root)))
        self.project=root/'demo'
        stages.init(self.project)
        self.source='engineering/test/test.eprj3'
        self.pcb=self.project/'engineering/test/pcb/main.epcb2'
        self.pcb.parent.mkdir(parents=True)
        store(self.project/self.source,dict(format='folder'))
        self.parts=[('J1',40,100,'SIG'),('R1',350,100,'SIG')]
        self.setup_board(self.parts)

    def setup_board(self,parts,extra=()):
        self.pcb.write_text(fixture(parts,extra),encoding='utf8')
        self.base=dict(source=self.source,snapshot=read(self.project,self.source)['snapshot'])

    def call(self,action='pcb_plan',**kw):
        return execute(self.project,action,dict(self.base,**kw))

    def test_reroute_keeps_request_order_and_original_copper(self):
        from reda.pcb.geometry import Board, track
        from reda.pcb.strategy_trials import optimize

        original = [track(net,1,(0,y),(5,y),3) for y,net in enumerate('ABBCA')]
        board = Board(copper=original[:])
        rules = dict(iterations=1,engine='astar',budget=40,reroute=['B','A'],zones={})
        baseline = dict(failures=[],open=[],unknown=[],status='PASS',score=10,vias=0,length_mil=5,hpwl=0)
        with patch('reda.pcb.strategy_trials.placement',return_value=[]), \
             patch('reda.pcb.strategy_trials.route',return_value=([],[])), \
             patch('reda.pcb.strategy_trials.tune'),patch('reda.pcb.strategy_trials.audit',return_value=baseline) as audit:
            out = optimize(board,rules,{},baseline)
        self.assertEqual(out['steps'],[dict(op='remove_routes',net=n) for n in 'BA'])
        self.assertEqual(audit.call_args.args[0].copper,[original[3]])
        self.assertEqual(board.copper,original)
        board.locked_nets.add('A')
        for nets,reason in [(['B','A','X'],'锁定'),(['B','X','A'],'没有可拆走线')]:
            with self.assertRaisesRegex(ValueError,reason):
                optimize(board,dict(rules,reroute=nets),{},baseline)
            self.assertEqual(board.copper,original)

    def test_route_publish_compare_and_restore(self):
        original=self.pcb.read_bytes()
        plan=self.call()
        self.assertEqual(plan['baseline']['open'],['SIG'])
        self.assertEqual(plan['result']['status'],'PASS')
        self.assertEqual(plan['result']['length_mil'],310)
        self.assertEqual(plan['steps'][0]['points'],[[40,100],[350,100]])
        self.assertFalse(plan['authorized'])
        self.assertEqual(plan['native_drc'],'UNVERIFIED')
        self.assertFalse((self.project/'candidates').exists())
        with self.assertRaises(ValueError):
            self.call('pcb_apply',plan_id=plan['id'],options={'width':7})
        saved=self.call('pcb_apply',plan_id=plan['id'])
        self.assertTrue(saved['source'].startswith('candidates/'))
        self.assertEqual(saved['quality'],plan['result'])
        self.assertEqual(self.pcb.read_bytes(),original)
        peer={k:saved[k] for k in self.base}
        self.assertEqual(self.call('pcb_compare',other=peer)['preferred'],saved['source'])
        self.assertTrue(self.call('pcb_apply',plan_id=plan['id'])['replayed'])
        restored=execute(self.project,'restore',dict(recovery=saved['recovery']))
        self.assertEqual(restored['snapshot'],self.base['snapshot'])

    def test_missing_geometry_blocks_false_success(self):
        self.pcb.write_text(self.pcb.read_text().replace('"foot"','"other"',1))
        self.base['snapshot']=read(self.project,self.source)['snapshot']
        result=self.call()
        self.assertEqual(result['status'],'BLOCKED')
        self.assertFalse(result['steps'])
        with self.assertRaises(ValueError):self.call('pcb_apply',plan_id=result['id'])

    def test_obstacle_and_budget(self):
        options=dict(keepouts=[[140,60,230,150]],iterations=1)
        result=self.call(options=options)
        self.assertTrue(result['selected'],result['versions'])
        self.assertGreater(result['result']['length_mil'],310)
        failed=self.call(options=dict(options,budget=1))
        self.assertFalse(failed['steps'])
        self.assertLessEqual(failed['spent'],1)
        self.assertEqual(failed['result']['status'],'FAIL')

    def test_placement_and_lock(self):
        plan=self.call(options=dict(movable=['R1']))
        self.assertEqual(plan['steps'][0]['op'],'place_components')
        self.assertLess(plan['result']['hpwl'],plan['baseline']['hpwl'])
        self.assertEqual(self.call('pcb_apply',options=dict(movable=['R1']),plan_id=plan['id'])['quality'],
                         plan['result'])
        with self.assertRaisesRegex(ValueError,'固定'):self.call(options=dict(movable=['J1']))

    def test_layer_change_and_clearance(self):
        line=dict(startX=200,startY=15,endX=200,endY=205,width=10,layerId=1,netName='WALL')
        self.setup_board(self.parts+[('J2',200,15,'WALL'),('J3',200,205,'WALL')],[('LINE',line)])
        plan=self.call(options=dict(iterations=1))
        self.assertEqual(plan['result']['vias'],2,plan['versions'])
        self.assertEqual(self.call('pcb_apply',plan_id=plan['id'],options=dict(iterations=1))['quality'],plan['result'])
        bad=dict(startX=40,startY=100,endX=350,endY=100,width=6,layerId=1,netName='SIG')
        self.setup_board(self.parts+[('J2',200,15,'WALL'),('J3',200,205,'WALL')],[('LINE',line),('LINE',bad)])
        self.assertIn('铜箔相交',str(self.call()['baseline']['failures']))

    def test_pair_and_return_path(self):
        self.setup_board([('J1',40,80,'USB_DP'),('J2',350,80,'USB_DP'),
                          ('J3',40,100,'USB_DM'),('J4',350,100,'USB_DM')])
        opts=dict(pairs=[['USB_DP','USB_DM']],gap=14)
        plan=self.call(options=opts)
        self.assertEqual(plan['pairs'],opts['pairs'])
        self.assertEqual(plan['status'],'UNVERIFIED')
        self.assertEqual(plan['result']['groups'][0]['gap_mil'],[14,14])
        good=self.call(options=dict(opts,planes={'1':[[0,0,400,220]]}))
        self.assertEqual(good['result']['status'],'PASS')
        split=[[0,0,190,220],[200,0,400,220]]
        bad=self.call(options=dict(opts,planes={'1':split,'2':split}))
        self.assertFalse(bad['steps'])
        self.assertIn('缺口',str(bad['versions']))

    def test_timing_and_power(self):
        self.setup_board(self.parts+[('J3',40,160,'CLK'),('J4',340,160,'CLK')])
        group=self.call(options=dict(groups=[['SIG','CLK']],tolerance=1))
        self.assertLess(group['result']['groups'][0]['skew_mil'],.001)
        self.assertTrue(group['selected'])
        plan=self.call(options=dict(current_ma={'SIG':3000},max_drop_mv=1))
        self.assertIn('压降',str(plan['versions']))
        self.assertFalse(plan['selected'])
        self.assertEqual(len(plan['stackup']['alternatives']),4)
        self.assertGreater(plan['stackup']['suggested_width_mil']['single'],0)

    def test_mechanical_and_stale(self):
        out=self.call('pcb_export')
        model=load_json(self.project/out['file'])
        self.assertEqual(model['outline'][1],[10.16,0])
        self.assertEqual(model['snapshot'],self.base['snapshot'])
        changes=dict(schema='reda.mechanical.changes.v1',snapshot=model['snapshot'],unit='mm',
                     moves={'R1':[6.35,2.54]},keepouts=[])
        p=self.call(options={'mechanical':changes})
        self.assertEqual(p['steps'][0]['x'],250)
        with self.assertRaises(ValueError):
            self.call(options={'mechanical':dict(changes,snapshot='stale')})
        with self.assertRaises(ValueError):
            self.call('pcb_export',options=dict(mounts_mm=[[1.016,2.54,1]]))
        self.pcb.write_bytes(self.pcb.read_bytes()+b'\n')
        with self.assertRaises(ValueError):
            self.call('pcb_apply',plan_id=p['id'],options={'mechanical':changes})

    def test_desktop_and_denied_write(self):
        board=dashboard('canvas_view','demo','project','{}')['board']
        args=dict(board={k:board[k] for k in ('file','snapshot')},options={})
        plan=dashboard('pcb_plan','demo','project',json.dumps(args))
        self.assertTrue(plan['selected'])
        security.manage(self.project,'project','security_policy',dict(mode='plan'))
        with self.assertRaises(security.AccessDenied):
            dashboard('pcb_apply','demo','project',json.dumps(dict(args,plan_id=plan['id'])))
        with self.assertRaises(security.AccessDenied):self.call('pcb_export')
        self.assertFalse((self.project/'candidates').exists())

    def test_invalid_constraints(self):
        for opts in (dict(width=float('nan')),dict(grid=0),dict(route=['bad']),dict(iterations=7),
                     dict(via=1),dict(height=0),dict(fixed=['J1'],movable=['J1']),dict(code='script')):
            with self.subTest(opts=opts),self.assertRaises(ValueError):
                self.call(options=opts)

    def test_agent_can_analyze_but_cannot_apply(self):
        from reda.model import stage_tools
        args={'board_file':self.pcb.relative_to(self.project).as_posix()}
        for stage in ('P6','P7','P8','P9'):
            self.assertIn('pcb_quality',stage_tools.catalog(stage,self.project)['tools'])
            self.assertNotIn('pcb_apply',stage_tools.catalog(stage,self.project)['tools'])
        result=stage_tools.execute(self.project,'P7','pcb_quality',args)
        self.assertEqual(result['status'],'FAIL')
        self.assertTrue(result['candidate'])
        self.assertFalse((self.project/'candidates').exists())
        with self.assertRaises(ValueError):
            stage_tools.execute(self.project,'P2','pcb_quality',args)

    def test_drc_failure_closes_owned_session_and_rejects_incomplete(self):
        from reda.ops import driver
        def mock(cmd,*args,**kwargs):
            if cmd=='open':return dict(path=str(args[-1]),sessionId='ours')
            if cmd=='invoke':return dict(uuid='board',report={'state':'passed'})
            self.assertEqual(args,('close','--session','ours','--destroy'))
        with patch.object(driver,'call',side_effect=mock) as cli:
            with self.assertRaisesRegex(ValueError,'totalCount'):
                self.call('pcb_drc')
            self.assertEqual(cli.call_count,3)
        with patch.object(driver,'call',return_value=dict(path=str(self.pcb),sessionId='other')) as cli:
            with self.assertRaisesRegex(ValueError,'归属'):
                self.call('pcb_drc')
            self.assertEqual(cli.call_count,1)

    @unittest.skipUnless(os.environ.get('REDA_CANVAS_SMOKE')=='1','requires LCEDA')
    def test_real_drc(self):
        from reda.ops import workspace
        from reda.verification import _drc
        path=Path(__file__).resolve().parents[2]/'projects/BREATH-555-R3/BREATH-555-R3/BREATH-555-R3.eprj3'
        workspace.adopt(self.project,path)
        source='engineering/BREATH-555-R3/BREATH-555-R3.eprj3'
        ir=read(self.project,source)
        params=dict(source=source,snapshot=ir['snapshot'])
        result=execute(self.project,'pcb_drc',params)
        self.assertEqual(result['status'],_drc(self.project,result['file'],ir)['status'])
        self.assertEqual(ir['snapshot'],read(self.project,source)['snapshot'])
        print('native PCB DRC',result['status'],result['count'])

    def test_multilayer_signal_only(self):
        extra=[]
        for z,(layer,kind) in enumerate([(1,'TOP'),(16,'SIGNAL'),(15,'PLANE'),(2,'BOTTOM')]):
            extra.append(('LAYER',dict(key=json.dumps(['LAYER',layer]),layerType=kind,use=True)))
            extra.append(('LAYER_PHYS',dict(key=json.dumps(['LAYER_PHYS',layer]),zIndex=z)))
        wall=dict(startX=200,startY=15,endX=200,endY=205,width=10,netName='WALL')
        extra.extend(('LINE',dict(wall,layerId=k)) for k in (1,2))
        self.setup_board(self.parts+[('J2',200,15,'WALL'),('J3',200,205,'WALL')],extra)
        opts=dict(signal_layers=[1,16],iterations=1)
        plan=self.call(options=opts)
        self.assertEqual(plan['stackup']['actual_layers'],[1,16,15,2])
        self.assertEqual([s['layer'] for s in plan['steps'] if 'layer' in s],[1,16,1])
        self.assertEqual(self.call('pcb_apply',options=opts,plan_id=plan['id'])['quality'],plan['result'])
        for layers in ([15,1],[1,17],[1,1]):
            with self.assertRaises(ValueError):self.call(options=dict(signal_layers=layers))
        self.assertFalse(self.call(options={'iterations':1})['selected'])
        with self.assertRaises(ValueError):
            self.call('apply',steps=plan['steps'])

    def test_pair_must_route_together(self):
        self.setup_board([('J1',40,80,'USB_DP'),('J2',350,80,'USB_DP'),
                          ('J3',350,100,'USB_DM'),('J4',40,100,'USB_DM')])
        opts=dict(pairs=[['USB_DP','USB_DM']],gap=14,route=['USB_DP'])
        self.assertEqual(len(self.call(options=opts)['steps']),2)
        plan=self.call(options=dict(opts,keepouts=[[180,97,210,105]]))
        self.assertFalse(plan['steps'])
        self.assertIn('成对',str(plan['versions']))

    def test_no_skew_or_drop_claim_for_stubs(self):
        def trace(x,y,a,b,n='SIG'):
            return ('LINE',dict(startX=x,startY=y,endX=a,endY=b,width=6,layerId=1,netName=n))
        for extra in ([trace(120,100,120,140)],[trace(50,50,90,50)],
                      [trace(40,100,40,120),trace(40,120,350,120),trace(350,120,350,100)]):
            self.setup_board(self.parts+[('J3',40,170,'B'),('J4',350,170,'B')],
                            [trace(40,100,350,100),trace(40,170,350,170,'B'),*extra])
            result=self.call(options=dict(groups=[['SIG','B']],current_ma={'SIG':100}))['baseline']
            self.assertIsNone(result['groups'][0]['skew_mil'])
            self.assertNotIn('estimated_drop_mv',result['nets']['SIG'])
            self.assertEqual(result['status'],'UNVERIFIED',result)

    def test_mount_is_reserved_during_routing(self):
        plan=self.call(options=dict(mounts_mm=[[5.08,2.54,1]],iterations=1))
        self.assertGreater(plan['result']['length_mil'],310)
        with self.assertRaises(ValueError):
            self.call(options=dict(mechanical=dict(schema='reda.mechanical.changes.v1',
                      snapshot=self.base['snapshot'],unit='mm',moves={},keepouts=['1234'])))

    def test_failed_independent_readback_never_publishes(self):
        from reda.pcb import service
        plan=self.call()
        original=service.audit
        def wrong(board,r):
            report=original(board,r)
            if (self.project/'candidates').exists():
                report['score']=0
            return report
        with patch.object(service,'audit',wrong):
            with self.assertRaisesRegex(ValueError,'回读'):
                self.call('pcb_apply',plan_id=plan['id'])
        self.assertEqual(list((self.project/'candidates').rglob('*.eprj3')),[])
        self.assertEqual(read(self.project,self.source)['snapshot'],self.base['snapshot'])

    def test_evidence_survives_candidate_publication(self):
        self.setup_board([('J1',40,100,'CLK'),('R1',350,100,'CLK')])
        plan=self.call()
        result=self.call('pcb_apply',plan_id=plan['id'])
        self.assertEqual(result['status'],'UNVERIFIED')
        self.assertFalse(result['authorized'])
        self.assertEqual(result['quality']['status'],'UNVERIFIED')

    def test_multiterminal_atomic_and_copper_scope(self):
        self.setup_board(self.parts+[('J2',200,180,'SIG')])
        self.assertFalse(self.call(options=dict(budget=1))['steps'])
        plan=self.call()
        self.assertEqual(plan['result']['nets']['SIG']['islands'],1)
        self.assertEqual(len(plan['steps']),2)
        self.setup_board(self.parts,[('POUR',dict(netName='SIG',layerId=1,path=[[0,0,400,220]]))])
        self.assertEqual(self.call()['status'],'BLOCKED')
        self.assertEqual(self.call()['baseline']['open'],['SIG'])

    def test_freecad_macro_exchange_without_gui(self):
        import runpy
        import sys
        from types import SimpleNamespace as Obj
        macro=Path(__file__).resolve().parents[2]/'scripts/RedaPCB.FCMacro'
        dialog=Obj(getOpenFileName=lambda *a:('', ''))
        modules=dict(FreeCAD=Obj(Vector=tuple,ActiveDocument=None),FreeCADGui=Obj(),
                     Part=Obj(),PySide=Obj(QtGui=Obj(QFileDialog=dialog)))
        with patch.dict(sys.modules,modules):
            changes=runpy.run_path(str(macro))['changes']
        model=load_json(self.project/self.call('pcb_export')['file'])
        base=Obj(RedaModel=json.dumps(model),Placement=Obj(Base=Obj(Length=0),Rotation=Obj(Angle=0)))
        doc=Obj(RedaBoard=base,Objects=[])
        for part in model['parts']:
            x,y,r,t=part['box']
            pos=Obj(Base=Obj(x=x,y=y,z=model['thickness']),Rotation=Obj(Angle=0))
            doc.Objects.append(Obj(RedaRef=part['ref'],Placement=pos,Length=Obj(Value=r-x),
                                   Width=Obj(Value=t-y),Height=Obj(Value=1)))
        locked,free=doc.Objects
        free.Placement.Base.x-=2.54
        doc.Objects.append(Obj(Label='Keepout1',Shape=Obj(BoundBox=Obj(XMin=4,YMin=4,XMax=5,YMax=5))))
        opts=dict(mechanical=changes(doc))
        plan=self.call(options=opts)
        self.assertEqual(plan['steps'][0]['x'],250)
        self.assertEqual(len(plan['geometry']['keepouts']),1)
        saved=self.call('pcb_apply',options=opts,plan_id=plan['id'])
        self.assertEqual(saved['quality'],plan['result'])
        locked.Placement.Base.y+=1
        with self.assertRaisesRegex(ValueError,'Fixed'):changes(doc)
        locked.Placement.Base.y-=1
        free.Placement.Rotation.Angle=1
        with self.assertRaisesRegex(ValueError,'XY'):changes(doc)
