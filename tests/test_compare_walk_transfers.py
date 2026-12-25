"""Lost or much longer transfers must stop a walking network refresh until a person accepts them."""
import contextlib
import copy
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import yaml

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('compare_walk_transfers', ROOT / 'scripts/compare-walk-transfers.py')
comparison = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(comparison)
KUNGLA = json.loads((ROOT / 'tests/fixtures/kungla-transfers.json').read_text())


def network(transfers, stops='ABC'):
    """Synthetic stops named by letter; transfers map 'AB' to metres."""
    return {'stops': [{'id': s, 'name': f'Stop {s}'} for s in stops],
            'transfers': [[[stops.index(pair[1]), 1, metres] for pair, metres in transfers.items() if pair[0] == s] for s in stops]}


def build(net):
    return {'network': net, 'walk': {'vertices': [0, 0], 'edges': [0]},
            'validation': {'checks': [{'id': 'walking_network', 'platforms_snapped': len(net['stops'])}]}}


def run(old, new, *args):
    """Run the command as the workflow does, on two builds; return exit code and report files."""
    with tempfile.TemporaryDirectory() as directory, \
            mock.patch.object(comparison, 'load', side_effect=[build(old), build(new)]), \
            mock.patch.dict('os.environ', GITHUB_STEP_SUMMARY=''), \
            contextlib.redirect_stdout(io.StringIO()):
        code = comparison.main([*args, '--output', directory])
        return code, json.loads((Path(directory) / 'transfers.json').read_text()), (Path(directory) / 'summary.md').read_text()


class TransferComparisonTests(unittest.TestCase):
    def pairs(self, entries):
        return [(e['from'], e['to']) for e in entries]

    def test_kungla_edit_is_stopped_and_named(self):
        code, report, summary = run(KUNGLA['good'], KUNGLA['bad'])
        self.assertEqual((code, report['status']), (1, 'failed'))
        self.assertEqual(len(report['lost']), 10)
        self.assertTrue(all('Kungla' in (e['fromName'], e['toName']) for e in report['lost']))
        self.assertEqual({e['toName'] for e in report['lost'] if e['fromName'] == 'Kungla'}, {'Volta', 'Kalamaja', 'Noblessneri'})
        self.assertEqual([(e['fromName'], e['toName'], e['oldMetres'], e['newMetres']) for e in report['grown']],
                         [('Kungla', 'Kungla', 76, 475)] * 2)
        self.assertIn('| Kungla (1214) | Kungla (1215) | 76 m | 475 m |', summary)
        self.assertIn(report['changesSha256'], summary)

    def test_unchanged_network_passes(self):
        code, report, _ = run(KUNGLA['good'], KUNGLA['good'])
        self.assertEqual((code, report['status'], report['changesSha256']), (0, 'passed', None))

    def test_growth_needs_both_more_than_100_metres_and_more_than_50_percent(self):
        for old, new, grown in [(200, 300, False), (200, 301, True),   # exactly / over both limits
                                (100, 200, False), (100, 201, True),   # exactly / over 100 m, well over 50 %
                                (300, 450, False), (300, 451, True),   # exactly / over 50 %, well over 100 m
                                (400, 590, False), (50, 149, False),   # only one limit exceeded
                                (451, 300, False)]:                    # shorter
            with self.subTest(old=old, new=new):
                report = comparison.compare(network({'AB': old}), network({'AB': new}))
                self.assertEqual(self.pairs(report['grown']), [('A', 'B')] if grown else [])
                self.assertEqual(report['lost'], [])

    def test_only_stops_in_both_builds_count_and_they_match_by_id(self):
        old = network({'AB': 100, 'BA': 100, 'BC': 100}, 'ABC')
        new = network({'AB': 100, 'BA': 100, 'DB': 50}, 'DBA')  # C is gone, D is new, the order differs.
        report = comparison.compare(old, new)
        self.assertEqual((report['lost'], report['grown'], report['transfersAdded']), ([], [], 0))
        self.assertEqual((report['stopsCompared'], report['stopsOnlyInOld'], report['stopsOnlyInNew']), (2, 1, 1))

    def test_loss_in_one_direction_is_found(self):
        report = comparison.compare(network({'AB': 100, 'BA': 100}), network({'BA': 100}))
        self.assertEqual(self.pairs(report['lost']), [('A', 'B')])

    def test_rerun_with_the_code_from_the_report_is_accepted(self):
        _, first, _ = run(KUNGLA['good'], KUNGLA['bad'])
        code, report, _ = run(KUNGLA['good'], KUNGLA['bad'], '--accept=' + first['changesSha256'])
        self.assertEqual((code, report['status']), (0, 'accepted'))
        self.assertEqual(report['lost'], first['lost'])  # Still recorded in the evidence.

    def test_code_does_not_accept_any_other_change(self):
        _, first, _ = run(KUNGLA['good'], KUNGLA['bad'])
        accept = '--accept=' + first['changesSha256']
        worse, different = copy.deepcopy(KUNGLA['bad']), copy.deepcopy(KUNGLA['bad'])
        worse['transfers'][0].pop()
        edge = next(e for e in different['transfers'][2] if e[0] == 3)
        edge[2] += 1
        for new in [worse, different]:
            code, report, summary = run(KUNGLA['good'], new, accept)
            self.assertEqual((code, report['status']), (1, 'failed'))
            self.assertNotEqual(report['changesSha256'], first['changesSha256'])
            self.assertIn('ei vasta', summary)

    def test_malformed_code_accepts_nothing_and_still_leaves_a_report(self):
        _, first, _ = run(KUNGLA['good'], KUNGLA['bad'])
        for value in ['yes', 'true', first['changesSha256'][:12], '$(id)', '--force']:
            code, report, _ = run(KUNGLA['good'], KUNGLA['bad'], '--accept=' + value)
            self.assertEqual((code, len(report['lost'])), (1, 10))

    def test_stop_names_cannot_break_the_report_table(self):
        old = network({'AB': 100})
        old['stops'][0]['name'] = 'A|B <img src=x>\nC'
        new = copy.deepcopy(old)
        new['transfers'][0] = []
        self.assertIn('| A&#124;B &lt;img src=x&gt; C (A) |', run(old, new)[2])


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.walk, self.gtfs = (yaml.safe_load((ROOT / f'.github/workflows/maintenance-{name}.yml').read_text())
                                for name in ['walk', 'gtfs'])
        self.steps = self.walk['jobs']['update']['steps']

    def index(self, text):
        return next(i for i, step in enumerate(self.steps) if text in step.get('run', ''))

    def test_jobs_that_push_to_main_wait_for_each_other_and_are_not_cancelled(self):
        self.assertEqual(self.walk['concurrency'], self.gtfs['concurrency'])
        self.assertEqual((self.walk['concurrency']['queue'], self.walk['concurrency']['cancel-in-progress']), ('max', False))
        for workflow in [self.walk, self.gtfs]:
            checkout = workflow['jobs']['update']['steps'][0]
            self.assertEqual(checkout['with']['ref'], 'main')  # A run that waited starts from the new main.

    def test_nothing_is_built_or_committed_when_upstream_is_unchanged(self):
        for step in self.steps[self.index('update-walk.py') + 1:]:
            if 'transfer report' not in step['name']:
                self.assertIn("steps.refresh.outputs.changed == 'true'", step['if'])

    def test_transfer_check_runs_after_the_build_and_before_the_commit(self):
        check = self.index('compare-walk-transfers.py')
        self.assertLess(self.index('pipeline.py'), check)
        self.assertLess(check, self.index('git commit'))
        self.assertNotIn('continue-on-error', self.steps[check])
        self.assertNotIn('always()', self.steps[self.index('git commit')]['if'])

    def test_inputs_and_outputs_reach_the_shell_only_through_the_environment(self):
        for step in self.steps:
            self.assertNotIn('${{', step.get('run', ''))


if __name__ == '__main__':
    unittest.main()
