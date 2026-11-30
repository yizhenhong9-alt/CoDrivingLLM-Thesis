"""M26: one frozen query, copy-only Chroma 0.4.15 layer diagnosis on Spark.

No traffic, Qwen, service, re-embedding of the corpus, or search parameter change.
Private hooks only observe this isolated diagnostic process and restore methods.
"""
import argparse
from contextlib import contextmanager, ExitStack
import functools
import hashlib
import inspect
import json
import math
import os
from pathlib import Path
import platform
import shutil
import sqlite3
import struct
import sys
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from llm_controller.local_memory import canonical, personal_path, vector
from validation.diagnose_memory_retrieval import inventory
from validation.memory_service_session import offline_env

PILOT = Path('/home/nclab/Yizhen/runs/M25-memory-on-seed0-9lGes4')
BATCH = Path('/home/nclab/Yizhen/runs/M25-intersection-memory-on-20seeds-RCULJU')
STEP = 'seed-01/live/20261128T015827Z-a5eda537/traffic/20261128T020032Z-6f641d11/step-0000.json'
SNAPSHOT = 'faa12ad6edce7001d45ee4f5b00004ce9adafe46b7a91bcf49282687a9ba90f4'


def require(ok, message):
    if not ok:
        raise ValueError(message)


def plain(value):
    if hasattr(value, 'tolist'):
        return plain(value.tolist())
    if isinstance(value, dict):
        return {str(k): plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [plain(v) for v in value]
    return value


def vector_hash(value):
    return hashlib.sha256(struct.pack('<{}f'.format(len(value)), *value)).hexdigest()


def cosine_distance(a, b):
    require(len(a) == len(b) and len(a) > 0, 'Vector shape mismatch')
    require(all(math.isfinite(x) for x in list(a)+list(b)), 'Non-finite vector')
    norm = math.sqrt(sum(x*x for x in a)*sum(x*x for x in b))
    require(norm > 0, 'Zero vector')
    return 1-sum(x*y for x, y in zip(a, b))/norm


def exact_rank(rows, query, ids=None):
    selected = None if ids is None else set(ids)
    ranked = [dict(id=r['id'], seq_id=r['seq_id'], text=r['text'],
                   distance=cosine_distance(query, r['vector']))
              for r in rows if selected is None or r['id'] in selected]
    return sorted(ranked, key=lambda r: (r['distance'], r['id']))


def compare_candidates(candidates, exact):
    """Compare distances rather than IDs: different IDs can be valid boundary ties."""
    reference = {r['id']: r['distance'] for r in exact}
    require(all(r['id'] in reference for r in candidates), 'Candidate outside its observed partition')
    best = min((reference[r['id']] for r in candidates), default=None)
    optimal = exact[0]['distance'] if exact else None
    return dict(returned_ids=[r['id'] for r in candidates], best_exact_distance=optimal,
                best_returned_exact_distance=best,
                best_distance_gap=None if best is None or optimal is None else best-optimal,
                reported_distance_max_error=max((abs(r['distance']-reference[r['id']])
                                                 for r in candidates), default=0))


def read_queue(database, dimension):
    """Read raw stored vectors from the COPY, without importing Chroma/ML."""
    connection = sqlite3.connect(database.resolve().as_uri()+'?mode=ro', uri=True)
    try:
        data = connection.execute('SELECT seq_id,id,operation,encoding,vector,metadata '
                                  'FROM embeddings_queue ORDER BY seq_id').fetchall()
    finally:
        connection.close()
    rows = []
    for seq_id, key, operation, encoding, blob, metadata in data:
        require(operation == 0 and encoding == 'FLOAT32' and
                len(blob) == dimension*4, 'Expected add-only float32 pilot queue')
        meta = json.loads(metadata)
        rows.append(dict(seq_id=seq_id, id=key, text=meta['chroma:document'],
                         vector=list(struct.unpack('<{}f'.format(dimension), blob)),
                         vector_sha256=hashlib.sha256(blob).hexdigest()))
    require(len(rows) == 396 and len({r['id'] for r in rows}) == 396,
            'Expected exactly 396 distinct pilot additions')
    return rows


def segment_state(segment):
    batch = segment._curr_batch
    return dict(hnsw_ids=sorted(segment._id_to_label),
                buffered_ids=sorted(batch.get_written_ids()),
                updates=batch.update_count, deletes=batch.delete_count,
                batch_size=segment._batch_size, sync_threshold=segment._sync_threshold,
                search_ef=segment._params.search_ef, construction_ef=segment._params.construction_ef,
                M=segment._params.M, threads=segment._params.num_threads,
                max_seq_id=segment._max_seq_id)


@contextmanager
def observe_layers(persistent, hnsw, brute_force, trace, phase):
    """Wrap actual methods, returning original objects without altering results."""
    def wrap(cls, name, layer):
        original = getattr(cls, name)

        @functools.wraps(original)
        def observed(self, query):
            q = plain(query['vectors'])
            row = dict(phase=phase[0], layer=layer, k=query['k'],
                       query_sha256=[vector_hash(v) for v in q],
                       allowed_ids=plain(query.get('allowed_ids')),
                       include_embeddings=query.get('include_embeddings'))
            trace.append(row)
            try:
                result = original(self, query)
                row['results'] = plain(result)
                if layer == 'persistent-merged':
                    row['state'] = segment_state(self)
                return result
            except Exception as error:
                row.update(error_type=type(error).__name__, error=str(error))
                raise
        return patch.object(cls, name, observed)

    with ExitStack() as stack:
        for cls, name, layer in ((persistent, 'query_vectors', 'persistent-merged'),
                                 (hnsw, 'query_vectors', 'hnsw'),
                                 (brute_force, 'query', 'buffer-brute-force')):
            stack.enter_context(wrap(cls, name, layer))
        yield


def verify_trace(trace, query_sha256):
    for phase in ('collection-query', 'adapter-search'):
        rows = [r for r in trace if r['phase'] == phase]
        require(all(any(r['layer'] == layer for r in rows) for layer in
                    ('persistent-merged', 'hnsw', 'buffer-brute-force')),
                'Missing layer hook; runtime differs from expected Chroma 0.4.15')
        require(all(r['query_sha256'] == [query_sha256] for r in rows),
                'Layers received different query vectors')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run-dir', type=Path, required=True)
    args = parser.parse_args()
    require(sys.platform == 'linux' and platform.machine() == 'aarch64' and
            sys.byteorder == 'little' and
            Path(sys.prefix) == Path('/home/nclab/Yizhen/envs/memory-chroma0415-py312'),
            'Only the existing Spark memory environment is supported')
    run = personal_path(args.run_dir)
    require(run.is_dir() and not any(run.iterdir()), 'Fresh empty run directory required')
    source = personal_path(PILOT/'test-chroma')
    require(source.is_dir() and not (source/'writer.lock').exists(),
            'Pilot missing or writer lock present; never remove it automatically')
    contract = json.loads((ROOT/'modification_reports/M25-unique-modulo-labels/'
                          'seed18-recovery-source-contract.json').read_text())
    receipt_path = personal_path(BATCH/'retained-seed0.json')
    require(hashlib.sha256(receipt_path.read_bytes()).hexdigest() ==
            contract['source_files_sha256']['retained-seed0.json'], 'Historical receipt changed')
    receipt = json.loads(receipt_path.read_text())
    before = inventory(source)
    require(before == receipt['source_database_hashes'] and receipt['count'] == 396 and
            receipt['snapshot'] == SNAPSHOT, 'Original pilot files differ from reviewed source')
    step_path = personal_path(BATCH/STEP)
    require(hashlib.sha256(step_path.read_bytes()).hexdigest() ==
            contract['source_files_sha256'][STEP], 'Historical query evidence changed')
    step = json.loads(step_path.read_text())
    historical = step['memory_queries'][0]
    require(historical['corpus_count'] == 396 and historical['snapshot_sha256'] == SNAPSHOT,
            'Expected the first seed1 query before any new write')
    clone = run/'database-copy'
    report = dict(status='initializing', source=str(source), source_files=before,
                  historical_query=historical, scope='One fixed query; diagnostic copy only', trace=[])
    try:
        shutil.copytree(str(source), str(clone))
        require(inventory(clone) == before, 'Physical copy mismatch')
        runtime = run/'runtime'
        runtime.mkdir()
        os.environ.update(offline_env(runtime))
        spec = json.loads((clone/'manifest.json').read_text())
        rows = read_queue(clone/'chroma.sqlite3', spec['dimension'])
        import importlib.metadata
        report['packages'] = {name: importlib.metadata.version(name) for name in
                              ('chromadb', 'chroma-hnswlib', 'numpy', 'torch', 'transformers')}
        require(report['packages']['chromadb'] == '0.4.15', 'Wrong Chroma version')
        from validation.serve_local_memory import verified_snapshot
        from validation.serve_local_embedding import load_encoder
        import torch
        require(torch.version.cuda is None, 'CPU-only torch required')
        torch.set_num_threads(1)
        snapshot = verified_snapshot(personal_path(Path('/home/nclab/Yizhen/runs/'
                                                        'M20-R6-minilm-acceptance-tNg6E3')))
        # Block network in this process, including accidental model downloads.
        def blocked(*unused, **kwargs):
            raise RuntimeError('Network prohibited during offline retrieval diagnosis')
        with patch('socket.socket.connect', blocked), patch('socket.socket.connect_ex', blocked):
            encode = load_encoder(snapshot, spec)
            query = vector(encode([historical['query']])[0], spec['dimension'])
        query_sha = vector_hash(query)
        (run/'query-vector.json').write_text(canonical(dict(text=historical['query'],
                    vector=query, float32_sha256=query_sha, manifest=spec))+'\n', encoding='utf-8')
        exact = exact_rank(rows, query)
        report.update(query_sha256=query_sha, exact_all=exact,
                      same_text_ids=[r['id'] for r in rows
                                     if r['text'].strip() == historical['query'].strip()])
        from chromadb.segment.impl.vector.local_persistent_hnsw import PersistentLocalHnswSegment
        from chromadb.segment.impl.vector.local_hnsw import LocalHnswSegment
        from chromadb.segment.impl.vector.brute_force_index import BruteForceIndex
        from llm_controller.chroma_memory import ChromaMemoryStore
        report['runtime_source_sha256'] = {}
        for cls in (PersistentLocalHnswSegment, LocalHnswSegment, BruteForceIndex):
            file = Path(inspect.getfile(cls))
            report['runtime_source_sha256'][file.name] = hashlib.sha256(file.read_bytes()).hexdigest()
            shutil.copyfile(str(file), str(run/(file.name+'.SOURCE')))
        phase = ['collection-query']
        with observe_layers(PersistentLocalHnswSegment, LocalHnswSegment, BruteForceIndex,
                            report['trace'], phase):
            with ChromaMemoryStore(clone, spec) as store:
                require(store.count() == 396 and store.snapshot_sha256() == SNAPSHOT,
                        'Logical copy differs before query')
                report['raw_collection'] = plain(store.collection.query(query_embeddings=[query],
                    n_results=2, include=['documents', 'metadatas', 'distances']))
                phase[0] = 'adapter-search'
                report['adapter_hits'] = store.search(query, 2)
                verify_trace(report['trace'], query_sha)
                state = next(r['state'] for r in report['trace']
                             if r['phase'] == 'collection-query' and r['layer'] == 'persistent-merged')
                require(not state['updates'] and not state['deletes'] and
                        set(state['hnsw_ids']).isdisjoint(state['buffered_ids']) and
                        set(state['hnsw_ids']) | set(state['buffered_ids']) == {r['id'] for r in rows},
                        'Unexpected replay partition; do not assume 300/96')
                report['exact_hnsw_partition'] = exact_rank(rows, query, state['hnsw_ids'])
                report['exact_buffer_partition'] = exact_rank(rows, query, state['buffered_ids'])
                references = {'hnsw': report['exact_hnsw_partition'],
                              'buffer-brute-force': report['exact_buffer_partition'],
                              'persistent-merged': exact}
                report['comparisons'] = [dict(phase=r['phase'], layer=r['layer'],
                    **compare_candidates(r['results'][0], references[r['layer']]))
                    for r in report['trace']]
                report['adapter_comparison'] = compare_candidates(report['adapter_hits'], exact)
                report['logical_copy_unchanged'] = store.count() == 396 and store.snapshot_sha256() == SNAPSHOT
                require(report['logical_copy_unchanged'], 'Logical copy mutated')
        report['status'] = 'measured'
        report['limitation'] = ('New process replay, not recovery of historical in-memory HNSW. '
            'Actual MiniLM query vector was not logged historically. Identical-file copies may rebuild '
            'different graphs. Low recall localization is separate from driving-outcome causality.')
    except BaseException as error:
        report.update(status='failed', error_type=type(error).__name__, error=str(error))
        raise
    finally:
        report['source_unchanged'] = inventory(source) == before
        if not report['source_unchanged']:
            report['status'] = 'failed-source-changed'
        (run/'layers.json').write_text(canonical(plain(report))+'\n', encoding='utf-8')
    require(report['source_unchanged'], 'Source files changed')
    print('M26 measured; source unchanged; no traffic or memory writes', flush=True)


if __name__ == '__main__':
    main()
