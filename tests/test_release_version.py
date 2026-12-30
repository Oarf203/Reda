"""Reda's Z boundary, desktop metadata and local version changes."""
import json
from pathlib import Path
import runpy
import tempfile
import tomllib
import unittest
from unittest.mock import patch

from reda.core.version import MILESTONE, VERSION, version_for
from reda.integrations import gateway
from scripts import release_version as release


class ReleaseVersions(unittest.TestCase):
    def test_milestones_and_round_boundaries(self):
        cases = {
            'A': '0.1.0', 'Y.7': '0.25.7', 'Z': '1.0.0', 'Z.1': '1.0.1',
            'AA': '1.1.0', 'AF.4': '1.6.4', 'AG.1': '1.7.1', 'AH.4': '1.8.4',
            'AH.10': '1.8.10', 'AI': '1.9.0', 'AJ': '1.10.0', 'AY': '1.25.0', 'AZ': '2.0.0',
            'AZ.2': '2.0.2', 'BA': '2.1.0', 'BZ': '3.0.0', 'ZZ': '27.0.0',
            'AAA': '27.1.0',
        }
        for topic, expected in cases.items():
            with self.subTest(topic=topic):
                self.assertEqual(version_for(topic), expected)

    def test_bad_milestones(self):
        for bad in ('', 'ah', 'Ab.1', ' AH', 'AH-39', 'AH.', 'AH.-1', 'Z.01', 'AH.1.1',
                    'v1.8.4', 'AA.65535', 'ZZZZZZ', 'AH.4+local'):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                version_for(bad)

    def test_build_and_engine_use_the_same_version(self):
        self.assertEqual(release.checked_version(), VERSION)
        self.assertEqual(version_for(MILESTONE), VERSION)
        shell = release.ROOT / 'shell'
        package = tomllib.loads((shell/'Cargo.toml').read_text('utf8'))['package']
        lock = tomllib.loads((shell/'Cargo.lock').read_text('utf8'))['package']
        self.assertEqual(package['version'], VERSION)
        self.assertEqual([p['version'] for p in lock if p['name']=='reda-shell'], [VERSION])
        self.assertEqual(json.loads((shell/'tauri.conf.json').read_text('utf8'))['version'], VERSION)
        build = runpy.run_path(str(release.ROOT/'scripts/build-portable.py'))
        metadata = build['launcher_version']()
        self.assertIn(f'AssemblyInformationalVersion("{VERSION}")', metadata)
        self.assertIn(f'AssemblyFileVersion("{VERSION}.0")', metadata)
        hello = dict(protocolVersion=gateway._PROTOCOL, serverInfo=dict(name='easyeda-gateway', version='1'),
                     capabilities=dict(tools={}))
        with patch.object(gateway, '_rpc', return_value=hello) as rpc:
            gateway._handshake(12345, 'fixture')
        self.assertEqual(rpc.call_args_list[0].args[3]['clientInfo'], dict(name='Reda', version=VERSION))

    def copy_tree(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for name in release.FIELDS:
            path = root / name
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_bytes((release.ROOT / name).read_bytes())
        return root

    def test_switch_keeps_history_dependencies_and_line_endings(self):
        root = self.copy_tree()
        lock = root/'shell/Cargo.lock'
        extra = f'\r\n[[package]]\r\nname = "other"\r\nversion = "{VERSION}"\r\n'.encode()
        with lock.open('ab') as file:
            file.write(extra)
        readme = root/'README.md'
        history = readme.read_bytes().splitlines()[3:]
        for label, expected in [('AY.9', '1.25.9'), ('AZ', '2.0.0'), ('BA', '2.1.0')]:
            self.assertEqual(release.set_milestone(label, root), expected)
            self.assertEqual(release.checked_version(root), expected)
            self.assertEqual(release.plan(root, label)[2], {})
            self.assertEqual(runpy.run_path(str(root/release.SOURCE))['VERSION'], expected)
            self.assertTrue(lock.read_bytes().endswith(extra))
            self.assertEqual(readme.read_bytes().splitlines()[3:], history)

    def test_mismatch_detected_and_missing_field_never_partially_written(self):
        root = self.copy_tree()
        path = root/'shell/tauri.conf.json'
        path.write_text('{"version":"9.99.1"}', encoding='utf8')
        with self.assertRaisesRegex(ValueError, 'tauri.conf.json'):
            release.checked_version(root)
        path.write_text('{}', encoding='utf8')
        original = {f: (root/f).read_bytes() for f in release.FIELDS}
        with self.assertRaisesRegex(ValueError, 'tauri.conf.json'):
            release.set_milestone('AZ', root)
        self.assertEqual(original, {f: (root/f).read_bytes() for f in release.FIELDS})

    def test_interrupted_write_restores_previous_versions(self):
        root = self.copy_tree()
        original = {f: (root/f).read_bytes() for f in release.FIELDS}
        replace = release.os.replace

        def fail_once(source, dest):
            if dest.name == 'Cargo.lock':
                raise OSError('fixture')
            replace(source, dest)

        with patch.object(release.os, 'replace', side_effect=fail_once), self.assertRaisesRegex(OSError, 'fixture'):
            release.set_milestone('BA.15' if MILESTONE!='BA.15' else 'AZ', root)
        self.assertEqual(original, {f: (root/f).read_bytes() for f in release.FIELDS})
        self.assertEqual(len([p for p in root.rglob('*') if p.is_file()]), len(original))
