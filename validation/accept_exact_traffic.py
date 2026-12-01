"""M30 exact online integration: seed1, at most20 steps, private writable396 copy."""
import argparse
import json
from pathlib import Path
import platform
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from llm_controller.local_memory import canonical, personal_path, text_hash
from llm_controller.memory_http import MemoryHTTPClient
from validation.accept_memory_episode import validate_episode
from validation.retain_m25_seed0 import load_evidence, validate_labels, SNAPSHOT, COUNT
from validation.compare_m25_exact_search import PILOT
from validation.diagnose_memory_retrieval import inventory
from validation.memory_service_session import memory_service


def require(ok, message):
    if not ok:
        raise ValueError(message)


def validate_run(outer, episode, steps, known, service):
    require(episode['settings']['max_steps'] == 20 and episode['settings']['wall_seconds'] == 1800,
            'Only20 steps /1800 seconds permitted')
    require(episode['memory_session']['initial_snapshot_sha256'] == SNAPSHOT,
            'Initial snapshot differs from reviewed396 boundary')
    validate_episode(outer, episode, steps, expected_seed=1, initial_records=known,
                     test_only=True, bounded_steps=20)
    for step in steps:
        validate_labels(step)
    session = episode['memory_session']
    require(service['writable'] is True and service['count'] == session['final_count'] and
            service['snapshot_sha256'] == session['final_snapshot_sha256'], 'Service final corpus mismatch')
    return dict(steps=len(steps), writes=session['writes'], initial_count=COUNT,
                final_count=service['count'], final_snapshot=service['snapshot_sha256'],
                terminal=episode['status'] == 'episode_terminal')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run-dir', type=Path, required=True)
    args = parser.parse_args()
    require(sys.platform == 'linux' and platform.machine() == 'aarch64' and
            Path(sys.prefix) == Path('/home/nclab/Yizhen/envs/codriving-sim-py38'), 'Existing Spark sim Python required')
    run, source = personal_path(args.run_dir), personal_path(PILOT/'test-chroma')
    personal_path(ROOT)
    require(run.is_dir() and not (run/'acceptance.json').exists() and not (run/'experiment-chroma').exists() and
            source != run and source not in run.parents and run not in source.parents, 'Fresh disjoint run required')
    git = ['git', '-c', 'safe.directory='+ROOT.as_posix()]
    commit = subprocess.run(git+['rev-parse','HEAD'],cwd=str(ROOT),capture_output=True,text=True,check=True).stdout.strip()
    require(not subprocess.run(git+['status','--porcelain=v1'],cwd=str(ROOT),capture_output=True,text=True,check=True).stdout.strip(),
            'Clean committed Spark checkout required; do not discard edits')
    unused, known = load_evidence(personal_path(PILOT))
    require(not (source/'writer.lock').exists(), 'Source writer lock present; inspect manually')
    before = inventory(source)
    expected_files = json.loads((ROOT/'validation/m30-source-contract.json').read_text())['database_files']
    require(before == expected_files, 'Pilot database changed since reviewed M27')
    report = dict(status='running', seed=1, search_mode='exact', max_steps=20, wall_seconds=1800,
                  git_commit=commit, initial_count=COUNT, initial_snapshot=SNAPSHOT,
                  limitation='Integration pilot only; labels may differ across processes; no paired traffic-effect claim.')
    save = lambda: (run/'acceptance.json').write_text(canonical(report)+'\n',encoding='utf-8')
    save()
    try:
        database = run/'experiment-chroma'
        shutil.copytree(str(source),str(database))
        require(inventory(database) == before, 'Physical copy mismatch')
        spec = json.loads((database/'manifest.json').read_text())
        client = MemoryHTTPClient(spec,18082)
        with memory_service(run/'service',database,spec,18082,writable=True,qwen_tokenizer=True,search_mode='exact'):
            initial = client.status()
            require(initial['count'] == COUNT and initial['snapshot_sha256'] == SNAPSHOT and initial['writable'] is True,
                    'Writable clone identity mismatch')
            config = dict(format='m22-original-v1',manifest=spec,port=18082,timeout=30,
                store_path_sha256=text_hash(database.as_posix()),context_limit=2048,output_tokens=256,test_only=True)
            cfg = run/'memory-config.json'
            cfg.write_text(canonical(config)+'\n')
            command = ['/home/nclab/Yizhen/envs/qwen-vllm034-py312/bin/python','-B',
                str(ROOT/'validation/run_qwen_live_session.py'),'--output-dir',str(run/'live'),
                '--project-entry','--seed','1','--max-steps','20','--wall-seconds','1800',
                '--memory','on','--memory-config',str(cfg)]
            with (run/'manager-console.txt').open('x',encoding='utf-8') as out:
                code = subprocess.run(command,cwd=str(ROOT),stdout=out,stderr=subprocess.STDOUT).returncode
            require(code == 0,'Traffic pilot failed; preserve partial writes; NO retry')
            managers = list((run/'live').glob('*/result.json'))
            require(len(managers) == 1,'Exactly one Qwen manager required')
            outer = json.loads(managers[0].read_text())
            ep_path = personal_path(Path(outer['traffic_report']))
            episode = json.loads(ep_path.read_text())
            require(episode['git_commit'] == outer['git_commit'] == commit and episode['git_status'] == '',
                    'Checkout changed during pilot')
            steps = [json.loads(personal_path(ep_path.parent/name).read_text()) for name in episode['step_files']]
            report.update(validate_run(outer,episode,steps,known,client.status()))
        report['status'] = 'PASS'
        print('M30 PASS: exact online seed1 integration; steps={}; writes={}; NO later seeds'.format(report['steps'],report['writes']))
    except BaseException as error:
        report.update(status='failed',error_type=type(error).__name__,error=str(error))
        raise
    finally:
        report['source_unchanged'] = inventory(source) == before
        save()
        require(report['source_unchanged'],'Source database changed; inspect manually')


if __name__ == '__main__':
    main()
