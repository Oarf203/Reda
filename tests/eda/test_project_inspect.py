import json
from pathlib import Path
import tempfile
import unittest
from reda.ops.parse_eprj3 import inspect_project


class InspectTests(unittest.TestCase):
    def test_board_scope_and_placement(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            project = root / 'demo.eprj3'
            project.write_text('{"format":"folder","name":"demo"}')
            (root / 'pcb').mkdir()
            path = root / 'pcb/test.epcb2'
            rows = [('DOCHEAD', '', {'docType': 'FOOTPRINT'}),
                    ('COMPONENT', 'library', {}), ('DOCHEAD', '', {'docType': 'PCB'}),
                    ('ATTR', 'a', {'key': 'Designator', 'parentId': 'c', 'value': 'R1'}),
                    ('COMPONENT', 'c', {'x': 10, 'y': -3, 'angle': 90, 'layerId': 1}),
                    ('PAD_NET', json.dumps(['PAD_NET', 'c', '1', 'pad']), {'padNet': 'VCC'})]
            path.write_text('\n'.join(json.dumps({'type': k, 'id': i}) + '||' + json.dumps(v) + '|' for k, i, v in rows))
            original = path.read_bytes()
            board, = inspect_project(project)['boards']
            self.assertEqual(board['components'], {'R1': rows[-2][2]})
            self.assertEqual(board['nets'], ['VCC'])
            self.assertEqual(board['pads'][0]['ref'], 'R1')
            self.assertEqual(original, path.read_bytes())
            path.write_bytes(original + b'\nbroken record')
            with self.assertRaisesRegex(ValueError, 'test.epcb2:7'):
                inspect_project(project)
