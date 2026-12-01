"""M28 stdlib regression: prompt provenance, exact handshake and owned shutdown."""
import copy
import json
from pathlib import Path
import signal
import tempfile
import unittest
from unittest.mock import Mock, patch

from validation.exact_prompt_preview import preview, restore_base
from validation.accept_exact_prompt import verify_hits, validate_service, CASES
from validation import memory_service_session as session

ROOT = Path(__file__).resolve().parents[1]


class PromptTests(unittest.TestCase):
    def setUp(self):
        self.record = json.loads((ROOT/'modification_reports/M28-exact-prompt-validation/frozen-preview.json').read_text())
        r = self.record
        self.step = dict(calls=[{}, dict(context=dict(vehicle_id=3), stage='action',
            parsers=dict(strict=dict(status='parsed')), raw_response=r['historical_reply'],
            messages=[dict(role='system', content=r['hnsw_prompt'])])],
            memory_queries=[dict(query=r['query'], query_sha256=r['query_sha256'],
                final_prompt_sha256=r['hnsw_prompt_sha256'], base_prompt_sha256=r['base_prompt_sha256'],
                candidates=r['historical_hits'], injected_count=2,
                snapshot_sha256=r['snapshot_sha256'], input_tokens=r['historical_input_tokens'])])
        self.diagnosis = dict(status='measured', encoder_calls=1, query_text_sha256=r['query_sha256'],
            source_unchanged={'pilot-396': True}, cases=[dict(name='pilot-396', logical_copy_unchanged=True,
                comparison=dict(samples=[dict(adapter=dict(status='ok',result=r['hnsw_hits']),
                                             exact=dict(status='ok',result=r['exact_hits']))]))])

    def test_full_frozen_prompt_roundtrip(self):
        result = preview(self.step, self.diagnosis)
        self.assertEqual(result, self.record)
        self.assertFalse(result['model_called'])
        self.assertFalse(result['token_budget_verified'])
        self.assertNotEqual(result['hnsw_prompt'], result['exact_prompt'])

    def test_corrupt_hash_rejected(self):
        self.step['memory_queries'][0]['query'] += ' '
        with self.assertRaisesRegex(ValueError, 'hash mismatch'):
            restore_base(self.step)

    def test_duplicate_vehicle_rejected(self):
        self.step['calls'].append(copy.deepcopy(self.step['calls'][1]))
        with self.assertRaisesRegex(ValueError, 'Exactly one'):
            restore_base(self.step)

    def test_unverified_source_rejected(self):
        self.diagnosis['source_unchanged']['pilot-396'] = False
        with self.assertRaisesRegex(ValueError, 'identity'):
            preview(self.step, self.diagnosis)

    def test_live_candidates_require_same_order_text_metadata_and_scores(self):
        hits = self.record['exact_hits']
        verify_hits(hits, hits)
        for mutate in ('id', 'text', 'metadata', 'score'):
            bad = copy.deepcopy(hits)
            bad[0][mutate] = 0 if mutate == 'score' else 'changed'
            with self.assertRaises(ValueError):
                verify_hits(bad, hits)
        with self.assertRaises(ValueError):
            verify_hits(list(reversed(hits)), hits)

    def client(self):
        client = Mock()
        client.status.return_value = dict(writable=False, count=396, snapshot_sha256=CASES[0][3])
        client.retrieve.return_value = self.record['exact_hits']
        client.count_messages.side_effect = lambda messages: (
            self.record['historical_input_tokens'] if messages[0]['content'] == self.record['hnsw_prompt'] else 1000)
        return client

    def test_service_to_complete_prompt_budget_and_raw_query(self):
        client = self.client()
        result = validate_service(client, copy.deepcopy(self.record))
        self.assertEqual(result['status'], 'PASS')
        client.retrieve.assert_called_once_with(self.record['query'], 2)
        client.add.assert_not_called()
        self.assertEqual(result['exact_token_receipt']['injected_count'], 2)
        self.assertEqual(result['exact_token_receipt']['input_tokens'], 1000)

    def test_tokenizer_drift_and_corpus_mutation_rejected(self):
        client = self.client()
        client.count_messages.side_effect = None
        client.count_messages.return_value = 999
        with self.assertRaisesRegex(ValueError, 'tokenizer'):
            validate_service(client, copy.deepcopy(self.record))
        client = self.client()
        client.status.side_effect = [client.status.return_value, dict(count=397)]
        with self.assertRaisesRegex(ValueError, 'changed'):
            validate_service(client, copy.deepcopy(self.record))

    def test_budget_cannot_silently_drop_a_memory(self):
        client = self.client()
        client.count_messages.side_effect = [981, 2000, 1000]
        with self.assertRaisesRegex(ValueError, 'whole-memory budget'):
            validate_service(client, copy.deepcopy(self.record))


class LifecycleTests(unittest.TestCase):
    def exercise(self, mode, announced):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)/'service'
            proc = Mock()
            proc.poll.return_value = None
            proc.wait.return_value = 0
            expected = dict(query_schema='test-schema')
            def start(command, **kwargs):
                self.command = command
                (folder/'ready.json').write_text(json.dumps(dict(manifest=expected, port=18082, writable=False)))
                (folder/'search-mode.json').write_text(json.dumps(dict(search_mode=announced, exact_matrix_cache=False)))
                return proc
            with patch.object(session, 'personal_path', side_effect=lambda p: Path(p)), \
                 patch.object(session, 'offline_env', return_value={}), \
                 patch.object(session.subprocess, 'Popen', side_effect=start):
                try:
                    with session.memory_service(folder, Path(temp)/'db', expected, 18082, search_mode=mode):
                        pass
                finally:
                    proc.send_signal.assert_called_once_with(signal.SIGINT)
                    proc.wait.assert_called_once_with(timeout=30)

    def test_exact_flag_and_handshake(self):
        self.exercise('exact', 'exact')
        self.assertEqual(self.command[-2:], ['--search-mode', 'exact'])

    def test_mismatched_mode_rejected_and_owned_child_stopped(self):
        with self.assertRaisesRegex(ValueError, 'mode mismatch'):
            self.exercise('exact', 'hnsw')

    def test_default_command_unchanged(self):
        self.exercise('hnsw', 'hnsw')
        self.assertNotIn('--search-mode', self.command)

    def test_invalid_mode_before_filesystem(self):
        with patch.object(session, 'personal_path') as path:
            with self.assertRaises(ValueError):
                with session.memory_service(None, None, {}, 18082, search_mode='bad'):
                    pass
            path.assert_not_called()


if __name__ == '__main__':
    unittest.main()
