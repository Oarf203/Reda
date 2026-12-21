"""Dependency closure, fallback and reuse are independent from evidence."""
from concurrent.futures import ThreadPoolExecutor
import unittest

from reda.knowledge import relations as graph


class Dependencies(unittest.TestCase):
    def test_typed_chain_and_cycles(self):
        g=graph.example()
        self.assertEqual(graph.KINDS,{e['kind'] for e in g['edges']})
        g['edges'].append({'from':'enclosure','to':'Q1','kind':'mechanical'})
        result=graph.analyze(g,['Q1','Q1'])
        self.assertFalse(result['full'])
        self.assertNotIn('U1',result['impacted'])
        self.assertEqual(graph.chain(result,'Q1'),[])
        self.assertEqual([e['kind'] for e in graph.chain(result,'check:clearance')],
                         ['thermal','mechanical','verification'])
        self.assertEqual(graph.analyze({'edges':g['edges'][::-1]},['Q1']),result)

    def test_unmapped_or_partial_needs_full_review(self):
        for data,key in (({},'Q1'),(dict(graph.example(),complete=False),'Q1'),
                         (graph.example(),'changed-other'),({'edges':[{}]},'X')):
            result=graph.analyze(data,[key])
            self.assertTrue(result['full'])
            self.assertIsNone(graph.chain(result,key))
        self.assertEqual(graph.analyze(graph.example(),[])['impacted'],[])

    def test_reuse_detaches_mutable_objects_and_scopes(self):
        def check(data):
            return [dict(id='power.stackup', nested=[data['x']])]
        rows,hit=graph.checked('project.A',{'x':1},check)
        self.assertFalse(hit)
        rows[0]['nested'].append('bad')
        self.assertEqual(graph.checked('project.A',{'x':1},check),
                         ([dict(id='power.stackup', nested=[1])],True))
        self.assertFalse(graph.checked('project.B',{'x':1},check)[1])
        self.assertFalse(graph.checked('project.A',{'x':1.0},check)[1])
        self.assertFalse(graph.checked('project.A',{'x':1},lambda d:[])[1])
        with ThreadPoolExecutor(max_workers=4) as pool:
            copies=list(pool.map(lambda _:graph.checked('project.A',{'x':1},check)[0],range(12)))
        self.assertEqual(len({id(r[0]['nested']) for r in copies}),12)

    def test_files_and_excess_avoid_cache(self):
        def check(data):
            return [{'x':1}]
        for value in ({'path':'a'}, {'name':'design.eprj3'}, {'x':'a'*65536}, {'src':'a/b'}):
            for _ in range(2):
                self.assertFalse(graph.checked('local',value,check)[1])
