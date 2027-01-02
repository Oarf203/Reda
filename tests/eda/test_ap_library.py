"""Workspace opt-in, isolated module copies and evidence replay. No editor or network."""
import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch

from reda.core import security
from reda.core.jsonio import store
from reda.engine.dashboard import dashboard
from reda.ops import module_library
from reda.hardware_ir import modules
from reda.pipeline import stages
from reda.references.catalog import Index
from tests.eda import test_synthesis as fixture


class Shelf(unittest.TestCase):
    register = fixture.Synthesis.register
    call = fixture.Synthesis.call

    def setUp(self):
        fixture.Synthesis.setUp(self)
        self.target = self.p.parent/'target'
        stages.init(self.target)
        self.enterContext(patch('socket.socket.connect', side_effect=AssertionError('offline only')))

    def ui(self, action, *, project='demo', **args):
        return dashboard(action, project, 'project', json.dumps(args))

    def share(self, key=None):
        key = key or self.good
        preview = self.ui('module_share_preview', key=key)
        args = dict(key=key, package=preview['package'])
        pending = self.ui('module_share', **args)
        self.assertEqual(pending['status'], 'PENDING')
        self.ui('security_decide', id=pending['approval']['id'], choice='once')
        self.assertEqual(self.ui('module_share', **args)['package'], args['package'])
        return args['package']

    def test_opt_in_import_replay_and_withdrawal(self):
        self.assertEqual(self.ui('module_library', project='target'), [])
        self.assertEqual(self.ui('module_list', project='target'), [])
        package = self.share()
        entry, = self.ui('module_library', project='target')
        self.assertEqual((entry['project'], entry['name'], entry['package']), ('demo', 'supplyB', package))
        self.assertEqual(self.ui('module_list', project='target'), [])
        self.assertNotIn('report', entry)
        result = self.ui('module_import', project='target', package=package)
        self.assertFalse(result['authorized'])
        self.assertNotEqual(result['id'], self.good)
        self.assertEqual(result, self.ui('module_import', project='target', package=package))
        self.assertEqual(len(self.ui('module_list', project='target')), 1)
        self.assertFalse((self.target/'engineering/supplyB').exists())
        self.assertFalse((self.target/'checks/supplyB.json').exists())
        with self.assertRaises(ValueError):
            self.ui('module_withdraw', project='target', package=package)
        self.ui('module_withdraw', package=package)
        self.assertEqual(self.ui('module_library'), [])
        with self.assertRaises(ValueError):
            self.ui('module_import', project='target', package=package)
        # The target owns a pinned copy. It never needs permission to read the source again.
        store(self.p/'checks/supplyB.json', {})
        (self.p/'engineering/supplyB/board.enet.json').unlink()
        self.p = self.target
        (self.p/'checks').mkdir(exist_ok=True)
        load = self.register('control', 40, False)
        slots = dict(P=[result['id']], S=[load])
        plan = self.call('synthesis_plan', slots=slots)
        self.assertEqual(plan['status'], 'PASS', plan['attempts'])
        self.assertEqual(plan['candidate']['sources']['P']['origin']['package'], package)
        receipt = self.call('synthesis_publish', slots=slots, plan_id=plan['plan_id'])
        self.assertEqual(self.call('inspect_hardware',source=receipt['source'])['nets'],
                         {'P.GND':['J1.2','J2.2'], 'P.OUT':['J1.1','J2.1']})
        with self.assertRaises(ValueError):
            self.ui('module_share_preview', project='target', key=result['id'])
        Index(self.target).save('module_package', package, {'schema': 'damaged'})
        changed = self.call('synthesis_plan', slots=slots)
        self.assertEqual(changed['status'], 'BLOCKED')
        self.assertIsNone(changed['candidate'])

    def test_workspace_scope_source_and_target_permissions(self):
        package = self.share()
        sibling = self.p.parent/'workspace2'/'board'
        stages.init(sibling)
        with patch.dict(os.environ, REDA_PROJECTS=str(sibling.parent)):
            self.assertEqual(self.ui('module_library', project='board'), [])
            with self.assertRaises(ValueError):
                self.ui('module_import', project='board', package=package)
        security.manage(self.target,'project','security_policy',dict(mode='read'))
        with self.assertRaises(security.AccessDenied):
            self.ui('module_import', project='target', package=package)
        security.manage(self.target,'project','security_policy',dict(mode='auto'))
        security.manage(self.p,'project','security_policy',dict(mode='custom', rules={'read':'deny'}))
        with self.assertRaises(security.AccessDenied):
            self.ui('module_import', project='target', package=package)
        self.assertEqual(self.ui('module_list', project='target'), [])
        with security.session(self.target,'P1'), self.assertRaises(security.AccessDenied):
            self.ui('module_library', project='target')

    def test_stale_license_and_tamper_are_not_silently_accepted(self):
        denied = self.register('unknown', 20, license='unknown')
        with self.assertRaisesRegex(ValueError, '许可'):
            self.ui('module_share_preview', key=denied)
        package = self.share()
        with self.assertRaises(ValueError):
            self.ui('module_import', project='target', package='../other')
        file = self.p/'checks/supplyB.json'
        data = file.read_bytes()
        file.write_bytes(data+b' ')
        with self.assertRaisesRegex(ValueError, '证据'):
            self.ui('module_import', project='target', package=package)
        file.write_bytes(data)
        source = self.p/'engineering/supplyB/board.enet.json'
        source.write_bytes(source.read_bytes()+b' ')
        with self.assertRaisesRegex(ValueError, '版本'):
            self.ui('module_import', project='target', package=package)
        self.assertEqual(self.ui('module_list', project='target'), [])
        status = self.ui('module_inspect', key=self.good)
        self.assertEqual(status['status'], 'BLOCKED')

    def test_share_approval_pins_version(self):
        info = self.ui('module_share_preview', key=self.good)
        args = dict(key=self.good,package=info['package'])
        requested = self.ui('module_share', **args)
        self.assertEqual(self.ui('module_library'), [])
        self.ui('security_decide', id=requested['approval']['id'], choice='once')
        changed = self.ui('module_share', **dict(args, package='f'*64))
        self.assertEqual(changed['status'], 'PENDING')
        store(self.p/'checks/supplyB.json', {})
        with self.assertRaises(ValueError):
            self.ui('module_share', **args)
        self.assertEqual(self.ui('module_library'), [])

    def test_desktop_one_copy_decision_keeps_model_authorization_separate(self):
        plan = self.ui('synthesis_plan', slots=self.slots)
        args = dict(slots=self.slots, plan_id=plan['plan_id'])
        with security.session(self.p,'P1'):
            with self.assertRaises(security.AccessDenied):
                self.ui('synthesis_publish',**args)
            with self.assertRaises(security.ApprovalRequired):
                self.call('synthesis_publish',**args)
        security.manage(self.p,'project','security_policy',dict(mode='custom',rules={'copy':'ask'}))
        with self.assertRaises(security.ApprovalRequired) as pending:
            self.ui('synthesis_publish',**args)
        self.ui('security_decide', id=pending.exception.approval_id, choice='once')
        result = self.ui('synthesis_publish',**args)
        self.assertEqual(result['status'],'PASS')
        with self.assertRaises(security.ApprovalRequired):
            self.ui('synthesis_publish',**args)
        self.assertEqual(len(list((self.p/'candidates').glob('design-*'))),1)

    def test_no_other_project_bytes_in_preview(self):
        info = self.ui('module_share_preview', key=self.good)
        text = json.dumps(info)
        self.assertNotIn('supplyA', text)
        self.assertNotIn('sensor', text)
        self.assertNotIn(str(self.p.parent).replace('\\', '\\\\'), text)
        self.assertEqual(info['level'], 'L2')
        self.assertFalse(info['authorized'])

    def test_single_damaged_package_does_not_hide_valid_modules(self):
        package = self.share()
        bad = self.share(self.load)
        module_library.Library(self.p).save('shared',bad,{'corrupt':True})
        entries = self.ui('module_library',project='target')
        self.assertEqual([r['package'] for r in entries if r.get('status')!='BLOCKED'],[package])
        self.assertEqual(entries[0]['status'],'BLOCKED')
        self.assertEqual(entries[0]['package'],bad)
        self.assertNotIn('project',entries[0])
        with self.assertRaisesRegex(ValueError,'损坏'):
            self.ui('module_import',project='target',package=bad)
        self.assertEqual(self.ui('module_import',project='target',package=package)['name'],'supplyB')

    def test_evidence_changes_during_share_and_import_roll_back(self):
        original = module_library._insert
        file = self.p/'checks/supplyB.json'
        saved = file.read_bytes()
        def change(db,kind,key,data):
            original(db,kind,key,data)
            if kind in ('shared','module'):
                file.write_bytes(saved+b' ')
        with patch.object(module_library,'_insert',side_effect=change), self.assertRaises(ValueError):
            self.share()
        self.assertEqual(self.ui('module_library'),[])
        file.write_bytes(saved)
        package = self.share()
        with patch.object(module_library,'_insert',side_effect=change), self.assertRaises(ValueError):
            self.ui('module_import',project='target',package=package)
        self.assertEqual(self.ui('module_list',project='target'),[])
        self.assertIsNone(Index.peek(self.target,'module_package',package))

    def test_report_numbers_match_decimal_spelling_but_not_boolean(self):
        item = self.call('get_module',key=self.good)
        report, = item['records']
        file = self.p/report['evidence']
        raw = json.loads(file.read_bytes())
        raw['ports']['OUT']['ma'] = 100.0
        raw['ports']['GND']['voltage'] = [0.0,0.0]
        store(file,raw)
        record, = modules.report_records(self.p,[report['evidence']])
        self.assertIsNotNone(modules.proof(self.p,item,record))
        raw['ports']['GND']['voltage'] = [False,False]
        store(file,raw)
        record, = modules.report_records(self.p,[report['evidence']])
        self.assertIsNone(modules.proof(self.p,item,record))
