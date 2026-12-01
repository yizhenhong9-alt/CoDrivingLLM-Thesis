"""M31 manual formal exact memory-on sequence, fresh empty corpus, seeds0..19."""
import argparse
import json
from pathlib import Path
import platform
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from llm_controller.local_memory import canonical, manifest, personal_path, text_hash
from llm_controller.memory_http import MemoryHTTPClient
from llm_controller.memory_prompt import QUERY_SCHEMA
from validation.memory_service_session import memory_service
from validation.accept_memory_episode import validate_episode
from validation.retain_m25_seed0 import validate_labels
from llm_controller.output_schema import label_mapping, parse_negotiation, label_negotiation_checks

MAX_STEPS = 300
WALL_SECONDS = 7200


def require(ok,message):
    if not ok:
        raise ValueError(message)


def validate_label_episode(outer, episode, steps):
    """Reparse saved raw replies independently before advancing the corpus boundary."""
    require(outer.get('negotiation_format') == 'label-json' and
            episode['settings'].get('negotiation_format') == 'label-json',
            'M35 requires explicit label-json in manager and episode')
    for step in steps:
        validate_labels(step)
        resolution = step.get('negotiation_resolution')
        if resolution is not None:
            require(resolution.get('version') == 'M36-empty-conflicts-v1' and
                    resolution.get('source') == 'program' and resolution.get('sent_to_model') is False and
                    resolution.get('reason') == 'no-conflict-pairs' and
                    resolution.get('decisions') == [] and resolution.get('context', {}).get('pairs') == [] and
                    step.get('negotiation_format') == 'label-json' and
                    all(c['stage'] == 'action' for c in step['calls']), 'Invalid program empty decision')
            names = {str(r['simulation_id']):r['legacy_label'] for r in step['vehicle_identifiers']}
            require({str(k):v for k,v in resolution['context']['names'].items()} == names,
                    'Program empty mapping differs from registered vehicles')
            continue
        call = step['calls'][0]
        require(step.get('negotiation_format') == call.get('negotiation_format') == 'label-json' and
                call['stage'] == 'negotiation', 'M35 negotiation format mismatch')
        names = {r['simulation_id']: r['legacy_label'] for r in step['vehicle_identifiers']}
        context_names = {str(key): value for key,value in names.items()}
        require({str(key): value for key,value in call['context']['names'].items()} == context_names,
                'Saved negotiation mapping differs from registered vehicles')
        labels = label_mapping(names)
        pairs = call['context']['pairs']
        parsed = parse_negotiation(call['raw_response'], pairs, label_to_id=labels)
        checks = label_negotiation_checks(call['raw_response'], pairs, labels)
        require(call['label_json_checks'] == checks and checks['pairs_complete'],
                'Label completeness receipt mismatch')
        require(call['parsers']['strict']['status'] == 'parsed' and
                call['parsers']['strict']['value'] == parsed, 'Label normalized decisions mismatch')


def outcome(episode,steps):
    collision = any(s['info']['cav_crashed'] or any(v['crashed'] for v in s['final_vehicles']) for s in steps)
    timed_out = len(steps) >= episode['config']['duration']*episode['config']['policy_frequency']-1
    return ('cav_collision' if collision else 'environment_time_limit' if timed_out else
            'all_arrived_inferred' if all(steps[-1]['info']['agents_dones']) else 'other_terminal')


def execute_seeds(report,known,previous,run_one,save,*,retained=False):
    if retained:
        from validation.retain_m36_seed0 import COUNT, SNAPSHOT
        require(report.get('experiment') == 'M37' and report.get('seeds') == list(range(1,20)) and
                len(known) == COUNT and previous == SNAPSHOT and len(report['episodes']) == 1 and
                report['episodes'][0]['seed'] == 0 and report['episodes'][0]['status'] == 'verified' and
                report['episodes'][0]['final_count'] == COUNT and
                report['episodes'][0]['final_snapshot_sha256'] == SNAPSHOT,
                'Verified retained M36 seed0 boundary required')
    else:
        require(not known and not report['episodes'],'New empty sequence only; no resume or retained pilot')
    for seed in report.get('seeds', list(range(20))):
        row = dict(seed=seed,status='running',initial_count=len(known),initial_snapshot_sha256=previous)
        report['episodes'].append(row)
        save()
        result,events = run_one(seed,known,previous)
        require(set(events).isdisjoint(known),'Duplicate cross-episode memory ID')
        known.update(events)
        previous = result['final_snapshot_sha256']
        require(result['final_count'] == len(known),'Final count differs from verified writes')
        row.update(result,status='verified')
        save()
        print('{} seed {} verified; steps={}; outcome={}; corpus={}'.format(
            report.get('experiment','M31'),seed,row['steps'],row['outcome'],len(known)),flush=True)
    return previous


def main(experiment='M31'):
    require(experiment in ('M31','M33','M35','M36','M37'),'Unknown experiment version')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run-dir',type=Path,required=True)
    args = parser.parse_args()
    require(sys.platform == 'linux' and platform.machine() == 'aarch64' and
            Path(sys.prefix) == Path('/home/nclab/Yizhen/envs/codriving-sim-py38'),'Existing Spark sim Python required')
    run = personal_path(args.run_dir)
    personal_path(ROOT)
    require(run.is_dir() and not (run/'batch-result.json').exists() and not (run/'experiment-chroma').exists(),
            'Fresh run only; preserve existing attempts, do not retry over them')
    git = ['git','-c','safe.directory='+ROOT.as_posix()]
    commit = subprocess.run(git+['rev-parse','HEAD'],cwd=str(ROOT),capture_output=True,text=True,check=True).stdout.strip()
    dirty = subprocess.run(git+['status','--porcelain=v1'],cwd=str(ROOT),capture_output=True,text=True,check=True).stdout.strip()
    require(not dirty,'Clean committed Spark checkout required; preserve edits and stop')
    baseline = json.loads((ROOT/'validation/memory_on_baseline_contract.json').read_text())
    report = dict(format=experiment.lower()+'-exact-memory-on-v1',experiment=experiment,status='running',git_commit=commit,
        seeds=list(range(20)),episodes=[],memory='on',search_mode='exact',initial_corpus='fresh-empty',
        corpus_policy='shared-in-seed-order-original-per-vehicle-pre-step',test_only=False,
        max_steps=MAX_STEPS,wall_seconds=WALL_SECONDS,baseline_contract=baseline,
        wall_limit_note='7200s per episode instead of historical3600; resource timeout is failure, never traffic outcome',
        comparison_limit='Historical off labels differ; current modulo labels may differ across processes; no pure-memory causal claim.')
    if experiment == 'M33':
        report.update(negotiation_prompt='M32-no-fixed-numeric-example',
            distance_summary='M32-other-vehicle-distance-field-fix',
            fixed_case_live_replay='not-run-user-selected-fresh-seed0-batch')
    if experiment in ('M35','M36','M37'):
        report.update(negotiation_format='label-json', negotiation_prompt='M34-label-json',
            distance_summary='M32-other-vehicle-distance-field-fix',
            arrival_policy='unchanged-current-state-all-controlled-vehicles',
            seed0_gate='full natural-terminal episode and memory/label/shutdown verification before seed1',
            fixed_case_live_replay='M34-reviewed-6-scenes-12-calls-all-pairs-passed')
    if experiment == 'M36':
        report['empty_conflict_policy'] = 'M36-program-empty-no-negotiation-call'
        report['seeds'] = [0]
        report['scope'] = 'seed0-only-acceptance-no-later-seeds'
        report['seed0_gate'] = 'full episode and receipts; stop after seed0 even when verified'
    if experiment == 'M37':
        report.update(empty_conflict_policy='M36-program-empty-no-negotiation-call',
            seeds=list(range(1,20)), initial_corpus='verified-copy-of-M36-seed0-396',
            scope='retain-seed0-run-seeds1-through19',
            seed0_gate='reviewed M36 evidence and physical/logical database copy before seed1')
    save = lambda: (run/'batch-result.json').write_text(canonical(report)+'\n',encoding='utf-8')
    save()
    database,spec = run/'experiment-chroma',manifest(QUERY_SCHEMA)
    known = {}
    try:
        retained = experiment == 'M37'
        if retained:
            from validation.retain_m36_seed0 import SOURCE, SNAPSHOT, load_evidence
            with (run/'preparation-console.txt').open('x',encoding='utf-8') as output:
                code = subprocess.run(['/home/nclab/Yizhen/envs/memory-chroma0415-py312/bin/python','-B',
                    str(ROOT/'validation/retain_m36_seed0.py'),'--run-dir',str(run)],
                    cwd=str(ROOT),stdout=output,stderr=subprocess.STDOUT).returncode
            require(code == 0,'M36 seed0 copy preparation failed; NO traffic started')
            row,known = load_evidence(SOURCE)
            row.update(retained=True, provenance='reviewed-M36-seed0',source_commit='8bae18e28f0ea67774c4b27ce346b3f3d35b2fe1')
            report['episodes'] = [row]
            report['retained_seed0_source'] = str(SOURCE)
            save()
        with memory_service(run/'service',database,spec,18082,create=not retained,writable=retained,
                            qwen_tokenizer=True,search_mode='exact'):
            client = MemoryHTTPClient(spec,18082)
            initial = client.status()
            require(initial['count'] == len(known) and initial['writable'] is True,'Initial writable corpus mismatch')
            if retained:
                require(initial['snapshot_sha256'] == SNAPSHOT,'Retained boundary snapshot mismatch')
            report['initial_snapshot_sha256'] = initial['snapshot_sha256']
            cfg = run/'memory-config.json'
            cfg.write_text(canonical(dict(format='m22-original-v1',manifest=spec,port=18082,timeout=30,
                store_path_sha256=text_hash(database.as_posix()),context_limit=2048,output_tokens=256,test_only=False))+'\n')
            def run_one(seed,records,previous):
                phase = run/('seed-{:02d}'.format(seed))
                phase.mkdir()
                command = ['/home/nclab/Yizhen/envs/qwen-vllm034-py312/bin/python','-B',
                    str(ROOT/'validation/run_qwen_live_session.py'),'--output-dir',str(phase/'live'),
                    '--project-entry','--seed',str(seed),'--max-steps',str(MAX_STEPS),
                    '--wall-seconds',str(WALL_SECONDS),'--memory','on','--memory-config',str(cfg)]
                if experiment in ('M35','M36','M37'):
                    command.extend(['--negotiation-format','label-json'])
                with (phase/'console.txt').open('x',encoding='utf-8') as output:
                    code = subprocess.run(command,cwd=str(ROOT),stdout=output,stderr=subprocess.STDOUT).returncode
                report['episodes'][-1]['manager_exit_code'] = code
                save()
                require(code == 0,'Seed {} failed; retain partial writes; stop; NO automatic retry'.format(seed))
                managers = list((phase/'live').glob('*/result.json'))
                require(len(managers) == 1,'Exactly one manager required')
                outer = json.loads(managers[0].read_text())
                path = personal_path(Path(outer['traffic_report']))
                ep = json.loads(path.read_text())
                require(ep['git_commit'] == outer['git_commit'] == commit and ep['git_status'] == '',
                        'Checkout changed during batch')
                require(ep['config'] == baseline['config'] and ep['model'] == baseline['model'] and
                        ep['parser_mode'] == 'strict' and ep['settings']['max_steps'] == MAX_STEPS and
                        ep['settings']['wall_seconds'] == WALL_SECONDS,'Environment/model/settings mismatch')
                require(ep['memory_session']['initial_snapshot_sha256'] == previous,'Seed boundary snapshot mismatch')
                steps = [json.loads(personal_path(path.parent/name).read_text()) for name in ep['step_files']]
                validate_episode(outer,ep,steps,expected_seed=seed,initial_records=records,test_only=False)
                if experiment in ('M35','M36','M37'):
                    validate_label_episode(outer,ep,steps)
                for step in steps:
                    validate_labels(step)
                events = {e['id']:e for s in steps for e in s['memory_updates']}
                final = client.status()
                require(final['count'] == ep['memory_session']['final_count'] == len(records)+len(events) and
                        final['snapshot_sha256'] == ep['memory_session']['final_snapshot_sha256'],
                        'Final service corpus differs from traffic receipts')
                return dict(steps=len(steps),outcome=outcome(ep,steps),final_count=final['count'],
                    final_snapshot_sha256=final['snapshot_sha256'],manager_report=str(managers[0]),episode_report=str(path),
                    simulated_seconds=sum(s['step_observation']['simulated_seconds'] for s in steps)),events
            previous = execute_seeds(report,known,initial['snapshot_sha256'],run_one,save,retained=retained)
        report.update(status='completed',final_count=len(known),final_snapshot_sha256=previous)
        save()
        print(experiment+' requested seeds completed; retain full corpus and evidence',flush=True)
    except BaseException as error:
        report.update(status='stopped_requires_review',error_type=type(error).__name__,error=str(error),
                      last_verified_count=len(known))
        save()
        raise


if __name__ == '__main__':
    main()
