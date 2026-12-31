"""Local fixtures only. Never invoke a native program or query a device service."""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from reda.core.jsonio import load_json
from reda.hardware_ir.document import Document
from reda.hardware_ir.layout import units
from reda.ops import evidence
from reda.schematic import audit, layout, native, review, semantics, workflow

ROOT = Path(__file__).resolve().parents[2]
DIVIDER = ROOT/'examples/native-divider'
PROJECT = ROOT/'projects/INV48-CN'
SAVED = PROJECT/'engineering/G-e166b84aefe64698'


def component(net, name='1', **extra):
    return dict(pins={'1':net}, pin_names={'1':name}, group='main', **extra)


def fixture():
    c = {r:component('DATA') for r in ('U1','U2','U3')}
    ir = dict(components=c,nets={'DATA':['U1.1','U2.1','U3.1']})
    geom, boxes = {}, {}
    for ref,x,y,side in [('U1',0,0,'right'),('U2',200,0,'left'),('U3',100,100,'bottom')]:
        geom[ref] = dict(primitiveId=ref,pins=[dict(pinNumber='1',pinId='p',pinName='1',x=x,y=y,side=side)])
        dx,dy = layout.DIR[side]
        boxes[ref] = [x-dx*10-10,y-dy*10-10,x-dx*10+10,y-dy*10+10]
    return ir,geom,boxes


def devices(ir):
    return {c['chosen']['code']:dict(c['chosen'],device='dev',symbol='sym',footprint='fp',library='lib',
            box=dict(minX=-20,minY=-10,maxX=20,maxY=10)) for c in ir['components'].values()}


class Semantics(unittest.TestCase):
    def test_input_path_anchor_and_immutable_position(self):
        design = load_json(DIVIDER/'design.json')
        design['schematic'] = dict(symbols=dict(R1=dict(role='input',locked=True,x=150.5,y=980),
                                               R2=dict(role='feedback',anchor='R1')))
        ir = semantics.compile_design(design,DIVIDER)
        rows,boxes = layout.place(ir,['R2','R1'],devices(ir))
        self.assertEqual(rows[1][2:4],[150.5,980])
        self.assertEqual([n % 10 for n in rows[0][2:4]],[0,0])
        self.assertLess(boxes['R2'][3],boxes['R1'][1])
        ir['components']['R2'].update(locked=True,x=151,y=980)
        with self.assertRaisesRegex(ValueError,'锁定'):
            layout.place(ir,['R1','R2'],devices(ir))

    def test_roles_flow_and_read_order(self):
        ir = dict(components=dict(U1=dict(group='main',pins={'1':'VIN','2':'S','3':'ADJ'},
                                     pin_names={'1':'VIN','2':'OUT','3':'FB'}),
                                  U2=component('S','IN'),R1=component('ADJ'),
                                  C1=dict(group='main',pins={'1':'VIN','2':'GND'},pin_names={'1':'1','2':'2'})),
                  nets=dict(S=['U2.1','U1.2'],VIN=['C1.1','U1.1'],GND=['C1.2'],ADJ=['R1.1','U1.3']))
        roles,owners,edges = semantics.topology(ir)
        self.assertEqual((roles['R1'],roles['C1']),('feedback','decoupling'))
        self.assertEqual(owners,{'R1':'U1','C1':'U1'})
        self.assertIn(('U1','U2'),edges)
        refs, = layout.groups(ir)
        self.assertLess(refs.index('U1'),refs.index('U2'))
        self.assertEqual(sorted(['D10','D2','D1'],key=semantics.natural),['D1','D2','D10'])

    def test_scope_and_no_self_approval(self):
        ir,intent,_ = workflow.load_inputs(DIVIDER)
        ports = semantics.port_index(ir,layout.groups(ir))
        self.assertEqual([p['page'] for p in ports['MID']['pages']],[1,2])
        self.assertEqual(review.freeze(ir,intent)['classes']['MID'],['R1.2','R2.1','R3.2','R4.1'])
        ir['net_rules'] = dict(MID=dict(scope='page'))
        with self.assertRaisesRegex(ValueError,'跨页重名'):
            semantics.port_index(ir,layout.groups(ir))
        with patch.object(native,'seed') as seed, self.assertRaisesRegex(ValueError,'独立'):
            workflow.render(None,None,ir,dict(intent,**{'R2.1':'GND'}),False,False)
        seed.assert_not_called()

    def test_wrong_pin_or_omitted_nc_on_export(self):
        ir = load_json(SAVED/'physical-ir.json')
        intent = load_json(PROJECT/'engineering-intent.json')
        data = load_json(SAVED/'actual.json')
        self.assertEqual(len(audit.verify_net(ir,data,intent,[])),len(ir['components']))
        ref,n = next(k.split('.') for k,v in intent.items() if not v)
        pins = next(c['pinInfoMap'] for c in data['components'].values() if c['props']['Designator']==ref)
        pins[n]['number']='9999'
        with self.assertRaisesRegex(ValueError,'物理引脚'):
            audit.verify_net(ir,data,intent,[])
        del pins[n]
        with self.assertRaisesRegex(ValueError,'网表差异'):
            audit.verify_net(ir,data,intent,[])


class Routes(unittest.TestCase):
    def test_library_aliases_are_bound_to_kind_and_library(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        def write(name,source):
            file = folder/name
            file.write_text('{"type":"DOCHEAD"}||{"docType":"DEVICE","uuid":"local"}|\n'
                            '{"type":"META"}||'+json.dumps(dict(source=source))+'|\n',encoding='utf8')
            return file
        a = write('sheet.esch2','device|lib')
        b = write('other.esch2','device|elsewhere')
        mapping = audit.library_sources([a])
        actual = dict(device='device',footprint='device',library='lib')
        self.assertTrue(audit._identity(mapping,'Device','local',actual))
        self.assertFalse(audit._identity(mapping,'Footprint','local',actual))
        self.assertFalse(audit._identity(mapping,'Device','other',actual))
        self.assertFalse(audit._identity(mapping,'Device','local',dict(actual,library='other')))
        with self.assertRaisesRegex(ValueError,'来源冲突'):
            audit.library_sources([a,b])

    def test_source_pairs_reserve_the_native_name(self):
        ir,geometry,boxes = fixture()
        for table in (ir['components'],geometry,boxes):
            del table['U3']
        ir['nets']['DATA'] = ['U1.1','U2.1']
        routes,nc = layout.route(ir,geometry,boxes,native_labels=True)
        self.assertTrue(all(row[2] for row in routes))
        review.planned(ir,{'U1.1':'DATA','U2.1':'DATA'},geometry,boxes,routes,nc,
                       semantics.port_index(ir,[list(geometry)]))

    def test_drc_warning_keeps_designators_instead_of_internal_identifiers(self):
        items = [dict(name=f'C{i}($2I{i})',primitiveId='a'*64) for i in range(1,13)]
        summary = audit._drc_summary([dict(type='warn',rule='ATTRMATCHCODE',primitives=items)])
        self.assertIn('ATTRMATCHCODE',summary)
        self.assertIn('C12',summary)
        self.assertNotIn('primitiveId',summary)

    def test_three_terminal_trunk_is_split_at_junction(self):
        ir,geom,boxes = fixture()
        paths,nc = layout.route(ir,geom,boxes)
        intent = {'U1.1':'DATA','U2.1':'DATA','U3.1':'DATA'}
        ports = semantics.port_index(ir,[list(geom)])
        result = review.planned(ir,intent,geom,boxes,paths,nc,ports)
        self.assertEqual((result['junctions'],result['labels'],result['islands']),(1,0,{'DATA':1}))
        with self.assertRaises(ValueError):
            review.planned(ir,intent,geom,boxes,paths[:-1],nc,ports)
        retry,nc = layout.route(ir,geom,boxes,True)
        alt = review.planned(ir,intent,geom,boxes,retry,nc,ports)
        self.assertEqual(alt['labels'],3)
        retry[0][2]=False
        with self.assertRaises(ValueError):
            review.planned(ir,intent,geom,boxes,retry,nc,ports)

    def test_far_branch_keeps_local_conductor(self):
        ir,geom,boxes = fixture()
        geom['U3']['pins'][0]['x']=1100
        boxes['U3']=[1090,100,1110,120]
        paths,nc = layout.route(ir,geom,boxes)
        self.assertEqual(len(paths),2)
        self.assertTrue(all(p[2] for p in paths))
        review.planned(ir,{'U1.1':'DATA','U2.1':'DATA','U3.1':'DATA'},geom,boxes,paths,nc,
                       semantics.port_index(ir,[list(geom)]))

    def test_four_end_trunk_leaves_space_for_native_midpoint_labels(self):
        ir,_,_ = workflow.load_inputs(DIVIDER)
        ir['nets'] = {'MID':['R1.2','R2.1','R3.2','R4.1']}
        geom, boxes = {}, {}
        for i in range(4):
            ref = 'R'+str(i+1)
            x,y = (400 if i%2 else 200),1000-100*i
            num,dx,side = ('1',-20,'left') if i%2 else ('2',20,'right')
            ir['components'][ref]['pins'] = {num:'MID'}
            geom[ref] = dict(pins=[dict(x=x+dx,y=y,pinNumber=num,pinName=num,side=side)])
            boxes[ref] = [x-20,y-10,x+20,y+10]
        paths,_ = layout.route(ir,geom,boxes)
        self.assertEqual(len(paths),7)
        for net,line,visible in paths:
            a,b = line[:2]
            rect = layout.label_box([(x+y)/2 for x,y in zip(a,b)],net)
            self.assertFalse(any(layout.intersects(rect[:2],rect[2:],box) for box in boxes.values()))

    def test_fake_crossing_and_isolated_domains(self):
        pins = {'A.1':(0,0),'B.1':(50,0),'C.1':(25,-10),'D.1':(25,20)}
        intent = {'A.1':'AGND','B.1':'AGND','C.1':'ISO_GND','D.1':'ISO_GND'}
        tracks = [('AGND',(0,0),(50,0)),('ISO_GND',(25,-10),(25,20))]
        with self.assertRaisesRegex(ValueError,'假交点'):
            review.check_page(intent,pins,[],tracks,[])
        with self.assertRaisesRegex(ValueError,'假交点'):
            review.check_page(dict.fromkeys(pins,'AGND'),pins,[],[('AGND',a,b) for n,a,b in tracks],[])
        ir,geom,boxes = fixture()
        ir['components']['U1']['pins']['1']='AGND'
        ir['components']['U2']['pins']['1']='ISO_GND'
        ir['nets']={'AGND':['U1.1'],'ISO_GND':['U2.1'],'DATA':['U3.1']}
        paths,_ = layout.route(ir,geom,boxes)
        self.assertEqual({n for n,_,visible in paths if visible},set(ir['nets']))

    def test_text_obstruction_open_pin_and_budget(self):
        pins = {'A.1':(0,0),'B.1':(10,0),'C.1':(0,5)}
        intent = {'A.1':'A','B.1':'A','C.1':''}
        lines = [('A',(0,0),(10,0))]
        with self.assertRaisesRegex(ValueError,'未接'):
            review.check_page(intent,pins,[],lines,[])
        with self.assertRaisesRegex(ValueError,'遮挡'):
            review.check_page(intent,pins,['C.1'],lines,[('A',(1,0))],boxes={'Z':[2,3,7,10]})
        with self.assertRaisesRegex(ValueError,'预算'):
            review.check_page(intent,pins,['C.1'],lines*2049,[])
        with self.assertRaisesRegex(ValueError,'标签'):
            review.check_page(intent,pins,['C.1'],lines,[],['A'])


class DiskReview(unittest.TestCase):
    def test_reopen_from_real_symbol_records_without_a_gui(self):
        ir = load_json(SAVED/'physical-ir.json')
        report = load_json(SAVED/'report.json')
        intent = load_json(PROJECT/'engineering-intent.json')
        index = semantics.port_index(ir,report['pages'])
        path = SAVED/'sch/Schematic1/P5_4.esch2'
        refs = report['pages'][3]
        # Old 30-unit exits on a row of vertical pins leave overlapping labels.
        with self.assertRaisesRegex(ValueError,'标签遮挡 PRI1'):
            review.readback(path,ir,intent,refs,index,report['devices'])
        changed = deepcopy(ir)
        changed['components'][refs[0]].update(locked=True,x=5555,y=5555)
        with self.assertRaisesRegex(ValueError,'锁定'):
            review.readback(path,changed,intent,refs,index,report['devices'])

    def test_reopened_page_is_checked_against_expected_endpoints(self):
        ir = dict(components={'R1':component('A',chosen={'code':'C1'}),
                              'R2':component('A',chosen={'code':'C1'})},nets={'A':['R1.1','R2.1']})
        intent = {'R1.1':'A','R2.1':'A'}
        records = []
        def row(tag,ident,**body):
            records.append(json.dumps(dict(type=tag,id=ident))+'||'+json.dumps(body)+'|')
        row('DOCHEAD','s',docType='SYMBOL',uuid='sym')
        row('PIN','p',partId='R.1',x=0,y=0,rotation=0)
        row('PIN','q',partId='R.2',x=0,y=0,rotation=180)
        row('ATTR','b',key='Pin Number',parentId='q',value='1')
        row('ATTR','a',key='Pin Number',parentId='p',value='1')
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            manifest = native.seed(folder)
            page = folder/'sch/Schematic1/P5.esch2'
            records.append(page.read_text(encoding='utf8').strip())
            for ref,x in [('R1',0),('R2',100)]:
                row('COMPONENT',ref,partId='R.1' if x else 'R.2',x=x,y=0)
                row('ATTR',ref+'s',key='Symbol',parentId=ref,value='sym')
                row('ATTR',ref+'d',key='Designator',parentId=ref,value=ref)
            row('WIRE','w')
            row('ATTR','net',key='NET',parentId='w',value='A',valueVisible=False)
            row('LINE','l',lineGroup='w',startX=0,startY=0,endX=100,endY=0)
            text = '\n'.join(records)+'\n'
            page.write_text(text,encoding='utf8')
            report = dict(pages=[['R1','R2']],devices={'C1':dict(box=dict(minX=-10,minY=-10,maxX=10,maxY=10))})
            result = review.review(folder,ir,intent,report)
            self.assertEqual(result['blind_review'],'PENDING')
            self.assertTrue(manifest.exists())
            page.write_text(text.replace('"rotation": 180','"rotation": 0'),encoding='utf8')
            with self.assertRaisesRegex(ValueError,'反向出线'):
                review.review(folder,ir,intent,report)
            page.write_text(text.replace('"endX": 100','"endX": 80'),encoding='utf8')
            with self.assertRaisesRegex(ValueError,'漏接'):
                review.review(folder,ir,intent,report)


    def test_replan_from_saved_library_with_independent_intent(self):
        ir = load_json(SAVED/'physical-ir.json')
        library = load_json(SAVED/'report.json')['devices']
        intent = load_json(PROJECT/'engineering-intent.json')
        rows = {}
        for path in (SAVED/'sch').rglob('*.esch2'):
            doc = Document(path.read_bytes(),'SCH_PAGE')
            page, = evidence.parse(path)
            for part,_,_,points in units(path,doc,page):
                rows[part['ref']] = points
        for retry in (False,True):
            pages = layout.groups(ir,12 if retry else 20)
            ports = semantics.port_index(ir,pages)
            stats = []
            for refs in pages:
                parts,boxes = layout.place(ir,refs,library,220 if retry else 120)
                self.assertFalse([r for r,_,x,y,_ in parts if x%10 or y%10])
                geom = {}
                for ref,_,x,y,_ in parts:
                    pins = []
                    for key,dx,dy,u,v in rows[ref]:
                        n = key.split('.')[1]
                        side = next(k for k,d in layout.DIR.items() if d==(u,v))
                        pins.append(dict(x=x+dx,y=y+dy,side=side,pinNumber=n,pinId=n,
                                         pinName=ir['components'][ref]['pin_names'][n]))
                    geom[ref] = dict(primitiveId=ref,pins=pins)
                routes,nc = layout.route(ir,geom,boxes,retry)
                # The saved symbols include pins offset by five from their origins.
                self.assertFalse([p for _,line,_ in routes for p in line if any(n%5 for n in p)])
                stats.append(review.planned(ir,intent,geom,boxes,routes,nc,ports))
            self.assertEqual(sum(s['pins'] for s in stats),len(intent))
            self.assertEqual(sum(s['nc'] for s in stats),sum(not n for n in intent.values()))
            if not retry:
                self.assertGreater(sum(s['junctions'] for s in stats),0)

    def test_canvas_persists_labels_before_reopen_and_rejects_bad_export(self):
        from contextlib import contextmanager
        ir,intent,_ = workflow.load_inputs(DIVIDER)
        events = []
        @contextmanager
        def offline(manifest, visible=False):
            events.append(('open',visible))
            def go(action, **args):
                events.append((action,args))
                if action=='devices':
                    return dict(missing={k:[] for k in ('library','source','export','pcb','canvas')},
                                board=True,devices=devices(ir))
                if action=='check_devices':
                    return dict(drc=[])
                if action=='place':
                    geom = {}
                    for ref,_,x,y,_ in args['parts']:
                        geom[ref] = dict(primitiveId=ref,pins=[
                            dict(pinId=n,pinName=n,pinNumber=n,x=x+dx,y=y,side=side)
                            for n,dx,side in [('1',-20,'left'),('2',20,'right')]])
                    return dict(geometry=geom)
                if action=='export':
                    return dict(enet=json.dumps({'components':{'wrong':dict(props={'Designator':'R1'},
                                pinInfoMap={'1':dict(net='GND')})}}),drc=[])
                if action not in ('wire','frame'):
                    self.fail(action)
                return {}
            yield go
            events.append(('close',visible))
        with tempfile.TemporaryDirectory() as tmp, patch.object(native,'editor',offline):
            root = Path(tmp)
            (root/'.pipeline').mkdir()
            with self.assertRaisesRegex(ValueError,'网表差异'):
                workflow.render(root,root/'G',ir,intent,True,False)
        self.assertEqual([v for action,v in events if action=='open'],[True,False,False])
        batches = [kwargs['labels'] for action,kwargs in events if action=='wire' and 'labels' in kwargs]
        self.assertEqual(len(batches),2)
        for labels in batches:
            self.assertCountEqual([n for n,pt in labels],['VIN','MID','GND'])
        self.assertEqual(events[-1][0],'export')
