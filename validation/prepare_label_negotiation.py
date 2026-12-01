"""M34 freeze12 prompts and count locally before the single owned Qwen launch."""
import argparse
from pathlib import Path
import os
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from llm_controller.label_replay import cases
from llm_controller.local_memory import personal_path,canonical,text_hash
from llm_controller.memory_replay import load_config
from validation.memory_service_session import offline_env


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run-dir',type=Path,required=True)
    args=parser.parse_args()
    if sys.platform!='linux' or Path(sys.prefix)!=Path('/home/nclab/Yizhen/envs/qwen-vllm034-py312'):
        raise RuntimeError('Existing Spark Qwen Python required')
    personal_path(ROOT)
    run=personal_path(args.run_dir)
    if not run.is_dir() or (run/'replay-config.json').exists():
        raise ValueError('Fresh personal preparation required')
    tokenizer=run/'tokenizer-check'
    tokenizer.mkdir()
    os.environ.update(offline_env(tokenizer))
    # Existing pinned local tokenizer, network blocked by its loader; no weights.
    from validation.serve_local_memory import load_qwen_counter
    counter=load_qwen_counter()
    receipts=[]
    for case in cases():
        count=counter(case['messages'])
        if type(count) is not int or count<1 or count+256>2048:
            raise ValueError('Complete prompt exceeds unchanged token budget')
        receipts.append(dict(messages_sha256=text_hash(canonical(case['messages'])),input_tokens=count))
    cfg=run/'replay-config.json'
    with cfg.open('x',encoding='utf-8') as stream:
        stream.write(canonical(dict(format='m34-negotiation-comparison-v1',counts=receipts))+'\n')
    bundle=load_config(cfg)
    (run/'preflight.json').write_text(canonical(dict(status='PASS',requests=12,scenes=6,
        input_tokens=[r['input_tokens'] for r in receipts],config_sha256=bundle['config_sha256'],
        scope='M32 integer JSON versus label JSON, seed14 failure first; no simulator or memory writes'))+'\n')
    print('M34 preflight PASS:12 frozen negotiation prompts; zero simulation/writes')


if __name__=='__main__':
    main()
