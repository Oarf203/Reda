import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from reda.core import security
from reda.engine.dashboard import dashboard
from reda.model import stage_tools
from reda.pipeline import stages
from reda.references import analysis, catalog, service, sources
from reda.references.catalog import Candidate, Index


def benchmark():
    suite = json.loads((Path(__file__).resolve().parents[1]/'reference_cases.json').read_text(encoding='utf8'))
    misses = []
    for text,voltage,expected in suite['queries']:
        rows = []
        for key,title,tags,limits in suite['candidates']:
            c = Candidate(title,'local',key,key,[dict(path='board.epcb2',kind='pcb')],tags=tags).record()
            if not analysis.matches(text,c)[0]:
                continue
            c['id'] = key
            report = dict(facts=dict(input_v=limits))
            rows.append(analysis.evaluate(c,report,text,service.parse_voltage(voltage)))
        top = [r['id'] for r in analysis.rank(rows) if not r['conflicts']][:3]
        if expected not in top:
            misses.append((text,expected,top))
    return len(suite['candidates']),len(suite['queries']),misses


class References(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        env = patch.dict(os.environ,REDA_CONFIG_HOME=str(root/'home'),REDA_PROJECTS=str(root),
                         REDA_REFERENCE_ROOTS='')
        env.start()
        self.addCleanup(env.stop)
        self.project = root/'demo'
        stages.init(self.project)
        self.base = self.project/'design'
        self.base.mkdir()
        self.meta = self.base/'reference.json'
        self.meta.write_text(json.dumps(dict(title='XSAMPLE timer',input_v=[3,6])),encoding='utf8')
        self.netlist = self.base/'model.enet.json'
        self.netlist.write_text(json.dumps(dict(components={'1':dict(
            props={'Designator':'U1','Manufacturer Part':'TLC555QDRG4'},
            pinInfoMap={'8':dict(net='BAT'),'1':dict(net='GND')})})),encoding='utf8')
        self.profile = self.base/'model.topology.json'
        self.profile.write_text('{"source":"lab","rails_v":{"BAT":[5,6]}}',encoding='utf8')

    def call(self,name,**params):
        return dashboard('reference_'+name,'demo','project',json.dumps(params))

    def search(self):
        result = self.call('search',query='XSAMPLE',voltage='3.0-4.2')
        return result['search'],result['candidates'][0]['id']

    def test_benchmark(self):
        size,total,misses = benchmark()
        self.assertGreaterEqual(size,20)
        self.assertGreaterEqual(total,20)
        self.assertLessEqual(len(misses),total*0.1,misses)

    def test_private_siblings_and_diagnostic_inputs_are_not_reference_projects(self):
        bundled = self.project.parent/'projects'
        board = bundled/'BREATH-555-R3'
        for file in (bundled/'private/board.epcb2', board/'.local/notes.pdf',
                     board/'BREATH-555-R3/main.eprj3', board/'checks/offline/pins.enet.json',
                     board/'checks/offline/r3.topology.json'):
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(b'{}')
        errors = []
        with patch.object(catalog, 'PROJECTS', bundled):
            hits = list(catalog.local(self.project, Index(self.project), errors))
            self.assertEqual(errors, [])
            self.assertEqual({h['origin'] for h in hits},
                             {'project/design', 'projects/BREATH-555-R3/BREATH-555-R3'})
            fixture = next(h for h in hits if h['origin'].startswith('projects/'))
            self.assertEqual([f['kind'] for f in fixture['files']], ['project', 'profile'])
            for origin, name in [('projects/private', 'board.epcb2'),
                                 ('projects/BREATH-555-R3/.local', 'notes.pdf')]:
                with self.assertRaises(ValueError):
                    catalog.local_bytes(self.project, origin, name)
            with patch.dict(os.environ, REDA_REFERENCE_ROOTS=str(bundled/'private')):
                hits = list(catalog.local(self.project, Index(self.project), errors))
                self.assertIn('library0/.', [h['origin'] for h in hits])
                self.assertEqual(errors, [])

    def test_content_similarity_and_revision(self):
        found = self.call('search',query='TLC555QDRG4')['candidates']
        sample = next(c for c in found if c['title']=='XSAMPLE timer')
        self.assertIn('tlc555qdrg4',sample['content_hits'])
        clone = self.project/'other'
        clone.mkdir()
        (clone/'other.enet.json').write_text(self.netlist.read_text().replace('U1','U9').replace('BAT','VCC'))
        other = self.call('search',query='unrelated',similar=sample['id'])['candidates'][0]
        self.assertEqual((other['title'],other['similarity']),('other',1))
        self.netlist.write_text('{}')
        self.assertNotIn('XSAMPLE timer',[r['title'] for r in self.call('search',query='TLC555QDRG4')['candidates']])

    def test_previous_measurement_breaks_equal_matches(self):
        self.call('search',query='XSAMPLE')
        other = self.project/'zz'
        other.mkdir()
        (other/'a.enet.json').write_bytes(self.netlist.read_bytes())
        (other/'reference.json').write_text(json.dumps(dict(title='ZZ XSAMPLE',license='MIT',
            measurement=dict(source='test',result='ok',status='pass',date='2026-01-01'))))
        found = self.call('search',query='XSAMPLE')['candidates']
        self.assertEqual(found[0]['title'],'ZZ XSAMPLE')
        self.assertTrue(found[0]['measured'])

    def test_workflow(self):
        with patch.object(sources,'request',side_effect=AssertionError):
            sid,cid = self.search()
            entry = self.call('inspect',id=cid)['candidate']
            self.assertEqual(entry['policy'],'research_only')
            self.assertEqual(len(self.call('fetch',id=cid)['files']),3)
            graph = self.call('analyze',id=cid)['boards'][0]
            self.assertEqual(graph['constraint_status'],'pass')
            result = self.call('compare',search=sid)
            self.assertEqual(result,self.call('compare',search=sid))
            self.assertEqual(result['rows'][0]['status'],'pass')
            args = dict(id=cid,comparison=result['comparison'],reason='research')
            self.call('select',**args)
            root = self.project/'refs'
            for name in ('refs.md','borrows.json','candidates.json','sources.json','selected.json',
                         'differences.json',f'evidence/{cid}.json'):
                self.assertTrue((root/name).is_file())
            self.assertFalse((self.project/'reviews/P1.json').exists())
            self.assertFalse(list(root.rglob('*.epcb2')))
            self.assertEqual(stages.read_stage(self.project,'P1')['scope'],'research_handoff')
            self.assertFalse(stages.read_stage(self.project,'P1')['evidence']['approved'])
            self.call('select',**args)
            (root/'borrows.json').write_text('manual',encoding='utf8')
            with self.assertRaisesRegex(ValueError,'人工'):
                self.call('select',**args)
            self.assertEqual((root/'borrows.json').read_text(),'manual')

    def test_reference_handoff_preserves_shared_draft(self):
        from reda.pipeline import shared
        shared.operate(self.project,'P1','publish_record',dict(key='REF',value='对比草稿',evidence='原始资料'))
        path = self.project/'refs/refs.md'
        old = path.read_bytes()
        sid,cid = self.search()
        self.call('analyze',id=cid)
        comparison = self.call('compare',search=sid)['comparison']
        path.write_bytes(b'manual notes')
        with self.assertRaisesRegex(ValueError,'人工'):
            self.call('select',id=cid,comparison=comparison,reason='research')
        path.write_bytes(old)
        self.call('select',id=cid,comparison=comparison,reason='research')
        self.assertNotEqual(path.read_bytes(),old)
        saved, = (path.parent/'evidence').glob('shared-*.md')
        self.assertEqual(saved.read_bytes(),old)

    def test_supply_conflict(self):
        self.profile.write_text('{"source":"lab","rails_v":{"BAT":[3,4.2]}}')
        sid,cid = self.search()
        self.call('analyze',id=cid)
        result = self.call('compare',search=sid)
        row = result['rows'][0]
        self.assertEqual(row['status'],'fail')
        self.assertIsNone(row['score'])
        with self.assertRaisesRegex(ValueError,'硬冲突'):
            self.call('select',id=cid,comparison=result['comparison'],reason='test')

    def test_unknown_and_stale(self):
        sid,cid = self.search()
        result = self.call('compare',search=sid)
        self.assertEqual(result['rows'][0]['status'],'unverified')
        self.netlist.write_text('{}')
        with self.assertRaisesRegex(ValueError,'变化'):
            self.call('fetch',id=cid)
        sid,cid = self.search()
        self.assertTrue(self.call('analyze',id=cid)['warnings'])
        result = self.call('compare',search=sid)
        (self.project/'spec.md').write_text('5 V')
        with self.assertRaisesRegex(ValueError,'规格'):
            self.call('select',id=cid,comparison=result['comparison'],reason='changed')

    def test_offline_cache_and_integrity(self):
        sid,cid = self.search()
        files = self.call('fetch',id=cid)['files']
        self.netlist.write_text('{}')
        self.assertTrue(self.call('analyze',id=cid)['boards'])
        (Index(self.project).root/files[0]['sha256']).write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError,'哈希'):
            self.call('analyze',id=cid)

    def test_snapshot_and_deduplication(self):
        import shutil
        shutil.copytree(self.base,self.project/'duplicate')
        result = self.call('search',query='XSAMPLE')
        self.assertEqual(len(result['candidates']),1)
        cid = result['candidates'][0]['id']
        self.call('analyze',id=cid)
        selection = self.call('compare',search=result['search'])
        index = Index(self.project)
        report = index.get('analysis',cid)
        report['warnings'].append('changed')
        index.save('analysis',cid,report)
        with self.assertRaisesRegex(ValueError,'分析证据'):
            self.call('select',id=cid,comparison=selection['comparison'],reason='review')

    def test_approval_does_not_include_other_sources(self):
        result = self.call('search',query='TLC555')
        cid = next(c['id'] for c in result['candidates'] if c['source']=='ti')
        with self.assertRaises(security.ApprovalRequired):
            self.call('fetch',id=cid)
        self.approve()
        with patch.object(sources,'request',side_effect=AssertionError):
            with self.assertRaises(security.ApprovalRequired):
                self.call('search',query='XSAMPLE',github='test')

    def approve(self):
        pending = security.manage(self.project,'project','security_view',{})['approvals']
        self.assertEqual(pending[0]['action'],'cloud')
        security.manage(self.project,'project','security_decide',dict(id=pending[0]['id'],choice='once'))

    def test_cloud_approval_and_partial_failure(self):
        with patch.object(sources,'request',side_effect=TimeoutError('test')) as request:
            args = dict(query='XSAMPLE',github='555 kicad')
            with self.assertRaises(security.ApprovalRequired):
                self.call('search',**args)
            request.assert_not_called()
            self.approve()
            result = self.call('search',**args)
            self.assertTrue(result['warnings'])
            self.assertTrue(result['candidates'])
            self.assertNotIn('XSAMPLE',request.call_args.args[0])
            with self.assertRaises(security.ApprovalRequired):
                self.call('search',**args)

    def test_github_tree_and_blob(self):
        data = b'board'
        oid = hashlib.sha1(b'blob 5\0board').hexdigest()
        repo = dict(full_name='sample/board',default_branch='main',license={'spdx_id':'MIT'})
        blob = dict(path='demo.epcb2',type='blob',mode='100644',sha=oid,size=5)
        tree = dict(sha='b'*40,truncated=True,tree=[blob,dict(blob,path='../secret.epcb2'),
                    dict(blob,path='run.py'),dict(blob,path='alias.epcb2',mode='120000')])
        with patch.object(sources,'request',side_effect=[json.dumps(dict(items=[repo,repo])),
                          TimeoutError('timeout'),json.dumps(tree),data,b'other']):
            warnings = []
            c, = sources.github('board',warnings)
            self.assertTrue(warnings)
            self.assertEqual(len(c['files']),1)
            self.assertEqual(c['revision'],'b'*40)
            self.assertEqual(sources.download(c,c['files'][0]),data)
            with self.assertRaisesRegex(ValueError,'固定版本'):
                sources.download(c,c['files'][0])

    def test_ti_cache_and_url_boundaries(self):
        for url in ('http://127.0.0.1','https://www.ti.com.evil/lit/ds/symlink/x.pdf',
                    'https://www.ti.com/lit/ds/symlink/../x.pdf','file:///c:/x.pdf'):
            with self.assertRaises(ValueError):
                self.call('search',query='x',link=url)
        result = self.call('search',query='TLC555')
        cid = next(c['id'] for c in result['candidates'] if c['source']=='ti')
        with patch.object(sources,'request',return_value=b'%PDF-test') as get:
            with self.assertRaises(security.ApprovalRequired):
                self.call('fetch',id=cid)
            self.approve()
            first = self.call('fetch',id=cid)
            self.assertEqual(first,self.call('fetch',id=cid))
            self.assertEqual(get.call_count,1)
        with patch.object(analysis.datasheet,'extract',return_value=dict(
                counts={'supply':2},sha256=first['files'][0]['sha256'],missing_sections=[],records=[])):
            self.assertEqual(self.call('analyze',id=cid)['manuals'][0]['review'],'pending')

    def test_limit_and_untrusted_url(self):
        with patch.object(sources,'build_opener') as opener:
            opener.return_value.open.side_effect=HTTPError('url',429,'limited',{},None)
            with self.assertRaisesRegex(ValueError,'429'):
                sources.request(sources.API+'/search/repositories')
            with self.assertRaises(ValueError):
                sources.request('https://localhost/')

    def test_stage_and_history(self):
        self.assertTrue(set(service.FIELDS).issubset(stage_tools.catalog('P1')['tools']))
        self.assertFalse(set(service.FIELDS).intersection(stage_tools.catalog('P0')['tools']))
        result = stage_tools.execute(self.project,'P1','reference_search',{'query':'XSAMPLE'})
        self.assertIn('search',result)
        with patch.object(service.lessons,'access',return_value=[dict(topic='timer',method='check pin')]):
            self.assertEqual(self.call('compare',search=result['search'])['lessons'][0]['topic'],'timer')
        security.manage(self.project,'project','security_policy',dict(mode='read'))
        with self.assertRaises(security.AccessDenied):
            self.call('select',id='x',comparison='x',reason='x')
