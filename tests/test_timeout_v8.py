import json
import socket
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from dataset import validate_dataset as ref
from experiment.runner import request
from service.backends import Models, _post, oracle
from service.errors import CallError

S = next(s for s in ref.scenarios if s['id'] == 'AI01')

class TimeoutV8Tests(unittest.TestCase):
    def test_socket_timeout_from_http(self):
        with patch('urllib.request.urlopen', side_effect=socket.timeout('timed out')):
            with self.assertRaises(CallError) as err:
                _post('http://127.0.0.1:11434/api/chat', {}, {}, time.monotonic_ns()+int(5e9))
            self.assertEqual(err.exception.kind, 'transport_or_timeout')

    def test_read_timeout(self):
        with patch('urllib.request.urlopen') as stub:
            stub.return_value.__enter__.return_value.read.side_effect = socket.timeout('timed out')
            with self.assertRaises(CallError) as err:
                _post('http://127.0.0.1:11434/api/chat', {}, {}, time.monotonic_ns()+int(5e9))
            self.assertEqual(err.exception.kind, 'transport_or_timeout')

    def run_request(self, cloud_failure=None):
        c = {'cloud_provider': 'codex_cli', 'selective_policy': 'risk_aware',
             'routing_trace': True, 'selective_local_budget_ms': 5000,
             'deadline_ms': {'simple': 14000, 'complex': 14000}}
        with tempfile.TemporaryDirectory() as td:
            from unittest.mock import MagicMock
            quota = MagicMock()
            log = Path(td)/'calls.jsonl'
            m = Models(c, quota, log)
            with patch.object(m, '_ollama', side_effect=socket.timeout('timed out')),                  patch('service.codex_cli.invoke', return_value=(json.dumps(oracle(S)), {}, {}), side_effect=cloud_failure):
                row = request(m, S, 'selective', time.monotonic_ns(), c)
            records = [json.loads(line) for line in log.read_text().splitlines()]
            self.assertEqual(records[0]['error'], 'transport_or_timeout')
            self.assertEqual(records[0]['provider'], 'local')
            self.assertEqual(records[1]['provider'], 'cloud')
            self.assertTrue(row['cloud_called'])
            self.assertEqual(row['fallback_reason'], 'transport_or_timeout')
            return row

    def test_local_timeout_cloud_success(self):
        self.assertTrue(self.run_request()['on_time_correct'])

    def test_cloud_timeout_is_request_failure(self):
        row = self.run_request(socket.timeout('timed out'))
        self.assertEqual(row['error'], 'transport_or_timeout')
        self.assertFalse(row['on_time_correct'])
        self.assertFalse(row['quota_stop'])

    def test_quota_still_stops(self):
        row = self.run_request(CallError('http_429'))
        self.assertTrue(row['quota_stop'])

    def test_auth_still_distinct(self):
        row = self.run_request(CallError('codex_chatgpt_login_required'))
        self.assertEqual(row['error'], 'codex_chatgpt_login_required')

    def test_unrelated_oserror_not_swallowed(self):
        with patch('urllib.request.urlopen', side_effect=OSError('unrelated failure')):
            with self.assertRaises(OSError):
                _post('http://127.0.0.1:11434/api/chat', {}, {}, time.monotonic_ns()+int(5e9))

if __name__ == '__main__':
    unittest.main()
