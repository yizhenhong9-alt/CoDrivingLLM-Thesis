"""M37 copy-only retention of reviewed M36 seed0; never open the source DB."""
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from llm_controller.local_memory import canonical, manifest, personal_path
from llm_controller.memory_prompt import QUERY_SCHEMA
from validation.diagnose_memory_retrieval import inventory
from validation.memory_service_session import offline_env

SOURCE = Path('/home/nclab/Yizhen/runs/M36-intersection-memory-on-seed0-Xh4Mz8')
SOURCE_COMMIT = '8bae18e28f0ea67774c4b27ce346b3f3d35b2fe1'
SNAPSHOT = '89248632a74da0905202c17dcb655cedaaa78452109f79ee0b1fbc0b91981d21'
COUNT = 396
REFERENCE = ROOT/'modification_reports/M37-retained-m36-memory-on/seed0-source-contract.json'


def require(ok, message):
    if not ok:
        raise ValueError(message)


def load_evidence(source):
    from validation.accept_memory_episode import validate_episode
    from validation.run_exact_memory_batch import validate_label_episode, outcome
    reference = json.loads(REFERENCE.read_text(encoding='utf-8'))
    for name, expected in reference['source_sha256'].items():
        file = source/name
        file.resolve().relative_to(source.resolve())
        require(file.is_file() and hashlib.sha256(file.read_bytes()).hexdigest() == expected,
                'Reviewed M36 evidence hash mismatch: '+name)
    batch = json.loads((source/'batch-result.json').read_text())
    managers = list(source.glob('seed-00/live/*/result.json'))
    episodes = list(source.glob('seed-00/live/*/traffic/*/result.json'))
    require(len(managers) == len(episodes) == 1, 'Exactly one retained seed0 required')
    outer = json.loads(managers[0].read_text())
    episode = json.loads(episodes[0].read_text())
    steps = [json.loads((episodes[0].parent/name).read_text()) for name in episode['step_files']]
    validate_episode(outer, episode, steps, expected_seed=0, test_only=False)
    validate_label_episode(outer, episode, steps)
    require(batch['status'] == 'completed' and batch['seeds'] == [0] and
            batch['git_commit'] == outer['git_commit'] == episode['git_commit'] == SOURCE_COMMIT and
            episode['git_status'] == '' and len(steps) == 99 and
            outcome(episode, steps) == 'all_arrived_inferred' and
            batch['final_count'] == episode['memory_session']['final_count'] == COUNT and
            batch['final_snapshot_sha256'] == episode['memory_session']['final_snapshot_sha256'] == SNAPSHOT,
            'Wrong M36 retained boundary')
    known = {event['id']:event for step in steps for event in step['memory_updates']}
    require(len(known) == COUNT, 'Expected 396 distinct retained records')
    return dict(batch['episodes'][0]), known


def check_decision_sources():
    paths = ['highway_env', 'llm_controller', 'Run_multi_CAV_LLM.py',
             'validation/run_qwen_live_session.py', 'validation/memory_service_session.py',
             'validation/serve_local_memory.py', 'validation/serve_local_embedding.py',
             'validation/accept_memory_episode.py', 'validation/accept_memory_live_step.py']
    result = subprocess.run(['git','-c','safe.directory='+ROOT.as_posix(), 'diff',
        '--exit-code',SOURCE_COMMIT,'--']+paths,cwd=str(ROOT),capture_output=True,text=True)
    require(result.returncode == 0, 'Decision/service sources differ from retained M36; stop')
    return dict(source_commit=SOURCE_COMMIT, unchanged_paths=paths)


def verify_copy(store, known):
    require(len(known) == store.count() == COUNT and store.snapshot_sha256() == SNAPSHOT,
            'Copy count/snapshot mismatch')
    data = store.collection.get(include=['documents','metadatas'])
    require(len(data['ids']) == len(set(data['ids'])) == COUNT and set(data['ids']) == set(known) and
            len(data['documents']) == len(data['metadatas']) == COUNT, 'Copy ID/shape mismatch')
    for key, text, meta in zip(data['ids'],data['documents'],data['metadatas']):
        require(text == known[key]['text'] and
                meta == {'codriving:metadata_json':canonical(known[key]['metadata'])},
                'Copy text/metadata mismatch')


def prepare(source, run):
    source,run = personal_path(source),personal_path(run)
    require(source == SOURCE and source.is_dir() and run.is_dir() and
            source != run and source not in run.parents and run not in source.parents and
            not (run/'experiment-chroma').exists() and not (run/'retained-seed0.json').exists(),
            'Exact reviewed source and fresh disjoint target required')
    _, known = load_evidence(source)
    fingerprints = check_decision_sources()
    original = personal_path(source/'experiment-chroma')
    require(original.is_dir() and not (original/'writer.lock').exists(),
            'Source absent or locked; do not remove locks automatically')
    before = inventory(original)
    require(bool(before), 'Empty source database directory')
    for file in original.rglob('*'):
        require(not file.is_symlink(), 'Source database symlink rejected')
    receipt = dict(status='preparing',source=str(source),count=COUNT,snapshot=SNAPSHOT,
                   source_database_hashes=before,decision_sources=fingerprints)
    try:
        clone = run/'experiment-chroma'
        shutil.copytree(str(original),str(clone))
        require(inventory(clone) == before, 'Physical database copy mismatch')
        receipt['physical_copy_verified'] = True
        runtime = run/'preparation-runtime'
        runtime.mkdir()
        os.environ.update(offline_env(runtime))
        from llm_controller.chroma_memory import ChromaMemoryStore
        with ChromaMemoryStore(clone,manifest(QUERY_SCHEMA),writable=True,search_mode='exact') as store:
            verify_copy(store,known)
        reference = json.loads(REFERENCE.read_text(encoding='utf-8'))
        for name in reference['source_sha256']:
            dest = run/'retained-seed0'/name
            dest.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(str(source/name),str(dest))
        receipt['status'] = 'ready'
    except BaseException as error:
        receipt.update(status='failed',error_type=type(error).__name__,error=str(error))
        raise
    finally:
        receipt['source_unchanged'] = inventory(original) == before
        if not receipt['source_unchanged']:
            receipt['status'] = 'failed-source-changed'
        (run/'retained-seed0.json').write_text(canonical(receipt)+'\n',encoding='utf-8')
    require(receipt['status'] == 'ready', 'Copy preparation failed; preserve partial files')
    print('M37 retained M36 seed0 READY: original unchanged, copy 396; NO traffic started',flush=True)


if __name__ == '__main__':
    require(sys.platform == 'linux' and platform.machine() == 'aarch64' and
            Path(sys.prefix) == Path('/home/nclab/Yizhen/envs/memory-chroma0415-py312'),
            'Existing Spark memory environment required')
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run-dir',type=Path,required=True)
    prepare(SOURCE,parser.parse_args().run_dir)
