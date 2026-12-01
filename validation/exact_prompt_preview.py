"""M28 frozen prompt comparison. No models, tokenizer, Chroma or service startup."""
from llm_controller.local_memory import text_hash
from llm_controller.memory_prompt import INTRO, MARKER, original_experience


def require(ok, message):
    if not ok:
        raise ValueError(message)


def restore_base(step, vehicle_id=3):
    calls = step['calls'][1:]
    positions = [i for i, call in enumerate(calls) if call['context']['vehicle_id'] == vehicle_id]
    require(len(positions) == 1, 'Exactly one frozen action call required')
    position = positions[0]
    call, receipt = calls[position], step['memory_queries'][position]
    require(call['stage'] == 'action' and call['parsers']['strict']['status'] == 'parsed',
            'Frozen action must have a valid recorded reply')
    require(len(call['messages']) == 1 and call['messages'][0]['role'] == 'system',
            'Expected one original system message')
    prompt = call['messages'][0]['content']
    require(text_hash(prompt) == receipt['final_prompt_sha256'] and
            text_hash(receipt['query']) == receipt['query_sha256'], 'Frozen text hash mismatch')
    size = receipt['injected_count']
    require(type(size) is int and 0 <= size <= len(receipt['candidates']) <= 2, 'Invalid frozen memory count')
    section = '\n'+INTRO+original_experience(receipt['candidates'][:size])+'\n'
    require(prompt.count(MARKER) == 1 and prompt.count(section+MARKER) == 1,
            'Original memory insertion boundary mismatch')
    base = prompt.replace(section+MARKER, MARKER, 1)
    require(text_hash(base) == receipt['base_prompt_sha256'], 'Recovered base prompt hash mismatch')
    return base, call, receipt


def preview(step, diagnosis):
    base, call, historical = restore_base(step)
    case = next(c for c in diagnosis['cases'] if c['name'] == 'pilot-396')
    require(diagnosis['status'] == 'measured' and diagnosis['encoder_calls'] == 1 and
            diagnosis['query_text_sha256'] == historical['query_sha256'] and
            diagnosis['source_unchanged']['pilot-396'] is True and case['logical_copy_unchanged'] is True,
            'Reviewed M27 query/corpus identity required')
    sample = case['comparison']['samples'][0]
    require(sample['adapter']['status'] == sample['exact']['status'] == 'ok', 'Both search paths required')
    old, new = sample['adapter']['result'], sample['exact']['result']
    # This is a text preview only. Full chat-template token validation runs on Spark.
    def assemble(hits):
        section = '\n'+INTRO+original_experience(hits)+'\n'
        return base.replace(MARKER, section+MARKER, 1)
    old_prompt, new_prompt = assemble(old), assemble(new)
    require(old_prompt == call['messages'][0]['content'],
            'HNSW replay wording differs from the historical prompt')
    return dict(vehicle_id=3, query=historical['query'], query_sha256=historical['query_sha256'],
        snapshot_sha256=historical['snapshot_sha256'], base_prompt=base,
        base_prompt_sha256=text_hash(base), historical_input_tokens=historical['input_tokens'],
        historical_reply=call['raw_response'], historical_hits=historical['candidates'],
        hnsw_hits=old, exact_hits=new, hnsw_experience=original_experience(old),
        exact_experience=original_experience(new), hnsw_prompt=old_prompt, exact_prompt=new_prompt,
        hnsw_prompt_sha256=text_hash(old_prompt), exact_prompt_sha256=text_hash(new_prompt),
        token_budget_verified=False, model_called=False,
        limitation='Frozen action prompt only. Exact prompt has no new Qwen reply or traffic outcome.')
