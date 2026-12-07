import importlib.util
import copy
import io
import json
import os
from contextlib import redirect_stdout
from pathlib import Path
import unittest
from unittest.mock import patch
from datetime import datetime, timezone

spec = importlib.util.spec_from_file_location('betterstack', Path(__file__).parents[1] / 'scripts/betterstack-monitoring.py')
monitoring = importlib.util.module_from_spec(spec)
spec.loader.exec_module(monitoring)


def monitor(config, monitor_id, **overrides):
    return {'id': monitor_id, 'attributes': {**config, **overrides}}


class FakeAPI:
    def __init__(self, rows=(), page_size=50):
        self.rows = copy.deepcopy(list(rows))
        self.calls = []
        self.page_size = page_size

    def __call__(self, path, method='GET', body=None):
        self.calls.append((path, method, copy.deepcopy(body)))
        if method == 'GET':
            start = int(path.split('/page/')[1]) if path.startswith('/page/') else 0
            end = start + self.page_size
            return {'data': copy.deepcopy(self.rows[start:end]),
                    'pagination': {'next': f'/page/{end}' if end < len(self.rows) else None}}
        if method == 'PATCH':
            row = next(row for row in self.rows if row['id'] == path.rsplit('/', 1)[1])
            row['attributes'].update(body)
        elif method == 'POST':
            row = monitor(body, f'created-{len(self.rows)}')
            self.rows.append(row)
        else:
            raise AssertionError('Unexpected mutation: ' + method)
        return {'data': copy.deepcopy(row)}


class MonitoringTests(unittest.TestCase):
    def setUp(self):
        environment = patch.dict(os.environ, {'BETTERSTACK_TEAM_NAME': ''})
        environment.start()
        self.addCleanup(environment.stop)

    def test_config_preserves_liveness_and_checks_each_gps_source(self):
        live, tallinn, elron = monitoring.configured_monitors()
        self.assertTrue(live['url'].endswith('/health/live'))
        self.assertEqual(live['check_frequency'], 180)
        self.assertEqual(live['request_timeout'], 10)
        for config, path in [(tallinn, '/vehicles'), (elron, '/trains')]:
            self.assertTrue(config['url'].endswith(path))
            self.assertEqual(config['monitor_type'], 'status')
            self.assertEqual(config['http_method'], 'get')
            self.assertEqual(config['check_frequency'], 300)
            self.assertEqual(config['request_timeout'], 15)
            self.assertEqual(config['confirmation_period'], 300)
            self.assertEqual(config['recovery_period'], 180)

    def test_apply_updates_existing_monitors_and_creates_only_missing(self):
        configs = monitoring.configured_monitors()
        calls = []

        def api(path, method='GET', body=None):
            calls.append((path, method, body))
            if method == 'GET':
                return {'data': [{'id': '1', 'attributes': {'url': configs[0]['url']}}]}
            return {}

        with patch.dict(os.environ, {'BETTERSTACK_TEAM_NAME': ''}):
            monitoring.apply_monitors(api)
        self.assertEqual([row[1] for row in calls], ['GET', 'PATCH', 'POST', 'POST'])
        for _, _, payload in calls[1:]:
            self.assertEqual(payload['confirmation_period'], 300)
            self.assertEqual(payload['recovery_period'], 180)
            self.assertTrue(payload['email'])
            self.assertIsNone(payload['policy_id'])
            self.assertFalse(any(payload[key] for key in ['sms', 'call', 'push', 'critical_alert', 'paused']))

    def test_migration_preserves_id_and_repeat_apply_creates_no_duplicates(self):
        live, tallinn, elron = monitoring.configured_monitors()
        legacy = next(iter(monitoring.PREVIOUS_URLS[tallinn['url']]))
        api = FakeAPI([monitor(live, 'worker'), monitor(tallinn, 'legacy',
            url=legacy, pronounceable_name='Tallinn liigub – reaalajaandmed',
            check_frequency=180, request_timeout=10)], page_size=1)
        monitoring.apply_monitors(api)
        self.assertEqual([method for _, method, _ in api.calls], ['GET', 'GET', 'PATCH', 'PATCH', 'POST'])
        self.assertEqual(api.rows[1]['id'], 'legacy')
        self.assertEqual(api.rows[1]['attributes'], tallinn)
        self.assertEqual(api.rows[2]['attributes'], elron)
        api.calls.clear()
        monitoring.apply_monitors(api)
        self.assertEqual([method for _, method, _ in api.calls], ['GET'] * 3 + ['PATCH'] * 3)
        self.assertEqual(len(api.rows), 3)

    def test_manual_migration_and_setting_or_url_drift_update_in_place(self):
        configs = monitoring.configured_monitors()
        for url_drift in [False, True]:
            with self.subTest(url_drift=url_drift):
                rows = [monitor(config, str(i)) for i, config in enumerate(configs)]
                rows[1]['attributes'].update(check_frequency=180, http_method='head', email=False)
                if url_drift:
                    rows[1]['attributes']['url'] = 'https://example.test/edited-url'
                else:
                    rows[1]['attributes']['pronounceable_name'] = 'Tallinn liigub – reaalajaandmed'
                api = FakeAPI(rows)
                monitoring.apply_monitors(api)
                self.assertEqual([method for _, method, _ in api.calls], ['GET'] + ['PATCH'] * 3)
                self.assertEqual(api.rows[1]['attributes'], configs[1])

    def test_legacy_and_current_monitor_conflict_aborts_before_any_write(self):
        live, tallinn, elron = monitoring.configured_monitors()
        legacy = next(iter(monitoring.PREVIOUS_URLS[tallinn['url']]))
        api = FakeAPI([monitor(live, 'worker'), monitor(tallinn, 'current'),
                       monitor(tallinn, 'legacy', url=legacy)], page_size=1)
        with self.assertRaisesRegex(ValueError, 'Multiple monitors'):
            monitoring.apply_monitors(api)
        self.assertTrue(all(method == 'GET' for _, method, _ in api.calls))

    def test_duplicate_last_monitor_aborts_before_any_write(self):
        configs = monitoring.configured_monitors()
        api = FakeAPI([monitor(config, str(i)) for i, config in enumerate(configs)] +
                      [monitor(configs[-1], 'duplicate')])
        with self.assertRaisesRegex(ValueError, 'Multiple monitors'):
            monitoring.apply_monitors(api)
        self.assertEqual([method for _, method, _ in api.calls], ['GET'])

    def test_conflicting_name_and_url_cannot_reuse_one_monitor(self):
        live, tallinn, _ = monitoring.configured_monitors()
        api = FakeAPI([monitor(live, 'shared', pronounceable_name=tallinn['pronounceable_name'])])
        with self.assertRaisesRegex(ValueError, 'multiple configured monitors'):
            monitoring.apply_monitors(api)
        self.assertEqual([method for _, method, _ in api.calls], ['GET'])

    def test_duplicate_config_url_or_name_aborts_before_any_write(self):
        for key in ['url', 'pronounceable_name']:
            configs = monitoring.configured_monitors()
            configs[2][key] = configs[1][key]
            api = FakeAPI()
            with patch.object(monitoring, 'configured_monitors', return_value=configs):
                with self.assertRaisesRegex(ValueError, 'Duplicate configured monitor'):
                    monitoring.apply_monitors(api)
            self.assertEqual([method for _, method, _ in api.calls], ['GET'])

    def test_team_scope_preserves_other_teams_and_unrelated_monitors(self):
        live, tallinn, elron = monitoring.configured_monitors()
        legacy = next(iter(monitoring.PREVIOUS_URLS[tallinn['url']]))
        untouched = [monitor(tallinn, 'other-team', team_name='Other'),
                     monitor(tallinn, 'other-legacy', team_name='Other', url=legacy),
                     monitor(live, 'unrelated', team_name='Transit', url='https://example.test/',
                             pronounceable_name='Unrelated')]
        api = FakeAPI(untouched + [monitor(tallinn, 'legacy', team_name='Transit', url=legacy)])
        with patch.dict(os.environ, {'BETTERSTACK_TEAM_NAME': 'Transit'}):
            monitoring.apply_monitors(api)
        self.assertEqual(api.rows[:3], untouched)
        self.assertEqual(api.rows[3]['attributes'], {**tallinn, 'team_name': 'Transit'})
        created = [body for _, method, body in api.calls if method == 'POST']
        self.assertEqual(created, [{**live, 'team_name': 'Transit'}, {**elron, 'team_name': 'Transit'}])

    def test_default_plan_is_offline_even_without_credentials(self):
        output = io.StringIO()
        with patch.dict(os.environ, {}, clear=True), patch('sys.argv', ['betterstack-monitoring.py']), \
                patch.object(monitoring, 'urlopen') as network, redirect_stdout(output):
            monitoring.main()
        network.assert_not_called()
        self.assertEqual(json.loads(output.getvalue()), monitoring.configured_monitors())

    def test_digest_paginates_and_keeps_long_running_and_recently_resolved_incidents(self):
        configs = monitoring.configured_monitors()
        monitors = [{'id': str(i), 'attributes': {**config, 'status': 'up'}} for i, config in enumerate(configs)]
        incidents = [
            {'id': 'old-open', 'attributes': {'started_at': '2026-10-01T00:00:00Z', 'resolved_at': None, 'cause': '503'}},
            {'id': 'recently-closed', 'attributes': {'started_at': '2026-10-01T00:00:00Z', 'resolved_at': '2026-10-30T07:00:00Z', 'cause': 'timeout'}},
            {'id': 'old-closed', 'attributes': {'started_at': '2026-10-01T00:00:00Z', 'resolved_at': '2026-10-02T00:00:00Z'}},
        ]
        def api(path):
            if 'monitors?' in path:
                return {'data': monitors}
            if path == '/next':
                return {'data': incidents[1:]}
            return {'data': incidents[:1], 'pagination': {'next': '/next'}}

        text = monitoring.report(api, datetime(2026, 10, 30, 8, tzinfo=timezone.utc))
        self.assertIn('old-open', text)
        self.assertIn('recently-closed', text)
        self.assertNotIn('old-closed', text)
        for config in configs:
            self.assertIn(config['pronounceable_name'], text)

    def test_digest_rejects_missing_or_duplicate_monitors_in_selected_team(self):
        configs = monitoring.configured_monitors()
        rows = [monitor(config, str(i), team_name='Transit', status='up') for i, config in enumerate(configs)]
        for invalid in [rows[:-1], rows + [monitor(configs[-1], 'duplicate', team_name='Transit')],
                        rows[:-1] + [monitor(configs[-1], 'wrong-team', team_name='Other')]]:
            with patch.dict(os.environ, {'BETTERSTACK_TEAM_NAME': 'Transit'}):
                with self.assertRaisesRegex(ValueError, 'exactly one of each monitor'):
                    monitoring.report(FakeAPI(invalid))

    def test_duplicate_monitor_aborts_instead_of_deleting_history(self):
        url = monitoring.configured_monitors()[0]['url']
        with self.assertRaises(ValueError):
            monitoring.apply_monitors(lambda _: {'data': [{'id': str(i), 'attributes': {'url': url}} for i in range(2)]})

    def test_email_uses_tls_and_configured_recipient(self):
        with patch.dict(os.environ, {
            'MONITORING_EMAIL_FROM': 'monitor@example.com', 'MONITORING_EMAIL_TO': 'owner@example.com',
            'MONITORING_SMTP_HOST': 'smtp.example.com', 'MONITORING_SMTP_PORT': '',
            'MONITORING_SMTP_USERNAME': 'monitor', 'MONITORING_SMTP_PASSWORD': 'test-only',
        }), patch.object(monitoring.smtplib, 'SMTP') as smtp, patch.object(monitoring.Path, 'read_text', return_value='report'):
            monitoring.send_report('/tmp/unused-report.txt')
        session = smtp.return_value.__enter__.return_value
        session.starttls.assert_called_once()
        session.send_message.assert_called_once()
        message = session.send_message.call_args.args[0]
        self.assertEqual(message['To'], 'owner@example.com')


if __name__ == '__main__':
    unittest.main()
