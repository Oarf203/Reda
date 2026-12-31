"""AJ tests use a synthetic empty board and the synchronized (unrouted) MP4 board only."""
from copy import deepcopy
from importlib.util import find_spec
import json
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from reda import hardware_ir
from reda.core import security
from reda.core.digest import fingerprint
from reda.core.jsonio import load_json, store
from reda.hardware_ir.service import execute
from reda.pipeline.stages import init

ROOT=Path(__file__).resolve().parents[2]
PCB=bool(find_spec('numpy') and find_spec('shapely'))
if PCB:
    from reda.pcb.autoboard import planning, native_review
    from reda.pcb.autoboard.grid import Grid
    from reda.pcb.autoboard.placement import pads_at
    from reda.pcb.autoboard.render import materialize
    from reda.pcb.autoboard.routing import merge
    from reda.pcb.autoboard.verify import preflight


def simple():
    lines=[]
    def add(tag,key,/,**fields):
        if type(key) is list:key=json.dumps(key,separators=(',',':'))
        head=dict(type=tag,id=key,ticket=len(lines)+1)
        lines.append(json.dumps(head)+'||'+json.dumps(fields)+'|')
    add('DOCHEAD','fp',docType='FOOTPRINT',uuid='foot')
    for i in range(3):
        add('PAD',str(i),num=str(i+1),layerId=1,centerX=0,centerY=80*(i-1),
            defaultPad=dict(padType='RECT',width=40,height=36))
    add('DOCHEAD','board',docType='PCB',uuid='pcb1')
    add('META','meta',board='small')
    for layer,name in ((1,'TOP'),(2,'BOTTOM'),(15,'SIGNAL'),(16,'SIGNAL')):
        add('LAYER',['LAYER',layer],layerId=layer,use=layer<3,layerType=name)
    for lid,z,t in [(1,1000,1.379),(361,1001,59.449),(2,9000,1.378)]:
        add('LAYER_PHYS',['LAYER_PHYS',lid],thickness=t,zIndex=z)
    for n in (1,2):
        ref='U'+str(n)
        add('COMPONENT',ref,x=1000+n*200,y=-100,angle=0,layerId=1,locked=False)
        for k,v in [('Designator',ref),('Footprint','foot')]:
            add('ATTR',ref+k,key=k,value=v,parentId=ref)
        for i,net in enumerate(('0V','BUS','PWR')):
            add('PAD_NET',['PAD_NET',ref,str(i+1),str(i)],padNet=net)
    return '\n'.join(lines)


class Context(unittest.TestCase):
    def setUp(self):
        folder=self.enterContext(TemporaryDirectory())
        root=Path(folder).resolve()
        self.enterContext(patch.dict(os.environ,REDA_CONFIG_HOME=str(root/'profile'),REDA_PROJECTS=str(root)))
        self.project=root/'tiny'
        init(self.project)
        self.source='engineering/tiny/tiny.eprj3'
        self.file=self.project/'engineering/tiny/pcb/main.epcb2'
        self.file.parent.mkdir(parents=True)
        store(self.project/self.source,dict(format='folder',profile=dict(pcbs={'pcb1':{}})))
        self.file.write_text(simple(),encoding='utf8')
        self.spec=dict(schema='reda.autoboard.v1',size_mm=[36.08,26.03],ground='0V',
                       power_planes=['PWR'],zones={'U1':'W','U2':'E'},variants=1)
        self.params=dict(source=self.source,snapshot=hardware_ir.read(self.project,self.source)['snapshot'],
                         options=dict(autoboard=self.spec))


@unittest.skipUnless(PCB,'install requirements-pcb.txt')
class BoardTests(Context):
    def solve(self):
        return planning.plan(self.project,**self.params)

    def test_two_blocks_one_plane_and_no_known_project_names(self):
        before=self.file.read_bytes()
        p=execute(self.project,'pcb_plan',self.params)
        self.assertEqual(p['status'],'UNVERIFIED')
        self.assertEqual(p['native_drc'],'UNVERIFIED')
        self.assertEqual(p['result']['net_count'],3)
        self.assertEqual(p['result']['pads'],6)
        self.assertEqual(p['geometry']['layers'],[1,15,16,2])
        self.assertEqual(set(p['geometry']['fields']),{'0V','PWR'})
        self.assertEqual(p['id'],self.solve()[1]['id'])
        self.assertFalse(p['authorized'])
        self.assertEqual(self.file.read_bytes(),before)
        self.assertFalse((self.project/'candidates').exists())

    def test_malformed_rules_and_no_geometry_injection(self):
        for changes in [dict(ground='missing'),dict(variants=True),dict(rounds=20),dict(power_planes=['0V']),
                        dict(poses={'U1':[1,2,3]}),dict(size_mm=[1,2]),dict(native_rework=3),
                        dict(decoupling={'U1.1':['U2.3']}),dict(mounts_mm=[[2,2,2],[2,2,2]])]:
            with self.subTest(changes=changes),self.assertRaises(ValueError):
                execute(self.project,'pcb_plan',dict(self.params,options=dict(autoboard={**self.spec,**changes})))
        for name in ('../board-constraints.json','.pipeline/P0.json','arbitrary.json'):
            with self.assertRaises(ValueError):
                execute(self.project,'pcb_plan',dict(self.params,options=dict(autoboard=name)))

    def test_old_preview_changed_config_and_source(self):
        f=self.project/'board-constraints.json'
        store(f,self.spec)
        self.params['options']['autoboard']=f.name
        p=execute(self.project,'pcb_plan',self.params)
        with patch.object(native_review,'invoke',side_effect=AssertionError('no editor')):
            store(f,dict(self.spec,stitch_mm=8))
            with self.assertRaisesRegex(ValueError,'预览过期'):
                execute(self.project,'pcb_apply',dict(self.params,plan_id=p['id']))
            self.file.write_text(simple()+'\n',encoding='utf8')
            with self.assertRaisesRegex(ValueError,'变更'):
                execute(self.project,'pcb_apply',dict(self.params,plan_id=p['id']))
        self.assertFalse((self.project/'candidates').exists())

    def test_locked_existing_or_incomplete_board(self):
        for content in (simple().replace('"locked": false','"locked": true'),
                        simple()+'\n{"type":"LINE","id":"t"}||{"netName":"BUS","layerId":1,'
                        '"startX":1,"startY":2,"endX":3,"endY":4,"width":6}|'):
            self.file.write_text(content,encoding='utf8')
            self.params['snapshot']=hardware_ir.read(self.project,self.source)['snapshot']
            with self.assertRaises(ValueError):self.solve()

    def test_unroutable_hard_constraints_return_no_candidate(self):
        self.spec['keep_apart_mm']=[['U1','U2',100]]
        plan=execute(self.project,'pcb_plan',self.params)
        self.assertEqual(plan['status'],'BLOCKED')
        self.assertEqual(plan['selected'],0)
        self.assertTrue(plan['versions'][0]['error'])
        with self.assertRaises(ValueError):
            execute(self.project,'pcb_apply',dict(self.params,plan_id=plan['id']))

    def test_open_short_wrong_side_via_in_pad_and_tampered_field(self):
        d,_,item=self.solve()
        def broken(fragment):
            bad=deepcopy(item)
            p=bad['routing']
            bus=p['routes']['BUS']
            if fragment=='open':
                p['lines']-=len(bus['lines'])
                p['length_mm']-=sum(((x-u)**2+(y-v)**2)**.5 for _,x,y,u,v in bus['lines'])
                bus['lines']=[]
            if fragment=='side':bus['lines']=[(2,*row[1:]) for row in bus['lines']]
            if fragment=='short':
                l,x,y,u,v=bus['lines'][0]
                p['routes']['0V']['lines'].append((l,x,y,u,v));p['lines']+=1
                p['length_mm']+=((x-u)**2+(y-v)**2)**.5
            if fragment=='duplicate':
                l,x,y,u,v=bus['lines'][0]
                bus['lines'].append((l,u,v,x,y));p['lines']+=1
                p['length_mm']+=((x-u)**2+(y-v)**2)**.5
            if fragment=='length':p['length_mm']+=1
            if fragment=='stitching':p['stitching'].append((1,1))
            if fragment=='drill':
                bus['vias'].append(pads_at(d,item['layout']['poses'])['U1.2'].center);p['vias']+=1
            if fragment=='field':p['fields']['PWR']=(0,0,1,1)
            return bad
        for variant in ('open','side','short','duplicate','drill','field','length','stitching'):
            with self.subTest(variant=variant),self.assertRaises(ValueError):
                preflight(d,**broken(variant))

    def test_repour_errors_and_unknown_violation_do_not_publish(self):
        d,p,item=self.solve()
        with self.assertRaisesRegex(ValueError,'无法将原生'):
            planning.repair(d,item,[dict(message='BUS')],1)
        with patch.object(native_review,'run',side_effect=native_review.Violations(dict(totalCount=1,violations=[]))):
            with self.assertRaises(native_review.Violations):
                execute(self.project,'pcb_apply',dict(self.params,plan_id=p['id']))
        self.assertFalse(list((self.project/'candidates').iterdir()))
        self.assertEqual(hardware_ir.read(self.project,self.source)['snapshot'],self.params['snapshot'])

    def test_native_track_ids_resolve_on_the_checked_candidate_only(self):
        from reda.hardware_ir.document import Document
        d,p,item=self.solve()
        (self.project/'inspect').mkdir()
        path=materialize(d,self.source,self.project/'inspect'/'tiny',**item)
        pcb=path.parent/d.model['pcb']
        doc=Document(pcb.read_bytes(),'PCB')
        line=next(k for k,b in doc.all('LINE') if b['netName']=='BUS')
        via,body=next(doc.all('VIA'))
        item=dict(errorType='No Connection',obj1=line,obj1Type='Track',explanation='0V')
        self.assertEqual(planning.affected([item],d.by_net,pcb),['BUS'])
        pair=dict(item,obj2=via,obj2Type='Via')
        self.assertEqual(planning.affected([pair],d.by_net,pcb),sorted({'BUS',body['netName']}))
        for errors in ([dict(item,obj1='stale')],[dict(item,obj1Type='Via')],
                       [item,dict(errorType='unknown')],[item,dict(nets=['unknown'])]):
            with self.subTest(errors=errors),self.assertRaises(ValueError):
                planning.affected(errors,d.by_net,pcb)

    def test_p6_stage_and_stale_binding(self):
        from reda.model import stage_tools
        from reda.ops.workspace import EngineeringSnapshot, SnapshotChanged
        index=EngineeringSnapshot(self.project)
        f=self.project/'board-constraints.json'
        store(f,self.spec)
        args=dict(board_file=self.file.relative_to(self.project).as_posix(),constraints=f.name)
        result=stage_tools.execute(self.project,'P6','pcb_quality',args,snapshot=index)
        self.assertEqual(len(result['plan_id']),64)
        self.assertNotIn('geometry',result)
        self.assertNotIn('pcb_build',stage_tools.catalog('P8',self.project)['tools'])
        store(f,dict(self.spec,rounds=1))
        with self.assertRaises(SnapshotChanged):index.validate()

    def test_collinear_copper_union_and_boundary_masks(self):
        grid=Grid(24,23,{},[])
        a,b,c,e,f=[grid.node((x,5)) for x in (1,3,5,7,9)]
        self.assertEqual(list(merge(grid,[(b,a),(c,b),(e,b),(e,f),(a,b)])),[(a,f)])
        idx=grid._indices(0,0,.8)
        self.assertTrue(all(i>=0 and i%grid.cols<=8 and i<grid.plane for i in idx))
        across=grid._indices(grid.node((0,4)),grid.node((24,4)),.8)
        self.assertTrue(all(32<=grid.xy(i)[1]<=48 for i in across))
        self.assertNotIn(grid.node((24,3.1)),across)
        grid.mask('BUS',.16,{})
        self.assertTrue(grid.blocked[0])


@unittest.skipUnless(PCB,'install requirements-pcb.txt')
class SyncedMp4(unittest.TestCase):
    def test_real_synchronized_input_and_network_rework(self):
        self.enterContext(patch.dict(os.environ,REDA_CONFIG_HOME=self.enterContext(TemporaryDirectory())))
        folder=Path(self.enterContext(TemporaryDirectory())).resolve()
        init(folder)
        src,=(ROOT/'projects/MP4-FM-R1/engineering').glob('G-*/*.eprj3')
        source='engineering/'+src.stem+'/'+src.name
        shutil.copytree(src.parent,(folder/source).parent)
        spec=load_json(ROOT/'projects/MP4-FM-AJ/board-constraints.json')
        digest=hardware_ir.read(folder,source)['snapshot']
        d,p,choice=planning.plan(folder,source,digest,dict(autoboard=spec))
        self.assertTrue(choice,p['versions'])
        q=p['result']
        self.assertEqual([q[k] for k in ('parts','pads','net_count','nc','npth','decoupling')],[67,217,46,15,9,21])
        self.assertLessEqual(q['max_decoupling_mm'],3)
        self.assertGreaterEqual(q['minimum_clearance_mm'],.18)
        self.assertTrue(any(t['retained'] for t in p['iterations']))
        self.assertEqual(q['classes']['rf']['vias'],0)
        self.assertEqual(q['classes']['clock']['vias'],0)
        from reda.model.board_tools import summarize
        summary=summarize(p)
        self.assertEqual(summary['passed_candidates']+summary['failed_candidates'],5)
        self.assertEqual(summary['selection'],f"全部 5 套中的第 {p['variant']+1} 套")
        self.assertEqual(summary['selected_routing_rounds']['completed_by_round'][-1],46)
        repaired,log=planning.repair(d,choice,[{'primitives':[dict(netName='MOSI')]}],1)
        self.assertEqual(log['retained'],45)
        for n,row in choice['routing']['routes'].items():
            if n!='MOSI':self.assertEqual(row,repaired['routing']['routes'][n])
        root=folder/'inspect'
        root.mkdir()
        path=materialize(d,source,root/src.stem,**choice)
        self.assertEqual(fingerprint(hardware_ir.inventory(path.parent)),p['preview_snapshot'])
        self.assertFalse((path.parent/'actual.json').exists())
        self.assertFalse((path.parent/'report.json').exists())
        manifest=load_json(path)
        bad=deepcopy(manifest)
        next(iter(bad['profile']['schematics'].values()))['board']='mismatched'
        store(path,bad)
        with self.assertRaisesRegex(ValueError,'归属'):
            native_review.readback(d,path,choice['layout'],poured=False)
        store(path,manifest)
        with self.assertRaisesRegex(ValueError,'完整的重铺铜'):
            native_review.readback(d,path,choice['layout'],poured=True)
        self.assertEqual(hardware_ir.read(folder,source)['snapshot'],digest)
