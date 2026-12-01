"""M27 stdlib doubles only; no Windows Chroma or model imports."""
import copy
import json
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
import threading
from http.server import HTTPServer
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT/'validation'))
from validation import check_chroma_memory as chroma_checks
from validation.check_local_memory import unit
from llm_controller import local_memory as lm
from llm_controller.chroma_memory import ChromaMemoryStore
from llm_controller.exact_cosine import rank_chroma_rows
from validation.compare_m25_exact_search import compare_frozen, verify_added_visibility


class Tests(unittest.TestCase):
    setUp = chroma_checks.ChromaTests.setUp
    tearDown = chroma_checks.ChromaTests.tearDown
    store = chroma_checks.ChromaTests.store

    def add(self, store, key, embedding):
        store.add(key, 'text '+key, dict(source=dict(test_only=True),
                  final_action='[1]', negotiation_result='None'), embedding)

    def test_exact_matches_independent_sqlite_reference_and_ties(self):
        with self.store(create=True, search_mode='exact') as store, lm.MemoryStore(
                self.root/'oracle.sqlite3', self.spec, create=True) as oracle:
            for key, embedding in [('z', unit()), ('a', unit()), ('orthogonal', unit(1)),
                                    ('opposite', unit(sign=-1))]:
                self.add(store, key, embedding)
                oracle.add(key, 'text '+key, dict(source=dict(test_only=True),
                           final_action='[1]', negotiation_result='None'), embedding)
            hits = store.search(unit(), 4)
            self.assertEqual([r['id'] for r in hits], ['a', 'z', 'orthogonal', 'opposite'])
            expected = oracle.search(unit(), 4)
            self.assertEqual([{k:v for k,v in h.items() if k != 'distance'} for h in hits], expected)
            self.assertEqual([r['distance'] for r in hits], [0., 0., 1., 2.])
            self.assertEqual(self.fake.collection.queries, [])

    def test_default_stays_hnsw_and_exact_finds_omitted_candidate(self):
        with self.store(create=True) as store:
            self.add(store, 'best', unit())
            self.add(store, 'wrong', unit(1))
            def omitted(**unused):
                row = self.fake.collection.rows['wrong']
                return dict(ids=[['wrong']], documents=[[row[0]]], metadatas=[[row[1]]], distances=[[1.]])
            with patch.object(self.fake.collection, 'query', side_effect=omitted):
                self.assertEqual(store.search(unit(), 1)[0]['id'], 'wrong')
                self.assertEqual(store.search_exact(unit(), 1)[0]['id'], 'best')
            self.assertEqual(store.search_mode, 'hnsw')

    def test_new_write_visible_no_stale_cache_and_payload_unchanged(self):
        with self.store(create=True, search_mode='exact') as store:
            self.add(store, 'old', unit(1))
            before = copy.deepcopy(self.fake.collection.rows)
            self.assertEqual(store.search(unit())[0]['id'], 'old')
            receipt = verify_added_visibility(store, unit(), 'query text')
            self.assertEqual(receipt['rank'], 1)
            self.assertTrue(receipt['returned_in_top100'])
            self.assertEqual(receipt['after_count'], 2)
            self.assertEqual(self.fake.collection.rows['old'], before['old'])
            self.assertEqual(store.search(unit(), 1)[0]['id'], '!M27-exact-write-probe')

    def test_empty_invalid_queries_and_mode(self):
        with self.store(create=True, search_mode='exact') as store:
            self.assertEqual(store.search(unit()), [])
            for k in (True, 0, 101):
                with self.assertRaises(ValueError): store.search(unit(), k)
            for embedding in ([], [0.]*384, [float('nan')]+[0.]*383):
                with self.assertRaises(ValueError): store.search(embedding)
        with self.assertRaises(ValueError):
            ChromaMemoryStore(self.root/'never-created', self.spec, create=True, search_mode='unknown')
        self.assertFalse((self.root/'never-created').exists())

    def test_invalid_stored_data_is_failure_not_empty_hits(self):
        with self.store(create=True) as store:
            self.add(store, 'valid', unit())
            original = self.fake.collection.get
            for fault in ('shape', 'duplicate', 'nan', 'zero', 'dimension', 'metadata'):
                def changed(**kwargs):
                    data = original(**kwargs)
                    if fault == 'shape': data['documents'] = []
                    elif fault == 'duplicate':
                        for key in data: data[key] = data[key]*2
                    elif fault == 'nan': data['embeddings'][0] = [float('nan')]+[0.]*383
                    elif fault == 'zero': data['embeddings'][0] = [0.]*384
                    elif fault == 'dimension': data['embeddings'][0] = [1.]
                    else: data['metadatas'][0] = {'codriving:metadata_json':'{}'}
                    return data
                with self.subTest(fault=fault), patch.object(self.fake.collection, 'get', side_effect=changed):
                    with self.assertRaises(ValueError): store.search_exact(unit())
                    self.assertIsNone(store.last_search_metrics)

    def test_actual_norms_inside_manifest_tolerance(self):
        with self.store(create=True) as store:
            embedding = [1.00001]+[0.]*383
            self.add(store, 'scaled', embedding)
            self.assertEqual(store.search_exact(unit())[0]['score'], 1.)

    def test_frozen_probe_does_not_encode_or_write_and_detects_gap(self):
        with self.store(create=True) as store:
            self.add(store, 'a', unit())
            self.add(store, 'b', unit(1))
            original = self.fake.collection.query
            vectors = []
            def record(**kwargs):
                vectors.extend(copy.deepcopy(kwargs['query_embeddings']))
                return original(**kwargs)
            before = store.snapshot_sha256()
            with patch.object(self.fake.collection, 'query', side_effect=record):
                result = compare_frozen(store, unit(), 2)
            self.assertEqual(vectors, [unit()]*4)
            self.assertEqual(store.snapshot_sha256(), before)
            self.assertEqual(result['full_rank'][0]['id'], 'a')
            self.assertTrue(all(s['adapter']['best_distance_gap'] == 0 for s in result['samples']))
            self.assertTrue(all(s['exact_metrics']['read_seconds'] >= 0 for s in result['samples']))

    def test_http_exact_retrieval_keeps_original_hit_contract(self):
        from llm_controller.memory_http import MemoryHTTPClient
        from validation.serve_local_memory import make_handler
        encoded = []
        class Encoder:
            manifest = self.spec
            def encode(self, texts):
                encoded.extend(texts)
                return [unit() for text in texts]
        with self.store(create=True, search_mode='exact') as store:
            memory = lm.LocalMemory(store, Encoder())
            server = HTTPServer(('127.0.0.1', 0), make_handler(self.spec, memory))
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                client = MemoryHTTPClient(self.spec, server.server_port)
                meta = dict(source=dict(test_only=True), human_question='None',
                            negotiation_result='None', final_action='[1]', comments='unchanged')
                client.add('z', 'original text', meta)
                hits = client.retrieve('\n query with whitespace ')
                self.assertEqual(hits[0]['metadata'], meta)
                self.assertEqual(hits[0]['distance'], 0.)
                self.assertEqual(encoded, ['original text', '\n query with whitespace '])
                self.assertEqual(self.fake.collection.queries, [])
            finally:
                server.shutdown()
                server.server_close()
                thread.join()

    def test_spark_diagnostic_orchestration_with_doubles_encodes_once(self):
        from validation import compare_m25_exact_search as diag
        from validation.serve_local_memory import verified_snapshot
        from validation.diagnose_memory_retrieval import inventory
        import hashlib
        root = self.root/'pipeline'
        root.mkdir()
        batch = root/'batch'
        batch.mkdir()
        cases = []
        def factory(path):
            client = chroma_checks.FakeClient()
            client.collection = chroma_checks.FakeCollection({
                'hnsw:space':'cosine', 'codriving:manifest':lm.canonical(self.spec),
                'codriving:backend':'M20-R1-chroma-0.4.15'})
            client.collection.rows = json.loads((path/'rows.json').read_text())
            return client
        for name, count in [('pilot-396', 1), ('batch-8728', 2)]:
            database = root/name
            database.mkdir()
            (database/'manifest.json').write_text(lm.canonical(self.spec))
            rows = {str(i):['past', {'codriving:metadata_json':lm.canonical(
                dict(source=dict(test_only=True)))}, unit(i)] for i in range(count)}
            (database/'rows.json').write_text(json.dumps(rows))
            with ChromaMemoryStore(database, self.spec, _client_factory=factory) as store:
                digest = store.snapshot_sha256()
            cases.append((name, database, count, digest))
        step = batch/diag.STEP
        step.parent.mkdir(parents=True)
        query_text = '\n  frozen whitespace query  '
        step.write_text(json.dumps(dict(memory_queries=[dict(query=query_text, corpus_count=396,
            snapshot_sha256=cases[0][3], query_sha256=lm.text_hash(query_text))],
            calls=[{}, dict(context=dict(vehicle_id=3))])))
        (batch/'retained-seed0.json').write_text(json.dumps(dict(
            source_database_hashes=inventory(cases[0][1]))))
        (batch/'batch-result.json').write_text('{}')
        repo = root/'repo'
        contract = repo/'modification_reports/M25-unique-modulo-labels/seed18-recovery-source-contract.json'
        contract.parent.mkdir(parents=True)
        contract.write_text(json.dumps(dict(source_files_sha256={name:hashlib.sha256(
            (batch/name).read_bytes()).hexdigest() for name in (diag.STEP,'retained-seed0.json','batch-result.json')})))
        run = root/'run'
        run.mkdir()
        encoded = []
        def load_encoder(*unused):
            def encode(texts):
                encoded.extend(texts)
                return [unit() for text in texts]
            return encode
        def path_checked(path):
            if path.as_posix().startswith('/home/nclab/Yizhen/runs/M20-R6'):
                return root/'encoder'
            return lm.personal_path(path)
        with patch.object(diag, 'ROOT', repo), patch.object(diag, 'BATCH', batch), \
             patch.object(diag, 'CASES', cases), patch.object(diag, 'personal_path', side_effect=path_checked), \
             patch.object(sys, 'platform', 'linux'), patch.object(diag.platform, 'machine', return_value='aarch64'), \
             patch.object(sys, 'prefix', '/home/nclab/Yizhen/envs/memory-chroma0415-py312'), \
             patch.object(sys, 'argv', ['compare', '--run-dir', str(run), '--repeats', '1']), \
             patch.dict(sys.modules, {'torch':NS(version=NS(cuda=None), set_num_threads=lambda n:None)}), \
             patch('validation.serve_local_memory.verified_snapshot', return_value=root/'encoder'), \
             patch('validation.serve_local_embedding.load_encoder', side_effect=load_encoder), \
             patch('llm_controller.chroma_memory._production_client', side_effect=factory), \
             patch.object(diag.importlib.metadata, 'version', return_value='test-double'):
            diag.main()
        self.assertEqual(encoded, [query_text])
        result = json.loads((run/'diagnosis.json').read_text())
        self.assertEqual(result['status'], 'measured')
        self.assertTrue(all(result['source_unchanged'].values()))
        self.assertEqual(result['encoder_calls'], 1)
        self.assertTrue(all(c['write_visibility']['after_count'] == c['expected_count']+1
                            for c in result['cases']))


if __name__ == '__main__':
    unittest.main(verbosity=2)
