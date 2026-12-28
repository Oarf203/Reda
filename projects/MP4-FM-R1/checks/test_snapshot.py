"""R1 negative controls. All edits are confined to temporary copies or memory."""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import check_routes
import verify_project as verify
from board_index import BOARD, ROOT
from reda.understanding.native import read


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        # Only copy recorded files. Never include local state or optional media.
        temporary = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.copy = temporary / ROOT.name
        self.copy.mkdir()
        listing = verify.local(verify.LISTING).read_bytes()
        for line in listing.decode('utf8').splitlines():
            _, name = line.split('  ', 1)
            src = verify.local(name)
            dst = self.copy / src.relative_to(ROOT)
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(src.read_bytes())
        self.listing = self.copy / verify.LISTING
        self.listing.write_bytes(listing)
        self.enterContext(patch.object(verify, 'ROOT', self.copy))

    def change_with_new_checksum(self, name):
        path = verify.local(name)
        before = verify.digest(name)
        path.write_bytes(path.read_bytes() + b'\n')
        after = sha256(path.read_bytes()).hexdigest()
        line = (before + '  ' + name + '\n').encode()
        listing = self.listing.read_bytes()
        self.assertEqual(listing.count(line), 1)
        self.listing.write_bytes(listing.replace(line, (after + '  ' + name + '\n').encode()))
        # A regenerated file list does not update a sign-off or a tool receipt.
        verify.inventory()

    def test_changed_board_or_model_evidence(self):
        for name in (BOARD, 'verification/model-runs.json'):
            with self.subTest(name=name):
                item = verify.local(name)
                before = item.read_bytes()
                try:
                    item.write_bytes(before + b'\n')
                    with self.assertRaisesRegex(ValueError, 'File digest mismatch'):
                        verify.inventory()
                finally:
                    item.write_bytes(before)

    def test_extra_first_article_signature(self):
        (self.copy / 'reviews/P11.json').write_bytes(b'{"approved":true}')
        with self.assertRaisesRegex(ValueError, 'Unlisted design/production file'):
            verify.inventory()
        with self.assertRaisesRegex(ValueError, 'Unexpected sign-off'):
            verify.verify_reviews()

    def test_changed_requirements_with_refreshed_listing(self):
        self.change_with_new_checksum('spec.md')
        with self.assertRaisesRegex(ValueError, 'Changed stage input spec.md'):
            verify.verify_reviews()

    def test_changed_manufacturing_bill_with_refreshed_listing(self):
        self.change_with_new_checksum('fab/BOM.csv')
        with self.assertRaisesRegex(ValueError, 'fab/BOM.csv'):
            verify.verify_fabrication()

    def test_changed_first_article_with_refreshed_listing(self):
        self.change_with_new_checksum('first-article.md')
        with self.assertRaisesRegex(ValueError, 'Document page mismatch first-article.md'):
            verify.verify_model_log(verify.verify_reviews())


class TraceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.board = read(ROOT / BOARD)
        cls.cam = check_routes.materialize()

    def test_reversed_record_order_and_endpoints_are_equivalent(self):
        pcb = deepcopy(self.board)
        for name in ('tracks', 'pins', 'vias'):
            pcb[name].reverse()
        for trace in pcb['tracks']:
            trace['a'], trace['b'] = trace['b'], trace['a']
        check_routes.check(pcb, self.cam)
        self.assertEqual(check_routes.ledger(pcb), (ROOT / 'verification/routes.csv').read_bytes())

    def test_modified_strokes_pads_or_vias_fail(self):
        for part, field, value in [('tracks', 'net', 'GND'), ('tracks', 'width', .23),
                                   ('tracks', 'layer', 'bottom'), ('vias', 'drill', .31),
                                   ('vias', 'diameter', .59), ('vias', 'net', 'V30'),
                                   ('pins', 'x', 8.5)]:
            with self.subTest(part=part, field=field):
                pcb = deepcopy(self.board)
                self.assertNotEqual(pcb[part][0][field], value)
                pcb[part][0][field] = value
                with self.assertRaises(ValueError):
                    check_routes.check(pcb, self.cam)


if __name__ == '__main__':
    unittest.main()
