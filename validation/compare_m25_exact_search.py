"""M27 frozen-vector retrieval replay/benchmark. Manual Spark, private copies only."""
import argparse
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import shutil
import struct
import sys
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from llm_controller.local_memory import canonical, personal_path, text_hash, vector
from llm_controller.exact_cosine import rank_chroma_rows
from validation.diagnose_memory_retrieval import inventory
from validation.memory_service_session import offline_env

PILOT = Path('/home/nclab/Yizhen/runs/M25-memory-on-seed0-9lGes4')
BATCH = Path('/home/nclab/Yizhen/runs/M25-intersection-memory-on-20seeds-RCULJU')
STEP = 'seed-01/live/20261128T015827Z-a5eda537/traffic/20261128T020032Z-6f641d11/step-0000.json'
CASES = [('pilot-396', PILOT/'test-chroma', 396,
          'faa12ad6edce7001d45ee4f5b00004ce9adafe46b7a91bcf49282687a9ba90f4'),
         ('batch-8728', BATCH/'experiment-chroma', 8728,
          '676fc9248029c7bc4d766dee91710aad64ba327f1b687d92dc16adb086ef4e86')]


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


def timed(call):
    start = time.perf_counter()
    try:
        return dict(status='ok', result=plain(call()), seconds=time.perf_counter()-start)
    except Exception as error:
        return dict(status='failed', error_type=type(error).__name__, error=str(error),
                    seconds=time.perf_counter()-start)


def compare_frozen(store, query, repeats, query_text=None):
    """Never encodes text. Every search receives this exact numeric query."""
    samples = []
    for unused in range(repeats):
        raw = timed(lambda: store.collection.query(query_embeddings=[query], n_results=2,
                    include=['documents', 'metadatas', 'distances']))
        adapter = timed(lambda: store.search(query, 2))  # Default remains HNSW.
        exact = timed(lambda: store.search_exact(query, 2))
        require(exact['status'] == 'ok', 'Exact search failed: '+str(exact))
        samples.append(dict(raw_collection=raw, adapter=adapter, exact=exact,
                            exact_metrics=dict(store.last_search_metrics)))
    read_started = time.perf_counter()
    data = store.collection.get(include=['documents', 'metadatas', 'embeddings'])
    read_seconds = time.perf_counter()-read_started
    rank_started = time.perf_counter()
    ranked = rank_chroma_rows(data, query, store.manifest['dimension'])
    rank_seconds = time.perf_counter()-rank_started
    reference = {row['id']: row for row in ranked}
    for sample in samples:
        for name in ('raw_collection', 'adapter'):
            candidate = sample[name]
            if candidate['status'] != 'ok':
                continue
            try:
                value = candidate['result']
                ids = value['ids'][0] if name == 'raw_collection' else [row['id'] for row in value]
                distances = value['distances'][0] if name == 'raw_collection' else [row['distance'] for row in value]
                require(len(ids) == len(distances), 'Misaligned candidate distances')
                require(all(key in reference for key in ids), 'Returned unknown candidate ID')
                candidate['exact_distances'] = [reference[key]['distance'] for key in ids]
                candidate['best_distance_gap'] = (min(candidate['exact_distances'])-ranked[0]['distance']) if ids else None
                candidate['reported_distance_error'] = [abs(d-reference[key]['distance'])
                                                          for key, d in zip(ids, distances)]
            except (ValueError, KeyError, IndexError, TypeError) as error:
                candidate['comparison_error'] = str(error)
    return dict(samples=samples, full_rank=[dict(rank=i+1, id=row['id'],
        distance=row['distance'], score=row['score']) for i, row in enumerate(ranked)],
        same_text_ids=[] if query_text is None else [row['id'] for row in ranked
                                                   if row['text'].strip() == query_text.strip()],
        reference_read_seconds=read_seconds, reference_validate_score_sort_seconds=rank_seconds)


def verify_added_visibility(store, query, text):
    """Only a separate scratch COPY is passed here. No new query encoding."""
    before = store.count()
    key = '!M27-exact-write-probe'
    store.add(key, text, dict(source=dict(test_only=True, method='exact-visibility-probe')), query)
    hits = store.search_exact(query, 100)
    require(store.last_search_metrics['count'] == before+1, 'Exact query used a stale corpus')
    data = store.collection.get(include=['documents', 'metadatas', 'embeddings'])
    ranked = rank_chroma_rows(data, query, store.manifest['dimension'])
    positions = [i+1 for i, row in enumerate(ranked) if row['id'] == key]
    require(len(positions) == 1, 'Added row absent from fresh exact ranking')
    return dict(id=key, before_count=before, after_count=store.count(), rank=positions[0],
                returned_in_top100=any(row['id'] == key for row in hits),
                exact_metrics=store.last_search_metrics,
                scope='One diagnostic addition to independent scratch copy; not training memory')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run-dir', required=True, type=Path)
    parser.add_argument('--repeats', type=int, default=5)
    args = parser.parse_args()
    require(sys.platform == 'linux' and platform.machine() == 'aarch64' and
            Path(sys.prefix) == Path('/home/nclab/Yizhen/envs/memory-chroma0415-py312'),
            'Existing Spark memory environment required')
    require(1 <= args.repeats <= 20, 'repeats must be 1..20')
    run = personal_path(args.run_dir)
    require(run.is_dir(), 'Fresh personal run directory required')
    for name, database, count, digest in CASES:
        database = personal_path(database)
        require(run != database and run not in database.parents and database not in run.parents,
                'Run directory must be disjoint from every original database')
    with (run/'diagnosis-started.json').open('x', encoding='utf-8') as marker:
        marker.write(canonical(dict(scope='offline-private-copy-only'))+'\n')
    contract = json.loads((ROOT/'modification_reports/M25-unique-modulo-labels/'
                          'seed18-recovery-source-contract.json').read_text(encoding='utf-8'))
    for name in (STEP, 'retained-seed0.json', 'batch-result.json'):
        path = personal_path(BATCH/name)
        require(hashlib.sha256(path.read_bytes()).hexdigest() == contract['source_files_sha256'][name],
                'Historical evidence changed: '+name)
    step = json.loads((BATCH/STEP).read_text(encoding='utf-8'))
    historical = step['memory_queries'][0]
    require(step['calls'][1]['context']['vehicle_id'] == 3 and historical['corpus_count'] == 396,
            'Expected seed1 step0 CAV3 query')
    query_text = historical['query']  # Preserve all whitespace.
    require(historical['snapshot_sha256'] == CASES[0][3] and
            historical['query_sha256'] == text_hash(query_text), 'Historical query identity mismatch')
    before, copies = {}, {}
    report = dict(status='initializing', historical=historical, cases=[], source_unchanged={})
    try:
        receipt = json.loads((BATCH/'retained-seed0.json').read_text(encoding='utf-8'))
        for name, database, count, digest in CASES:
            database = personal_path(database)
            require(not (database/'writer.lock').exists(), 'Source writer lock present; never remove it')
            before[name] = inventory(database)
            require(bool(before[name]), 'Missing source database')
            if name == 'pilot-396':
                require(before[name] == receipt['source_database_hashes'], 'Pilot physical files changed')
            clone = run/(name+'-copy')
            shutil.copytree(str(database), str(clone))
            require(inventory(clone) == before[name], 'Physical copy mismatch')
            copies[name] = clone
        runtime = run/'runtime'
        runtime.mkdir()
        os.environ.update(offline_env(runtime))
        spec = json.loads((copies['pilot-396']/'manifest.json').read_text(encoding='utf-8'))
        from validation.serve_local_memory import verified_snapshot
        from validation.serve_local_embedding import load_encoder
        from llm_controller.chroma_memory import ChromaMemoryStore
        import torch
        require(torch.version.cuda is None, 'CPU-only torch required')
        torch.set_num_threads(1)
        snapshot = verified_snapshot(personal_path(Path('/home/nclab/Yizhen/runs/M20-R6-minilm-acceptance-tNg6E3')))
        def blocked(*unused, **kwargs):
            raise RuntimeError('Network prohibited during retrieval diagnosis')
        with patch('socket.socket.connect', blocked), patch('socket.socket.connect_ex', blocked):
            encode = load_encoder(snapshot, spec)
            start = time.perf_counter()
            query = vector(encode([query_text])[0], spec['dimension'])
            report['embedding_seconds'] = time.perf_counter()-start
        report['encoder_calls'] = 1
        report['query_text_sha256'] = text_hash(query_text)
        report['query_float32_sha256'] = hashlib.sha256(struct.pack('<{}f'.format(len(query)), *query)).hexdigest()
        (run/'query-vector.json').write_text(canonical(dict(text=query_text, embedding=query,
             manifest=spec, float32_sha256=report['query_float32_sha256']))+'\n', encoding='utf-8')
        report['packages'] = {name: importlib.metadata.version(name) for name in
                              ('chromadb', 'chroma-hnswlib', 'numpy', 'torch', 'transformers')}
        for name, database, count, digest in CASES:
            row = dict(name=name, expected_count=count, source=str(database),
                       source_file_hashes=before[name], physical_copy_verified=True,
                       expected_snapshot=digest)
            report['cases'].append(row)
            with ChromaMemoryStore(copies[name], spec) as store:
                require(store.count() == count and store.snapshot_sha256() == digest, 'Logical copy boundary mismatch')
                row['comparison'] = compare_frozen(store, query, args.repeats, query_text)
                row['logical_copy_unchanged'] = store.count() == count and store.snapshot_sha256() == digest
                require(row['logical_copy_unchanged'], 'Diagnostic query changed logical corpus')
            # Independently copy source files, never the already-open persistent client.
            scratch = run/(name+'-write-probe-copy')
            shutil.copytree(str(database), str(scratch))
            require(inventory(scratch) == before[name], 'Write-probe copy mismatch')
            with ChromaMemoryStore(scratch, spec, writable=True, search_mode='exact') as store:
                require(store.count() == count and store.snapshot_sha256() == digest, 'Write-probe boundary mismatch')
                row['write_visibility'] = verify_added_visibility(store, query, query_text)
        report.update(status='measured', limitation='New-process replay, not historical in-memory HNSW recovery. '
            '8728 corpus is a latency diagnostic, not the seed1 historical corpus. No Qwen or simulation. '
            'Query embedding is generated once; benchmark excludes model loading and snapshot audit costs. '
            'No threshold, deduplication, prompt or stored-content change.')
    except BaseException as error:
        report.update(status='failed', error_type=type(error).__name__, error=str(error))
        raise
    finally:
        for name, database, count, digest in CASES:
            if name in before:
                report['source_unchanged'][name] = inventory(database) == before[name]
        if not all(report['source_unchanged'].values()):
            report['status'] = 'failed-source-changed'
        (run/'diagnosis.json').write_text(canonical(plain(report))+'\n', encoding='utf-8')
    require(all(report['source_unchanged'].values()), 'Source changed; preserve evidence')
    print('M27 measured; both sources unchanged; no traffic or Qwen', flush=True)


if __name__ == '__main__':
    main()
