import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from reda.requirements import parse
from reda.requirements.spec import render


LAMP = '帮我设计一个 Type-C 充电、单节锂电池供电的红色 LED 呼吸灯，呼吸周期约 8 秒，尽量复用现有成熟设计。'


class RequirementsTests(unittest.TestCase):
    def test_lamp_source_and_unknowns(self):
        doc = parse(LAMP)
        self.assertEqual(doc,parse(LAMP))
        self.assertEqual(doc['status'],'draft')
        self.assertEqual(doc['source']['sha256'],hashlib.sha256(LAMP.encode()).hexdigest())
        fields = doc['fields']
        self.assertEqual({k:f['value'] for k,f in fields.items()},dict(usb_c=True,charging=True,lithium=True,
                         cells=1,color='红色',led=True,breathing=True,period_s=8,reuse=True))
        self.assertEqual(fields['period_s']['operator'],'approx')
        self.assertEqual(fields['reuse']['operator'],'prefer')
        for item in fields.values():
            for e in item['evidence']:
                self.assertEqual(e['source'],'user')
                self.assertEqual(LAMP[e['start']:e['end']],e['quote'])
        self.assertTrue({'input_v','battery_v','charge_ma','period_tolerance','protection'} <=
                        {p['field'] for p in doc['pending']})
        self.assertEqual(set(doc['reference_search']),{'query'})
        self.assertIn('呼吸灯',doc['reference_search']['query'])
        self.assertIn('呼吸周期：约 8 s',render(doc))

    def test_sensor_and_negative_requirements(self):
        doc = parse('低功耗 OLED 温湿度计，不要蓝牙，续航至少48小时，板尺寸不超过3cm×20mm，预算20元以内')
        fields = doc['fields']
        self.assertNotIn('led',fields)
        self.assertFalse(fields['bluetooth']['value'])
        self.assertNotIn('蓝牙',doc['reference_search']['query'])
        self.assertTrue(fields['temperature_humidity']['value'])
        self.assertEqual(fields['runtime_h']['operator'],'min')
        self.assertEqual(fields['board_mm']['value'],[30,20])
        self.assertEqual(fields['board_mm']['operator'],'max')
        self.assertEqual(fields['cost_cny']['operator'],'max')

    def test_units_and_rails(self):
        doc = parse('呼吸灯，周期8000ms，输入4500mV至5.5V，电池电压3.0~4.2V，输出3300mV，充电电流0.2A，容量1.5Ah')
        f = doc['fields']
        for k,v in dict(input_v=[4.5,5.5],battery_v=[3,4.2],output_v=3.3,period_s=8,charge_ma=200,capacity_mah=1500).items():
            self.assertEqual(f[k]['value'],v)
        self.assertEqual(doc['reference_search']['voltage'],'4.5-5.5')

    def test_merge_compatible_limits(self):
        for text in ('输入5V，供电不超过6V','输入不超过6V，供电5000mV'):
            result = parse('呼吸灯，'+text)
            self.assertEqual(result['reference_search']['voltage'],'5')
            self.assertEqual(len(result['fields']['input_v']['evidence']),2)
        closed = parse('呼吸灯，输入至少3V，输入不超过5V')
        self.assertEqual(closed['reference_search']['voltage'],'3-5')
        self.assertIn('(3, 5] V',render(parse('输入大于3V，输入不超过5V')))

    def test_conflict_holds_search_and_retains_evidence(self):
        for text,k in [('输入5V，输入9V','input_v'),('输入大于5V，输入至多5V','input_v'),
                       ('输入6-3V','input_v'),('周期0秒','period_s'),('不要蓝牙，需要蓝牙','bluetooth')]:
            with self.subTest(text=text):
                doc = parse('呼吸灯，'+text)
                self.assertEqual(doc['status'],'conflict')
                self.assertNotIn(k,doc['fields'])
                self.assertIsNone(doc['reference_search'])
                self.assertEqual(doc['conflicts'][0]['items'][0]['evidence']['quote'],text.split('，')[0])

    def test_no_inferred_input_voltage(self):
        for text in ('电池电压3.0-4.2V','输出5V','输入约5V','输入不超过5V','输入大于3V，输入小于6V','电池供电3.7V'):
            with self.subTest(text=text):
                doc = parse('呼吸灯，'+text)
                self.assertNotIn('voltage',doc['reference_search'] or {})

    def test_ambiguous_or_unsupported_conditions(self):
        for text in ('输入5V或9V','供电5V±5%','5V','供电待定','不要输入5V','输入5V/9V','输入5V？','接口另议'):
            with self.subTest(text=text):
                doc = parse('呼吸灯，'+text)
                self.assertIsNone(doc['reference_search'])
                self.assertTrue(doc['unparsed'])
                self.assertNotIn('input_v',doc['fields'])

    def test_invalid_input_and_quoted_data(self):
        for raw in (None,[], '', '  ', 'a'*8001, 'a\x00b'):
            with self.assertRaises(ValueError): parse(raw)
        doc = parse('呼吸灯，<a>![x](file)')
        self.assertNotIn('<a>',render(doc))
        self.assertNotIn('![x]',render(doc))
        self.assertIsNone(doc['reference_search'])

    def test_cli_export_and_refuse_overwrite(self):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root)/'draft'
            command = [sys.executable,'-B','-m','reda.requirements']
            raw = subprocess.run(command+[LAMP],capture_output=True,check=True)
            self.assertEqual(json.loads(raw.stdout),parse(LAMP))
            args = command+[LAMP,'--out',str(folder)]
            subprocess.run(args,capture_output=True,check=True)
            self.assertEqual(json.loads((folder/'requirements.json').read_bytes()),parse(LAMP))
            spec = folder/'spec.md'
            self.assertEqual(spec.read_text(encoding='utf8'),render(parse(LAMP)))
            spec.write_text('existing')
            self.assertEqual(subprocess.run(args,capture_output=True).returncode,2)
            self.assertEqual(spec.read_text(),'existing')
            self.assertEqual(subprocess.run(command+['输入5V，输入9V'],capture_output=True).returncode,1)

    @unittest.skipUnless((Path(__file__).resolve().parents[1]/'reda/references/service.py').exists(),'P2 未安装')
    def test_p2_local_handoff(self):
        from reda.pipeline import stages
        from reda.references import service, sources, handoff
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ,REDA_CONFIG_HOME=tmp,REDA_PROJECTS=tmp,REDA_REFERENCE_ROOTS=''):
            project = Path(tmp)/'demo'
            stages.init(project)
            doc = parse('呼吸灯，输入4.5至5.5V，周期8秒')
            (project/'spec.md').write_text(render(doc),encoding='utf8')
            self.assertIn('呼吸周期：8 s',handoff.specification(project)['items'])
            design = project/'design'
            design.mkdir()
            (design/'reference.json').write_text(json.dumps(dict(title='H1 呼吸灯',input_v=[4,6])))
            (design/'demo.enet.json').write_text('{"components":{}}')
            with patch.object(sources,'request',side_effect=AssertionError('unexpected network')):
                result = service.run(project,'P1','reference_search',doc['reference_search'])
            self.assertEqual(result['voltage'],[4.5,5.5])
            self.assertIn('H1 呼吸灯',[c['title'] for c in result['candidates']])
