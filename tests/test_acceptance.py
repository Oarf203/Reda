import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from reda.acceptance import RULES, build, compare
from reda.acceptance.__main__ import render
from reda.requirements import LABELS, parse


LAMP = '帮我设计一个 Type-C 充电、单节锂电池供电的红色 LED 呼吸灯，呼吸周期约 8 秒，尽量复用现有成熟设计。'


def criterion(text,field):
    return next(c for c in build(parse(text))['criteria'] if c['field']==field)


class AcceptanceTests(unittest.TestCase):
    def test_lamp_coverage_and_provenance(self):
        self.assertEqual(set(RULES),set(LABELS))
        draft = parse(LAMP)
        plan = build(draft)
        self.assertEqual(plan['status'],'blocked')
        self.assertEqual(len(plan['criteria']),9)
        self.assertEqual(len(plan['questions']),8)
        self.assertCountEqual([c['id'] for c in plan['criteria']],['H2.'+k for k in draft['fields']])
        questions = {p['field'] for p in plan['questions']}
        for c in plan['criteria']:
            self.assertTrue(c['method'] and c['evidence_required'])
            self.assertEqual(c['source'],draft['fields'][c['field']]['evidence'])
            self.assertTrue(set(c['blocked_by'])<=questions)
            self.assertEqual(c['status'],'blocked' if c['blocked_by'] else 'unverified')
        self.assertEqual(criterion(LAMP,'reuse')['priority'],'preference')
        self.assertIn('protection',criterion(LAMP,'charging')['blocked_by'])
        self.assertIn('约 8 s',render(plan))

    def test_approximate_target_has_no_invented_tolerance(self):
        for text,field in [(LAMP,'period_s'),('温湿度计，续航约48小时','runtime_h')]:
            row = criterion(text,field)
            self.assertEqual(row['status'],'blocked')
            self.assertEqual(compare(row,row['target']['value'],row['target']['unit']),'blocked')
            self.assertTrue(any(k.endswith('tolerance') for k in row['blocked_by']))

    def test_explicit_period_interval_and_malformed_measurements(self):
        row = criterion('呼吸灯，周期7500ms至8.5秒','period_s')
        for n in (7.5,8,8.5): self.assertEqual(compare(row,n,'s'),'within')
        for n in (7.499,8.501): self.assertEqual(compare(row,n,'s'),'outside')
        for n in (True,None,'8',[8],float('nan'),float('inf')):
            self.assertEqual(compare(row,n,'s'),'unverified')
        self.assertEqual(compare(row,8000,'ms'),'unverified')
        self.assertEqual(row['status'],'unverified')

    def test_strict_and_inclusive_endpoints(self):
        row = criterion('周期大于7秒，周期不超过9秒','period_s')
        self.assertEqual(compare(row,7,'s'),'outside')
        self.assertEqual(compare(row,9,'s'),'within')
        self.assertEqual(compare(criterion('成本小于15元','cost_cny'),15,'元'),'outside')
        self.assertEqual(compare(criterion('续航至少48小时','runtime_h'),48,'h'),'within')

    def test_voltage_support_must_cover_required_range(self):
        row = criterion('输入3.0-4.2V','input_v')
        for pair in ([3,4.2],[2.8,5]): self.assertEqual(compare(row,pair,'V'),'within')
        for pair in ([3.1,5],[2,4.1],[3.6,3.6]): self.assertEqual(compare(row,pair,'V'),'outside')
        for invalid in (3.7,[4.2,3],[False,5],[3,float('nan')]):
            self.assertEqual(compare(row,invalid,'V'),'unverified')
        out = criterion('输入5V，输出3.1-3.5V','output_v')
        self.assertEqual(compare(out,3.3,'V'),'within')
        self.assertEqual(compare(out,3.6,'V'),'outside')

    def test_dimensions_are_not_area(self):
        row = criterion('板尺寸不超过3cm×20mm','board_mm')
        self.assertEqual(compare(row,[30,20],'mm'),'within')
        self.assertEqual(compare(row,[20,30],'mm'),'outside')
        self.assertEqual(compare(row,[0,10],'mm'),'unverified')
        self.assertEqual(compare(row,600,'mm'),'unverified')

    def test_excluded_function_cannot_pass_from_missing_data(self):
        row = criterion('温湿度计，不要蓝牙','bluetooth')
        self.assertIs(row['target']['value'],False)
        self.assertIn('排除',row['evidence_required'])
        self.assertEqual(compare(row,False,''),'unverified')
        self.assertEqual(criterion('低功耗温湿度计','low_power')['blocked_by'],['power_limit'])

    def test_conflicting_and_ambiguous_claims_do_not_become_targets(self):
        plan = build(parse('输入5V，输入9V，周期8秒或10秒，OLED'))
        self.assertEqual(plan['status'],'blocked')
        self.assertEqual([c['field'] for c in plan['criteria']],['oled'])
        self.assertEqual(plan['conflicts'][0]['field'],'input_v')
        self.assertEqual(plan['unparsed'][0]['quote'],'周期8秒或10秒')
        self.assertIn('输入9V',render(plan))

    def test_edited_or_stale_draft_rejected(self):
        draft = parse(LAMP)
        for path,value in [(('source','sha256'),'other'),(('source','text'),'OLED'),(('fields','cells','value'),True),
                           (('fields','period_s','operator'),'eq'),(('pending',),[]),(('schema',),'v2')]:
            changed = copy.deepcopy(draft)
            obj = changed
            for key in path[:-1]: obj = obj[key]
            obj[path[-1]] = value
            with self.subTest(path=path), self.assertRaises(ValueError): build(changed)
        self.assertEqual(build(draft),build(json.loads(json.dumps(draft,sort_keys=True))))
        self.assertNotEqual(build(draft)['requirements_sha256'],build(parse(LAMP.replace('8','9')))['requirements_sha256'])

    def test_cli_handoff_and_refuse_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root/'H1/requirements.json'
            dest = root/'H2'
            subprocess.run([sys.executable,'-B','-m','reda.requirements',LAMP,'--out',str(source.parent)],capture_output=True,check=True)
            original = source.read_bytes()
            cli = [sys.executable,'-B','-m','reda.acceptance',str(source)]
            expected = build(json.loads(original))
            self.assertEqual(json.loads(subprocess.run(cli,capture_output=True,check=True).stdout),expected)
            subprocess.run(cli+['--out',str(dest)],capture_output=True,check=True)
            self.assertEqual(json.loads((dest/'acceptance.json').read_bytes()),expected)
            report = dest/'acceptance.md'
            self.assertEqual(report.read_text(encoding='utf8'),render(expected))
            report.write_text('existing')
            self.assertEqual(subprocess.run(cli+['--out',str(dest)],capture_output=True).returncode,2)
            self.assertEqual(report.read_text(),'existing')
            self.assertEqual(source.read_bytes(),original)
            source.write_text(json.dumps(parse('输入5V，输入9V')))
            self.assertEqual(subprocess.run(cli,capture_output=True).returncode,1)
            source.write_text('{"source":{},"source":{}}')
            self.assertEqual(subprocess.run(cli,capture_output=True).returncode,2)
