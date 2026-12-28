import codecs
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from reda.model import library, orchestrator, recall, receipts, stage_tools
from reda.model.pages import Pages, input_page, record_page
from reda.model.tool_registry import InvalidArguments, validate
from reda.ops import workspace
from reda.pipeline import shared, stages


def board(count,part=''):
    rows = [('DOCHEAD','',dict(docType='PCB'))]
    for i in range(count):
        ref = 'J'+str(i)
        rows.extend([('COMPONENT',ref,dict(x=i,y=0,angle=0,layerId=1)),
                     ('ATTR','a'+ref,dict(parentId=ref,key='Designator',value=ref)),
                     ('ATTR','b'+ref,dict(parentId=ref,key='Manufacturer Part',value=part)),
                     ('PAD_NET',json.dumps(['PAD_NET',ref,'1','pad']),dict(padNet='BUS'))])
    return '\n'.join(json.dumps(dict(type=t,id=k))+'||'+json.dumps(body)+'|' for t,k,body in rows)


class Paging(unittest.TestCase):
    def test_finished_small_review_keeps_inner_pages_and_board_inventory(self):
        self.pcb.write_text(board(40))
        first = self.request(query='BUS')
        self.assertIn('inventory',first['boards'][0])
        steps = [dict(tool='board_query',result=first,status='completed')]
        original = '左' * 460 + '中段不可省略' + 'xy\\n' * 1150
        self.file.write_bytes(codecs.BOM_UTF8+original.encode())
        args = dict(file=self.file.name)
        while True:
            page = self.request('read_input',**args)
            steps.append(dict(tool='read_input',status='completed',result=page))
            if not page.get('next'):
                break
            args['cursor'] = page['next']['excerpt']
        self.assertGreater(len(steps),3)
        wire = []
        for i,step in enumerate(steps):
            wire.extend((dict(tool_calls=[dict(id=i)]),
                         dict(tool_call_id=i,content=json.dumps(step['result']))))
        native = [json.loads(m['content']) for m in receipts._model_wire(wire,steps)[1::2]]
        text = [s['result'] for s in reversed(receipts.text_receipts(steps))]
        for values in [native,text]:
            short = values[0]
            self.assertTrue(short['abridged'])
            for key in ('file','sha256','components','nets','pins','inventory'):
                self.assertEqual(short['boards'][0][key],first['boards'][0][key])
            self.assertEqual(''.join(r['excerpt'] for r in values[1:]),original)
        self.assertFalse(receipts._intact_reads(steps,budget=2000))
        self.assertFalse(receipts._intact_reads(steps[:-1]))
        self.assertFalse(receipts._intact_reads(steps[:2]+steps[3:]))
        steps[2]['result']['sha256'] = 'b'*64
        self.assertFalse(receipts._intact_reads(steps))

    def test_board_inventory_separates_enabled_layers_from_physical_order(self):
        def row(tag,ident,**body):
            return json.dumps(dict(type=tag,id=ident))+'||'+json.dumps(body)+'|'
        rows = [board(2)]
        for lid in (2,16,15,1):
            rows.append(row('LAYER',str(lid),layerId=lid,layerType='SIGNAL',use=True))
        rows += [row('LAYER_PHYS',json.dumps(['LAYER_PHYS',lid]),zIndex=pos)
                 for pos,lid in enumerate((1,15,16,2))]
        rows += [row('POLY','outline',layerId=11,path=[0,0,'L',0,500,1000,500,1000,0,0,0]),
                 row('LINE','trace',layerId=1),row('POUR','plane',layerId=15)]
        self.pcb.write_text('\n'.join(rows))
        result = self.request(query='J0')['boards'][0]['inventory']
        self.assertEqual(result,dict(enabled_copper=4,physical_order=[1,15,16,2],outline_polys=1,
                                     outline_mm=[25.4,12.7],lines=1,vias=0,pours=1,line_or_pour_layers=[1,15]))
        self.snapshot = workspace.EngineeringSnapshot(self.project)
        self.pcb.write_text('\n'.join(r for r in rows if 'LAYER_PHYS' not in r))
        partial = self.request(query='J0')['boards'][0]['inventory']
        self.assertIsNone(partial['physical_order'])
        self.assertEqual(partial['enabled_copper'],4)

    def test_records_page_by_version_and_offset_for_both_readers(self):
        old = dict(key='方案', value='中𠀀\n\\"'*760, evidence='待核'*600)
        shared.operate(self.project,'P0','publish_record',old)
        change = shared.operate(self.project,'P0','request_change',
                                dict(old,version=1,value='当前',evidence='新',reason='更正'))
        shared.operate(self.project,'project','decide_change',
                       dict(id=change['id'],accept=True,reason='已核'))
        for stage in ('project','P3'):
            parts = []
            def infer(ctx,guide):
                args = dict(key=old['key'],version=1)
                if 'receipts' in ctx:
                    receipt = ctx['receipts'][0]
                    page = receipt['result']
                    self.assertLessEqual(len(json.dumps(page,ensure_ascii=False)),2100)
                    self.assertEqual((page['version'],page['current_version'],page['historical']),(1,2,True))
                    self.assertEqual(page['offset'],sum(map(len,parts)))
                    parts.append(page['excerpt'])
                    if page['next_offset'] is None:
                        self.assertFalse(page['truncated'])
                        return dict(answer='ok')
                    args['offset'] = page['next_offset']
                return dict(answer=json.dumps(dict(tool='lookup_record',args=args)))
            reply = orchestrator.respond(self.project,stage,{},infer,None,profile=dict(max_tools=16))
            self.assertGreater(len(parts),2)
            self.assertEqual(len(parts),len(reply['steps']))
            self.assertEqual(json.loads(''.join(parts)),dict(value=old['value'],evidence=old['evidence']))
        current = shared.operate(self.project,'P3','lookup_record',dict(key=old['key']))
        self.assertEqual(record_page(current),current)
        with self.assertRaises(InvalidArguments):
            record_page(current,9999)
        for offset in (-1,10,False):
            with self.assertRaises(InvalidArguments):
                validate('lookup_record',dict(key=old['key'],offset=offset))

    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ,REDA_CONFIG_HOME=str(root/'cfg'),REDA_PROJECTS=str(root)))
        self.project = root/'demo'
        stages.init(self.project)
        self.file = self.project/'placement.json'
        self.pcb = self.project/'board.epcb2'
        self.snapshot = workspace.EngineeringSnapshot(self.project)
        self.pages = Pages()

    def request(self,name='board_query',stage='P6',**args):
        result = stage_tools.execute(self.project,stage,name,args,snapshot=self.snapshot,pages=self.pages)
        self.assertLessEqual(len(json.dumps(result,ensure_ascii=False)),2100)
        return result

    def collect(self,first,key,**args):
        values = list((first if key=='boards' else first['boards'][0])[key])
        cursor = first.get('next',{}).get(key)
        seen = set()
        raw = ''
        while cursor:
            self.assertNotIn(cursor,seen)
            seen.add(cursor)
            self.assertLess(len(seen),64)
            result = self.request(cursor=cursor,**args)
            page = result['page']
            self.assertEqual((page['field'],page['start']),(key,len(values)))
            if 'fragment' in result:
                f = result['fragment']
                self.assertEqual(f['offset'],len(raw))
                self.assertTrue(f['text'])
                raw += f['text']
                if len(raw)==f['total']:
                    values.append(json.loads(raw))
                    raw = ''
            else:
                values.extend((result if key=='boards' else result['boards'][0])[key])
            self.assertEqual(page['end'],len(values))
            cursor = result.get('next',{}).get(key)
        self.assertFalse(raw)
        self.assertEqual(len(values),first['totals'][key])
        return values

    def test_sections_pass_both_legacy_limits_and_reuse_index(self):
        self.pcb.write_text(board(85))
        legacy = workspace.index(self.project,'BUS')['boards'][0]
        self.assertEqual([len(legacy[k]) for k in ('matches','links','placements','related')],[50,50,50,60])
        with patch.object(workspace,'_lookup',wraps=workspace._lookup) as lookup:
            first = self.request(query='BUS')
            self.assertTrue(first['boards'][0]['topology_limited'])
            for key in ('matches','links','placements','related'):
                values = self.collect(first,key,query='BUS')
                refs = values if key=='related' else [v['ref'] for v in values]
                self.assertCountEqual(refs,['J'+str(i) for i in range(85)])
            self.assertEqual(lookup.call_count,1)

    def test_large_single_record_roundtrip(self):
        part = '型号\\"甲'*970
        self.pcb.write_text(board(1,part))
        first = self.request(query='J0')
        self.assertEqual(first['boards'][0]['matches'][0]['net'],'BUS')
        row, = self.collect(first,'links',query='J0')
        self.assertEqual(row['pcb']['mpn'],part)

    def test_select_board_and_reject_different_source(self):
        count = 48
        for i in range(count):
            (self.project/f'panel-{i}.epcb2').write_text(board(1))
        first = self.request(query='BUS')
        cursor = first['next']['boards']
        for args in [dict(query='J0'),dict(query='BUS',board_file='panel-0.epcb2'),dict(query='BUS',stage='P4')]:
            with self.assertRaises(InvalidArguments): self.request(cursor=cursor,**args)
        rows = self.collect(first,'boards',query='BUS')
        self.assertEqual(len(set(r['file'] for r in rows)),count)
        self.assertTrue(all('matches' not in r for r in rows))
        self.pages = Pages()
        with self.assertRaises(InvalidArguments): self.request(query='BUS',cursor=cursor)

    def test_text_utf8_and_escaped_receipts(self):
        text = '中𠀀文\n\\"\x01'*850+'end'
        source = codecs.BOM_UTF8+text.encode()
        self.file.write_bytes(source)
        parts = []
        def infer(ctx,guide):
            args = dict(file=self.file.name)
            if 'receipts' in ctx:
                latest = json.loads(recall.encode_context(ctx))['receipts'][0]['result']
                self.assertEqual(latest['start_byte'],3+len(''.join(parts).encode()))
                self.assertEqual(latest['page_chars'],len(latest['excerpt']))
                self.assertEqual(latest['total_bytes'],len(source))
                self.assertEqual(latest['total_lines'],len(text.splitlines()))
                self.assertEqual(latest['sha256'],hashlib.sha256(source).hexdigest())
                parts.append(latest['excerpt'])
                if not latest['truncated']:
                    return dict(answer='ok')
                args['cursor'] = latest['next']['excerpt']
            return dict(answer=json.dumps(dict(tool='read_input',args=args)))
        result = orchestrator.respond(self.project,'P6',dict(evidence='x'*12000),infer,None,profile=dict(max_tools=32))
        self.assertEqual(''.join(parts),text)
        self.assertGreater(len(parts),3)
        self.assertEqual(len(result['steps']),len(parts))

    def test_line_count_is_explicit_only_for_bounded_text(self):
        for source,count in ((codecs.BOM_UTF8,0),(b'a\rb\nc\r\n',3),
                             (b'\n'*128+b'tail',129),(b'x'*262144,1),(b'y'*262145,None)):
            self.file.write_bytes(source)
            result = input_page(self.file,self.file.name)
            self.assertEqual(result.get('total_lines'),count)
            self.assertEqual(result['sha256'],hashlib.sha256(source).hexdigest())
            self.assertEqual(result['total_bytes'],len(source))
            self.assertLessEqual(len(json.dumps(result,ensure_ascii=False)),2100)

    def test_recheck_version_and_disabled_plugin(self):
        self.file.write_bytes(b'x'*5000)
        for action,expected in [('change','snapshot_changed'),('disable','access_denied')]:
            def infer(ctx,guide):
                args = dict(file=self.file.name)
                if 'receipts' in ctx:
                    prior = ctx['receipts'][0]
                    if prior['status']=='error': return dict(answer='stop')
                    args['cursor'] = prior['result']['next']['excerpt']
                    if action=='change': self.file.write_bytes(b'x'*4999+b'y')
                    else: library.manage(self.project,'P6',dict(action='set',skills=[],disabled=['read_input']))
                return dict(answer=json.dumps(dict(tool='read_input',args=args)))
            result = orchestrator.respond(self.project,'P6',{},infer,None)
            self.assertEqual(result.get('reason') or result['steps'][-1]['code'],expected)
            if action=='change': self.assertEqual(result['steps'][0]['status'],'stale')

    def test_native_context_keeps_ids_and_recent_batches_with_budget(self):
        self.file.write_bytes(b'x'*20000)
        seen = []
        def infer(ctx,guide):
            wire = ctx['_wire']
            seen.append(wire)
            if not ctx['_allowed']: return dict(answer='stop')
            args = dict(file=self.file.name)
            if wire: args['cursor'] = json.loads(wire[-1]['content'])['next']['excerpt']
            call = dict(id=str(len(seen)),type='function',function=dict(name='read_input',arguments=json.dumps(args)))
            return dict(answer='',assistant=dict(role='assistant',tool_calls=[call]),call=('read_input',args))
        result = orchestrator.respond(self.project,'P6',{},infer,None,profile=dict(tool_mode='native',max_tools=8))
        steps = result['steps']
        self.assertEqual(len(steps),8)
        wire = seen[-1]
        full = list(wire)
        for i,step in enumerate(steps):
            assistant,reply = wire[2*i:2*i+2]
            self.assertEqual(assistant['tool_calls'][0]['id'],reply['tool_call_id'])
            value = json.loads(reply['content'])
            self.assertIn('excerpt',step['result'])
            if i<6: self.assertTrue(value['abridged'])
            else: self.assertEqual(value,step['result'])
            full[2*i+1] = dict(reply,content=json.dumps(step['result'],ensure_ascii=False))
        self.assertLess(len(json.dumps(wire)),len(json.dumps(full))*.65)

    def test_parallel_continuations_are_file_bound(self):
        files = ['placement.json','reviews/P6.json']
        for file in files:
            path = self.project/file
            path.parent.mkdir(exist_ok=True)
            path.write_bytes((file[0]*2300).encode())
        def infer(ctx,guide):
            wire = ctx['_wire']
            if len(wire)==6: return dict(answer='ok')
            args = [dict(file=f) for f in files]
            if wire:
                for a,r in zip(args,wire[1:]): a['cursor'] = json.loads(r['content'])['next']['excerpt']
            return dict(answer='',calls=[('read_input',a) for a in args],
                        assistant=dict(tool_calls=[dict(id=str(len(wire))+f) for f in files]))
        steps = orchestrator.respond(self.project,'P6',{},infer,None,profile=dict(tool_mode='native',batch_reads=True))['steps']
        self.assertTrue(all(s['parallel'] for s in steps))
        for i,file in enumerate(files):
            self.assertEqual(''.join(s['result']['excerpt'] for s in steps[i::2]),file[0]*2300)
