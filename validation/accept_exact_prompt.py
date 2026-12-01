"""M28 readonly exact-service and frozen action-prompt acceptance; no Qwen weights."""
import argparse
import hashlib
import json
from pathlib import Path
import platform
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from llm_controller.local_memory import canonical, personal_path
from llm_controller.memory_http import MemoryHTTPClient
from llm_controller.memory_prompt import fit_prompt
from validation.compare_m25_exact_search import PILOT, BATCH, STEP, CASES
from validation.diagnose_memory_retrieval import inventory
from validation.exact_prompt_preview import preview, require
from validation.memory_service_session import memory_service


def verify_hits(actual, expected):
    require(len(actual) == len(expected) == 2, 'Expected two exact candidates')
    for left, right in zip(actual, expected):
        require(all(left[key] == right[key] for key in ('id', 'text', 'metadata')) and
                abs(left['score']-right['score']) <= 1e-6,
                'Exact service differs from reviewed frozen search')


def validate_service(client, result):
    initial = client.status()
    require(initial['writable'] is False and initial['count'] == 396 and
            initial['snapshot_sha256'] == CASES[0][3], 'Readonly pilot identity mismatch')
    hits = client.retrieve(result['query'], 2)
    verify_hits(hits, result['exact_hits'])
    for name, candidates in [('hnsw', result['hnsw_hits']), ('exact', hits)]:
        prompt, receipt = fit_prompt(result['base_prompt'], candidates, client.count_messages,
                                    output_tokens=256, context_limit=2048)
        require(prompt == result[name+'_prompt'] and receipt['injected_count'] == 2,
                'Prompt formatting or whole-memory budget changed')
        result[name+'_token_receipt'] = receipt
    require(result['hnsw_token_receipt']['input_tokens'] == result['historical_input_tokens'],
            'Historical tokenizer/template count changed')
    final = client.status()
    require(final == initial, 'Readonly service corpus/status changed')
    result.update(status='PASS', token_budget_verified=True, service_status=final,
                  live_exact_hits=hits)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run-dir', type=Path, required=True)
    args = parser.parse_args()
    require(sys.platform == 'linux' and platform.machine() == 'aarch64' and
            Path(sys.prefix) == Path('/home/nclab/Yizhen/envs/codriving-sim-py38'),
            'Existing Spark simulation Python required; no simulation is executed')
    run = personal_path(args.run_dir)
    source = personal_path(PILOT/'test-chroma')
    require(run.is_dir() and all(p.name == 'console.txt' and p.is_file() for p in run.iterdir()) and run != source and
            source not in run.parents and run not in source.parents, 'Fresh disjoint run required')
    contract = json.loads((ROOT/'validation/m28-source-contract.json').read_text())
    paths = dict(step=BATCH/STEP,
                 diagnosis=Path('/home/nclab/Yizhen/runs/M27-exact-search-cSu7j6/diagnosis.json'))
    loaded = {}
    for name, path in paths.items():
        data = personal_path(path).read_bytes()
        require(hashlib.sha256(data).hexdigest() == contract[name], 'Frozen source hash mismatch: '+name)
        loaded[name] = json.loads(data)
    result = preview(loaded['step'], loaded['diagnosis'])
    require(not (source/'writer.lock').exists(), 'Source has writer lock; inspect manually')
    before = inventory(source)
    case = next(c for c in loaded['diagnosis']['cases'] if c['name'] == 'pilot-396')
    require(before == case['source_file_hashes'], 'Pilot files changed since M27')
    clone = run/'database-copy'
    try:
        shutil.copytree(str(source), str(clone))
        require(inventory(clone) == before, 'Database copy mismatch')
        spec = json.loads((clone/'manifest.json').read_text())
        client = MemoryHTTPClient(spec, 18082)
        with memory_service(run/'service', clone, spec, 18082,
                            qwen_tokenizer=True, search_mode='exact'):
            validate_service(client, result)
    finally:
        unchanged = inventory(source) == before
        (run/'source-integrity.json').write_text(canonical(dict(unchanged=unchanged))+'\n')
        require(unchanged, 'Original pilot files changed; inspect before any further work')
    (run/'acceptance.json').write_text(canonical(result)+'\n', encoding='utf-8')
    print('M28 PASS: readonly exact service; two complete memories; tokenizer verified; NO traffic/Qwen weights')


if __name__ == '__main__':
    main()
