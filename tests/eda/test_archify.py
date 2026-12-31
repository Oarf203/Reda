"""Reda integration only; no model, real project or SDK required for the default suite."""
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from xml.etree import ElementTree
from zipfile import ZipFile

from reda.core import security
from reda.engine.dashboard import dashboard
from reda.integrations import archify
from reda.model import stage_tools, transport
from reda.pipeline import stages


def sample(kind='workflow'):
    return dict(type=kind, title='双路测温', nodes=[dict(id='a', label='传感器', note='NTC'),
                dict(id='b', label='主控')], edges=[{'from': 'a', 'to': 'b', 'label': '采集'}])


NODE = bool(shutil.which('node') or os.environ.get('REDA_NODE'))


class Archify(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.project = self.root/'projects/试验'
        self.enterContext(patch.dict(os.environ, REDA_CONFIG_HOME=str(self.root/'config'),
                                     REDA_PROJECTS=str(self.project.parent)))
        stages.init(self.project)

    def request(self, fmt=None, spec=None, actor='project'):
        body = {'spec': sample() if spec is None else spec}
        if fmt:
            body['format'] = fmt
        return dashboard('archify_export' if fmt else 'archify_preview',
                         self.project.name, actor, json.dumps(body))

    def test_prompt_is_on_demand_and_not_a_tool_request(self):
        self.assertEqual(transport._diagram_hint('核对原理图和 ERC'), '')
        answer = transport._diagram_hint('画流程图')
        self.assertIsNone(stage_tools.request_from(answer))
        spec = json.loads(answer.split('archify\n')[-1].splitlines()[0])
        self.assertEqual(archify.diagram(spec)['diagram_type'], 'architecture')

    def test_reject_unknown_fields_bad_references_and_resources_before_spawn(self):
        bad = [dict(type='explainer'), dict(meta={'output':'out.html'}), dict(title='<b>图</b>'),
               dict(nodes=[dict(id='a',label='X',href='file:///abc')]), dict(nodes=[]),
               dict(edges=[{'from':[], 'to':'a'}]), dict(edges=[{'from':'a', 'to':'missing'}]),
               dict(edges=sample()['edges']*65), dict(nodes=sample()['nodes']*2),
               dict(nodes=sample()['nodes']*17), dict(title='x'*49)]
        with patch.object(archify, 'render') as render:
            for change in bad:
                with self.subTest(change=change), self.assertRaises(ValueError):
                    self.request(spec=sample() | change)
            for args in [('archify_preview','试验','P888','{}'), ('archify_preview','../x','project','{}'),
                         ('archify_export','试验','project','{"spec":0,"spec":1}'),
                         ('archify_preview','试验','project','x'*65537),
                         ('archify_export','试验','project',json.dumps(dict(spec=sample(),format='../../x'))),
                         ('archify_preview','试验','project',json.dumps(dict(spec=sample(),format='html')))]:
                with self.assertRaises(ValueError):
                    dashboard(*args)
            render.assert_not_called()

    def test_missing_runtime_timeout_and_environment_isolation(self):
        with patch.dict(os.environ, REDA_NODE=str(self.root/'absent'), ARCHIFY_REPO_ROOT='ignore',
                        NODE_OPTIONS='ignore', REDA_GATEWAY_TOKEN='test', FAKE_KEY='test'):
            for analysis in (True, False):
                self.assertFalse(set(archify.environment(analysis=analysis)) &
                                 {'ARCHIFY_REPO_ROOT','NODE_OPTIONS','REDA_GATEWAY_TOKEN','FAKE_KEY'})
            with self.assertRaisesRegex(ValueError, 'Node.js'):
                self.request()
        with patch.object(archify, 'node', return_value='node'), patch.object(
                subprocess, 'run', side_effect=subprocess.TimeoutExpired('node', 20)):
            with self.assertRaisesRegex(ValueError, '超时'):
                self.request('html')
        self.assertFalse((self.project/'diagrams').exists())

    def test_export_honors_actor_and_rechecks_stop(self):
        security.manage(self.project,'P1','security_policy',dict(scope='agent',mode='read'))
        with patch.object(archify, 'render', return_value=b'<svg/>') as render:
            with self.assertRaises(ValueError):
                self.request('svg', actor='P1')
            render.assert_not_called()
            self.request(actor='P1')
        def stop(*_):
            security.manage(self.project,'project','security_stop',{})
            return b'<svg/>'
        with patch.object(archify, 'render', side_effect=stop), self.assertRaises(ValueError):
            self.request('svg')
        self.assertFalse((self.project/'diagrams').exists())

    def test_only_fixed_directory_create_only(self):
        folder = self.project/'diagrams'
        folder.mkdir()
        path = folder/'workflow-taken.svg'
        path.write_bytes(b'original')
        with patch.object(archify, 'uuid4') as uid, patch.object(archify, 'render', return_value=b'new'):
            uid.return_value.hex = 'taken'
            with self.assertRaises(FileExistsError):
                self.request('svg')
        self.assertEqual(path.read_bytes(), b'original')
        with patch('reda.pipeline.shared_drafts.linked', side_effect=lambda p: p == folder), \
             patch.object(archify, 'render', return_value=b'new'), self.assertRaises(ValueError):
            self.request('html')

    @unittest.skipUnless(NODE, 'requires Node.js')
    def test_real_preview_stdin_and_project_exports_never_sign_off(self):
        before = {p:p.read_bytes() for p in self.project.rglob('*') if p.is_file()}
        run = subprocess.run([sys.executable,'-B','-m','reda.engine.dashboard','archify_preview',
                              self.project.name,'P1','--stdin'], capture_output=True,
                             input=json.dumps(dict(spec=sample('architecture')),ensure_ascii=False).encode(),
                             cwd=archify.ROOT, timeout=30)
        self.assertEqual(run.returncode, 0, run.stdout[:300])
        preview = json.loads(run.stdout)
        svg = ElementTree.fromstring(preview['svg'])
        self.assertIn('传感器', ''.join(svg.itertext()))
        self.assertFalse(svg.findall('.//{*}script'))
        self.assertFalse((self.project/'diagrams').exists())
        for fmt in archify.FORMATS:
            receipt = self.request(fmt)
            self.assertFalse(receipt['authorized'])
            self.assertEqual(receipt['status'], 'draft')
            path = self.project/receipt['path']
            self.assertEqual(path.parent, self.project/'diagrams')
            self.assertEqual(path.stat().st_size, receipt['bytes'])
            data = path.read_text(encoding='utf8')
            if fmt == 'svg':
                self.assertIn('采集', ''.join(ElementTree.fromstring(data).itertext()))
            elif fmt == 'html':
                self.assertIn('Content-Security-Policy', data)
                self.assertIn('archify-software-notices', data)
                self.assertNotIn('class="page-feedback-brand"', data)
            else:
                self.assertEqual(json.loads(data)['type'], 'excalidraw')
        self.assertEqual(before, {p:p.read_bytes() for p in before})
        self.assertFalse((self.project/'reviews').exists())

    def cli(self, *params, code=0):
        run = subprocess.run([sys.executable,'-B','-m','reda.engine','archify',*params],
                             cwd=archify.ROOT, capture_output=True, timeout=180)
        self.assertEqual(run.returncode, code, (run.stdout[:900], run.stderr[:500]))
        return json.loads(run.stdout)

    @unittest.skipUnless(NODE, 'requires Node.js')
    def test_local_cli_analysis_and_explainer(self):
        source = self.root/'代码 样例'
        source.mkdir()
        (source/'alpha.py').write_text('import beta\nraise Exception("not executed")\n')
        (source/'beta.py').write_text('import alpha\n')
        report = self.root/'out.json'
        result = self.cli('analyze',source,report,'py')
        self.assertEqual(result['edges'], 2)
        self.assertNotIn('"sourceText":', report.read_text(encoding='utf8'))
        self.cli('analyze',source,source/'out.json','py',code=2)
        example = archify.CORE/'examples/review.archify.md'
        output = self.root/'页面.html'
        self.assertTrue(self.cli('render',example,output)['ok'])
        self.assertIn('<table',output.read_text(encoding='utf8'))
        self.assertTrue(self.cli('check',output)['ok'])
        self.cli('render',example,output,code=2)

    @unittest.skipUnless(NODE, 'requires Node.js')
    def test_portable_manifest_runs_in_isolation(self):
        add = runpy.run_path(str(archify.ROOT/'scripts/build-portable.py'))['add_archify']
        with ZipFile(self.root/'payload.zip','w') as archive:
            add(archive)
        with ZipFile(self.root/'payload.zip') as archive:
            self.assertIn('third_party/archify/archify/modules/code-analysis/extract/rust/Cargo.lock',archive.namelist())
            self.assertIn('third_party/archify/archify/modules/code-analysis/extract/cpp/extract.py',archive.namelist())
            self.assertFalse(any('/test/' in p or '/target/' in p for p in archive.namelist()))
            archive.extractall(self.root/'payload')
        bridge = self.root/'payload/reda/integrations/archify.mjs'
        with patch.object(archify, 'WORKER', bridge), patch.object(
                archify, 'CORE', self.root/'payload/third_party/archify'):
            self.assertIn('主控', self.request()['svg'])

    @unittest.skipUnless(os.environ.get('REDA_ARCHIFY_NATIVE')=='1', 'opt in with local Rust and libclang')
    def test_native_rust_c_cpp_and_partial_coverage(self):
        rust = self.root/'Rust 示例'
        (rust/'src').mkdir(parents=True)
        (rust/'Cargo.toml').write_text('[package]\nname="board"\nversion="0.1.0"\nedition="2021"\n')
        (rust/'src/lib.rs').write_text('mod sensor;\npub fn sample() -> i32 { sensor::read() }\n')
        (rust/'src/sensor.rs').write_text('pub fn read() -> i32 { 1 }\n')
        self.assertEqual(self.cli('analyze',rust,self.root/'rs.json','rust')['coverage']['files'], 2)
        for language in ('c','cpp'):
            root = self.root/('采集 '+language)
            root.mkdir()
            name = 'main.' + language
            (root/name).write_text('int read(void){return 1;}\nint main(void){return read();}\n')
            db = [dict(directory=str(root),file=name,arguments=['clang','-c',name])]
            (root/'compile_commands.json').write_text(json.dumps(db))
            result = self.cli('analyze',root,self.root/(language+'.json'),language)
            self.assertEqual(result['coverage']['unparsedUnits'],0)
            (root/name).write_text('#include "missing.h"\nint main(void){return 0;}\n')
            partial = self.cli('analyze',root,self.root/(language+'-bad.json'),language,code=1)
            self.assertEqual(partial['status'],'partial')
            self.assertFalse(partial['ok'])
            self.assertGreater(partial['coverage']['parseErrors'],0)
