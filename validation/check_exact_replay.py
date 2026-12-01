"""M29 source pinning and two-call strict replay, without models or simulation."""
import copy
import json
from pathlib import Path
import tempfile
import sys
import unittest
from unittest.mock import patch
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))
from llm_controller import exact_replay as er
from llm_controller.local_memory import text_hash
from llm_controller.memory_replay import load_config, run_replay, validate_result
from llm_controller.memory_prompt import MARKER

ROOT = Path(__file__).resolve().parents[1]


class Tests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root/'validation').mkdir()
        r = json.loads((ROOT/'modification_reports/M28-exact-prompt-validation/frozen-preview.json').read_text())
        self.accepted = copy.deepcopy(r)
        self.accepted.update(status='PASS', token_budget_verified=True)
        for name, count in [('hnsw',981), ('exact',993)]:
            self.accepted[name+'_token_receipt'] = dict(input_tokens=count, injected_count=2,
                excluded_count=0, output_tokens=256, context_limit=2048,
                final_prompt_sha256=r[name+'_prompt_sha256'])
        self.step = dict(calls=[{},dict(context=dict(vehicle_id=3,available_actions=['IDLE','FASTER','SLOWER']),
            stage='action',parsers=dict(strict=dict(status='parsed')), raw_response=r['historical_reply'],
            messages=[dict(role='system',content=r['hnsw_prompt'])])],memory_queries=[dict(
                query=r['query'], query_sha256=r['query_sha256'], final_prompt_sha256=r['hnsw_prompt_sha256'],
                base_prompt_sha256=r['base_prompt_sha256'], injected_count=2, candidates=r['historical_hits'],
                snapshot_sha256=r['snapshot_sha256'], input_tokens=981)])
        self.config = dict(format='m29-exact-frozen-v1',
            acceptance='/home/nclab/Yizhen/runs/M28-exact-prompt-l4O44X/acceptance.json',
            step='/home/nclab/Yizhen/runs/M25-intersection-memory-on-20seeds-RCULJU/'+
                 'seed-01/live/20261128T015827Z-a5eda537/traffic/20261128T020032Z-6f641d11/step-0000.json')
        self.path = self.root/'config.json'
        self.path.write_text(json.dumps(self.config))
        self.pin()
        def local(path):
            return self.root/path.name if path.as_posix() in self.config.values() else path
        self.addCleanup(patch.stopall)
        patch.object(er, 'ROOT', self.root).start()
        patch.object(er, 'personal_path', side_effect=local).start()
        patch('llm_controller.memory_replay.personal_path',side_effect=lambda p:p).start()

    def pin(self):
        contract = {}
        for name, value in [('acceptance', self.accepted), ('step',self.step)]:
            path = self.root/Path(self.config[name]).name
            path.write_text(json.dumps(value),encoding='utf-8')
            contract[name] = text_hash(path.read_text(encoding='utf-8'))
        (self.root/'validation/m29-source-contract.json').write_text(json.dumps(contract))

    def test_two_calls_same_context_only_memory_changes(self):
        bundle = load_config(self.path)
        self.assertEqual([c['input_tokens'] for c in bundle['cases']], [981,993])
        self.assertEqual(bundle['cases'][0]['context'],bundle['cases'][1]['context'])
        report = {}
        calls = []
        def complete(messages,stage,context):
            calls.append((messages,stage,context))
            return '{"vehicle_id":3,"decision":"IDLE"}'
        transport = SimpleNamespace(mode='live',max_tokens=256,last_response={'raw':'saved'},complete=complete)
        run_replay(bundle,transport,report,lambda r:None)
        validate_result(report)
        self.assertEqual(len(calls),2)
        self.assertEqual(report['actual_environment_steps'],0)
        self.assertEqual([c['memory_receipt']['condition'] for c in report['calls']],['hnsw','exact'])
        self.assertTrue(all(c['api_response'] == {'raw':'saved'} for c in report['calls']))

    def test_changed_source_bytes_rejected(self):
        with (self.root/'acceptance.json').open('a') as stream:
            stream.write(' ')
        with self.assertRaisesRegex(ValueError,'hash mismatch'):
            load_config(self.path)

    def test_prompt_alteration_rejected_even_when_source_resealed(self):
        self.accepted['exact_prompt'] += 'changed'
        self.pin()
        with self.assertRaisesRegex(ValueError,'prompt/token'):
            load_config(self.path)

    def test_changed_control_count_rejected(self):
        self.accepted['hnsw_token_receipt']['input_tokens'] = 980
        self.pin()
        with self.assertRaisesRegex(ValueError,'control'):
            load_config(self.path)

    def test_invalid_first_reply_stops_without_second_request(self):
        bundle = load_config(self.path)
        calls = []
        def complete(*unused):
            calls.append(1)
            return 'invalid'
        report = {}
        transport=SimpleNamespace(mode='live',max_tokens=256,last_response={'raw':'invalid'},complete=complete)
        with self.assertRaises(Exception):
            run_replay(bundle,transport,report,lambda r:None)
        self.assertEqual(calls,[1])
        self.assertEqual(report['status'],'failed')
        self.assertEqual(report['calls'][0]['raw_response'],'invalid')


if __name__ == '__main__':
    unittest.main()
