"""Only files that a walking network refresh is known to write may reach the commit."""
import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('stage_walk_refresh', ROOT / 'scripts/stage-walk-refresh.py')
stager = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(stager)
RECORD = 'runs/run-20270115-120000.json'
CHANGED = ['data/derived/network.json', 'data/source/tallinn-walk.osm.pbf', 'data/source/walk-acquisition.json',
           'project.yaml', 'public/data/network.json', 'validation/latest-report.json']


class StageTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.git('init', '-q')
        for path in [*CHANGED, 'README.md', 'runs/run-20261220-100056.json']:
            self.write(path, 'old')
        self.git('add', '-A')
        self.git('-c', 'user.name=t', '-c', 'user.email=t@example.invalid', 'commit', '-qm', 'base')
        for path in [*CHANGED, RECORD]:
            self.write(path, 'new')
        self.write('project.yaml', yaml.safe_dump({
            'outputs': {'network': {'path': 'data/derived/network.json'}, 'dashboard': {'path': 'dist/index.html'}},
            'sources': {'walk_osm': {'pin': {'path': 'data/source/tallinn-walk.osm.pbf'}}},
            'runs': {'latest': {'record': {'path': RECORD}, 'validation_report': {'path': 'validation/latest-report.json'}}}}))

    def write(self, path, text):
        (self.root / path).parent.mkdir(parents=True, exist_ok=True)
        (self.root / path).write_text(text)

    def git(self, *args):
        return subprocess.run(['git', *args], cwd=self.root, check=True, capture_output=True, text=True).stdout

    def staged(self):
        return self.git('diff', '--cached', '--name-only').split()

    def test_known_files_and_the_new_run_record_are_staged(self):
        self.assertEqual(stager.stage(self.root), sorted([*CHANGED, RECORD]))
        self.assertEqual(self.staged(), sorted([*CHANGED, RECORD]))
        self.assertEqual(self.git('status', '--porcelain').count('\n'), len(CHANGED) + 1)

    def test_any_other_change_is_rejected_and_nothing_is_staged(self):
        for path in ['validation/debug.json', 'data/derived/extra.json', 'runs/run-20270115-115900.json',
                     'runs/run-20261220-100056.json', 'README.md', 'new file']:
            with self.subTest(path=path):
                old = (self.root / path).read_text() if (self.root / path).exists() else None
                self.write(path, 'changed')
                with self.assertRaisesRegex(ValueError, path):
                    stager.stage(self.root)
                self.assertEqual(self.staged(), [])
                (self.root / path).unlink() if old is None else self.write(path, old)

    def test_deleted_output_is_rejected(self):
        (self.root / 'data/derived/network.json').unlink()
        with self.assertRaisesRegex(ValueError, 'network.json'):
            stager.stage(self.root)

    def test_missing_run_record_is_rejected(self):
        (self.root / RECORD).unlink()
        with self.assertRaisesRegex(ValueError, 'did not change'):
            stager.stage(self.root)

    def test_publish_job_allows_exactly_the_files_that_the_build_job_stages(self):
        workflow = yaml.safe_load((ROOT / '.github/workflows/maintenance-walk.yml').read_text())
        step = next(s for s in workflow['jobs']['publish']['steps'] if 'ALLOWED_FILES' in s.get('env', {}))
        tracked, _ = stager.expected_files(yaml.safe_load((ROOT / 'project.yaml').read_text()))
        self.assertEqual(step['env']['ALLOWED_FILES'].split('\n'), sorted(tracked))

    def test_list_from_the_real_project_matches_the_last_manual_refresh(self):
        tracked, record = stager.expected_files(yaml.safe_load((ROOT / 'project.yaml').read_text()))
        self.assertLessEqual({
            'data/derived/network.json', 'data/derived/stops.geojson', 'data/derived/walk-network.json',
            'data/source/tallinn-walk.osm.pbf', 'data/source/walk-acquisition.json', 'delivery/dashboard-evidence.json',
            'findings.md', 'index.html', 'project.yaml', 'public/data/network.json', 'public/data/project.json',
            'public/data/stops.geojson', 'public/data/walk-network.json', 'validation/latest-report.json'}, tracked)
        self.assertTrue(all((ROOT / path).is_file() for path in tracked | {record}))
        self.assertEqual(json.loads((ROOT / record).read_text())['run_id'], Path(record).stem)


if __name__ == '__main__':
    unittest.main()
