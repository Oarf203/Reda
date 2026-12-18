import unittest
import tempfile
from pathlib import Path
from reda.core.jsonio import store
from reda.pipeline import stages


class Gates(unittest.TestCase):
    def test_latest_native_board_is_used_by_default(self):
        from unittest.mock import patch
        from reda.ops.canvas import drawing
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()
            name='G-0123456789abcdef'
            store(root/'native-schematic.json',dict(name=name))
            new='engineering/'+name+'/pcb/PCB1.epcb2'
            with patch('reda.ops.canvas.workspace.EngineeringSnapshot') as cls:
                obj=cls.return_value
                obj.board_files.return_value=['engineering/A/pcb/PCB1.epcb2',new]
                obj.drawing.side_effect=RuntimeError
                with self.assertRaises(RuntimeError):
                    drawing(root)
                obj.drawing.assert_called_once_with(new)

    def test_downstream_loses_status_after_input_change(self):
        from reda.ops.driver import sha
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()
            stages.init(root,stages.IDS[:4])
            store(root/'design.json',{'test':1})
            store(root/'native-schematic.json',{'name':'G-0123456789abcdef'})
            rev=sha(root/'native-schematic.json')
            for s in ['P4','P5','P6']:
                store(root/f'.pipeline/{s}.json',dict(id=s,status='passed',native_revision=rev,
                      artifacts={'design.json':sha(root/'design.json')} if s=='P4' else {}))
            store(root/'design.json',{'test':2})
            self.assertEqual(stages.read_stage(root,'P6')['status'],'blocked')

    def test_mcu_nc_and_unrounded_supply_pins(self):
        from reda.schematic.layout import route
        # Synthetic minimal MCU. Duplicate power/ground pin names must keep distinct numbers.
        pins={str(i):'GND' if i%2 else 'VDD' for i in range(1,33)}
        pins['32']='GPIO'
        ir={'components':{'U1':dict(pin_names=pins,pins=dict(pins,**{'32':''}))}}
        points=[dict(pinId='p'+n,pinNumber=n,pinName=v,x=100.5,y=int(n)*10.5,side='right')
                for n,v in pins.items()]
        wires,nc=route(ir,{'U1':dict(primitiveId='mcu',pins=points)},{'U1':[0,0,100.5,350]})
        self.assertEqual(nc,[['mcu','p32']])
        self.assertEqual(len(wires),31)
        self.assertEqual(wires[0][1][0],[100.5,10.5])
        points[0]['pinName']='VDD'
        with self.assertRaises(ValueError):
            route(ir,{'U1':dict(primitiveId='mcu',pins=points)},{'U1':[0,0,100.5,350]})

    def test_dc_dc_missing_evidence_and_out_of_range(self):
        from reda.components import select
        pins={'1':'IN','2':'OUT','3':'GND'}
        spec=dict(pins=pins,limits={'vin_max':[30,60],'vin_min':[0,20]},min_stock=2,max_fen=550)
        item=dict(code='C123',package='TEST',mpn='fixture',pins=pins,source='synthetic',
                  stock=5,fen=490,ratings={'vin_min':10,'vin_max':36})
        low=dict(item,code='C124',ratings={'vin_max':25,'vin_min':10})
        for bad in [low,dict(item,source=''),dict(item,stock=0),dict(item,fen=900),dict(item,ratings={})]:
            with self.assertRaises(ValueError):
                select(dict(spec,candidates=[bad]))
        self.assertEqual(select(dict(spec,candidates=[low,item]))['code'],'C123')

    def test_editor_empty_rule_selector_eof(self):
        from reda.ops.parse_eprj3 import read_pcb
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'pcb.epcb2'
            p.write_text('{"type":"DOCHEAD"}||{"docType":"PCB"}|\n{"type":"RULE_SELECTOR","id":"x"}||')
            self.assertEqual(read_pcb(p)['pads'],[])

    def test_locked_editor_directory_does_not_prevent_publication(self):
        from unittest.mock import patch
        from reda.schematic.workflow import build
        import shutil
        def fake(root,folder,*_):
            (folder/'sample.json').write_bytes(b'{}')
            return dict(status='pass')
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp).resolve()
            shutil.copytree(Path(__file__).resolve().parents[1]/'examples/native-divider',p,dirs_exist_ok=True)
            stages.init(p,stages.IDS[:4])
            with patch('reda.schematic.workflow.render',side_effect=fake),patch.object(Path,'rename',side_effect=PermissionError):
                self.assertEqual(build(p)['status'],'pass')
            self.assertEqual(len(list((p/'engineering').rglob('sample.json'))),1)
    def test_new_inputs_do_not_keep_old_native_approval(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)
            stages.init(p)
            store(p/'.pipeline/P4.json',dict(id='P4',scope='engineering_schematic',
                      status='passed',native_revision='previous',artifacts={}))
            self.assertEqual(stages.read_stage(p,'P4')['status'],'blocked')

    def test_failed_attempt_is_not_a_project_board(self):
        from unittest.mock import patch
        from reda.schematic.workflow import build
        from reda.ops.workspace import EngineeringSnapshot
        import shutil
        def bad(root,folder,*_):
            (folder/'unverified.epcb2').write_bytes(b'')
            raise ValueError('网表差异 R2.1')
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp).resolve()
            shutil.copytree(Path(__file__).resolve().parents[1]/'examples/native-divider',p,dirs_exist_ok=True)
            stages.init(p,stages.IDS[:4])
            with patch('reda.schematic.workflow.render',side_effect=bad) as render:
                result=build(p)
                self.assertEqual(result['status'],'BLOCKED')
                self.assertEqual(render.call_count,2)
            self.assertFalse((p/'native-schematic.json').exists())
            self.assertFalse(EngineeringSnapshot(p).board_files())

    def test_module_nets_do_not_merge_by_name(self):
        from reda.hardware_ir.expansion import expand
        from reda.core.jsonio import load_json
        d=load_json(Path(__file__).resolve().parents[1]/'examples/native-divider/design.json')
        d['modules']['divider']['ports'].remove('MID')
        for child in d['instances'].values():
            del child['ports']['MID']
        self.assertIn('A_MID',expand(d)['nets'])
        d['instances']['A']['ports']['VIN']='A_MID'
        d['instances']['B']['ports']['VIN']='A_MID'
        with self.assertRaises(ValueError):
            expand(d)

    def test_stage_permissions(self):
        from reda.model import stage_tools
        from reda.core import security
        for s in stages.IDS:
            tools=stage_tools.catalog(s)['tools']
            self.assertEqual('record_intent' in tools,s=='P2')
            self.assertEqual('draw_native' in tools,s=='P4')
        self.assertEqual(security.classify('draw_native'),'copy')
        self.assertEqual(security.classify('audit_native'),'analysis')

    def test_pcb_pad_swap_fails_even_for_matching_pin_counts(self):
        from reda.schematic.audit import verify_board
        p=dict(ref='R1',supplier_part='C123',mpn='r',footprint='a',footprint_name='b',instance='c',device='d')
        pins=[dict(ref='R1',pin='1',pad='x',net='V'),dict(ref='R1',pin='2',pad='y',net='G')]
        board=dict(components={'R1':{}},parts=[p],pads=pins)
        self.assertEqual(verify_board(board,{'R1.1':'V','R1.2':'G'},{'R1':p}),2)
        with self.assertRaises(ValueError):
            verify_board(board,{'R1.1':'G','R1.2':'V'},{'R1':p})

    def test_net_tombstone_is_scoped(self):
        from reda.ops.parse_eprj3 import read_pcb
        with tempfile.TemporaryDirectory() as tmp:
            f=Path(tmp)/'PCB1.epcb2'
            f.write_text('{"type":"DOCHEAD"}||{"docType":"PCB"}|\n{"type":"NET","id":"empty"}|||\n')
            self.assertEqual(read_pcb(f)['components'],{})

    def test_empty_board_is_not_sync(self):
        from reda.schematic.audit import verify_board
        with self.assertRaises(ValueError):
            verify_board(dict(components={},parts=[],pads=[]),{'R1.1':'MID'},{'R1':{}})

    def test_hierarchy_and_layout(self):
        from reda.hardware_ir.expansion import expand
        from reda.schematic.layout import groups, route
        from reda.core.jsonio import load_json
        d=load_json(Path(__file__).resolve().parents[1]/'examples/native-divider/design.json')
        ir=expand(d)
        self.assertEqual(groups(ir),[['R1','R2'],['R3','R4']])
        def pin(n,x,side):
            return dict(pinNumber=n,pinName=n,x=x,y=100.5,side=side)
        geo={r:dict(pins=[pin('1',x,'left'),pin('2',x+40,'right')]) for r,x in [('R1',50.5),('R2',200.5)]}
        paths,nc=route(ir,geo,{'R1':[50,90,91,110],'R2':[200,90,241,110]})
        self.assertEqual(len(paths),3)
        self.assertIn([90.5,100.5],next(p[1] for p in paths if p[0]=='MID'))
        d['modules']['divider']['instances']=d['instances']
        with self.assertRaises(ValueError):
            expand(d)

    def test_draft_cannot_pass_parts_by_signature(self):
        from hashlib import sha256
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)
            stages.init(p,stages.IDS[:4])
            state=dict(id='P4',status='passed',generated_schematic=True,
                       template_sha256=stages.card_hash(p,'P4',stages.CARDS),artifacts={})
            store(p/'.pipeline/P4.json',state)
            (p/'parts.csv').write_bytes(b'x')
            (p/'reviews').mkdir()
            store(p/'reviews/P5.json',dict(reviewer='tester',approved=True,
                         artifact_sha256=sha256(b'x').hexdigest()))
            self.assertEqual(stages.run(p,'P5')['status'],'blocked')

    def test_mismatched_pin_functions_and_missing_ratings(self):
        from reda.components import select
        part=dict(pins={'1':'G','2':'D','3':'S'},package='SOT',limits={'v_max':[30,100]})
        item=dict(code='C123',package='SOT',mpn='T',pins={'1':'G','2':'S','3':'D'},
                  ratings={'v_max':40},source='test')
        for bad in [item,dict(item,pins=part['pins'],ratings={}),dict(item,pins=part['pins'],ratings={'v_max':20})]:
            with self.assertRaises(ValueError):
                select(dict(part,candidates=[bad]))
        self.assertEqual(select(dict(part,candidates=[item,dict(item,pins=part['pins'])]))['code'],'C123')
