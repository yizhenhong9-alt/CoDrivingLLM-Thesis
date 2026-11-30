"""M26 offline tests of ranking, tracing and queue guards; no Chroma/ML imports."""
import copy
import json
from pathlib import Path
import sqlite3
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from validation.trace_m25_retrieval_layers import (
    cosine_distance, exact_rank, compare_candidates, observe_layers,
    vector_hash, verify_trace, read_queue)


class Tests(unittest.TestCase):
    def test_exact_ranking_and_partition_use_same_vector(self):
        rows = [dict(id='low', seq_id=1, text='', vector=[0., 1.]),
                dict(id='same', seq_id=2, text='conflict', vector=[1., 0.]),
                dict(id='tie', seq_id=3, text='conflict', vector=[1., 0.])]
        self.assertEqual([r['id'] for r in exact_rank(rows, [1., 0.])], ['same', 'tie', 'low'])
        self.assertEqual(exact_rank(rows, [1., 0.], ['low'])[0]['distance'], 1)
        self.assertAlmostEqual(cosine_distance([2., 0.], [1., 0.]), 0)
        self.assertEqual(vector_hash([1., 0.]), vector_hash([1, 0]))

    def test_recall_gap_distinguishes_ties_and_wrong_distances(self):
        exact = [dict(id='a', distance=0.), dict(id='b', distance=0.), dict(id='c', distance=.8)]
        self.assertEqual(compare_candidates([dict(id='b', distance=0.)], exact)['best_distance_gap'], 0)
        self.assertEqual(compare_candidates([dict(id='c', distance=.2)], exact)['best_distance_gap'], .8)
        self.assertAlmostEqual(compare_candidates([dict(id='c', distance=.2)], exact)['reported_distance_max_error'], .6)
        with self.assertRaisesRegex(ValueError, 'outside'):
            compare_candidates([dict(id='unknown', distance=0.)], exact)

    def test_zero_and_shape_invalid_vectors_rejected(self):
        for a, b in [([0., 0.], [1., 0.]), ([1.], [1., 0.]), ([float('nan')], [1.])]:
            with self.assertRaises(ValueError):
                cosine_distance(a, b)

    def test_hooks_are_observational_and_restore_even_on_error(self):
        result = [[dict(id='x', distance=.8)]]
        class Hnsw:
            def query_vectors(self, query):
                return result
        class Brute:
            def query(self, query):
                return [[]]
        class Persistent(Hnsw):
            def query_vectors(self, query):
                Brute().query(query)
                return super().query_vectors(query)
        # State capture is separately mocked; methods/results are the real test doubles.
        from unittest.mock import patch
        import validation.trace_m25_retrieval_layers as module
        originals = (Persistent.query_vectors, Hnsw.query_vectors, Brute.query)
        q = dict(vectors=[[1., 0.]], k=2, allowed_ids=None, include_embeddings=False)
        unchanged = copy.deepcopy(q)
        trace, phase = [], ['collection-query']
        with patch.object(module, 'segment_state', return_value={'hnsw_ids':['x']}):
            with self.assertRaisesRegex(RuntimeError, 'deliberate'):
                with observe_layers(Persistent, Hnsw, Brute, trace, phase):
                    self.assertIs(Persistent().query_vectors(q), result)
                    phase[0] = 'adapter-search'
                    self.assertIs(Persistent().query_vectors(q), result)
                    verify_trace(trace, vector_hash([1., 0.]))
                    raise RuntimeError('deliberate')
        self.assertEqual((Persistent.query_vectors, Hnsw.query_vectors, Brute.query), originals)
        self.assertEqual(q, unchanged)
        trace[0]['query_sha256'] = ['wrong']
        with self.assertRaisesRegex(ValueError, 'different query'):
            verify_trace(trace, vector_hash([1., 0.]))
        with self.assertRaisesRegex(ValueError, 'Missing layer'):
            verify_trace([], vector_hash([1., 0.]))

    def test_sql_queue_preserves_raw_vectors_and_rejects_non_add(self):
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp)/'copy.sqlite3'
            c = sqlite3.connect(str(file))
            c.execute('CREATE TABLE embeddings_queue (seq_id INTEGER,id TEXT,operation INTEGER,'
                      'encoding TEXT,vector BLOB,metadata TEXT)')
            values = [(i, str(i), 0, 'FLOAT32', struct.pack('<2f', 1., 0.),
                       json.dumps({'chroma:document':'conflict'})) for i in range(1, 397)]
            c.executemany('INSERT INTO embeddings_queue VALUES (?,?,?,?,?,?)', values)
            c.commit()
            rows = read_queue(file, 2)
            self.assertEqual(len(rows), 396)
            self.assertEqual(rows[0]['seq_id'], 1)
            self.assertEqual(rows[0]['vector'], [1., 0.])
            c.execute('UPDATE embeddings_queue SET operation=1 WHERE seq_id=1')
            c.commit()
            with self.assertRaisesRegex(ValueError, 'add-only'):
                read_queue(file, 2)
            c.close()


if __name__ == '__main__':
    unittest.main(verbosity=2)
