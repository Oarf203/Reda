"""Offline synthetic observations; the extension and a live editor are not required."""
from copy import deepcopy
from hashlib import sha256
import json
import unittest

from reda.integrations.gateway_data import library_args, normalize


def reply(tool_action, **fields):
    return dict(ok=True, action=tool_action, warnings=[], **fields)


def board(count=1):
    parts = [dict(PrimitiveId=f'e{i}', Designator=f'R{i}', X=i, Y=-1.25, Rotation=90,
                  primitiveId=f'e{i}', designator=f'R{i}', Properties={'note': 'omit-this'})
             for i in range(1, count+1)]
    return reply('get_snapshot', components=parts, componentTotal=count,
                 counts=dict(tracks=4, vias=0, pours=1, fills=0),
                 outlines=[['R', 0, 0, 3, 4]], outlineIds=['e0'], outlineCount=1)


def sheet():
    part = dict(primitiveId='p1', designator='U1', x='0', y='-25.25', rotation='90',
                mirror='false', pins=[dict(pinNumber='1', pinName='omit-this', x='1', y='0')])
    return reply('get_snapshot', components=[part], otherPrimitives=[], otherCount=0, wireCount=3)


def check(target='pcb', count=0):
    data = reply('run_drc', target=target, total=count, passed=not count,
                 errorCount=count, warningCount=0, violations=[
                     dict(type='error', message='omit-this', code='omit-this', position=dict(x=0, y=1))
                     for _ in range(count)])
    if target == 'pcb':
        data.update(state='failed' if count else 'passed', failedItems=0, incomplete=False)
    return data


def library():
    item = dict(name='LM2904', uuid='d1', supplierId='C1234', libraryUuid='omit-this',
                description='omit-this', footprint=dict(name='SOIC-8', uuid='f1'),
                symbol=None, model3D=dict(name='SOIC-8', uuid='m1'))
    return reply('search_devices', devices=[item], scope='system', query='LM2904', total=1, count=1)


class GatewayDataTests(unittest.TestCase):
    def observe(self, action, data, complete=True):
        before = deepcopy(data)
        result = normalize(action, data)
        self.assertEqual(data, before)
        self.assertEqual(set(result), {'complete', 'issues', 'items', 'summary'})
        self.assertIs(result['complete'], complete, result['issues'])
        self.assertIs(bool(result['issues']), not complete)
        self.assertIsInstance(result['summary'], dict)
        self.assertTrue(all(type(item) is dict for item in result['items']))
        self.assertNotIn('omit-this', json.dumps(result, allow_nan=False))
        return result

    def test_wrong_envelope_is_not_data(self):
        for action, data in [('unknown', board()), ([], {}), ('pcb', None), ('pcb', [])]:
            self.observe(action, data, False)
        for field in ('ok', 'action', 'warnings'):
            data = board()
            del data[field]
            self.observe('pcb', data, False)
        for bad in (dict(action='set_layers'), dict(ok=1), dict(isError=1), dict(error='omit-this'),
                    dict(success=False), dict(warnings=None), dict(warnings=''), dict(truncated='false'),
                    dict(partial=True), dict(hasMore=True), dict(warnings=['omit-this']),
                    dict(status='error'), dict(blobPath='omit-this'), dict(incomplete=True)):
            self.observe('pcb', dict(board(), **bad), False)

    def test_snapshot_projection_is_numeric_and_bounded(self):
        result = self.observe('pcb', board())
        self.assertEqual(result['items'], [dict(ref='R1', x=1, y=-1.25, rotation=90, primitiveId='e1')])
        self.assertEqual(result['summary']['tracks'], 4)
        result = self.observe('schematic', sheet())
        self.assertEqual(result['items'], [dict(ref='U1', x=0, y=-25.25, rotation=90,
                                               primitiveId='p1', pinCount=1)])
        self.assertEqual(result['summary']['wireCount'], 3)
        self.observe('pcb', sheet(), False)
        self.observe('schematic', board(), False)

    def test_pcb_limit_and_inconsistent_totals(self):
        self.observe('pcb', board(200))
        self.observe('pcb', dict(board(200), componentTotal=201), False)
        self.assertEqual(len(self.observe('pcb', board(201), False)['items']), 200)
        for bad in (dict(componentTotal=False), dict(componentTotal=1.0), dict(counts={}),
                    dict(outlineCount=2), dict(outlines=[]), dict(components=[None])):
            self.observe('pcb', dict(board(), **bad), False)

    def test_no_ambiguous_or_nonfinite_poses(self):
        for value in (None, False, float('inf'), float('nan'), 'nan', '1e999', '1x', 10**500):
            data = sheet()
            data['components'][0]['x'] = value
            self.observe('schematic', data, False)
        for key, value in (('designator', 'R2'), ('X', None), ('x', True), ('Rotation', {})):
            data = board()
            data['components'][0][key] = value
            self.observe('pcb', data, False)
        for key, alias in (('primitiveId', 'PrimitiveId'), ('designator', 'Designator')):
            data = board(2)
            part = data['components'][1]
            part[key] = part[alias] = data['components'][0][key]
            self.observe('pcb', data, False)

    def test_schematic_implicit_caps_and_missing_pins(self):
        data = sheet()
        pins = data['components'][0]['pins']
        pins[:] = [dict(pinNumber=str(i), x='-2', y='3') for i in range(64)]
        self.observe('schematic', data, False)
        pins.clear()
        self.observe('schematic', data, False)
        del data['components'][0]['pins']
        self.observe('schematic', data, False)
        data = sheet()
        data['components'] = [dict(data['components'][0], designator=f'U{i}', primitiveId=f'p{i}')
                              for i in range(200)]
        result = self.observe('schematic', dict(data, warnings=['omit-this']), False)
        self.assertIsNone(result['summary']['componentTotal'])
        self.observe('schematic', dict(sheet(), otherCount=201), False)

    def test_drc_coverage_is_not_a_pass(self):
        self.assertIs(self.observe('drc', check())['summary']['passed'], True)
        result = self.observe('drc', check(count=200))
        self.assertIs(result['summary']['passed'], False)
        self.assertEqual(result['summary']['total'], 200)
        self.assertEqual(result['items'][0], dict(type='error', x=0, y=1))
        data = check(count=201)
        data['violations'].pop()
        self.observe('drc', data, False)
        self.assertEqual(len(self.observe('drc', check(count=201), False)['items']), 200)

    def test_drc_false_green_and_copper_warning(self):
        for bad in (dict(target='schematic'), dict(incomplete=True), dict(failedItems=1),
                    dict(failedItems=False), dict(state='checking'), dict(state='failed'),
                    dict(totalCount=1), dict(errorCount=1), dict(total=False), dict(passed=1),
                    dict(violations=[{}]), dict(warnings=['omit-this'])):
            result = self.observe('drc', dict(check(), **bad), False)
            self.assertIsNot(result['summary'].get('passed'), True)
        self.observe('drc', dict(check(count=1), passed=True), False)
        self.observe('drc', dict(check('schematic'), target='pcb'), False)

    def test_schematic_check_and_warnings(self):
        self.observe('erc', check('schematic'))
        self.observe('erc', check('schematic', 1))
        self.observe('erc', check(), False)
        bad = dict(check('schematic', 1), passed=True, errorCount=0, warningCount=1,
                   violations=[dict(type='warning')])
        self.observe('erc', bad, False)
        self.observe('erc', dict(check('schematic'), passed=False), False)
        self.observe('erc', dict(check('schematic'), warnings=['omit-this']), False)

    def test_ratlines_no_raw_records_or_truncated_zero(self):
        data = reply('get_unrouted', unroutedCount=100, unrouted=[dict(net='omit-this')]*100,
                     truncated=False)
        result = self.observe('unrouted', data)
        self.assertEqual(result['summary']['unroutedCount'], 100)
        for bad in (dict(unroutedCount=101), dict(unroutedCount=99), dict(truncated=True),
                    dict(truncated=0), dict(unrouted=[None]*100), dict(warnings=['omit-this'])):
            self.observe('unrouted', dict(data, **bad), False)
        self.observe('unrouted', dict(data, unroutedCount=0, unrouted=[]))

    def test_netlist_exact_digest_not_raw_text(self):
        raw = '(\r\nomit-this\r\nR1-1\r\nU1-2\r\n)\r\n'
        data = reply('get_netlist', format='Protel2', netlist=raw, empty=False)
        result = self.observe('netlist', data)
        self.assertEqual(result['summary']['sha256'], sha256(raw.encode()).hexdigest())
        self.assertEqual(result['summary']['netCount'], 1)
        for bad in (dict(netlist='; only header'), dict(netlist='NETLIST'), dict(netlist='('),
                    dict(netlist='(\n)'), dict(netlist=')\n('), dict(netlist='(\nN1\n)'),
                    dict(netlist='(\nN1\nR1-1\n)\n('), dict(format='PADS'),
                    dict(netlist=raw+'…(truncated; omit-this)'), dict(empty=True), dict(empty=0),
                    dict(format='omit-this'), dict(netlist='\ud800'), dict(warnings=['omit-this']),
                    dict(netlist={}), dict(match=None)):
            result = self.observe('netlist', dict(data, **bad), False)
            self.assertNotIn('sha256', result['summary'])

    def test_length_limit_uses_javascript_code_units(self):
        raw = '(\nN1\nR1-1\n)\n'
        data = reply('get_netlist', format='Protel2', empty=False,
                     netlist=raw + ' '*(60000-len(raw)))
        self.observe('netlist', data)
        for clipped in (data['netlist'] + ' ', data['netlist'][:-1] + '😀'):
            self.observe('netlist', dict(data, netlist=clipped), False)

    def test_sanitized_system_library_queries_only(self):
        for action in ('devices', 'models3d', 'footprints'):
            self.assertEqual(library_args(action, ' SOIC-8 '),
                             dict(action='search_'+action, limit=10, query='SOIC-8', scope='system'))
        self.assertEqual(library_args('devices', 'C1234')['lcsc'], 'C1234')
        for bad in ('', '  ', 'bad\n', '../omit-this', 'a:b', 'Bearer omit-this', 'api_key', 'a,b',
                    'x'*81, {}, None):
            with self.assertRaises(ValueError):
                library_args('devices', bad)
        with self.assertRaises(ValueError):
            library_args('bind_footprint', 'U1')

    def test_device_associations_and_page_coverage(self):
        result = self.observe('devices', library())
        self.assertEqual(result['items'], [dict(name='LM2904', uuid='d1', supplierId='C1234',
                                                footprint='SOIC-8', footprintUuid='f1',
                                                model3D='SOIC-8', model3DUuid='m1')])
        for bad in (dict(scope='project'), dict(total=None), dict(total=2), dict(count=0),
                    dict(count=True), dict(warnings=['omit-this'])):
            self.observe('devices', dict(library(), **bad), False)

    def test_no_paths_or_credentials_in_display_fields(self):
        for field, value in (('name', 'file://omit-this'), ('uuid', 'sk-omit-this'),
                             ('footprint', dict(name=r'..\omit-this')), ('supplierId', 'token_omit-this'),
                             ('model3D', dict(uuid='ghp_omit-this')), ('name', 'omit-this\u202e')):
            data = library()
            data['devices'][0][field] = value
            self.observe('devices', data, False)
        data = sheet()
        data['components'][0]['primitiveId'] = 'omit-this/part'
        self.observe('schematic', data, False)

    def test_models_and_footprints_single_page(self):
        for action in ('models3d', 'footprints'):
            data = reply('search_'+action, scope='system',
                         items=[dict(name='SOT-23', uuid='f1', description='omit-this')])
            self.observe(action, data)
            data['items'] = [dict(name='SOT-23', uuid=f'f{i}') for i in range(10)]
            self.observe(action, data, False)

    def test_stackup_preserves_only_physical_metadata(self):
        layer = dict(name='Top', type='Copper', thickness='0.035', material='Cu', note='omit-this')
        for stack in ([layer], dict(layers=[layer])):
            result = self.observe('stackup', reply('get_stackup', stackup=stack))
            self.assertEqual(result['items'][0]['thickness'], 0.035)
        for stack in (None, [], [{}], [dict(layer, thickness=False)], [dict(layer, thickness=-1)],
                      dict(layers=[layer], truncated=True), dict(layers=[layer], layerCount=2)):
            self.observe('stackup', reply('get_stackup', stackup=stack), False)
