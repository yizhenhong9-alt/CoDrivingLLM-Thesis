"""M29 two frozen M28 prompts, reusing the owned M21 inference lifecycle."""
import json
from pathlib import Path
from .local_memory import personal_path, text_hash
from .qwen_step import MODEL
from .memory_prompt import INTRO, MARKER, original_experience

ROOT = Path(__file__).resolve().parents[1]


def require(ok, message):
    if not ok:
        raise ValueError(message)


def load_bundle(path, config):
    contract = json.loads((ROOT/'validation/m29-source-contract.json').read_text())
    require(config == dict(format='m29-exact-frozen-v1',
            acceptance='/home/nclab/Yizhen/runs/M28-exact-prompt-l4O44X/acceptance.json',
            step='/home/nclab/Yizhen/runs/M25-intersection-memory-on-20seeds-RCULJU/'+
                 'seed-01/live/20261128T015827Z-a5eda537/traffic/20261128T020032Z-6f641d11/step-0000.json'),
            'Only the reviewed M28 pair is allowed')
    values = {}
    for name in ('acceptance', 'step'):
        raw = personal_path(Path(config[name])).read_bytes().decode('utf-8')
        require(text_hash(raw) == contract[name], 'Frozen source hash mismatch: '+name)
        values[name] = json.loads(raw)
    accepted, step = values['acceptance'], values['step']
    from validation.exact_prompt_preview import restore_base
    base, call, historical = restore_base(step)
    require(accepted['status'] == 'PASS' and accepted['token_budget_verified'] is True and
            accepted['model_called'] is False and accepted['base_prompt'] == base and
            accepted['historical_reply'] == call['raw_response'] and
            accepted['snapshot_sha256'] == historical['snapshot_sha256'], 'Expected reviewed M28 acceptance')
    cases = []
    for name in ('hnsw', 'exact'):
        hits = accepted[name+'_hits']
        prompt = base.replace(MARKER, '\n'+INTRO+original_experience(hits)+'\n'+MARKER, 1)
        receipt = accepted[name+'_token_receipt']
        count = receipt['input_tokens']
        require(len(hits) == 2 and prompt == accepted[name+'_prompt'] and
                text_hash(prompt) == accepted[name+'_prompt_sha256'] == receipt['final_prompt_sha256'] and
                receipt['injected_count'] == 2 and receipt['excluded_count'] == 0 and
                type(count) is int and count+256 <= 2048 and receipt['output_tokens'] == 256 and
                receipt['context_limit'] == 2048, 'Frozen prompt/token receipt mismatch')
        if name == 'hnsw':
            require(prompt == call['messages'][0]['content'] and count == historical['input_tokens'],
                    'Historical control changed')
        cases.append(dict(messages=[dict(role='system', content=prompt)],
            context=call['context'], input_tokens=count,
            memory_receipt=dict(condition=name, candidates=hits,
                query_sha256=accepted['query_sha256'], snapshot_sha256=accepted['snapshot_sha256'],
                token_receipt=receipt, historical_reply=accepted['historical_reply'])))
    return dict(config=config, cases=cases, snapshot_sha256=accepted['snapshot_sha256'],
                config_sha256=text_hash(path.read_text(encoding='utf-8')))
