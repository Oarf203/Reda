"""AO-01/03. Hypothetical inputs only. No purchase, network or physical tests."""
import json
import unittest
from unittest.mock import patch

from reda.checks.study import sweep
from reda.model import stage_tools, tool_registry
from reda.references import analysis, catalog, handoff, hub, service
from tests.analysis import test_ac_reference_hub


def review(**params):
    return sweep(dict(model='selection',source='给定条件',**params))


def circuit(**params):
    base = dict(kind='series',contact='NC',near_when='closed',expected=[True,False],
                supply_v=[2.4,3.2],input_v=[2.4,3.2],rating_source='给定的输入范围')
    return review(circuit={**base,**params})


PRICES = [
    ([[3,6],[8,12],[1,2],[2,3],[2,3],[5,10],[8,15],[5,8]],[34,59]),
    ([[3,6],[8,12],[2,4],[2,3],[2,3],[3,6],[8,15],[5,8]],[33,57]),
]


class Selection(unittest.TestCase):
    def test_truth_table_does_not_treat_a_controller_as_a_contact(self):
        for near in ('open','closed'):
            for contact in ('NO','NC'):
                result = circuit(near_when=near,contact=contact)
                ok = (near=='closed')==(contact=='NC')
                self.assertEqual(result['status'],'PASS' if ok else 'FAIL')
                self.assertEqual([row['on'] for row in result['states']],[ok,not ok])
                self.assertEqual([row['door'] for row in result['states']],['open','closed'])
                self.assertFalse(result['authorized'])
        self.assertEqual(circuit(kind='controller',contact='NO')['status'],'UNVERIFIED')
        self.assertEqual(circuit(kind='controller',contact='NO',observed=[True,False])['status'],'PASS')
        self.assertEqual(circuit(kind='controller',observed=[False,True])['status'],'FAIL')
        self.assertEqual(circuit(kind='unknown')['status'],'UNVERIFIED')
        self.assertEqual(circuit(near_when=None)['status'],'UNVERIFIED')
        self.assertEqual(circuit(contact=None)['status'],'UNVERIFIED')

    def test_voltage_checks_the_entire_declared_input_interval(self):
        result = circuit(input_v=[4.75,5.25])
        self.assertEqual(result['status'],'FAIL')
        self.assertAlmostEqual(result['margin_v']['low'],-2.35)
        self.assertEqual(circuit(input_v=[2.4,3.199])['status'],'FAIL')
        self.assertEqual(circuit(input_v=[2.4,3.2])['status'],'PASS')
        self.assertEqual(circuit(rating_source='')['status'],'UNVERIFIED')
        self.assertEqual(circuit(input_v=None)['status'],'UNVERIFIED')
        self.assertEqual(circuit(kind='controller',input_v=[2.2,3.3],observed=[True,False])['status'],'PASS')
        self.assertEqual(circuit(kind='controller',input_v=None,observed=[True,False])['status'],'UNVERIFIED')

    def test_totals_distinguish_optional_items_spares_and_units(self):
        for prices,expected in PRICES:
            out = review(costs=[dict(unit=row) for row in prices])
            self.assertEqual(out['totals']['required'],expected)
        rows = [dict(unit=[0.1,0.2],qty=3),dict(unit=[1,2],qty=2,group='optional'),
                dict(unit=[3,3],group='spare')]
        totals = review(costs=rows)['totals']
        self.assertEqual(totals,dict(required=[0.3,0.6],optional=[2,4],spare=[3,3],all=[5.3,7.6]))

    def test_hard_constraints_before_cell_preference_missing_is_not_false(self):
        good = dict(door=True,hold=True,immediate=True,stick=True,cells=2)
        options = {'甲':dict(good,hold=False),'乙':dict(good,cells=3),
                   '丙':dict(good,door=None,hold=None,immediate=None),
                   '丁':dict(good,hold=None),'戊':dict(good,immediate=False)}
        out = review(options=options)
        self.assertEqual(out['ranking'],['乙'])
        self.assertEqual([r['status'] for r in out['options'].values()],
                         ['FAIL','PASS','UNVERIFIED','UNVERIFIED','FAIL'])
        self.assertEqual(review(options={'乙':dict(good,cells=3),'己':good})['ranking'],['己','乙'])
        self.assertEqual(review(options={'未给节数':dict(good,cells=None)})['ranking'],['未给节数'])
        self.assertEqual(review(options={'缺项':dict(good,door=None)})['status'],'UNVERIFIED')
        relaxed = review(options={'允许定时':dict(good,hold=False)},required=['door','immediate','stick'])
        self.assertEqual(relaxed['ranking'],['允许定时'])
        self.assertNotIn('hold',relaxed['required'])

    def test_malformed_values_are_not_guessed(self):
        for args in [dict(contact='no?'),dict(supply_v=[3,2]),dict(expected=[1,0]),dict(kind='driver'),
                     dict(input_v=[True,2]),dict(input_v=[0,float('inf')]),dict(near_when='unknown')]:
            with self.subTest(args=args),self.assertRaises(ValueError):
                circuit(**args)
        for row in [dict(unit=[-1,3]),dict(unit=[3,2]),dict(unit=[1,3],qty=True),
                    dict(unit=[3,4],group='other'),dict(unit=[.001,.1])]:
            with self.assertRaises(ValueError):
                review(costs=[row])
        for params in ({},dict(costs=[]),dict(options={'未知':dict(door='yes')}),
                       dict(circuit={'kind':'controller','extra':1}),dict(options={'甲':{}},required=[]),
                       dict(options={'甲':{}},required=['cells']),dict(options={'甲':{}},required=['door','door']),
                       dict(costs=[dict(unit=[1,2])],required=['door'])):
            with self.assertRaises(ValueError):
                review(**params)


class LocalSearch(test_ac_reference_hub.Isolated):
    def test_generic_content_hit_stays_weak_when_bare_title_loses_the_only_match(self):
        index = catalog.Index(self.root)
        query = '门磁 柜灯 LED 电池'
        c = catalog.Candidate('示例','local','example','rev1',[],tags='').record()
        features = {c['id']:dict(boards=[dict(text='LED')])}
        view = service._rank_pool(self.root,index,[c],query,None,[],{},'','',set(),features)
        self.assertEqual(view['candidates'][0]['relevance'],'weak')
        report = dict(boards=[dict(components=1,nets=1,constraints=[dict(status='pass')],branches=[])],
                      facts=dict(safety=dict(status='pass')))
        index.save('analysis',c['id'],report)
        review = service.compare(self.root,'P1',index,view['search'])
        self.assertEqual(review['rows'][0]['relevance'],'weak')
        self.assertFalse(review['shortlist'])
        with self.assertRaisesRegex(ValueError,'弱相关'):
            handoff.publish(self.root,index,index.get('comparison',review['comparison']),c['id'],'选用')
        report['boards'][0]['content']='cabinet light door switch'
        index.save('analysis',c['id'],report)
        self.assertEqual(service.compare(self.root,'P1',index,view['search'])['rows'][0]['relevance'],'candidate')

    def test_tools_reach_both_early_stages_and_respect_other_catalogs(self):
        params = dict(model='selection',source='模拟',costs=[dict(unit=[3,4])])
        for stage in ('P0','P1'):
            tools = stage_tools.catalog(stage,self.root)['tools']
            self.assertIn('engineering_compare', tools)
            self.assertIn('engineering_sweep',tools)
            result = stage_tools.execute(self.root,stage,'engineering_sweep',dict(params=json.dumps(params)))
            self.assertEqual(result['totals']['required'],[3,4])
        self.assertNotIn('engineering_sweep',stage_tools.catalog('P5')['tools'])
        self.assertIn('selection',tool_registry.TOOLS['engineering_sweep'].description)

    def test_function_before_generic_hits_and_no_weak_shortlist(self):
        query = '衣柜 门磁 柜灯 LED 电池'
        index = catalog.Index(self.root)
        pool = []
        for i,title in enumerate(['LED driver','LED timer','USB LED','battery charger','door switch 柜灯']):
            candidate = catalog.Candidate(title,'local','origin'+str(i),'v'+str(i),[],tags='').record()
            pool.append(candidate)
        with patch.object(service.sources,'ti',return_value=[]),patch.object(service,'local',return_value=pool), \
                patch.object(service.content,'summary',return_value={}):
            view = service.search(self.root,'P1',index,query)
            hits = view['candidates']
            self.assertEqual(hits[0]['title'],'door switch 柜灯')
            self.assertEqual(sum(h.get('relevance')=='weak' for h in hits),4)
            self.assertFalse(analysis.weak_match('LED',['led']))
            self.assertFalse(analysis.weak_match('电池',['电池']))
            for item in pool[:-1]:
                report = dict(boards=[dict(components=1,nets=1,constraints=[dict(status='pass')],branches=[])],
                              facts=dict(safety=dict(status='pass')))
                index.save('analysis',item['id'],report)
            comparison = service.compare(self.root,'P1',index,view['search'])
            self.assertFalse(comparison['shortlist'])
            self.assertTrue(all('弱相关' in str(row['gates']) for row in comparison['rows'] if row['analyzed']))
            with self.assertRaisesRegex(ValueError,'弱相关'):
                handoff.publish(self.root,index,index.get('comparison',comparison['comparison']),pool[0]['id'],'通用')
            with patch.object(service,'local',return_value=pool[:-1]),patch.object(hub.external_search,'lookup') as net:
                data = hub.engineering_search(self.root,'P1',query,kind='reference')
                net.assert_not_called()
            self.assertEqual(data['reason'],'local_weak')
            self.assertEqual(len(data['local']),4)
            self.assertTrue(all(item['relevance']=='weak' for item in data['local']))
