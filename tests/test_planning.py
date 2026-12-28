import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from reda import acceptance, planning
from reda.pipeline import catalog, stages
from reda.requirements import parse


LAMP = '帮我设计一个 Type-C 充电、单节锂电池供电的红色 LED 呼吸灯，呼吸周期约 8 秒，尽量复用现有成熟设计。'


def index(plan):
    return {t['id']:t for t in plan['tasks']}


class PlanningTests(unittest.TestCase):
    def setUp(self):
        self.req = parse(LAMP)
        self.criteria = acceptance.build(self.req)
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.project = self.root/'fixture'

    def plan(self,project=None):
        return planning.build(self.req,self.criteria,project=project)

    def test_every_criterion_mapped_once_and_questions_linked(self):
        plan = self.plan()
        tasks = index(plan)
        self.assertEqual(plan['mode'],'plan_only')
        self.assertEqual(len(tasks),len(plan['tasks']))
        self.assertCountEqual([t['criterion'] for t in plan['tasks'] if t['kind']=='verify'],
                              [r['id'] for r in self.criteria['criteria']])
        self.assertEqual(plan['ready'],['research'])
        for q in self.criteria['questions']:
            self.assertIn('stage.P1',tasks['ask.'+q['field']]['requires'])
        for row in self.criteria['criteria']:
            task = tasks['verify.'+row['field']]
            self.assertEqual(task['target'],row['target'])
            self.assertEqual(task['outputs'],[row['evidence_required']])
            self.assertTrue(all('ask.'+q in task['requires'] for q in row['blocked_by']))
        self.assertEqual(tasks['research']['scope'],'local_only')
        self.assertEqual(tasks['research']['params'],self.req['reference_search'])
        self.assertEqual(tasks['verify.reuse']['priority'],'preference')
        self.assertNotIn('verify.reuse',tasks['stage.P1']['requires'])
        self.assertIn('verify.period_s',tasks['stage.P11']['requires'])

    def test_dependencies_precede_children_and_propagate_gates(self):
        plan = self.plan()
        tasks = index(plan)
        self.assertEqual([t for layer in plan['layers'] for t in layer],list(tasks))
        for t in tasks.values():
            self.assertTrue(set(t['blocked_by'])<=plan['gates'].keys())
            for dep in t['requires']:
                self.assertLess(tasks[dep]['layer'],t['layer'])
                self.assertTrue(set(tasks[dep]['blocked_by'])<=set(t['blocked_by']))
        self.assertIn('review',tasks['stage.P4']['requires'])
        self.assertNotIn('approval',tasks['review']['blocked_by'])
        self.assertEqual(set(tasks['stage.P6']['blocked_by']),{'approval','revise'})
        self.assertIn('sample',tasks['stage.P12']['blocked_by'])

    def test_clear_spec_still_needs_authorization_and_sample(self):
        req = parse('OLED，输入5V，板尺寸30×20mm，成本不超过20元')
        plan = planning.build(req,acceptance.build(req))
        tasks = index(plan)
        self.assertNotIn('revise',plan['gates'])
        self.assertEqual(tasks['research']['status'],'ready')
        self.assertEqual(tasks['stage.P1']['requires'],['research'])
        self.assertEqual(tasks['stage.P0']['status'],'waiting')
        self.assertEqual(tasks['review']['status'],'waiting')
        self.assertEqual(tasks['stage.P4']['blocked_by'],['approval'])
        self.assertIn('sample',tasks['verify.oled']['blocked_by'])

    def test_conflicts_and_unknowns_never_schedule_search(self):
        for text in ['呼吸灯，输入5V，输入9V','温湿度计，输入5V或9V']:
            req = parse(text)
            plan = planning.build(req,acceptance.build(req))
            self.assertNotIn('research',index(plan))
            self.assertTrue(plan['ready'])
            self.assertEqual(plan['ready'],['stage.P1'])
            self.assertTrue(plan['conflicts'] or plan['unparsed'])

    def test_skipped_owners_cannot_issue_side_tasks(self):
        stages.init(self.project,skip=['P0','P1'])
        plan = self.plan(self.project)
        self.assertEqual(plan['ready'],[])
        tasks = index(plan)
        self.assertIn('skip.P1',tasks['research']['blocked_by'])
        self.assertIn('skip.P0',tasks['ask.brightness']['blocked_by'])
        self.assertEqual(tasks['verify.reuse']['gates'],['skip.P1'])
        self.assertIn('skip.P1',tasks['verify.reuse']['blocked_by'])
        self.assertIn('skip.P1',tasks['stage.P12']['blocked_by'])

    def test_custom_stage_reorders_display_not_owners_and_invalidates(self):
        stages.init(self.project)
        old = self.plan(self.project)
        custom = catalog.add(self.project,'独立复核','P1','before')['id']
        with self.assertRaisesRegex(ValueError,'重新规划'):
            planning.validate(old,self.req,self.criteria,project=self.project)
        tasks = index(self.plan(str(self.project)))
        self.assertEqual(tasks['research']['owner']['stage_key'],'P1')
        self.assertEqual(tasks['research']['owner']['number'],'P2')
        self.assertIn('stage.'+custom,tasks['stage.P1']['requires'])
        self.assertEqual(tasks['stage.'+custom]['requires'],[])
        self.assertEqual(tasks['stage.'+custom]['outputs'],catalog.custom(self.project)[custom]['rule']['files'])

    def test_changed_directory_during_build_is_rejected(self):
        stages.init(self.project)
        original = planning._directory(self.project)
        with patch.object(planning,'_directory',side_effect=[original,original[:-1]]):
            with self.assertRaisesRegex(ValueError,'工序目录已变化'): self.plan(self.project)

    def test_changed_requirements_criteria_and_plan_are_rejected(self):
        old = self.plan()
        req = parse(LAMP.replace('8','9'))
        with self.assertRaises(ValueError): planning.build(req,self.criteria)
        with self.assertRaises(ValueError): planning.validate(old,req,acceptance.build(req))
        edited = copy.deepcopy(self.criteria)
        edited['criteria'][0]['blocked_by'] = []
        with self.assertRaises(ValueError): planning.build(self.req,edited)
        old['ready'].append('stage.P6')
        with self.assertRaises(ValueError): planning.validate(old,self.req,self.criteria)

    def test_graph_errors_and_stable_layers(self):
        def task(name,*parents): return dict(id=name,requires=parents,gates=[])
        for tasks in [[task('a','b'),task('b','a')],[task('a','a')],[task('a','missing')],
                      [task('a'),task('a')],[task('a'),task('b','a','a')]]:
            with self.assertRaises(ValueError): planning.schedule(tasks)
        rows = [task('z','b','a'),task('b'),task('a')]
        self.assertEqual(planning.schedule(rows)[1],[['a','b'],['z']])
        self.assertEqual(planning.schedule(rows),planning.schedule(rows[::-1]))

    def test_cli_export_read_only_and_check(self):
        stages.init(self.project)
        before = {p:p.read_bytes() for p in self.project.rglob('*') if p.is_file()}
        cli = [sys.executable,'-B','-m']
        h1,h2,h3 = [self.root/k for k in ['h1','h2','h3']]
        req,criteria,plan = h1/'requirements.json',h2/'acceptance.json',h3/'execution_plan.json'
        def invoke(*args,code=0):
            result = subprocess.run([*cli,*args],capture_output=True)
            self.assertEqual(result.returncode,code,result.stderr)
            return result.stdout
        invoke('reda.requirements',LAMP,'--out',h1)
        invoke('reda.acceptance',req,'--out',h2)
        args = ['reda.planning',req,criteria,'--project',self.project]
        invoke(*args,'--out',h3)
        self.assertEqual(json.loads(invoke(*args)),json.loads(plan.read_bytes()))
        invoke(*args,'--check',plan)
        invoke(*args,'--out',h3,code=2)
        self.assertEqual(before,{p:p.read_bytes() for p in self.project.rglob('*') if p.is_file()})
        plan.write_text('{}')
        invoke(*args,'--check',plan,code=2)
        self.assertEqual(plan.read_text(),'{}')
