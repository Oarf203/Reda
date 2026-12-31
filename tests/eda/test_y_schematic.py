"""Y-08. Offline native workflow with two synthetic persisted sheets, no editor."""
from contextlib import contextmanager
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from reda.core.jsonio import load_json, store
from reda.hardware_ir import inventory
from reda.schematic import audit, layout, native, reflow, review, semantics, tools, workflow


DIVIDER = Path(__file__).resolve().parents[2]/'examples/native-divider'


def design():
    data = load_json(DIVIDER/'design.json')
    data['schematic'] = dict(reflow=['R3'], nets={n:dict(scope='project') for n in ('VIN','MID','GND')},
                             symbols=dict(R1=dict(x=120.5,y=850), R2=dict(x=350.5,y=850),
                                          R3=dict(x=900,y=850), R4=dict(x=350,y=970,locked=True)))
    return data


def export(ir, intent):
    components = {}
    for ref,c in ir['components'].items():
        part = c['chosen']
        props = {'Designator':ref, 'Footprint':'fp', 'FootprintName':'fp', 'Device':'dev',
                 'Symbol':'sym', 'Unique ID':ref, 'Supplier Part':part['code'],
                 'Manufacturer Part':part['mpn'], 'Supplier Footprint':part['package']}
        components[ref] = dict(props=props, pinInfoMap={n:dict(net=intent[ref+'.'+n], name=n)
                                                      for n in ('1','2')})
    return dict(components=components)


def save_sheet(path, parts, routes):
    records = []

    def record(kind, ident, **body):
        records.append(json.dumps(dict(type=kind,id=ident))+'||'+json.dumps(body)+'|')

    record('DOCHEAD','s',docType='SYMBOL',uuid='sym')
    for n,dx,angle in [('1',-20,0),('2',20,180)]:
        record('PIN','p'+n,partId='R',x=dx,y=0,rotation=angle)
        record('ATTR','a'+n,key='Pin Number',parentId='p'+n,value=n)
    records.append(path.read_text(encoding='utf8').strip())
    for ref,_,x,y,_ in parts:
        record('COMPONENT',ref,partId='R',x=x,y=y)
        record('ATTR',ref+'s',key='Symbol',parentId=ref,value='sym')
        record('ATTR',ref+'d',key='Designator',parentId=ref,value=ref)
    for i,(net,line,visible) in enumerate(routes):
        key = 'w'+str(i)
        record('WIRE',key)
        record('ATTR',key+'n',key='NET',parentId=key,value=net,valueVisible=visible,
               x=line[1][0],y=line[1][1])
        for j,(a,b) in enumerate(zip(line,line[1:])):
            record('LINE',key+'l'+str(j),lineGroup=key,startX=a[0],startY=a[1],endX=b[0],endY=b[1])
    path.write_text('\n'.join(records)+'\n',encoding='utf8')


class Reflow(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.pointer = self.root/workflow.POINTER
        self.ir = semantics.compile_design(design(), self.root)
        self.intent = load_json(DIVIDER/'intent.json')
        self.pages = layout.groups(self.ir)

    def test_legacy_and_scope_fail_closed_before_editor(self):
        old,intent,_ = workflow.load_inputs(DIVIDER)
        self.assertNotIn('reflow',old)
        self.assertEqual(semantics.port_index(old,self.pages)['MID']['scope'],'project')
        for refs in ([], ['R1','R1'], ['R9'], [None], 'R1', True):
            data = design()
            data['schematic']['reflow'] = refs
            with self.subTest(refs=refs), self.assertRaises(ValueError):
                semantics.compile_design(data,self.root)
        with patch.object(native,'seed') as seed:
            for scope in ('auto','page','unknown',None):
                self.ir['net_rules']['MID']['scope'] = scope
                with self.subTest(scope=scope), self.assertRaisesRegex(ValueError,'作用域|跨页'):
                    workflow.render(self.root,self.root/'G',self.ir,intent,False,False)
            seed.assert_not_called()

    def test_local_and_full_fallback_are_immutable(self):
        before = deepcopy(self.ir)
        local,trace = reflow.prepare(self.ir,self.pages,self.pointer)
        self.assertEqual(trace['affected'],['R3','R4'])
        self.assertEqual(trace['fixed'],dict(R1=[120.5,850],R2=[350.5,850],R4=[350,970]))
        self.assertNotIn('x',local['components']['R3'])
        self.assertEqual(self.ir,before)
        self.assertEqual(reflow.prepare(self.ir,self.pages,self.pointer,True)[1]['mode'],'full')
        del self.ir['components']['R2']['x']
        ir,trace = reflow.prepare(self.ir,self.pages,self.pointer)
        self.assertIs(ir,self.ir)
        self.assertEqual(trace['mode'],'full')
        self.assertIn('R2',trace['fallback'])

    def test_prepare_design_preview_and_unmodified_old_entry(self):
        (self.root/'.pipeline').mkdir()
        result = tools.execute(self.root,'prepare_design',dict(data=json.dumps(design())))
        self.assertEqual(result['reflow']['affected'],['R3','R4'])
        self.assertEqual(set(result['ports']),{'MID','GND','VIN'})
        self.assertEqual([row['page'] for row in result['ports']['MID']['pages']],[1,2])
        self.assertEqual(load_json(self.root/'design.json'),design())
        old = tools.execute(self.root,'prepare_design',
                            dict(data=(DIVIDER/'design.json').read_text(encoding='utf8'),
                                 previous=result['revision']))
        self.assertNotIn('reflow',old)
        self.assertNotIn('ports',old)

    def test_flat_sheet_repositions_only_target_near_fixed_peer(self):
        data = design()
        data['parts'] = data['modules']['divider']['parts']
        del data['instances']
        data['parts']['R1']['nets']['1'] = 'RETURN'
        data['parts']['R2']['nets']['2'] = 'RETURN'
        data['schematic'] = dict(reflow=['R1'],symbols=dict(R2=dict(x=1300.5,y=820)))
        ir = semantics.compile_design(data,self.root)
        pages = layout.groups(ir)
        local,trace = reflow.prepare(ir,pages,self.pointer)
        self.assertEqual(trace['affected'],['R1'])
        part = ir['components']['R1']['chosen']
        library = {part['code']:dict(part,device='dev',symbol='sym',footprint='fp',
                   library='lib',box=dict(minX=-20,minY=-10,maxX=20,maxY=10))}
        rows,_ = layout.place(local,pages[0],library,local=True)
        xy = {r:(x,y) for r,_,x,y,_ in rows}
        self.assertEqual(xy['R2'],(1300.5,820))
        self.assertLess(layout.distance(xy['R1'],xy['R2']),300)

    def test_previous_page_coordinates_and_changed_dependencies(self):
        old,_,_ = workflow.load_inputs(DIVIDER)
        name = 'G-0123456789abcdef'
        base = self.root/'engineering'/name
        base.mkdir(parents=True)
        rows = [dict(positions={r:[100+200*i,970] for i,r in enumerate(page)}) for page in self.pages]
        store(base/'physical-ir.json',old)
        store(base/'report.json',dict(pages=self.pages,drawing=dict(readback=rows)))
        store(self.pointer,dict(files=inventory(base),name=name))
        data = design()
        del data['schematic']['symbols']
        ir = semantics.compile_design(data,self.root)
        local,trace = reflow.prepare(ir,self.pages,self.pointer)
        self.assertEqual(trace['fixed'],rows[0]['positions'])
        self.assertTrue(local['components']['R2']['locked'])
        # A changed rule on an unlisted page expands the affected set.
        ir['net_rules']['MID']['drivers'] = ['R1.2']
        self.assertEqual(reflow.prepare(ir,self.pages,self.pointer)[1]['affected'],['R1','R2','R3','R4'])
        store(base/'report.json',dict(pages=self.pages,drawing=dict(readback=rows),edited=True))
        self.assertEqual(reflow.prepare(ir,self.pages,self.pointer)[1]['mode'],'full')

    def test_short_path_or_visible_labels_and_nc(self):
        ir = dict(components={r:dict(pins={'1':'SIG'},pin_names={'1':'P'},group='main')
                              for r in ('U1','U2')}, nets={'SIG':['U1.1','U2.1']})
        ir['components']['U1'].update(pins={'1':'SIG','2':''},pin_names={'1':'P','2':'NC'})
        intent = {'U1.1':'SIG','U2.1':'SIG','U1.2':''}
        index = semantics.port_index(ir,[['U1','U2']])
        for end in (200,460):
            geometry = {r:dict(primitiveId=r,pins=[dict(pinNumber='1',pinId='1',pinName='P',
                                                         x=x,y=0,side=side)])
                        for r,x,side in [('U1',0,'right'),('U2',end,'left')]}
            geometry['U1']['pins'].append(dict(pinNumber='2',pinId='2',pinName='NC',x=-20,y=0,side='left'))
            boxes = {'U1':[-20,-10,0,10],'U2':[end,-10,end+20,10]}
            legacy,_ = layout.route(ir,geometry,boxes)
            self.assertEqual(len(legacy),1)
            routes,nc = layout.route(ir,geometry,boxes,prefer_short=True)
            stats = review.planned(ir,intent,geometry,boxes,routes,nc,index)
            self.assertEqual((stats['pins'],stats['nc'],stats['labels']),(3,1,0 if end==200 else 2))
            with self.assertRaisesRegex(ValueError,'未接'):
                review.planned(ir,intent,geometry,boxes,routes,[],index)

    def test_all_export_pins_including_unaffected_module(self):
        for replacement in ('RENAMED','','MID',None):
            data = export(self.ir,self.intent)
            pins = data['components']['R1']['pinInfoMap']
            if replacement is None:
                del pins['1']
            else:
                pins['1']['net'] = replacement
            with self.subTest(net=replacement), self.assertRaisesRegex(ValueError,'网表差异.*R1.1'):
                audit.verify_net(self.ir,data,self.intent,[])

    def test_render_prioritizes_changed_page_and_reopens_both(self):
        folder = self.root/'G'
        (self.root/'.pipeline').mkdir()
        placed = {}
        ir, intent = self.ir,self.intent
        library = {c['chosen']['code']:dict(c['chosen'],device='dev',symbol='sym',footprint='fp',
                    library='lib',box=dict(minX=-20,minY=-10,maxX=20,maxY=10))
                   for c in ir['components'].values()}

        @contextmanager
        def offline(manifest, visible=False):
            def go(action,page=0,**args):
                if action=='devices':
                    return dict(missing={k:[] for k in ('library','source','export','pcb')},
                                board=True,devices=library)
                if action=='check_devices':
                    return dict(drc=[])
                if action=='place':
                    placed[page] = args['parts']
                    geom = {r:dict(primitiveId=r,pins=[dict(pinId=n,pinName=n,pinNumber=n,
                            x=x+dx,y=y,side=side) for n,dx,side in [('1',-20,'left'),('2',20,'right')]])
                            for r,_,x,y,_ in placed[page]}
                    return dict(geometry=geom)
                if action=='wire':
                    path = folder/'sch/Schematic1'/('P5_2.esch2' if page else 'P5.esch2')
                    save_sheet(path,placed[page],args['routes'])
                    return {}
                if action=='export':
                    return dict(enet=json.dumps(export(ir,intent)),drc=[])
                if action=='sync':
                    return dict(refs=list(ir['components']))
                self.fail(action)
            yield go

        # Exercise the real rendering, ENET check and persisted page review.
        # PCB import/validation requires a native installation.
        with patch.object(native,'editor',offline), patch.object(workflow.driver,'validate'), \
                patch.object(audit,'audit') as pcb:
            workflow.render(self.root,folder,ir,intent,False,False)
            pcb.assert_called_once()
        self.assertEqual(list(placed),[1,0])
        report = load_json(folder/'report.json')
        drawing = review.review(folder,ir,intent,report)
        self.assertEqual(drawing,report['drawing'])
        self.assertEqual(drawing['moved'],['R3'])
        self.assertEqual(sum(p['pins'] for p in drawing['readback']),8)
        for row in drawing['readback']:
            self.assertEqual(set(row['ports']),{'VIN','MID','GND'})
            self.assertEqual(len(row['ports']['MID']),1)
        manifest = folder/'G.eprj3'
        config = load_json(manifest)
        settings = config['config']['settings']['UNIVERSAL']['data']
        for enabled in (False, None):
            settings['netLabelCrossPageConnection'] = enabled
            store(manifest,config)
            with self.assertRaisesRegex(ValueError,'跨页标签作用域'):
                review.review(folder,ir,intent,report)
        settings['netLabelCrossPageConnection'] = True
        store(manifest,config)
        path = folder/'sch/Schematic1/P5.esch2'
        text = path.read_text(encoding='utf8')
        for changed in (text.replace('"VIN"','"RENAMED"'), text.replace('"VIN"','"GND"'),
                        text.replace('"valueVisible": true','"valueVisible": false'),
                        '\n'.join(s for s in text.splitlines() if '"type": "LINE"' not in s)):
            path.write_text(changed,encoding='utf8')
            with self.assertRaises(ValueError):
                review.review(folder,ir,intent,report)
        path.write_text(text,encoding='utf8')
        report['reflow']['fixed']['R1'][0] += 1
        with self.assertRaisesRegex(ValueError,'保留坐标'):
            review.review(folder,ir,intent,report)
