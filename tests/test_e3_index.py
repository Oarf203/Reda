import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from reda.engine.dashboard import dashboard
from reda.model import native, orchestrator, stage_tools
from reda.ops import evidence, workspace
from reda.pipeline import stages


def document(*rows):
    return '\n'.join(json.dumps(dict(type=t,id=k))+'||'+json.dumps(body)+'|' for t,k,body in rows)


def attr(key,value):
    return 'ATTR',key,dict(parentId='u',key=key,value=value)


def sheet(uid='i2',page='p1',mpn='ABC',ref='U2'):
    return document(('DOCHEAD','',dict(docType='DEVICE',uuid='d1')),
                    ('META','',dict(attributes={'Manufacturer Part':mpn,'Supplier Part':'C123',
                                                'Supplier Footprint':'SOIC-8','Footprint':'f1'})),
                    ('DOCHEAD','',dict(docType='FOOTPRINT',uuid='f1')),
                    ('META','',dict(title='SOIC-8_L5')),
                    ('DOCHEAD','',dict(docType='SCH_PAGE',uuid=page)),
                    ('META','',dict(schematic='main',title='Timer')),
                    ('COMPONENT','u',dict(x=0,y=0)),attr('Designator',ref),attr('Unique ID',uid),
                    attr('Device','d1'),attr('Manufacturer Part',None),
                    ('WIRE','w',{}),('LINE','l',dict(lineGroup='w',startX=0,startY=0,endX=5,endY=0)),
                    ('ATTR','n',dict(key='NET',parentId='w',value='OUT',x=2,y=0)))


class ProjectIndex(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ,REDA_CONFIG_HOME=str(root/'cfg'),REDA_PROJECTS=str(root)))
        self.project = root/'demo'
        stages.init(self.project)
        self.folder = self.project/'engineering/demo'
        self.key = 'engineering/demo/pcb/design.epcb2'
        self.pcb = self.project/self.key
        self.pcb.parent.mkdir(parents=True)
        (self.folder/'demo.eprj3').write_text('{"format":"folder"}')
        self.pcb.write_text(document(('DOCHEAD','',dict(docType='PCB',uuid='layout')),
            ('META','',dict(board='b1')),('COMPONENT','u',dict(x=1,y=3,angle=0,layerId=1,attrs={'Unique ID':'i2'})),
            attr('Designator','U2'),attr('Device','d1'),attr('Footprint','f1'),attr('Manufacturer Part','ABC'),
            ('PAD_NET',json.dumps(['PAD_NET','u','3','pad']),dict(padNet='OUT'))))
        self.page = self.folder/'sch/P1.esch2'
        self.page.parent.mkdir()
        self.config = self.page.with_suffix('.ecfg')
        self.config.write_text(document(('DOCHEAD','',dict(docType='SCH',uuid='main')),('META','',dict(board='b1'))))
        self.page.write_text(sheet())

    def board(self,q='U2.3'):
        return workspace.index(self.project,q,self.key)['boards'][0]

    def test_library_evidence_and_pin_are_separate(self):
        before = {p:p.stat().st_mtime_ns for p in self.folder.rglob('*')}
        for query in ('U2.3','u2',' out ','ABC','c123','SOIC-8','SOIC-8_L5'):
            b = self.board(query)
            self.assertEqual(b['matches'][0]['net'],'OUT')
            self.assertEqual(b['link_counts'],dict(matched=1))
            part = b['links'][0]['schematic']
            self.assertEqual((part['line'],part['device_line'],part['page'],part['instance']),(7,2,'p1','i2'))
            self.assertIn('mpn',part['from_device'])
            self.assertEqual(part['mpn'],'ABC')
            self.assertEqual(b['pages'][0]['net_labels'],['OUT'])
        self.page.write_text(sheet().replace('"OUT"','"OTHER"'))
        self.assertEqual(self.board()['pages'][0]['net_labels'],[])
        self.assertEqual(self.board('OTHER')['matches'],[])
        for path,stamp in before.items():
            if path.is_file() and path!=self.page:
                self.assertEqual(path.stat().st_mtime_ns,stamp)

    def test_reference_alone_is_not_confirmation(self):
        self.page.write_text(sheet(uid=None))
        self.assertEqual(self.board()['link_counts'],dict(candidate=1))
        self.page.write_text(sheet(uid='other'))
        row = self.board()['links'][0]
        self.assertEqual((row['status'],row['differences']),('conflict',['instance']))

    def test_conflicting_library_attributes_are_visible_in_overview(self):
        self.page.write_text(sheet(mpn='XYZ').replace('"f1"','"other"').replace('"d1"','"d2"'))
        row = self.board('')['links'][0]
        self.assertEqual(row['status'],'conflict')
        self.assertEqual(set(row['differences']),{'mpn','device','footprint'})
        self.assertEqual(row['pcb']['mpn'],'ABC')
        self.assertEqual(row['schematic']['mpn'],'XYZ')
        self.assertEqual(self.board('XYZ')['matches'],[])
        self.assertEqual(self.board('XYZ')['links'][0]['status'],'conflict')

    def test_duplicate_page_and_duplicate_instance(self):
        extra = self.page.with_name('other.esch2')
        extra.write_text(sheet())
        self.assertEqual(self.board()['pages'],[])
        for ref,uid in [('C1','i2'),('U2','other')]:
            extra.write_text(sheet(uid=uid,page='p2',ref=ref))
            self.assertEqual(self.board()['link_counts'],dict(ambiguous=1))

    def test_only_changed_inputs_are_reparsed(self):
        with patch.object(evidence,'parse',wraps=evidence.parse) as parse:
            first = self.board()
            self.assertEqual(parse.call_count,3)
            self.assertTrue(self.board()['pages'][0]['cached'])
            self.page.write_text(sheet(mpn='XYZ'))
            second = self.board()
            self.assertEqual(parse.call_count,4)
            self.assertEqual(parse.call_args.args,(self.page,))
            self.assertTrue(second['cached'])
            self.assertNotEqual(first['snapshot'],second['snapshot'])
            self.config.write_text(self.config.read_text().replace('b1','b2'))
            third = self.board()
            self.assertEqual(parse.call_count,5)
            self.assertNotEqual(second['snapshot'],third['snapshot'])
            self.assertEqual(third['link_counts'],dict(missing=1))
            self.assertEqual(third['pages'],[])
            self.assertEqual(self.board('C123')['matches'],[])

    def test_unbound_or_malformed_page_keeps_only_pcb(self):
        self.page.write_text('broken')
        self.assertIn('无法解析',self.board()['warnings'][0])
        self.page.write_text(sheet())
        self.config.unlink()
        self.assertEqual(self.board()['links'][0]['status'],'missing')
        self.assertEqual(self.board()['matches'][0]['net'],'OUT')
        self.page.unlink()
        self.assertEqual(self.board()['pages'],[])

    def test_changed_during_cached_query(self):
        self.board()
        original = workspace._lookup
        def change(*args):
            self.page.write_text(sheet(mpn='changed'))
            return original(*args)
        with patch.object(workspace,'_lookup',side_effect=change),self.assertRaisesRegex(ValueError,'变化'):
            self.board()

    def test_exact_board_scope_cli_dashboard_and_agent(self):
        copy = self.project/'candidates/run/demo'
        shutil.copytree(self.folder,copy)
        (copy/'sch/P1.esch2').write_text(sheet(mpn='XYZ'))
        args = dict(query='U2.3',board_file='candidates/run/demo/pcb/design.epcb2')
        boards = workspace.index(self.project,'U2')['boards']
        self.assertEqual([b['links'][0]['status'] for b in boards],['matched','conflict'])
        self.assertNotEqual(boards[0]['snapshot'],boards[1]['snapshot'])
        listing = stage_tools.board_receipt(stage_tools.execute(self.project,'P4','board_query',{}))
        self.assertEqual(listing['board_count'],2)
        self.assertNotIn('links',listing['boards'][0])
        schema = native.definitions(['board_query'],{})
        call = dict(id='c',type='function',function=dict(name='board_query',arguments=json.dumps(args)))
        name,values = native.parse([call],schema)
        raw = stage_tools.execute(self.project,'P4',name,values)
        self.assertEqual(raw['boards'][0]['manifest'],'candidates/run/demo/demo.eprj3')
        result = stage_tools.board_receipt(raw)
        self.assertLess(len(json.dumps(result,ensure_ascii=False)),2150)
        cli = subprocess.run([sys.executable,'-B','-m','reda.engine','project-index','--project',str(self.project),
                              '--query','U2.3','--board-file',args['board_file']],capture_output=True,check=True)
        for response in (result,json.loads(cli.stdout),dashboard('project_index','demo','P4','index:'+json.dumps(args))):
            b, = response['boards']
            self.assertEqual(b['links'][0]['status'],'conflict')
            self.assertEqual(b['file'],args['board_file'])
            self.assertEqual(b['matches'][0]['net'],'OUT')

    def test_long_model_receipt_keeps_pin_and_flags_omitted_data(self):
        self.page.write_text(sheet(mpn='X'*3000))
        result = stage_tools.execute(self.project,'P4','board_query',dict(query='U2.3'))
        receipt = stage_tools.board_receipt(result)
        row, = receipt['boards']
        self.assertTrue(row['truncated'])
        self.assertEqual(row['matches'][0]['net'],'OUT')
        self.assertEqual(row['link_counts'],dict(conflict=1))
        self.assertLessEqual(len(json.dumps(receipt,ensure_ascii=False)),2100)
        self.assertEqual(len(result['boards'][0]['links'][0]['schematic']['mpn']),3000)

    def run_batch(self):
        def infer(ctx,guide):
            if ctx['_wire']:
                self.assertTrue(ctx['_check_snapshot'])
                return dict(answer='verified')
            return dict(answer='', calls=[('board_query',dict(query=q)) for q in ('U2.3','U2')],
                        assistant=dict(tool_calls=[dict(id='a'),dict(id='b')]))
        return orchestrator.respond(self.project,'P6',{},infer,None,profile=dict(tool_mode='native',batch_reads=True))

    def test_parallel_layout_change_beyond_excerpt_rejects_answer(self):
        path=self.project/'placement.json'
        path.write_bytes(b'x'*5000+b'1')
        def infer(ctx,guide):
            if ctx['_wire']:
                path.write_bytes(b'x'*5000+b'2')
                return dict(answer='obsolete layout')
            return dict(answer='',calls=[('board_query',dict(query='U2.3')),('read_input',dict(file='placement.json'))],
                        assistant=dict(tool_calls=[dict(id='a'),dict(id='b')]))
        result=orchestrator.respond(self.project,'P6',{},infer,None,profile=dict(tool_mode='native',batch_reads=True))
        self.assertEqual(result['reason'],'snapshot_changed')
        self.assertNotIn('obsolete layout',result['answer'])
        self.assertEqual([s['status'] for s in result['steps']],['stale','stale'])
        self.assertTrue(all(s['parallel'] for s in result['steps']))

    def test_batch_loads_one_index_and_correlates_once(self):
        with patch.object(workspace,'_read_index',wraps=workspace._read_index) as read, \
             patch.object(evidence,'correlate',wraps=evidence.correlate) as link:
            result = self.run_batch()
        self.assertEqual(read.call_count,3)
        self.assertEqual(link.call_count,1)
        self.assertTrue(result['answer'].startswith('verified'))
        self.assertEqual(len({s['result']['boards'][0]['snapshot'] for s in result['steps']}),1)

    def test_batch_change_before_second_query_stops_before_summary(self):
        lookup = workspace._lookup
        def mutate(*args):
            self.pcb.write_text(self.pcb.read_text().replace('OUT','NEW'))
            return lookup(*args)
        with patch.object(workspace,'_lookup',side_effect=mutate):
            result = self.run_batch()
        self.assertEqual(result['reason'],'snapshot_changed')
        self.assertEqual([s['status'] for s in result['steps']],['stale','stale'])
        self.assertTrue(all(s['result']['boards'][0]['matches'][0]['net']=='OUT' for s in result['steps']))
        self.assertEqual(self.board()['matches'][0]['net'],'NEW')

    def test_reply_and_next_edit_rejected_after_change(self):
        def infer(ctx,guide):
            if 'receipts' not in ctx:
                return dict(answer=json.dumps(dict(tool='board_query',args=dict(query='U2'))))
            self.config.unlink()
            return dict(answer=json.dumps(dict(tool='move_candidate',args={})))
        with patch.object(workspace,'move') as edit:
            result = orchestrator.respond(self.project,'P6',{},infer,None)
        edit.assert_not_called()
        self.assertEqual(result['status'],'unverified')
        self.assertNotIn('move_candidate',result['answer'])

    def test_scope_and_discovery_are_revalidated(self):
        scoped = workspace.EngineeringSnapshot(self.project)
        scoped.query('U2',self.key)
        all_boards = workspace.EngineeringSnapshot(self.project)
        all_boards.query('U2')
        shutil.copytree(self.folder,self.project/'candidates/run/demo')
        scoped.validate()
        with self.assertRaises(workspace.SnapshotChanged): all_boards.validate()
        (self.folder/'ambiguous.eprj3').write_text('{}')
        with self.assertRaises(workspace.SnapshotChanged): scoped.validate()
        (self.folder/'ambiguous.eprj3').unlink()
        with self.assertRaises(workspace.SnapshotChanged): scoped.validate()

    def test_shared_dependency_change_invalidates_final_answer(self):
        def act(stage,name,**args):
            return stage_tools.execute(self.project,stage,name,args)
        act('P0','publish_record',key='CHIP',value='ABC',evidence='spec')
        act('P6','cite_record',key='CHIP',version=1,evidence='layout')
        cid = act('P4','request_change',key='CHIP',version=1,value='XYZ',reason='change',evidence='rev')['id']
        def infer(name,q,ctx,*args):
            if 'receipts' not in ctx:
                answer = json.dumps(dict(tool='board_query',args=dict(query='U2')))
            else:
                dashboard('decide_change','demo','project',json.dumps(dict(id=cid,accept=True,reason='new')))
                answer = 'obsolete conclusion'
            return dict(answer=answer,provider='mock',model='test')
        with patch('reda.model.providers.ask',side_effect=infer):
            result = dashboard('ask','demo','P6',json.dumps(dict(question='check')))
        self.assertEqual(result['reason'],'snapshot_changed')
        self.assertNotIn('obsolete conclusion',dashboard('thread','demo','P6')['turns'][0]['answer'])

    def test_master_rechecks_delegated_evidence(self):
        def infer(name,q,ctx,*args):
            if ctx['id']=='project':
                if 'receipts' in ctx:
                    self.page.write_text(sheet(mpn='XYZ'))
                    answer = 'obsolete master conclusion'
                else:
                    answer = json.dumps(dict(tool='delegate',args=dict(stage='P7',task='check')))
            else:
                answer = 'worker' if 'receipts' in ctx else json.dumps(dict(tool='board_query',args=dict(query='U2')))
            return dict(answer=answer,provider='mock',model='test')
        with patch('reda.model.providers.ask',side_effect=infer):
            result = dashboard('ask','demo','project',json.dumps(dict(question='check')))
        self.assertEqual(result['steps'][0]['status'],'stale')
        self.assertNotIn('obsolete master conclusion',result['answer'])

    def test_invalid_board_scope_never_falls_back(self):
        for value in ('../pcb/design.epcb2','design.epcb2',str(self.pcb),False):
            with self.assertRaises(ValueError):
                stage_tools.execute(self.project,'P4','board_query',dict(board_file=value))
        with self.assertRaises(ValueError):
            dashboard('project_index','demo','P4','index:{"query":"U2","board_file":"","path":"x"}')
