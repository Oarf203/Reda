"""Y-08 archive entry. Synthetic folder projects only, no editor or real boards."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from reda.core.jsonio import load_json, store
from reda.hardware_ir import edit, inventory, read, service
from reda.hardware_ir.document import Document
from reda.ops.schematic_generation import Document as Records
from reda.pipeline import stages


class LocalSheets(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name).resolve()
        self.enterContext(patch.dict(os.environ,REDA_CONFIG_HOME=str(home/'cfg'),REDA_PROJECTS=str(home)))
        self.project = home/'demo'
        stages.init(self.project)
        self.source = 'engineering/test/test.eprj3'
        self.manifest = self.project/self.source
        self.folder = self.manifest.parent
        self.folder.mkdir(parents=True)
        self.groups = dict(reflow=['R1','R2'],nets={n:dict(scope='project') for n in ('VIN','GND')})
        self.build()

    def build(self, nc=False, locked=True, single=False):
        settings = dict(UNIVERSAL=dict(data=dict(netLabelCrossPageConnection=True)))
        profile = dict(schematics={'sch':{}},sheets={k:dict(schematic_uuid='sch') for k in ('a','b')})
        store(self.manifest,dict(format='folder',profile=profile,config=dict(settings=settings)))
        parts = {}
        board = Records()
        board.begin('PCB','pcb',dict(title='PCB'))
        sheets = {'a':[('R1',120,400,'VIN','MID'),('R2',690,400,'MID','' if nc else 'GND'),
                       ('R5',900,520,'VIN','GND')],
                  'b':[('R3',120,400,'VIN','OUT'),('R4',650,400,'OUT','GND')]}
        if single:
            del sheets['b']
            del profile['sheets']['b']
            (self.folder/'b.esch2').unlink(missing_ok=True)
            store(self.manifest,dict(format='folder',profile=profile))
        for page,items in sheets.items():
            doc = Records()
            doc.begin('SYMBOL','sym',dict(title='Resistor'))
            doc.put('PART',dict(BBOX=[-10,-4,10,4]),'R')
            for n,dx,angle in [('1',-20,0),('2',20,180)]:
                doc.put('PIN',dict(partId='R',x=dx,y=0,rotation=angle),'p'+n)
                doc.attr('p'+n,'Pin Number',n)
            doc.begin('SCH_PAGE',page,dict(schematic='sch',title=page))
            for ref,x,y,left,right in items:
                props = {'Designator':ref,'Unique ID':'id'+ref,'Device':'resistor','Value':'10k'}
                parts[ref] = dict(props=props,pinInfoMap={'1':dict(net=left),'2':dict(net=right)})
                board.put('COMPONENT',dict(x=50*len(parts),y=0,angle=0,layerId=1),ref)
                doc.put('COMPONENT',dict(x=x,y=y,partId='R',locked=locked and ref=='R5'),ref)
                doc.attr(ref,'Symbol','sym')
                for key,value in props.items():
                    board.attr(ref,key,value)
                    if key=='Designator':
                        doc.put('ATTR',dict(parentId=ref,key=key,value=value,x=x,y=y+30),ref+'-text')
                    else:
                        doc.attr(ref,key,value)
                for n,sign,net in [('1',-1,left),('2',1,right)]:
                    board.put('PAD_NET',dict(padNet=net),json.dumps(['PAD_NET',ref,n,'pad'+n]))
                    wire = ref+'w'+n
                    if not net:
                        doc.attr(ref+'-p'+n,'NO_CONNECT','yes',x+20*sign,y)
                        continue
                    doc.put('WIRE',dict(locked=False),wire)
                    doc.put('LINE',dict(lineGroup=wire,startX=x+20*sign,startY=y,
                                       endX=x+50*sign,endY=y),wire+'l')
                    doc.put('ATTR',dict(parentId=wire,key='NET',value=net,x=x+50*sign,
                                        y=y,valueVisible=True),wire+'n')
            (self.folder/(page+'.esch2')).write_text('\n'.join(doc.lines)+'\n',encoding='utf8')
        (self.folder/'test.epcb2').write_text('\n'.join(board.lines)+'\n',encoding='utf8')
        store(self.folder/'test.enet.json',dict(components=parts))

    def call(self, groups=None, plan_id=None, source=None):
        model = read(self.project,source or self.source)
        params = dict(source=model['source'],snapshot=model['snapshot'],
                      groups=self.groups if groups is None else groups)
        if plan_id is not None:
            return service.execute(self.project,'schematic_apply',dict(params,plan_id=plan_id))
        return service.execute(self.project,'schematic_plan',params)

    def test_two_pages_preserve_every_other_record_and_replay(self):
        initial = inventory(self.folder)
        plan = self.call()
        self.assertEqual(plan,self.call())
        self.assertEqual(initial,inventory(self.folder))
        self.assertFalse((self.project/'candidates').exists())
        self.assertFalse(plan['authorized'])
        self.assertEqual(plan['pins'],10)
        self.assertEqual(plan['reflow']['joined'],['MID'])
        self.assertEqual(plan['reflow']['fixed'],dict(R3=[120,400],R4=[650,400],R5=[900,520]))
        self.assertEqual(plan['ports']['GND'],dict(scope='project',pages={'a':[[350,400],[950,520]],
                                                                        'b':[[700,400]]}))
        saved = self.call(plan_id=plan['id'])
        self.assertFalse(saved['authorized'])
        self.assertEqual(saved['ports'],plan['ports'])
        self.assertEqual(saved['pins'],10)
        self.assertTrue(self.call(plan_id=plan['id'])['replayed'])
        root = (self.project/saved['source']).parent
        self.assertEqual(initial,inventory(self.folder))
        self.assertEqual({k for k,v in inventory(root).items() if initial[k]!=v},{'a.esch2'})
        before = (self.folder/'a.esch2').read_bytes()
        after = (root/'a.esch2').read_bytes()
        self.assertEqual([line for line in before.splitlines() if b'R5' in line],
                         [line for line in after.splitlines() if b'R5' in line])
        doc = Document(after,'SCH_PAGE')
        self.assertEqual(doc.get('COMPONENT','R2')['x'],300)
        self.assertEqual(doc.get('ATTR','R2-text')['x'],300)
        self.assertEqual(doc.get('LINE','R1w2l')['endX'],280)
        self.assertFalse(doc.get('ATTR','R1w2n')['valueVisible'])
        self.assertNotIn(('WIRE','R2w1'),doc.records)
        self.assertEqual(read(self.project,saved['source'])['nets'],read(self.project,self.source)['nets'])

    def test_singleton_preserves_peer_stub_and_moves_nc(self):
        self.build(nc=True)
        groups = dict(self.groups,reflow=['R2'])
        plan = self.call(groups)
        saved = self.call(groups,plan['id'])
        doc = Document((self.project/saved['source']).with_name('a.esch2').read_bytes(),'SCH_PAGE')
        self.assertEqual(plan['reflow']['joined'],[])
        self.assertEqual(doc.get('LINE','R1w2l')['endX'],170)
        self.assertEqual(doc.get('LINE','R2w1l')['startX'],280)
        self.assertEqual([a['x'] for _,a in doc.all('ATTR') if a['key']=='NO_CONNECT'],[320])
        self.assertEqual(saved['pins'],10)

    def test_one_page_without_global_scope_noop_and_existing_direct_line(self):
        self.build(single=True)
        groups = dict(reflow=['R1','R2'])
        plan = self.call(groups)
        self.assertEqual((plan['ports'],plan['pins']),({},6))
        saved = self.call(groups,plan['id'])
        with self.assertRaisesRegex(ValueError,'没有有效改动'):
            self.call(groups,source=saved['source'])
        # A separated but connected pair can be shortened without changing a fixed peer.
        path = (self.project/saved['source']).with_name('a.esch2')
        doc = Document(path.read_bytes(),'SCH_PAGE')
        doc.get('COMPONENT','R2')['x'] += 100
        doc.get('ATTR','R2-text')['x'] += 100
        doc.get('LINE','R1w2l')['endX'] += 100
        doc.get('LINE','R2w2l')['startX'] += 100
        doc.get('LINE','R2w2l')['endX'] += 100
        doc.get('ATTR','R2w2n')['x'] += 100
        path.write_bytes(doc.render())
        plan = self.call(dict(reflow=['R2']),source=saved['source'])
        self.assertEqual(plan['placements'][0]['x'],300)
        self.assertEqual(plan['reflow']['joined'],[])

    def test_reject_locked_target_or_wire_and_shared_branch(self):
        path = self.folder/'a.esch2'
        raw = path.read_bytes()
        for tag,key in [('COMPONENT','R2'),('WIRE','R2w1'),('ATTR','R2-text')]:
            doc = Document(raw,'SCH_PAGE')
            doc.get(tag,key)['locked'] = True
            path.write_bytes(doc.render())
            with self.subTest(tag=tag),self.assertRaisesRegex(ValueError,'锁定'):
                self.call()
        doc = Document(raw,'SCH_PAGE')
        doc.get('LINE','R1w2l')['endX'] = 640
        path.write_bytes(doc.render())
        with self.assertRaisesRegex(ValueError,'共用分支'):
            self.call()

    def test_reject_bad_nc_owner_and_symbol_overlap(self):
        self.build(nc=True)
        path = self.folder/'a.esch2'
        original = path.read_text(encoding='utf8')
        path.write_text(original.replace('R2-p2','R2-p1'),encoding='utf8')
        with self.assertRaisesRegex(ValueError,'未接标志'):
            self.call()
        path.write_text(original.replace('[-10,-4,10,4]','[-100,-4,100,4]'),encoding='utf8')
        with self.assertRaisesRegex(ValueError,'重叠'):
            self.call()

    def test_reject_row_outside_original_span(self):
        path = self.folder/'a.esch2'
        doc = Document(path.read_bytes(),'SCH_PAGE')
        doc.get('COMPONENT','R2')['x'] -= 430
        doc.get('ATTR','R2-text')['x'] -= 430
        for wire in ('R2w1','R2w2'):
            doc.get('LINE',wire+'l')['startX'] -= 430
            doc.get('LINE',wire+'l')['endX'] -= 430
            doc.get('ATTR',wire+'n')['x'] -= 430
        path.write_bytes(doc.render())
        with self.assertRaisesRegex(ValueError,'横向空间'):
            self.call()

    def test_invalid_requests_and_changed_plan(self):
        for refs in ([],None,'R1',[None],['R2','R2'],['U1'],['R5']):
            with self.subTest(refs=refs),self.assertRaises(ValueError):
                self.call(dict(self.groups,reflow=refs))
        for options in ({},dict(self.groups,full=True),dict(self.groups,nets={'unknown':{'scope':'project'}})):
            with self.subTest(groups=options),self.assertRaises(ValueError):
                self.call(options)
        with self.assertRaisesRegex(ValueError,'过期'):
            self.call(dict(self.groups,reflow=['R2']),self.call()['id'])

    def test_scope_must_be_explicit_and_enabled_in_archive(self):
        for scope in (None,'auto','page','unknown'):
            rules = {'VIN':dict(scope='project')}
            if scope is not None:
                rules['GND'] = dict(scope=scope)
            with self.subTest(scope=scope),self.assertRaisesRegex(ValueError,'作用域|跨页'):
                self.call(dict(self.groups,nets=rules))
        manifest = load_json(self.manifest)
        for enabled in (False,None,1):
            manifest['config']['settings']['UNIVERSAL']['data']['netLabelCrossPageConnection'] = enabled
            store(self.manifest,manifest)
            with self.subTest(enabled=enabled),self.assertRaisesRegex(ValueError,'作用域'):
                self.call()
        manifest['profile']['sheets']['b']['schematic_uuid'] = 'different'
        store(self.manifest,manifest)
        with self.assertRaisesRegex(ValueError,'层级'):
            self.call()

    def test_unselected_page_rename_short_open_hidden_and_missing_pin(self):
        path = self.folder/'b.esch2'
        original = path.read_text(encoding='utf8')
        for old,new in [('"VIN"','"OTHER"'),('"VIN"','"OUT"'),('"startX":100','"startX":90'),
                        ('"valueVisible":true','"valueVisible":false'),('"partId":"R"','"partId":"X"')]:
            with self.subTest(old=old,new=new):
                self.assertIn(old,original)
                path.write_text(original.replace(old,new,1),encoding='utf8')
                with self.assertRaises(ValueError):
                    self.call()

    def test_enet_required_and_must_match_pcb(self):
        path = self.folder/'test.enet.json'
        net = load_json(path)
        net['components']['R3']['pinInfoMap']['1']['net'] = 'GND'
        store(path,net)
        with self.assertRaisesRegex(ValueError,'引脚意图'):
            self.call()
        path.unlink()
        with self.assertRaisesRegex(ValueError,'ENET'):
            self.call()

    def test_bad_candidate_stopped_before_publication(self):
        plan = self.call()
        original = edit.Revision.generate
        for name,old,new in [('b.esch2',b'"VIN"',b'"GND"'),
                             ('a.esch2',b'"x":900,"y":550',b'"x":999,"y":550')]:
            def tamper(rev,*args,**kwargs):
                updates = original(rev,*args,**kwargs)
                data = updates.get(name,(rev.root/name).read_bytes())
                self.assertIn(old,data)
                updates[name] = data.replace(old,new,1)
                return updates
            with self.subTest(change=new),patch.object(edit.Revision,'generate',tamper):
                with self.assertRaisesRegex(ValueError,'错接|预览'):
                    self.call(plan_id=plan['id'])
                self.assertFalse(list((self.project/'candidates').rglob('*.eprj3')))

    def test_plain_group_list_stays_legacy(self):
        self.build(locked=False)
        groups = [['R1','R2']]
        plan = self.call(groups)
        self.assertEqual(set(plan),{'status','scope','id','placements','authorized'})
        self.assertEqual(len(plan['placements']),5)
        saved = self.call(groups,plan['id'])
        self.assertNotIn('reflow',saved)
        self.assertEqual(saved['status'],'PASS')
