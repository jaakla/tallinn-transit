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
        # All 12 transfers that the complete networks of the two commits lose, in both directions.
        pairs = [('Niidi', 'Pelguranna', 592), ('Kungla', 'Volta', 301), ('Kungla', 'Volta', 427),
                 ('Kungla', 'Volta', 597), ('Kungla', 'Kalamaja', 548), ('Kungla', 'Noblessneri', 577)]
        self.assertEqual(sorted((e['fromName'], e['toName'], e['oldMetres']) for e in report['lost']),
                         sorted(pairs + [(b, a, metres) for a, b, metres in pairs]))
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
            self.assertEqual((code, len(report['lost'])), (1, 12))

    def test_malformed_code_without_changes_asks_for_a_rerun_without_a_code(self):
        code, report, summary = run(KUNGLA['good'], KUNGLA['good'], '--accept=yes')
        self.assertEqual((code, report['status'], report['changesSha256']), (1, 'failed', None))
        self.assertIn('jäta väli `accept_changes` tühjaks', summary)
        self.assertNotIn('sisesta kinnituskood', summary)  # The report has no code to enter.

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
        self.build, self.publish = self.walk['jobs']['build'], self.walk['jobs']['publish']
        self.steps = self.build['steps']

    def index(self, text):
        return next(i for i, step in enumerate(self.steps) if text in step.get('run', '') or text == step['name'])

    def test_workflows_that_push_to_main_wait_for_each_other(self):
        self.assertEqual(self.walk['concurrency'], self.gtfs['concurrency'])
        self.assertEqual((self.walk['concurrency']['queue'], self.walk['concurrency']['cancel-in-progress']), ('max', False))
        for job in [self.build, self.publish, self.gtfs['jobs']['update']]:
            self.assertNotIn('concurrency', job)  # One group is held from the first checkout to the push.
            self.assertEqual(job['steps'][0]['with']['ref'], 'main')  # A run that waited starts from the new main.

    def test_nothing_is_built_or_published_when_upstream_is_unchanged(self):
        for step in self.steps[self.index('update-walk.py') + 1:]:
            if step['name'] != 'Preserve the transfer report':
                self.assertIn("steps.refresh.outputs.changed == 'true'", step['if'])
        self.assertEqual(self.publish['if'], "needs.build.outputs.changed == 'true'")

    def test_transfer_report_is_kept_before_any_other_check_can_fail(self):
        order = [self.index(text) for text in [
            'pipeline.py', 'compare-walk-transfers.py', 'stage-walk-refresh.py', 'Preserve the transfer report',
            '--check-built', 'npm test', 'npm run test:browser', 'Package the tested files']]
        self.assertEqual(order, sorted(order))
        self.assertEqual(order[:4], list(range(order[0], order[0] + 4)))
        self.assertIn('always()', self.steps[order[3]]['if'])
        for step in self.steps:
            self.assertNotIn('continue-on-error', step)

    def test_only_the_tree_staged_after_the_comparison_is_published(self):
        tree = '${{ steps.stage.outputs.tree }}'
        self.assertIn('stage-walk-refresh.py', next(step for step in self.steps if step.get('id') == 'stage')['run'])
        self.assertEqual(self.build['outputs']['tree'], tree)
        self.assertEqual(self.steps[self.index('Package the tested files')]['env']['STAGED_TREE'], tree)

    def test_only_the_publish_job_can_write_and_it_runs_no_project_code(self):
        self.assertEqual(self.walk['permissions'], {'contents': 'read'})
        self.assertEqual(self.build['permissions'], {'contents': 'read'})
        self.assertIs(self.steps[0]['with']['persist-credentials'], False)
        self.assertEqual(self.publish['needs'], 'build')
        self.assertEqual([step['uses'].split('@')[0] for step in self.publish['steps'] if 'uses' in step],
                         ['actions/checkout', 'actions/download-artifact'])
        script = '\n'.join(step.get('run', '') for step in self.publish['steps'])
        self.assertNotRegex(script, r'python|node|npm|npx|scripts/|bash |sh -c')

    def test_inputs_and_outputs_reach_the_shell_only_through_the_environment(self):
        for step in self.steps + self.publish['steps']:
            self.assertNotIn('${{', step.get('run', ''))


if __name__ == '__main__':
    unittest.main()
