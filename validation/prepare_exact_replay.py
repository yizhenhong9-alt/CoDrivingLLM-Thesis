"""M29 prepare two pinned prompts and recount with the local tokenizer only."""
import argparse
import json
import os
from pathlib import Path
import sys
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from llm_controller.local_memory import canonical, personal_path
from llm_controller.memory_replay import load_config, require
from validation.memory_service_session import offline_env


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run-dir', type=Path, required=True)
    args = parser.parse_args()
    require(sys.platform == 'linux' and Path(sys.prefix) == Path('/home/nclab/Yizhen/envs/qwen-vllm034-py312'),
            'Existing Spark Qwen environment required')
    run = personal_path(args.run_dir)
    personal_path(ROOT)
    require(run.is_dir(), 'Fresh personal run directory required')
    config = dict(format='m29-exact-frozen-v1',
        acceptance='/home/nclab/Yizhen/runs/M28-exact-prompt-l4O44X/acceptance.json',
        step='/home/nclab/Yizhen/runs/M25-intersection-memory-on-20seeds-RCULJU/'+
             'seed-01/live/20261128T015827Z-a5eda537/traffic/20261128T020032Z-6f641d11/step-0000.json')
    path = run/'replay-config.json'
    with path.open('x', encoding='utf-8') as stream:
        stream.write(canonical(config)+'\n')
    bundle = load_config(path)
    folder = run/'tokenizer-check'
    folder.mkdir()
    os.environ.update(offline_env(folder))
    model = personal_path(Path('/home/nclab/Yizhen/models/Qwen3-30B-A3B-Instruct-2507-FP8-5a5a776300a4'))
    for item in model.rglob('*'):
        personal_path(item)
    def block(*unused, **kwargs):
        raise RuntimeError('Offline tokenizer check: network blocked')
    with patch('socket.socket.connect', block), patch('socket.socket.connect_ex', block):
        from transformers import AutoTokenizer
        tokenizer = AutoTokenizer.from_pretrained(str(model), local_files_only=True, trust_remote_code=False)
        counts = []
        for case in bundle['cases']:
            rendered = tokenizer.apply_chat_template(case['messages'], tokenize=False, add_generation_prompt=True)
            ids = tokenizer.encode(rendered, add_special_tokens=False)
            require(len(ids) == case['input_tokens'] and len(ids)+256 <= 2048, 'Tokenizer count changed')
            counts.append(len(ids))
    (run/'preflight.json').write_text(canonical(dict(status='PASS', input_tokens=counts,
        config_sha256=bundle['config_sha256'], conditions=['hnsw', 'exact'],
        scope='Two frozen action calls, zero simulation steps and memory writes'))+'\n')
    print('M29 tokenizer PASS: '+str(counts))


if __name__ == '__main__':
    main()
