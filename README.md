# CoDrivingLLM Reproduction

This branch starts at pre-Qwen commit `80680ae`. It reuses the original simulator,
conflict detection, scene descriptions and driving rules. The Qwen path adds a
local chat client, response validation and one action per controlled vehicle.

## Run on Spark

Use the existing Python 3.8 environment with Gym 0.15.3 and this repository's
local `highway_env`. Check shared GPU/unified memory, disk and port availability
before starting an instance. Only manage processes and services you own. Supply
the port of a local OpenAI-compatible service exposing
`Qwen/Qwen3-30B-A3B-Instruct-2507-FP8` as the model ID.

Push the `reproduction` branch to a repository you control. On Spark, clone
that repository into your own workspace or run `git pull --ff-only` in its
existing clone. The local copy has no remote configured, so select the shared
Git destination before the first push.

```bash
python Run_multi_CAV_LLM.py --scene intersection --negotiation on --memory off \
  --seed {0..19} --port 18080 --output-dir results/fig5-intersection-on
python Run_multi_CAV_LLM.py --scene intersection --negotiation off --memory off \
  --seed {0..19} --port 18080 --output-dir results/fig5-intersection-off
```

Use distinct output directories. Add `--video` for MP4, `--xlsx` for per-vehicle
trajectories, or both. XLSX records simulation seconds and an `is_cav` flag. Add
`--max-steps 2` for a smoke run. Each run records its Git commit, dirty status,
configuration, initial traffic states, model calls and outcomes. Success
requires all CAVs to have reached their initial destination and completed the
episode without a CAV collision. The arrival check uses the local environment's
exit-distance threshold. The highway scene has no destination success metric in
the public environment and reports completion separately. Merge retains the
original runner's 20 Hz physics, 5 Hz decisions and 40-second duration, with a
spawn cleanup fix that preserves CAVs. Highway runs use multi-agent dispatch.

The example covers Fig. 5's intersection negotiation ablation. Memory OFF is
our fixed experimental setting. In the reconstructed OFF condition, each CAV
gets its detected conflict pairs without a central recommendation and infers
its own passing order. The author's ON safety summary depends on central
recommendations. Log malformed, incomplete or duplicate replies separately
from traffic outcomes. No automatic retry or fallback action is applied.

`--memory on --memory-dir PATH` uses the author's OpenAI embeddings and Chroma
storage with `OPENAI_API_KEY` set in the environment. Use a dedicated directory
per condition. Memory is shared across that run's seeds in the supplied order
and written before the simulator step, as in the original update method. If a
run fails after a partial write, start with a fresh store or restore a
pre-episode copy before repeating it.

## Author's original README

# CoDrivingLLM: Towards Interactive and Learnable Cooperative Driving Automation: a Large Language Model-Driven Decision-making Framework
[Shiyu Fang](https://fangshiyuu.github.io/), [Jiaqi Liu](https://jiaqiliu-aca.netlify.app/), [Peng Hang](https://www.researchgate.net/profile/Peng-Hang-3), [Jian Sun](https://www.researchgate.net/profile/Jian-Sun-56)  
[Department of Traffic Engineering and Key Laboratory of Road and Traffic Engineering, Ministry of Education, Tongji University](https://tops.tongji.edu.cn/)  
[[Project web](https://fangshiyuu.github.io/CoDrivingLLM/)]

### Updates
* 2025/03/21: This work has been published in IEEE Transactions on Vehicular Technology. If you find it helpful, please consider citing our [[work](https://ieeexplore.ieee.org/document/10933798)].
* 2025/03/06: We have further enabled bidirectional interaction between autonomous driving and human driving through a localized large language model (LLM). You can express your intentions to the LLM-driven autonomous vehicle via microphone voice input—go ahead and see how it responds! [[Code](https://github.com/FanGShiYuu/Actor-Reasoner)]


## Getting started 🚀
Install the dependent package
```shell
pip install -r requirements.txt
```
Run CoDrivingLLM
```shell
python Run_multi_CAV_LLM.py
```
remember to add your API key first

## Overview 🔍
### Repo description
In this repository, you can expect to find the following features:

Included:
* Code for CoDrivingLLM (including highway, merge, intersection)
* Video and Raw Data of our experiment 

Not included:
* Code for Comparison Algorithm (including iDFST, Cooperative Game, MADQN)

### Files description
#### Run_multi_CAV_LLM.py 📄:
Main script for debuging and running LLM-based agent at different scenarios

#### llm_controller folder 📂:
Main modules for LLM agent and other tools

* llm_agent_action.py : 
main script for building the LLM agent, which needs to take the prompt and
scenario information as input, request the remote servers from OpenAI,
get the feedback, parse the feedback, and then output the final decision-making for each CAV.

* llm_agent_negotiation_system.py :
script for generating the advisory passing sequence of vehicles in each conflict pair based on the
severity of the conflict for each CAV final decision, features a centralized-distributed coupled architecture.

* memory.py :
stores all the functions required by the memory module, including the acquisition of similar memories and the storage of new memories.

* prompt_llm.py: all prompts used to connect the traffic scenario, CAV and ChatGPT.
Different scenarios may need different prompt, which needs to be revised and updated according
to the scenario's meets.

* scenario_description.py : the main function file for translating the traffic scenarios into natural
languages that LLM can understand.

#### highway_env folder 📂: 
Open source highway-env simulator with different traffic scenarios, 
including single-lane unsignalized intersection, on-ramp scenario, and highway scenario,which are corresponded to
intersection_env.py, merge_env_v1.py, and highway_env.py, respectively.

#### videos&data 📂: 
Video of vehicle operation and raw data of different cooperative driving method in each experiment.

### If you have any questions, feel free to contact us (fangshiyu@tongji.edu.cn) 📧.

#### Citation

Our paper has been pre-printed! If you find our work helpful, please consider citing us using the following reference 😊:

```bibtex
@ARTICLE{10933798,
  author={Fang, Shiyu and Liu, Jiaqi and Ding, Mingyu and Cui, Yiming and Lv, Chen and Hang, Peng and Sun, Jian},
  journal={IEEE Transactions on Vehicular Technology}, 
  title={Towards Interactive and Learnable Cooperative Driving Automation: a Large Language Model-Driven Decision-Making Framework}, 
  year={2025},
  volume={},
  number={},
  pages={1-12},
  keywords={Cognition;Autonomous vehicles;Decision making;Aerospace electronics;Safety;Memory modules;Sun;Space vehicles;Semantics;Roads;connected autonomous vehicles;cooperative driving automation;large language model;conflict negotiation;retrieval augment generation},
  doi={10.1109/TVT.2025.3552922}}
