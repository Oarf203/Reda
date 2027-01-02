"""Execute a saved two-project comparison into a new, independently read ENET."""
import json
import os
import shutil
import unittest
from unittest.mock import patch

from reda.core import security
from reda.core.digest import file_sha
from reda.core.jsonio import load_json, store
from reda.engine.dashboard import dashboard
from reda.hardware_ir import read
from reda.pipeline import stages
from tests.eda import test_hardware_ir as fixture


class Plans(unittest.TestCase):
    def setUp(self):
        fixture.Hardware.setUp(self)
        self.enterContext(patch.dict(os.environ, REDA_PROJECTS=str(self.project.parent)))
        self.other = self.project.parent/'supply'
        stages.init(self.other)
        shutil.copytree(self.folder,self.other/'engineering/board')
        self.args = dict(project='supply',connections=[['source.VCC','target.VCC']],versions=[])
        for project, key, side, direction, ma, voltage in (
                (self.project,'target','left','in',10,[3,5]),(self.other,'source','right','out',20,[3.3,3.3])):
            spec = self.ui('canvas_view', project=project)['board']
            self.args[key] = dict(file=spec['file'], snapshot=spec['snapshot'])
            ir = read(project,self.source)
            self.assertFalse(ir['baseline']['failures'])
            self.args['versions'].append(ir['snapshot'])
            ports = dict(VCC=dict(direction=direction,type='power',voltage=voltage,ma=ma))
            report = dict(status='PASS',snapshot=ir['snapshot'],refs=sorted(self.parts),ports=ports,
                          test='interface fixture',result='synthetic')
            path = project/'checks/limits.json'
            path.parent.mkdir(exist_ok=True)
            store(path,report)
            record = dict(status='PASS',evidence='checks/limits.json',snapshot=ir['snapshot'],sha256=file_sha(path))
            self.args[side] = dict(refs=sorted(self.parts),license='owned',ports=ports,records=[record])

    def ui(self, action, payload=None, *, project=None, actor='project'):
        return dashboard(action,(project or self.project).name,actor,json.dumps(payload or {}))

    def save(self):
        plan = self.ui('reuse_plan', self.args)
        self.assertEqual(plan['check']['status'],'PASS',plan['check'])
        self.key = plan['id']
        self.saved = self.ui('reuse_save',dict(self.args,id=self.key))
        return self.ui('reuse_preview',dict(id=self.key))

    def test_desktop_extraction_checks_project_policy_once(self):
        args = dict(board=self.args['target'],version=self.args['versions'][0],name='local',
                    selection=dict(self.args['left'],records=['checks/limits.json']))
        with security.session(self.project,'P1'), self.assertRaises(security.AccessDenied):
            self.ui('module_register',args)
        info = self.ui('module_register',args)
        self.assertEqual(self.ui('module_inspect',dict(key=info['id']))['status'],'PASS')
        security.manage(self.project,'project','security_policy',dict(mode='read'))
        with self.assertRaises(security.AccessDenied):
            self.ui('module_register',dict(args,name='forbidden'))
        self.assertEqual(len(self.ui('module_list')),1)

    def test_roundtrip_preserves_two_sources_and_is_idempotent(self):
        preview = self.save()
        summary, = self.ui('reuse_list')
        self.assertEqual(summary['id'],self.key)
        self.assertEqual(preview['status'],'PASS',preview['attempts'])
        self.assertFalse((self.project/'candidates').exists() and list((self.project/'candidates').iterdir()))
        args = dict(id=self.key,plan_id=preview['plan_id'])
        result = self.ui('reuse_apply',args)
        self.assertEqual(result,self.ui('reuse_apply',args))
        model = read(self.project,result['source'])
        self.assertEqual(len(model['components']),6)
        self.assertEqual(len(model['nets']['source.VCC']),4)
        self.assertIn('target.GND',model['nets'])
        self.assertIn('source.GND',model['nets'])
        review = load_json((self.project/result['source']).with_name('review.json'))
        self.assertEqual(review['reuse_id'],self.key)
        self.assertEqual(review['candidate']['sources']['source']['project'],'supply')
        self.assertEqual(review['candidate']['sources']['target']['project'],'demo')
        self.assertFalse(result['authorized'])
        self.assertFalse((self.other/'reuse').exists())
        self.assertEqual(self.ui('module_list'),[])
        for index, project in enumerate((self.project,self.other)):
            self.assertEqual(read(project,self.source)['snapshot'],self.args['versions'][index])

    def test_tampered_plan_changed_report_and_price_block_write(self):
        preview = self.save()
        args = dict(id=self.key,plan_id=preview['plan_id'])
        path = self.project/self.saved['file']
        old = path.read_bytes()
        with self.assertRaises(ValueError):
            self.ui('reuse_preview',dict(id='../checks/limits'))
        with self.assertRaises(ValueError):
            self.ui('reuse_preview',dict(id=self.key),actor='P1')
        store(path,dict(load_json(path),authorized=True))
        with self.assertRaises(ValueError):
            self.ui('reuse_apply',args)
        path.write_bytes(old)
        (self.project/'parts').mkdir(exist_ok=True)
        store(self.project/'parts/catalog.json',{})
        with self.assertRaises(ValueError):
            self.ui('reuse_apply',args)
        (self.project/'parts/catalog.json').unlink()
        report = self.other/'checks/limits.json'
        report.write_bytes(report.read_bytes()+b' ')
        with self.assertRaises(ValueError):
            self.ui('reuse_apply',args)
        self.assertFalse(list((self.project/'candidates').glob('design-*')))

    def test_source_change_during_publish_and_denial_leave_no_copy(self):
        from reda.hardware_ir import synthesis
        preview = self.save()
        args = dict(id=self.key,plan_id=preview['plan_id'])
        original = synthesis._check_files
        def change(folder,files):
            original(folder,files)
            path = self.other/self.source
            path.write_bytes(path.read_bytes()+b' ')
        with patch.object(synthesis,'_check_files',side_effect=change), self.assertRaises(ValueError):
            self.ui('reuse_apply',args)
        self.assertFalse(list((self.project/'candidates').iterdir()))
        security.manage(self.other,'project','security_policy',dict(mode='custom',rules={'read':'deny'}))
        with self.assertRaises(security.AccessDenied):
            self.ui('reuse_apply',args)

    def test_blocked_plan_stays_read_only(self):
        self.args['right']['license']='unknown'
        plan = self.ui('reuse_plan',self.args)
        self.ui('reuse_save',dict(self.args,id=plan['id']))
        view = self.ui('reuse_preview',dict(id=plan['id']))
        self.assertIsNone(view['candidate'])
        self.assertEqual(view['status'],'BLOCKED')
        with self.assertRaises(ValueError):
            self.ui('reuse_apply',dict(id=plan['id'],plan_id=view['plan_id']))
