# CoDrivingLLM Baseline

基準為作者公開提交 `f9e71fed08c1772cf4009ed61dfe91177019cf7d`。本專案用於核對三場景的執行與建立失敗案例，Fig. 5 的場景設定和評分仍須另行核對。

## 修改前後

| 項目 | 作者版 | Baseline |
|---|---|---|
| LLM 串接 | GPT-4o-mini、硬編碼 OpenAI 代理 | Spark 本機的 OpenAI 相容端點，啟動前檢查模型為 `Qwen/Qwen3-30B-A3B-Instruct-2507-FP8`。溫度 0，預設回覆上限 1024 token。 |
| 提示與解析 | 作者的 system 訊息、輸出範例與解析 | 沿用作者文字與解析函式。解析出未知動作時記錄原文並在推進模擬前中止。 |
| 實驗入口 | 固定 Intersection、100 回合、影片和 Excel | CLI 可選三種場景、seed、回合數和步數上限。JSONL 記錄逐步狀態、模型輸入與回覆，影片可選。透過 Gym 0.15.3 的 `.unwrapped` 呼叫作者自訂 reset/step。 |
| Memory | 每步建立雲端 DrivingMemory，原有檢索、更新呼叫均未啟用 | `--memory off`（預設）跳過記憶。 `--memory on` 啟用作者的 top-2 檢索與逐車線上寫入，明確指定個人 Chroma 路徑，記錄 embeddings 模型。 |
| pandas | 觀測用 `DataFrame._append()` 和 `append()` | 參考 Reproduction，以 `pd.concat()` 組合資料。 |
| 動作 ID | 縱向 ID 是 1、3、4，但空間宣告為 0、1、2；代理有另一份硬編碼對照表 | 稀疏空間使用真實 ID，代理讀環境控制器的對照表。Highway 設為多車動作並關閉單車式 action masking，沿用原五個動作 ID。 |
| 車輛標籤 | `id(self) % 1000` 可能讓不同車顯示同名 | 採用 Thesis 的 road 內唯一標籤與複製承接，保留 `MDPVehicle #數字` 等格式。相同 seed 跨程序仍可能出現不同顯示數字，因候選仍來自物件位址。 |
| Merge 初始清理 | 迭代時原地刪除車輛，條件可能包含受控車 | 已還原作者公開提交的檔案。Reproduction 的清理方式留待獨立配對驗證。 |
| 加速安全工具 | 函式要求 `env`，呼叫端只傳兩個參數 | 移除未使用的 `env` 參數。 |

Thesis 的對方衝突距離修正會改變提示中的數值，留待配對回放後決定。本版沿用作者的協商開啟流程、衝突規則與抵達判定。

## Windows SCP 與 Spark VS Code

下列範例假設 SSH 別名為 `spark`，可換成你的連線名稱。目的地請用一個新的目錄名稱。

~~~powershell
Set-Location "C:\master's thesis"
scp -r .\CoDrivingLLM-Baseline spark:~/CoDrivingLLM-Baseline-v1
~~~

在 VS Code Remote 的 Spark 終端啟用個人模擬環境，例如手冊中的 `codriving-sim-py38`，先執行不使用模型的檢查。

~~~bash
cd ~/CoDrivingLLM-Baseline-v1
for scene in intersection merge highway; do
  python Run_multi_CAV_LLM.py --smoke --scene "$scene" --output-dir "runs/smoke-$scene"
done
~~~

使用你已啟動、且已確認程序歸屬的 Spark loopback 端點。手冊曾記錄埠 18080，請換成你的實際埠。程式只使用所指定的 Spark 本機端點，服務啟動與資源安排沿用你的個人流程。

~~~bash
QWEN_PORT=18080
curl --fail --silent --show-error --max-time 5 "http://127.0.0.1:$QWEN_PORT/v1/models"
python Run_multi_CAV_LLM.py --scene intersection --seed 0 --max-steps 1 \
  --port "$QWEN_PORT" --output-dir runs/qwen-intersection-seed0-step1
~~~

每次使用新的輸出路徑。單回合的 `episode-000/events.jsonl` 依序記錄原始提示、回覆、動作與模擬狀態。錄影可加 `--video`。

### 記憶條件

`--memory off` 不載入記憶套件。`--memory on` 沿用 Thesis 的環境分工。模擬的 Python 3.8 自動啟動獨立 Chroma 子程序，由 `--memory-python` 指定已有 `chromadb==0.4.15` 的環境。兩個程序以匿名管道交換查詢與寫入，無需另開 Chroma HTTP 埠或在模擬環境安裝 Chroma。子程序使用既有的 Spark CPU MiniLM loopback 服務。向量是 `sentence-transformers/all-MiniLM-L6-v2` 的 384 維正規化向量，使用 cosine 檢索。

沿用你自己的 Thesis `validation/serve_local_embedding.py` 服務。若尚未啟動，請在個人的 CPU embedding 環境中，提供已備妥的 MiniLM snapshot、全新的 runtime 目錄和自己的埠。服務啟動時使用的 `--query-schema` 值須與 Baseline 的 `--embedding-schema` 一致。

~~~bash
python validation/serve_local_embedding.py --snapshot "$MINILM_SNAPSHOT" \
  --runtime-dir "$PERSONAL_EMBEDDING_RUNTIME" --port "$EMBEDDING_PORT" \
  --query-schema "$EMBEDDING_SCHEMA"
~~~

接著在 Baseline 的 Spark 終端執行，填入同一個 embedding 埠與 schema。服務的 manifest 沿用 Thesis 的協定，Baseline 另外依實際模擬場景驗證 Chroma 資料庫。

~~~bash
python Run_multi_CAV_LLM.py --scene intersection --seed 0 --max-steps 1 \
  --port "$QWEN_PORT" --memory on --memory-dir "$HOME/codriving-memory/minilm-intersection-seed0" \
  --memory-python /home/nclab/Yizhen/envs/memory-chroma0415-py312/bin/python \
  --embedding-port "$EMBEDDING_PORT" --embedding-schema "$EMBEDDING_SCHEMA" \
  --output-dir runs/qwen-intersection-seed0-memory-on
~~~

資料庫會跨回合保留並累積。請為 MiniLM 使用新的個人目錄，舊的 OpenAI 向量庫無法直接沿用。若要比較多個設定，且需要同一份既有經驗作為起點，請給每個設定各自一份相同起始內容的副本，因為 `on` 會寫入。

## 已驗證範圍

- 本機 Gym 0.15.3、pandas 1.3.5、NumPy 1.24.4 下，三場景各通過一次 IDLE smoke。
- 使用固定的協商空清單和 IDLE 回覆，三場景各通過一次作者 prompt 組裝、動作解析及模擬器推進。
- 三場景各通過 `off`、`on` 的固定回覆測試。`off` 沒有建立資料庫。`on` 用本機 HTTP 模擬 MiniLM 回覆，搭配實際 Chroma 驗證逐車寫入、檢索回填、資料庫重開與 schema 不符時拒絕載入。
- 雙程序接點另以模擬 MiniLM HTTP 回覆和實際 Chroma 驗證，包含持久化重開、HNSW／Exact Cosine 紀錄回傳及子程序正常結束。模擬端程序未匯入 Chroma。
- Merge 的 `merge_env_v1.py` 已逐位元組核對，與作者公開提交一致。
- Python AST 核對兩個代理的 prompt 組裝及原有解析函式，與作者一致。
- 尚未上傳 Spark，也尚未驗證真實 Qwen 回覆或完整 episode。

## 完整修改前後差異

### 同車道提示修正

- 加速使用前車，減速使用後車。維持速度分別評估前後車，兩車都在時在同一個提示欄位保留並標示各自的結論。
- 前車提示使用原有終點距離差的大小，避免寫成「前方負距離」。前後車分類和 TTC 計算公式在這次仍沿用原值。
- 本機回放 Merge off 第 37 步及 Merge on 第 21 步，確認 prompt 會列出正的前方距離、前車加速檢查，以及各自的維持速度評估。第 37 步的前車維持速度依舊被原 TTC 門檻判為安全。

### JSON Schema 對照模式

`--output-mode author` 為原格式，也是預設。`--output-mode schema` 在 vLLM 請求傳入 `response_format.type=json_schema`，並在收到回覆後做本機驗證。

- 中央協商每個偵測車對都有一個必填欄位，值只允許該對兩個車輛標籤之一。選中的車先行，程式從同一車對推導另一車後行。回覆遺漏、額外欄位、重複欄位、車號不符都會拒絕。零車對直接產生空決策，並記錄 `negotiation_skipped`。
- 逐車決策要求固定的該車 ID，`decision` 只允許該步的可用動作。原始回覆仍寫進事件紀錄。非法或截斷回覆會中止該組，不自動替換成其他動作。
- Schema 約束輸出格式與允許值。通行先後是否合理、不同車對是否有循環順序，以及動作是否安全，仍須由實驗核對。此對照沒有更換車道安全演算法或記憶檢索。

每段 `-` 為作者版，`+` 為 Baseline。

### `Run_multi_CAV_LLM.py`

~~~diff
--- Author/Run_multi_CAV_LLM.py
+++ Baseline/Run_multi_CAV_LLM.py
@@ -1,104 +1,210 @@
-from llm_controller.llm_agent_action import *
-from llm_controller.llm_agent_negotiation_system import *  # system perspective negotiation
-from llm_controller.memory import DrivingMemory
-import highway_env
-import imageio
-import openpyxl
+"""Run the author policy with a loopback Qwen endpoint."""
+import argparse
+import json
 import os
-import shutil
-
-def open_excel(i):
-    file_dir = './llm_controller/excel/' + '/'
-    file_name = file_dir + str(i) + '.xlsx'
-
-    if not os.path.exists(file_dir):
-        os.makedirs(file_dir)
-    workbook = openpyxl.Workbook()
-    if os.path.exists(file_name):
-        workbook = openpyxl.load_workbook(file_name)
-
-    # if 'Sheet' in workbook.sheetnames:
-    #     del workbook['Sheet']
-    return file_name, workbook
-
-def write_data(workbook, env, t):
-    column_names = ['t', 'x', 'y', 'v', 'theta', 'background_veh?']
-    for vehicle in env.road.vehicles:
-        sheet_name = str(vehicle.id)
-        if sheet_name not in workbook.sheetnames:
-            worksheet = workbook.create_sheet(sheet_name)
-            worksheet.append(column_names)
-        else:
-            worksheet = workbook[sheet_name]
-        controlled_vehicles = env.controlled_vehicles
-        if vehicle not in controlled_vehicles:
-            background_vehicles = False
-        else:
-            background_vehicles = True
-        state = [round(vehicle.position[0], 2), round(vehicle.position[1], 2), round(vehicle.speed, 2), round(vehicle.heading, 2), background_vehicles]
-        row_data = [t, round(vehicle.position[0], 2), round(vehicle.position[1], 2), round(vehicle.speed, 2), round(vehicle.heading, 2), background_vehicles]
-        worksheet.append(row_data)
-        worksheet.cell(row=t + 2, column=1, value=t)
-        for i, item in enumerate(state):
-            worksheet.cell(row=t + 2, column=i + 2, value=item)
-    return workbook
-
-# if choose merge, active config
-# config = {
-#     "simulation_frequency": 20,
-#     "policy_frequency": 5,
-#     "duration":40
-# }
-
-# env = gym.make('merge-multi-agent-v0', config=config)
-env = gym.make('intersection-multi-agent-v0')
-# env = gym.make('highway-v0')
-
-
-for i in range(100):
-    video_path = './llm_controller/video/' + str(i) + '.mp4'  
-    writer = imageio.get_writer(video_path, fps=30) 
-    file_name, workbook = open_excel(i)
-    terminated = False
-    t = 0
-    obs = env.reset()
-    while not (terminated):
-        print('---------------------------------------------------------------')
-        # memory module
-        memory = DrivingMemory(env)
-
-        # negotiation module
-        llm_agent_conflict_resolver = LlmAgent_negotiation_module(env)  # system perspective negotiation
-        negotiation_prompt, conflicting_info = llm_agent_conflict_resolver.llm_controller_run(env)
-
-        # decision
-        llm_agent = LlmAgent_action_module(env)  
-        sce = llm_agent.retrun_sce()  # sce data
-        llm_actions = llm_agent.llm_controller_run(env, negotiation_prompt, conflicting_info, env.controlled_vehicles, memory)  # negotiation results from upper layer and conflict info which stores distance speed
-
-
-        action = [item for sublist in llm_actions for item in sublist]  # [[1], [3]]->[1, 3]
-
-        for veh in env.controlled_vehicles:
-            print(veh, veh.speed)
-
-        obs, global_reward, terminated, info = env.step(tuple(action), env)
-        env.render()
-        print("llm_actions:", action)
-        print("global_reward_llm:", global_reward)
-
-        frame = env.render('rgb_array')
-        writer.append_data(frame)
-
-        workbook = write_data(workbook, env, t)
-        workbook.save(file_name)
-        t += 1
-
-        # action = [1,3,1,3]  # env.action_space.sample()
-        # obs, reward, terminated, info = env.step(tuple(action), env)
-        # print(action)
-        # print(terminated, info)
-        env.render()
-    writer.close()
-    print(i)
-
+from contextlib import ExitStack
+from pathlib import Path
+
+from llm_controller.qwen import MODEL, LocalQwen
+
+SCENES = {
+    "intersection": ("intersection-multi-agent-v0", {}),
+    "merge": ("merge-multi-agent-v0", {
+        "simulation_frequency": 20, "policy_frequency": 5, "duration": 40,
+    }),
+    "highway": ("highway-v0", {
+        "action": {
+            "type": "MultiAgentAction",
+            "action_config": {"type": "DiscreteMetaAction"},
+        },
+        "action_masking": False,
+    }),
+}
+
+
+def arguments(argv=None):
+    parser = argparse.ArgumentParser(description=__doc__)
+    parser.add_argument("--scene", choices=SCENES, default="intersection")
+    parser.add_argument("--seed", type=int, default=0)
+    parser.add_argument("--episodes", type=int, default=1)
+    parser.add_argument("--max-steps", type=int)
+    parser.add_argument("--port", type=int)
+    parser.add_argument("--timeout", type=float, default=120)
+    parser.add_argument("--max-tokens", type=int, default=1024)
+    parser.add_argument("--output-mode", choices=("author", "schema"), default="author")
+    parser.add_argument("--memory", choices=("off", "on"), default="off",
+                        help="Enable the author's retrieval and online memory updates")
+    parser.add_argument("--memory-dir", type=Path,
+                        help="Private Chroma directory for this scene and memory experiment")
+    parser.add_argument("--memory-python", type=Path,
+                        help="Python executable in the separate Chroma environment")
+    parser.add_argument("--output-dir", type=Path, required=True)
+    parser.add_argument("--embedding-port", type=int,
+                        help="Port of your Spark loopback CPU MiniLM service")
+    parser.add_argument("--embedding-schema",
+                        help="Query schema used to start the CPU MiniLM service")
+    parser.add_argument("--stop-on-all-arrivals", action="store_true",
+                        help="Stop once every controlled vehicle reaches its planned exit")
+    parser.add_argument("--audit-memory", action="store_true",
+                        help="Log an exact cosine comparison without changing retrieval")
+    parser.add_argument("--video", action="store_true")
+    parser.add_argument("--smoke", action="store_true",
+                        help="Run one deterministic IDLE step per episode without a model")
+    args = parser.parse_args(argv)
+    if args.episodes < 1 or (args.max_steps is not None and args.max_steps < 1):
+        parser.error("episodes and max-steps must be positive")
+    if args.timeout <= 0 or args.max_tokens < 1:
+        parser.error("timeout and max-tokens must be positive")
+    if not args.smoke and (args.port is None or not 1 <= args.port <= 65535):
+        parser.error("model runs require the port of your Spark loopback endpoint")
+    if args.memory == "on":
+        if (args.smoke or args.memory_dir is None or args.memory_python is None
+                or not args.embedding_schema
+                or args.embedding_port is None or not 1 <= args.embedding_port <= 65535):
+            parser.error("--memory on requires --memory-dir, --memory-python, --embedding-port and --embedding-schema")
+    elif any(value is not None for value in (args.memory_dir, args.memory_python,
+                                             args.embedding_port, args.embedding_schema)):
+        parser.error("Memory directory, worker and embedding options require --memory on")
+    if args.stop_on_all_arrivals and args.scene == "highway":
+        parser.error("Highway has no author destination-arrival predicate")
+    if args.audit_memory and args.memory != "on":
+        parser.error("--audit-memory requires --memory on")
+    return args
+
+
+def road_state(env):
+    return [{"id": getattr(v, "id", None), "label": str(v).split(":")[0],
+             "controlled": v in env.controlled_vehicles,
+             "position": v.position.tolist(), "speed": v.speed, "heading": v.heading,
+             "lane": v.lane_index, "route": getattr(v, "route", None),
+             "crashed": bool(v.crashed)}
+            for v in env.road.vehicles]
+
+
+def run_episode(env, args, client, seed, folder, memory=None):
+    from llm_controller.llm_agent_action import LlmAgent_action_module
+    from llm_controller.llm_agent_negotiation_system import LlmAgent_negotiation_module
+
+    env.reset(is_training=False, testing_seeds=seed)
+    vehicles = tuple(env.controlled_vehicles)
+    destinations = {v: v.route[-1][1] for v in vehicles if getattr(v, "route", None)}
+    arrivals = {}
+    collisions = set()
+    with ExitStack() as stack:
+        log = stack.enter_context((folder / "events.jsonl").open("x", encoding="utf-8"))
+
+        def record(event, **fields):
+            print(json.dumps({"event": event, **fields}, ensure_ascii=False, default=str),
+                  file=log, flush=True)
+
+        writer = None
+        if args.video:
+            import imageio.v2 as imageio
+            writer = stack.enter_context(imageio.get_writer(folder / "trajectory.mp4", fps=30))
+        if client is not None:
+            client.record = record
+        if memory is not None:
+            memory.audit_record = record if args.audit_memory else None
+        record("episode_start", seed=seed, scene=args.scene, memory=args.memory, smoke=args.smoke,
+               output_mode=args.output_mode,
+               memory_dir=str(args.memory_dir.resolve()) if memory is not None else None,
+               memory_python=str(args.memory_python.absolute()) if memory is not None else None,
+               embedding_manifest=memory.embedding_manifest if memory is not None else None,
+               model=MODEL if client else None, max_tokens=args.max_tokens,
+               stop_on_all_arrivals=args.stop_on_all_arrivals,
+               destinations={v.id: destination for v, destination in destinations.items()})
+        step = 0
+        try:
+            if args.stop_on_all_arrivals and (not vehicles or len(destinations) != len(vehicles)):
+                raise ValueError("Each controlled vehicle must have a planned destination")
+            while True:
+                record("decision_state", step=step + 1, vehicles=road_state(env))
+                chooser = LlmAgent_action_module(env, client)
+                if args.smoke:
+                    actions = tuple(chooser.get_action_id_from_name("IDLE", chooser.ACTIONS_ALL)
+                                    for _ in env.controlled_vehicles)
+                else:
+                    coordinator = LlmAgent_negotiation_module(env, client)
+                    prompt, conflicts = coordinator.llm_controller_run(env)
+                    record("negotiation_audit", step=step + 1, conflicts=conflicts,
+                           parsed_by_vehicle={
+                               v.id: chooser.extract_vehicle_conflicts(prompt, str(v).split(":")[0])
+                               for v in vehicles
+                           })
+                    decisions = chooser.llm_controller_run(
+                        env, prompt, conflicts, env.controlled_vehicles, memory)
+                    actions = tuple(int(action[0]) for action in decisions)
+                _, reward, done, info = env.step(actions, env)
+                step += 1
+                for v in vehicles:
+                    if v.crashed:
+                        collisions.add(v.id)
+                    if (hasattr(env, "has_arrived") and v in destinations
+                            and v.lane_index[1] == destinations[v] and env.has_arrived(v)):
+                        arrivals.setdefault(v.id, {"step": step, "simulation_tick": env.time})
+                all_arrived = args.stop_on_all_arrivals and len(arrivals) == len(vehicles)
+                record("step", step=step, actions=actions, reward=reward, done=done, info=info,
+                       executed_actions=getattr(env, "new_action", actions),
+                       arrivals=arrivals, collision_vehicle_ids=sorted(collisions),
+                       vehicles=road_state(env))
+                if writer is not None:
+                    writer.append_data(env.render("rgb_array"))
+                if all_arrived or done or args.smoke or step == args.max_steps:
+                    if args.smoke:
+                        outcome = "smoke"
+                    elif collisions:
+                        outcome = "collision"
+                    elif all_arrived:
+                        outcome = "all_arrived"
+                    else:
+                        outcome = "environment_done" if done else "step_limit"
+                    record("episode_end", steps=step, outcome=outcome, arrivals=arrivals,
+                           collision_vehicle_ids=sorted(collisions))
+                    return
+        except Exception as error:
+            record("episode_error", step=step + 1, error=repr(error))
+            raise
+        finally:
+            if client is not None:
+                client.record = None
+            if memory is not None:
+                memory.audit_record = None
+
+
+def main(argv=None):
+    args = arguments(argv)
+    client = None
+    if not args.smoke:
+        client = LocalQwen(args.port, args.timeout, args.max_tokens, args.output_mode)
+        client.preflight()
+
+    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
+    os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
+    import gym
+    import highway_env  # Registers the bundled environments.
+
+    args.output_dir.mkdir(parents=True, exist_ok=False)
+    env_id, config = SCENES[args.scene]
+    env = gym.make(env_id, config=dict(config, offscreen_rendering=True)).unwrapped
+    try:
+        memory = None
+        if args.memory == "on":
+            from llm_controller.memory_client import MemoryClient
+            memory = MemoryClient(
+                args.memory_python.absolute(), env.spec.id, args.memory_dir.resolve(),
+                embedding_port=args.embedding_port,
+                embedding_schema=args.embedding_schema)
+        for episode in range(args.episodes):
+            folder = args.output_dir / f"episode-{episode:03d}"
+            folder.mkdir()
+            run_episode(env, args, client, args.seed + episode, folder, memory)
+    finally:
+        try:
+            if memory is not None:
+                memory.close()
+        finally:
+            env.close()
+
+
+if __name__ == "__main__":
+    main()
~~~

### `highway_env/envs/common/abstract.py`

~~~diff
--- Author/highway_env/envs/common/abstract.py
+++ Baseline/highway_env/envs/common/abstract.py
@@ -1,3 +1,4 @@
+from highway_env.vehicle.labels import vehicle_label
 import copy
 import os
 from typing import List, Tuple, Optional, Callable
@@ -197,6 +198,9 @@
         # set the vehicle id for visualizing
         for i, v in enumerate(self.road.vehicles):
             v.id = i
+            vehicle_label(v)
+        # Episode-local high-water mark: removed IDs must not be reused by spawns.
+        self.road.next_vehicle_id = len(self.road.vehicles)
         obs = self.observation_type.observe()
         # # get action masks
         # if self.config["action_masking"]:
~~~

### `highway_env/envs/common/abstract_with_safetycheck.py`

~~~diff
--- Author/highway_env/envs/common/abstract_with_safetycheck.py
+++ Baseline/highway_env/envs/common/abstract_with_safetycheck.py
@@ -1,3 +1,4 @@
+from highway_env.vehicle.labels import vehicle_label
 import copy
 from typing import Optional, Callable
 import gym
@@ -197,6 +198,7 @@
         # set the vehicle id for visualizing
         for i, v in enumerate(self.road.vehicles):
             v.id = i
+            vehicle_label(v)
         obs = self.observation_type.observe()
         # # get action masks
         # if self.config["action_masking"]:
~~~

### `highway_env/envs/common/action.py`

~~~diff
--- Author/highway_env/envs/common/action.py
+++ Baseline/highway_env/envs/common/action.py
@@ -130,6 +130,20 @@
                 "steering": utils.lmap(action[0], [-1, 1], self.steering_range)
             })
         self.last_action = action
+
+
+class SparseActionSpace(spaces.Space):
+    """Expose the simulator's existing nonconsecutive action IDs."""
+
+    def __init__(self, actions):
+        self.ids = tuple(actions)
+        super().__init__(shape=(), dtype=np.int64)
+
+    def sample(self):
+        return int(self.np_random.choice(self.ids))
+
+    def contains(self, value):
+        return isinstance(value, (int, np.integer)) and value in self.ids
 
 
 class DiscreteMetaAction(ActionType):
@@ -208,7 +222,9 @@
 
 
     def space(self) -> spaces.Space:
-        return spaces.Discrete(len(self.actions))
+        if set(self.actions) == set(range(len(self.actions))):
+            return spaces.Discrete(len(self.actions))
+        return SparseActionSpace(self.actions)
 
     @property
     def vehicle_class(self) -> Callable:
@@ -246,6 +262,8 @@
         if type(action) is not tuple:
             action = tuple(action)
         assert isinstance(action, tuple)
+        if len(action) != len(self.agents_action_types):
+            raise ValueError("Expected one action per controlled vehicle")
         for agent_action, action_type in zip(action, self.agents_action_types):
             action_type.act(agent_action)
 
~~~

### `highway_env/envs/common/observation.py`

~~~diff
--- Author/highway_env/envs/common/observation.py
+++ Baseline/highway_env/envs/common/observation.py
@@ -205,10 +205,10 @@
                                                          see_behind=self.see_behind)
         if close_vehicles:
             origin = self.observer_vehicle if not self.absolute else None
-            df = df._append(pd.DataFrame.from_records(
+            nearby = pd.DataFrame.from_records(
                 [v.to_dict(origin, observe_intentions=self.observe_intentions)
-                 for v in close_vehicles[-self.vehicles_count + 1:]])[self.features],
-                           ignore_index=True)
+                 for v in close_vehicles[-self.vehicles_count + 1:]])[self.features]
+            df = pd.concat([df, nearby], ignore_index=True)
 
         # Normalize and clip
         if self.normalize:
@@ -216,7 +216,7 @@
         # Fill missing rows
         if df.shape[0] < self.vehicles_count:
             rows = np.zeros((self.vehicles_count - df.shape[0], len(self.features)))
-            df = df.append(pd.DataFrame(data=rows, columns=self.features), ignore_index=True)
+            df = pd.concat([df, pd.DataFrame(data=rows, columns=self.features)], ignore_index=True)
         # Reorder
         df = df[self.features]
         obs = df.values.copy()
~~~

### `highway_env/envs/intersection_env.py`

~~~diff
--- Author/highway_env/envs/intersection_env.py
+++ Baseline/highway_env/envs/intersection_env.py
@@ -1,3 +1,4 @@
+from highway_env.vehicle.labels import vehicle_label
 from typing import Dict, Tuple
 
 from gym.envs.registration import register
@@ -266,6 +267,10 @@
                 return
         vehicle.plan_route_to("o" + str(route[1]))
         vehicle.randomize_behavior()
+        if hasattr(self.road, 'next_vehicle_id'):
+            vehicle.id = self.road.next_vehicle_id
+            self.road.next_vehicle_id += 1
+            vehicle_label(vehicle)
         self.road.vehicles.append(vehicle)
         return vehicle
 
~~~

### `highway_env/vehicle/behavior.py`

~~~diff
--- Author/highway_env/vehicle/behavior.py
+++ Baseline/highway_env/vehicle/behavior.py
@@ -1,3 +1,4 @@
+from highway_env.vehicle.labels import copy_vehicle_label
 from typing import Tuple, Union
 
 import numpy as np
@@ -69,6 +70,9 @@
         v = cls(vehicle.road, vehicle.position, heading=vehicle.heading, speed=vehicle.speed,
                 target_lane_index=vehicle.target_lane_index, target_speed=vehicle.target_speed,
                 route=vehicle.route, timer=getattr(vehicle, 'timer', None))
+        if hasattr(vehicle, 'id'):
+            v.id = vehicle.id
+        copy_vehicle_label(vehicle, v)
         return v
 
     def act(self, action: Union[dict, str] = None):
~~~

### `highway_env/vehicle/controller.py`

~~~diff
--- Author/highway_env/vehicle/controller.py
+++ Baseline/highway_env/vehicle/controller.py
@@ -1,3 +1,4 @@
+from highway_env.vehicle.labels import copy_vehicle_label
 from typing import List, Tuple, Union
 
 import numpy as np
@@ -54,6 +55,9 @@
         v = cls(vehicle.road, vehicle.position, heading=vehicle.heading, speed=vehicle.speed,
                 target_lane_index=vehicle.target_lane_index, target_speed=vehicle.target_speed,
                 route=vehicle.route)
+        if hasattr(vehicle, 'id'):
+            v.id = vehicle.id
+        copy_vehicle_label(vehicle, v)
         return v
 
     def plan_route_to(self, destination: str) -> "ControlledVehicle":
~~~

### `highway_env/vehicle/kinematics.py`

~~~diff
--- Author/highway_env/vehicle/kinematics.py
+++ Baseline/highway_env/vehicle/kinematics.py
@@ -1,3 +1,4 @@
+from highway_env.vehicle.labels import vehicle_label, copy_vehicle_label
 from typing import Union, TYPE_CHECKING, Optional
 import numpy as np
 import pandas as pd
@@ -108,6 +109,9 @@
         :return: a new vehicle at the same dynamical state
         """
         v = cls(vehicle.road, vehicle.position, vehicle.heading, vehicle.speed)
+        if hasattr(vehicle, 'id'):
+            v.id = vehicle.id
+        copy_vehicle_label(vehicle, v)
         return v
 
     def act(self, action: Union[dict, str] = None) -> None:
@@ -260,7 +264,7 @@
         return d
 
     def __str__(self):
-        return "{} #{}: {}".format(self.__class__.__name__, id(self) % 1000, self.position)
+        return "{} #{}: {}".format(self.__class__.__name__, vehicle_label(self), self.position)
 
     def __repr__(self):
         return self.__str__()
~~~

### `highway_env/vehicle/labels.py`

~~~diff
--- Author/highway_env/vehicle/labels.py
+++ Baseline/highway_env/vehicle/labels.py
@@ -0,0 +1,32 @@
+"""Episode-local display labels; independent of simulation IDs and policy state."""
+
+LABEL_VERSION = 'M25-modulo1000-unique'
+
+
+def vehicle_label(vehicle):
+    """Keep the legacy remainder unless occupied; reserve a stable unused label.
+
+    One namespace is shared by all vehicle classes on a road. Reservations are
+    never released during that road's lifetime. No simulator RNG is consumed.
+    """
+    if hasattr(vehicle, 'display_id'):
+        return vehicle.display_id
+    road = getattr(vehicle, 'road', None)
+    if road is None:
+        raise ValueError('A road is required to allocate a unique vehicle label')
+    if not hasattr(road, '_vehicle_display_ids'):
+        road._vehicle_display_ids = set()
+    used = road._vehicle_display_ids
+    candidate = id(vehicle) % 1000
+    for offset in range(1000):
+        label = (candidate + offset) % 1000
+        if label not in used:
+            used.add(label)
+            vehicle.display_id = label
+            return label
+    raise ValueError('Vehicle display label namespace exhausted (1000 per episode)')
+
+
+def copy_vehicle_label(source, target):
+    """A replacement/prediction object represents the same logical vehicle."""
+    target.display_id = vehicle_label(source)
~~~

### `highway_env/vehicle/uncertainty/prediction.py`

~~~diff
--- Author/highway_env/vehicle/uncertainty/prediction.py
+++ Baseline/highway_env/vehicle/uncertainty/prediction.py
@@ -1,3 +1,4 @@
+from highway_env.vehicle.labels import copy_vehicle_label
 import copy
 from typing import List, Tuple, Callable, Union, TYPE_CHECKING
 import numpy as np
@@ -76,6 +77,9 @@
                 theta_a_i=getattr(vehicle, 'theta_a_i', None),
                 theta_b_i=getattr(vehicle, 'theta_b_i', None),
                 data=getattr(vehicle, "data", None))
+        if hasattr(vehicle, 'id'):
+            v.id = vehicle.id
+        copy_vehicle_label(vehicle, v)
         return v
 
     def step(self, dt: float, mode: str = "partial") -> None:
~~~

### `llm_controller/llm_agent_action.py`

~~~diff
--- Author/llm_controller/llm_agent_action.py
+++ Baseline/llm_controller/llm_agent_action.py
@@ -1,15 +1,15 @@
 from .prompt_llm import *
+from .structured_output import action_schema, parse_action
 from .Scenario_description import Scenario
 import json
-from openai import OpenAI
 import numpy as np
 import gym
 import re
 
-api_key = "your key here"
 
 class LlmAgent_action_module():
-    def __init__(self, env):
+    def __init__(self, env, client=None):
+        self.client = client
         # self.env = env
         # self.action_space = self.env.action_space
         # self.observation_space = self.env.observation_space
@@ -42,8 +42,9 @@
             negotiation_results = self.transfer_negotiation_prompts_to_results(ego_veh, negotiation_prompt)
             prompt_info = self.prompt_engineer(ego_veh, env.road, env, negotiation_results, conflicting_info)  # prompt engineer
             # print("prompt_info:", prompt_info)
-            llm_action = self.send_to_chatgpt(ego_veh, prompt_info, negotiation_results, memory)
-            # self.memory_update(memory, prompt_info, llm_action)  # active this line to restore new memory during interaction
+            llm_action = self.send_to_chatgpt(ego_veh, prompt_info, negotiation_results, memory, env=env)
+            if memory is not None:
+                self.memory_update(memory, prompt_info, llm_action)
             llm_actions.append(llm_action)
             print("llm_action:", llm_action, ego_veh, 'speed now:', ego_veh.speed)
         return llm_actions
@@ -56,25 +57,12 @@
 
     def get_actions(self, env):
         scene_name = self.get_scene_name(env)
-        if scene_name == 'highway':
-            self.ACTIONS_ALL = {
-                0: 'LANE_LEFT',
-                1: 'IDLE',
-                2: 'LANE_RIGHT',
-                3: 'FASTER',
-                4: 'SLOWER'
-            }
-            self.is_intersection = False
-        elif scene_name == 'merge' or scene_name == 'intersection':
-            self.ACTIONS_ALL = {
-                1: 'IDLE',
-                3: 'FASTER',
-                4: 'SLOWER',
-            }
-            self.is_intersection = True
-        else:
-            self.ACTIONS_ALL = None
-            self.is_intersection = None
+        self.is_intersection = scene_name in ("merge", "intersection")
+        action_type = env.action_type
+        controllers = getattr(action_type, "agents_action_types", (action_type,))
+        self.ACTIONS_ALL = controllers[0].actions
+        if any(controller.actions != self.ACTIONS_ALL for controller in controllers):
+            raise ValueError("Controlled vehicles use different action mappings")
 
     def retrun_sce(self):
         return self.sce
@@ -137,15 +125,7 @@
         print(' New mem has been added ...')
 
 
-    def send_to_chatgpt(self, ego_veh, current_scenario, negotiation_results, memory):
-        proxy_url = "http://127.0.0.1:7890"
-        import httpx
-        http_client = httpx.Client(proxies={"http://": proxy_url, "https://": proxy_url})
-
-        client = OpenAI(api_key=api_key,  # put your api key here
-                        base_url="https://api.openai.com/v1",
-                        http_client=http_client)
-
+    def send_to_chatgpt(self, ego_veh, current_scenario, negotiation_results, memory, *, env=None):
         if self.is_intersection:
             message_prefix = self.pre_prompt.SYSTEM_MESSAGE_PREFIX_intersection
             traffic_rules = self.pre_prompt.get_traffic_rules(self.is_intersection)
@@ -156,8 +136,7 @@
             decision_cautions = self.pre_prompt.get_decision_cautions()
         # action_name = ACTIONS_ALL.get(action_id, "Unknown Action")
         # action_description = ACTIONS_DESCRIPTION.get(action_id, "No description available")
-        # past_memory = self.relative_memory(memory, current_scenario)  # with this line to active memory retrivel, active line46 to build your own database before you output past memory
-        past_memory = ''
+        past_memory = self.relative_memory(memory, current_scenario) if memory is not None else ''
 
         prompt = (f"{message_prefix}"
                   f"You, the 'ego' car, are now driving. You have already driven for some seconds.\n"
@@ -177,16 +156,31 @@
                   "Final Answer: \n"
                   "    \"decision\": {\"<ego car's decision, ONE of the available actions (decision have to be one of the following action!!!:  LANE_LEFT, IDLE, LANE_RIGHT, FASTER, SLOWER)>\"},\n"
                   "```\n")
-        completion = client.chat.completions.create(
-            model="gpt-4o-mini",  # "gpt-3.5-turbo-16k-0613" # "gpt-3.5-turbo-1106"(cheaper)
-            messages=[{"role": "system", "content": prompt},])
-
-        llm_response = completion.choices[0].message
-        decision_content = llm_response.content
-        llm_suggested_action = self.extract_decision(decision_content)
+        if getattr(self.client, "output_mode", "author") == "schema":
+            available = tuple(self.ACTIONS_ALL[action_id] for action_id in
+                              self.toolModels[0]._get_available_actions1(ego_veh, env, self.is_intersection)
+                              if action_id in self.ACTIONS_ALL)
+            vehicle_id = int(ego_veh.id)
+            prompt = (
+                prompt.partition("Once you make a final decision, output it in the following format:")[0]
+                + f"Return one JSON object with vehicle_id {vehicle_id} and decision equal to one of: "
+                + ", ".join(available) + "."
+            )
+            decision_content = self.client.complete([{"role": "system", "content": prompt}],
+                                                    "action", schema=action_schema(vehicle_id, available))
+            llm_suggested_action = parse_action(decision_content, vehicle_id, available)
+        else:
+            decision_content = self.client.complete([{"role": "system", "content": prompt}], "action")
+            llm_suggested_action = self.extract_decision(decision_content)
         print(f"llm action: {llm_suggested_action}")
 
         llm_action_id = self.get_action_id_from_name(llm_suggested_action, self.ACTIONS_ALL)
+        record = getattr(self.client, "record", None)
+        if record is not None:
+            record("action_parse", vehicle_id=ego_veh.id, decision=llm_suggested_action,
+                   action_id=llm_action_id)
+        if llm_action_id < 0:
+            raise ValueError(f"Author parser returned an unknown action for {ego_veh}: {decision_content!r}")
         llm_action = np.array([llm_action_id])
         return llm_action
 
@@ -234,7 +228,9 @@
     def prompt_engineer(self,  ego_veh, road, env, negotiation_results, conflicting_info):
         # self.sce.updateVehicles(obs, frame, i)
         # Observation translation
-        msg0 = available_action(self.toolModels, ego_veh, road, env)
+        longitudinal_only = (getattr(self.client, "output_mode", "author") == "schema"
+                             and self.is_intersection)
+        msg0 = available_action(self.toolModels, ego_veh, road, env, longitudinal_only)
         availabel_lane, msg1 = get_available_lanes(self.toolModels, ego_veh, road, env)
         msg2, lane_cars_id = get_involved_cars(self.toolModels, ego_veh, road, env, availabel_lane)
         #lane_cars_id -- {'lane_0': {'leadingCar': None, 'rearingCar': IDMVehicle #224: [173.94198546   0.        ]}}
@@ -254,8 +250,12 @@
         return prompt_info
 
     def extract_vehicle_conflicts(self, prompt: str, vehicle_id: str) -> list:
-        pattern = re.compile(r'"first_vehicle": "(MDPVehicle #[0-9]+|IDMVehicle #[0-9]+)", "second_vehicle": "(MDPVehicle #[0-9]+|IDMVehicle #[0-9]+)"')
-        conflicts = pattern.findall(prompt)
+        if getattr(self.client, "output_mode", "author") == "schema":
+            conflicts = [(row["first_vehicle"], row["second_vehicle"])
+                         for row in json.loads(prompt)["decisions"]]
+        else:
+            pattern = re.compile(r'"first_vehicle": "(MDPVehicle #[0-9]+|IDMVehicle #[0-9]+)", "second_vehicle": "(MDPVehicle #[0-9]+|IDMVehicle #[0-9]+)"')
+            conflicts = pattern.findall(prompt)
 
         vehicle_conflicts = []
         for first, second in conflicts:
~~~

### `llm_controller/llm_agent_negotiation_system.py`

~~~diff
--- Author/llm_controller/llm_agent_negotiation_system.py
+++ Baseline/llm_controller/llm_agent_negotiation_system.py
@@ -1,14 +1,14 @@
 from llm_controller.prompt_llm import *
+from .structured_output import negotiation_bridge, negotiation_schema
 from llm_controller.Scenario_description import Scenario
-from openai import OpenAI
 import numpy as np
 import highway_env
 import json
 
-api_key = "your key here"
 
 class LlmAgent_negotiation_module():
-    def __init__(self, env):
+    def __init__(self, env, client=None):
+        self.client = client
         self.sce = Scenario(env.road, vehicleCount=len(env.controlled_vehicles))
         self.controlled_vehicles = env.controlled_vehicles
         self.pre_prompt = PRE_DEF_PROMPT()
@@ -140,14 +140,6 @@
     def send_to_chatgpt(self, env, conflict):
         # Implement your LLM interaction here (similar to LlmAgent_action_module)
         # This method sends the scenario description to LLM and retrieves the suggested action
-        proxy_url = "http://127.0.0.1:7890"
-        import httpx
-        http_client = httpx.Client(proxies={"http://": proxy_url, "https://": proxy_url})
-
-        client = OpenAI(api_key=api_key,  # put your api key here
-                        base_url="https://api.openai.com/v1",
-                        http_client=http_client)
-
         conflicting_vehicles_info = []
         conflict = self.detect_conflicts(env)
         print(conflict)
@@ -196,12 +188,32 @@
             "```\n"
         )
 
-        completion = client.chat.completions.create(
-            model="gpt-4o-mini",
-            messages=[{"role": "system", "content": prompt}, ])
-
-        llm_response = completion.choices[0].message
-        negotiation_content = llm_response.content
+        if getattr(self.client, "output_mode", "author") == "schema":
+            if not conflicting_vehicles_info:
+                if self.client.record is not None:
+                    self.client.record("negotiation_skipped", reason="no_conflict_pairs")
+                return negotiation_bridge("{}", {}), conflicting_vehicles_info
+            pairs = {}
+            lines = []
+            for number, group in enumerate(conflicting_vehicles_info, 1):
+                key = f"pair_{number}"
+                labels = tuple(str(group[role]).split(":", 1)[0].strip()
+                               for role in ("vehicle_i", "vehicle_j"))
+                if labels[0] == labels[1]:
+                    raise ValueError(f"Conflicting vehicles share a label in {key}")
+                pairs[key] = labels
+                lines.append(f"{key}: {labels[0]} or {labels[1]}")
+            prompt = (
+                prompt.partition("Output your answer in the following format:")[0]
+                + "Return one JSON object. Each pair key must have exactly one value, "
+                  "the label of the vehicle that should pass first. The other vehicle passes second.\n"
+                + "\n".join(lines)
+            )
+            raw = self.client.complete([{"role": "system", "content": prompt}],
+                                       "negotiation", schema=negotiation_schema(pairs))
+            negotiation_content = negotiation_bridge(raw, pairs)
+        else:
+            negotiation_content = self.client.complete([{"role": "system", "content": prompt}], "negotiation")
         # print(prompt)
         # print(f"LLM decision: {negotiation_content}")
         return negotiation_content, conflicting_vehicles_info
~~~

### `llm_controller/local_embedding.py`

~~~diff
--- Author/llm_controller/local_embedding.py
+++ Baseline/llm_controller/local_embedding.py
@@ -0,0 +1,91 @@
+"""Client for the Thesis Spark CPU MiniLM service."""
+import hashlib
+import json
+import math
+from urllib.request import Request, build_opener, ProxyHandler, HTTPRedirectHandler
+
+MODEL = 'sentence-transformers/all-MiniLM-L6-v2'
+REVISION = '717413c64de70e37b55cf53c9cdff0e2d331fac3'
+
+
+def canonical(value):
+    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False,
+                      separators=(',', ':'))
+
+
+def manifest(query_schema, scene='intersection-multi-agent-v0'):
+    if not isinstance(query_schema, str) or not query_schema.strip():
+        raise ValueError('Explicit query schema required')
+    return dict(format_version=1, model=MODEL, revision=REVISION, dimension=384,
+                pooling='attention-mask-mean', normalization='l2',
+                max_tokens=256, truncation='reject', query_schema=query_schema,
+                scene=scene, metric='cosine')
+
+
+def validate_manifest(value):
+    if not isinstance(value, dict) or value != manifest(value.get('query_schema'), value.get('scene')):
+        raise ValueError('Unsupported memory manifest')
+    if value['scene'] != 'intersection-multi-agent-v0':
+        raise ValueError('Unsupported memory scene')
+    return json.loads(canonical(value))
+
+
+def vector(value, dimension):
+    if not isinstance(value, list) or len(value) != dimension:
+        raise ValueError('Embedding dimension mismatch')
+    if any(type(x) not in (int, float) or not math.isfinite(x) for x in value):
+        raise ValueError('Non-finite/non-numeric embedding')
+    norm = math.hypot(*value)
+    if not math.isfinite(norm) or norm == 0 or abs(norm-1) > 1e-4:
+        raise ValueError('Expected a finite L2-normalized nonzero embedding')
+    return [float(x) for x in value]
+
+
+def texts_checked(texts):
+    if (not isinstance(texts, list) or not 1 <= len(texts) <= 32 or
+            any(not isinstance(t, str) or not t.strip() or len(t) > 16384 for t in texts)):
+        raise ValueError('Expected 1..32 nonempty texts, at most 16384 characters each')
+    return texts
+
+
+def text_hash(text):
+    return hashlib.sha256(text.encode('utf-8')).hexdigest()
+
+
+class NoRedirect(HTTPRedirectHandler):
+    def redirect_request(self, request, fp, code, msg, headers, newurl):
+        raise ValueError('Embedding redirects forbidden')
+
+
+class LocalEmbedding:
+    def __init__(self, expected_manifest, port=18081, timeout=30):
+        self.manifest = validate_manifest(expected_manifest)
+        if type(port) is not int or not 1 <= port <= 65535:
+            raise ValueError('Invalid embedding port')
+        if type(timeout) not in (int, float) or not math.isfinite(timeout) or timeout <= 0:
+            raise ValueError('Invalid embedding timeout')
+        self.url = 'http://127.0.0.1:{}/embed'.format(port)
+        self.timeout = timeout
+        self.opener = build_opener(ProxyHandler({}), NoRedirect())
+
+    def encode(self, texts):
+        texts_checked(texts)
+        body = canonical(dict(manifest=self.manifest, texts=texts)).encode('utf-8')
+        request = Request(self.url, data=body, headers={'Content-Type': 'application/json'})
+        with self.opener.open(request, timeout=self.timeout) as response:
+            raw = response.read(8*1024*1024+1)
+        if len(raw) > 8*1024*1024:
+            raise ValueError('Embedding response too large')
+        result = json.loads(raw.decode('utf-8'))
+        if result.get('manifest') != self.manifest:
+            raise ValueError('Embedding service manifest mismatch')
+        rows = result.get('data')
+        if not isinstance(rows, list) or len(rows) != len(texts):
+            raise ValueError('Embedding response count mismatch')
+        vectors = []
+        for index, (row, text) in enumerate(zip(rows, texts)):
+            if (type(row.get('index')) is not int or row['index'] != index or
+                    row.get('text_sha256') != text_hash(text)):
+                raise ValueError('Embedding response input order mismatch')
+            vectors.append(vector(row.get('embedding'), self.manifest['dimension']))
+        return vectors
~~~

### `llm_controller/memory.py`

~~~diff
--- Author/llm_controller/memory.py
+++ Baseline/llm_controller/memory.py
@@ -1,120 +1,88 @@
-import random
-from langchain.vectorstores import Chroma
-from langchain.embeddings.openai import OpenAIEmbeddings
-from langchain.docstore.document import Document
-import os
+"""Author memory interface backed by private Chroma and loopback MiniLM."""
+from math import fsum
+from uuid import uuid4
 
-api_key = 'your key here'
-os.environ["OPENAI_API_KEY"] = api_key
-# os.environ["http_proxy"] = 'http://127.0.0.1:7890'  # region gpt is not directly available
-# os.environ["https_proxy"] = 'http://127.0.0.1:7890'
+import chromadb
+from chromadb.config import Settings
+from chromadb.telemetry.product import ProductTelemetryClient, ProductTelemetryEvent
+from overrides import override
+
+from .local_embedding import LocalEmbedding, MODEL, canonical, manifest
+
+
+class DisabledTelemetry(ProductTelemetryClient):
+    @override
+    def capture(self, event: ProductTelemetryEvent) -> None:
+        pass
+
 
 class DrivingMemory:
-    def __init__(self, env) -> None:
-        self.embedding = OpenAIEmbeddings()
-        db_path = './db/' + str(env.spec.id)
-        self.scenario_memory = Chroma(
-            embedding_function=self.embedding,
-            persist_directory=db_path
+    embedding_model = MODEL
+
+    def __init__(self, env, directory, *, embedding_port, embedding_schema):
+        service_manifest = manifest(embedding_schema)
+        self.embedding = LocalEmbedding(service_manifest, port=embedding_port)
+        self.embedding_manifest = service_manifest
+        self.audit_record = None
+        identity = {
+            "scene": env.spec.id,
+            "embedding_manifest": canonical(service_manifest),
+            "memory_schema": "author-last-two-query-last-one-write-v1",
+            "hnsw:space": "cosine",
+        }
+        client = chromadb.PersistentClient(
+            path=str(directory),
+            settings=Settings(
+                anonymized_telemetry=False,
+                chroma_product_telemetry_impl=f"{__name__}.DisabledTelemetry",
+            ),
         )
-
-        print("==========Loaded ", db_path, " Memory, Now the database has ", len(self.scenario_memory._collection.get(include=['embeddings'])['embeddings']), " items.==========")
-
+        name = "baseline_minilm"
+        names = {collection.name for collection in client.list_collections()}
+        if names - {name}:
+            raise ValueError("Use a dedicated Baseline MiniLM memory directory")
+        if name in names:
+            self.collection = client.get_collection(name, embedding_function=None)
+            if self.collection.metadata != identity:
+                raise ValueError("Memory directory scene, model or schema mismatch")
+        else:
+            self.collection = client.create_collection(
+                name, metadata=identity, embedding_function=None)
 
     def retrieveMemory(self, query_scenario, top_k=5):
-        """Retrieve the most similar scenarios from memory."""
-        similarity_results = self.scenario_memory.similarity_search_with_score(query_scenario, k=top_k)
-        fewshot_results = []
-        for idx in range(0, len(similarity_results)):
-            fewshot_results.append(similarity_results[idx][0].metadata)
-        return fewshot_results
-
-    # def retrieveMemory(self, query_scenario, top_k=5):
-    #     """Retrieve the most similar scenarios from memory, limited to a certain number of items."""
-    #     # Get the first 'limit' embeddings
-    #     embeddings_data = self.scenario_memory._collection.get(include=['embeddings', 'documents', 'metadatas'])
-    #     limited_embeddings = embeddings_data['embeddings']
-    #     limited_documents = embeddings_data['documents']
-    #     limited_metadatas = embeddings_data['metadatas']
-
-    #     # Create a temporary Chroma collection with limited items
-    #     temp_memory = Chroma(
-    #         embedding_function=self.embedding,
-    #         persist_directory=None  # Temporary in-memory store
-    #     )
-
-    #     # Add the limited data to this temporary collection
-    #     temp_memory._collection.add(
-    #         embeddings=limited_embeddings,
-    #         documents=limited_documents,
-    #         metadatas=limited_metadatas
-    #     )
-
-    #     # Perform the similarity search on the limited data
-    #     similarity_results = temp_memory.similarity_search_with_score(query_scenario, k=top_k)
-
-    #     fewshot_results = []
-    #     for idx in range(0, len(similarity_results)):
-    #         fewshot_results.append(similarity_results[idx][0].metadata)
-
-    #     return fewshot_results
+        count = self.collection.count()
+        if not count:
+            if self.audit_record:
+                self.audit_record("memory_retrieval", query=query_scenario, count=0,
+                                  hnsw=[], exact=[])
+            return []
+        query = self.embedding.encode([query_scenario])[0]
+        results = self.collection.query(
+            query_embeddings=[query],
+            n_results=min(top_k, count),
+            include=["metadatas", "distances"],
+        )
+        if self.audit_record:
+            rows = self.collection.get(include=["embeddings", "documents"])
+            # The MiniLM service validates L2-normalized vectors.
+            scored = [(key, fsum(a * b for a, b in zip(query, embedding)), document)
+                      for key, embedding, document in
+                      zip(rows["ids"], rows["embeddings"], rows["documents"])]
+            exact = sorted(scored, key=lambda row: (-row[1], row[0]))[:top_k]
+            self.audit_record("memory_retrieval", query=query_scenario, count=count,
+                              hnsw=list(zip(results["ids"][0], results["distances"][0])),
+                              exact=exact)
+        return results["metadatas"][0]
 
     def addMemory(self, sce_descrip, human_question, negotiation, action, comments):
-        """Add a new scenario to memory."""
-        try:
-            doc = Document(page_content=sce_descrip, metadata={"human_question": human_question,
-                          'negotiation_result': negotiation, 'final_action': action, 'comments': comments})
-            self.scenario_memory.add_documents([doc])
-            # print(f"Added scenario to memory: {sce_descrip}")
-        except Exception as e:
-            print(f"Failed to add scenario: {e}")
-
-    def deleteMemory(self, scenario_id):
-        """Delete a scenario from memory by its ID."""
-        try:
-            if scenario_id in self.scenario_memory._collection.ids():
-                self.scenario_memory.delete([scenario_id])
-                print(f"Deleted scenario with ID: {scenario_id}")
-            else:
-                print(f"Scenario with ID: {scenario_id} does not exist.")
-        except Exception as e:
-            print(f"Failed to delete scenario: {e}")
-
-    def combineMemory(self, other_memory):
-        """Combine multiple scenarios into a single memory."""
-        try:
-            other_documents = other_memory.scenario_memory._collection.get(include=['documents', 'metadatas', 'embeddings'])
-            current_documents = self.scenario_memory._collection.get(include=['documents', 'metadatas', 'embeddings'])
-            for i in range(0, len(other_documents['embeddings'])):
-                if other_documents['embeddings'][i] in current_documents['embeddings']:
-                    print("Already have one memory item, skip.")
-                else:
-                    self.scenario_memory._collection.add(
-                        embeddings=other_documents['embeddings'][i],
-                        metadatas=other_documents['metadatas'][i],
-                        documents=other_documents['documents'][i],
-                        ids=other_documents['ids'][i]
-                    )
-            print("Merge complete. Now the database has ", len(
-                self.scenario_memory._collection.get(include=['embeddings'])['embeddings']), " items.")
-        except Exception as e:
-            print(f"Failed to combine scenarios: {e}")
-
-# Example usage:
-# if __name__ == "__main__":
-#     dm = DrivingMemory()
-#     random_speed = random.randint(10, 50)
-#     random_distance = random.randint(10, 500)
-#     random_delta_ttcp = 125
-#     # Add scenarios
-#     dm.addMemory('you are driving at intersection you time to collision is 'f'{random_delta_ttcp} second', 'who pass first', 'other first', 'FASTER', 'bad decision')
-#     dm.addMemory('you are driving at roundabout you time to collision is 'f'{random_delta_ttcp} second', 'who pass first', 'ego first', 'FASTER', 'good decision')
-#
-#     # Retrieve similar scenarios
-#     results = dm.retrieveMemory("now you are in a intersection, there is conflict infront of you, your time to colision is 135 second", top_k=2)
-#     print("Retrieved scenarios:", results)
-#
-#     # Combine scenarios
-#     # dm.combineMemory(dm)
-
-
+        self.collection.add(
+            ids=[uuid4().hex],
+            documents=[sce_descrip],
+            embeddings=self.embedding.encode([sce_descrip]),
+            metadatas=[{
+                "human_question": human_question,
+                "negotiation_result": negotiation,
+                "final_action": action,
+                "comments": comments,
+            }],
+        )
~~~

### `llm_controller/memory_client.py`

~~~diff
--- Author/llm_controller/memory_client.py
+++ Baseline/llm_controller/memory_client.py
@@ -0,0 +1,73 @@
+"""Private subprocess bridge from the simulator to the Chroma environment."""
+import json
+import queue
+import subprocess
+import threading
+from pathlib import Path
+
+
+class MemoryClient:
+    def __init__(self, python, scene, directory, *, embedding_port, embedding_schema):
+        root = Path(__file__).resolve().parents[1]
+        self.audit_record = None
+        self.responses = queue.Queue()
+        self.process = subprocess.Popen(
+            [str(python), "-B", "-u", "-m", "llm_controller.memory_worker",
+             scene, str(directory), str(embedding_port), embedding_schema],
+            cwd=str(root), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
+            encoding="utf-8",
+        )
+        self.reader = threading.Thread(target=self._read, daemon=True)
+        self.reader.start()
+        try:
+            self.embedding_manifest = self._response()["result"]
+        except BaseException:
+            self.close()
+            raise
+
+    def _read(self):
+        try:
+            for line in self.process.stdout:
+                self.responses.put(line)
+        finally:
+            self.responses.put(None)
+
+    def _response(self):
+        try:
+            line = self.responses.get(timeout=60)
+        except queue.Empty:
+            raise RuntimeError("Chroma worker timed out; a pending write may have been applied") from None
+        if line is None:
+            raise RuntimeError("Chroma worker exited before replying")
+        response = json.loads(line)
+        if "error" in response:
+            raise RuntimeError(f"Chroma worker: {response['error']}")
+        return response
+
+    def _call(self, operation, args):
+        request = dict(operation=operation, args=args, audit=self.audit_record is not None)
+        self.process.stdin.write(json.dumps(request, ensure_ascii=True) + "\n")
+        self.process.stdin.flush()
+        response = self._response()
+        if self.audit_record is not None:
+            for event, fields in response["audit"]:
+                self.audit_record(event, **fields)
+        return response["result"]
+
+    def retrieveMemory(self, query_scenario, top_k=5):
+        return self._call("retrieve", (query_scenario, top_k))
+
+    def addMemory(self, sce_descrip, human_question, negotiation, action, comments):
+        return self._call("add", (sce_descrip, human_question, negotiation, action, comments))
+
+    def close(self):
+        try:
+            self.process.stdin.close()
+        finally:
+            try:
+                self.process.wait(timeout=5)
+            except subprocess.TimeoutExpired:
+                self.process.kill()
+                self.process.wait()
+            self.reader.join()
+            self.process.stdout.close()
~~~

### `llm_controller/memory_worker.py`

~~~diff
--- Author/llm_controller/memory_worker.py
+++ Baseline/llm_controller/memory_worker.py
@@ -0,0 +1,51 @@
+"""Run the Baseline Chroma store under the dedicated memory interpreter."""
+import json
+import sys
+from contextlib import redirect_stdout
+from types import SimpleNamespace
+
+
+def serve():
+    protocol = sys.stdout
+
+    def reply(**fields):
+        print(json.dumps(fields, ensure_ascii=True, allow_nan=False), file=protocol, flush=True)
+
+    with redirect_stdout(sys.stderr):
+        try:
+            import chromadb
+            from .memory import DrivingMemory
+
+            if chromadb.__version__ != "0.4.15":
+                raise RuntimeError(f"Expected chromadb 0.4.15, got {chromadb.__version__}")
+            scene, directory, port, schema = sys.argv[1:]
+            store = DrivingMemory(SimpleNamespace(spec=SimpleNamespace(id=scene)), directory,
+                                  embedding_port=int(port), embedding_schema=schema)
+        except Exception as error:
+            reply(error=f"{type(error).__name__}: {error}")
+            return 1
+        reply(result=store.embedding_manifest)
+        for line in sys.stdin:
+            try:
+                request = json.loads(line)
+                audit = []
+                operation = request["operation"]
+                if operation == "retrieve":
+                    store.audit_record = (
+                        (lambda event, **fields: audit.append([event, fields]))
+                        if request["audit"] else None
+                    )
+                    result = store.retrieveMemory(*request["args"])
+                elif operation == "add":
+                    result = store.addMemory(*request["args"])
+                else:
+                    raise ValueError(f"Unknown memory operation: {operation}")
+                reply(result=result, audit=audit)
+            except Exception as error:
+                reply(error=f"{type(error).__name__}: {error}")
+                return 1
+    return 0
+
+
+if __name__ == "__main__":
+    sys.exit(serve())
~~~

### `llm_controller/prompt_llm.py`

~~~diff
--- Author/llm_controller/prompt_llm.py
+++ Baseline/llm_controller/prompt_llm.py
@@ -270,11 +270,11 @@
             return None, rearingCar, f"{rearingCar} is driving on {laneID} which is the same lane as you are driving, and it's driving behind the ego car. You need to make sure that your actions do not conflict with each of the vehicles mentioned."
         elif leadingCarIdx != -1 and rearingCarIdx == -1:
             leadingCar = laneVehicles[leadingCarIdx]
-            return leadingCar, None, f"{leadingCar} is driving at {round(leadingCar.speed, 1)}m/s on {laneID} which is the same lane as you are driving, and it's driving in front of the ego car for {round(distance[leadingCarIdx], 2)} meters. You need to make sure that your actions do not conflict with each of the vehicles mentioned."
+            return leadingCar, None, f"{leadingCar} is driving at {round(leadingCar.speed, 1)}m/s on {laneID} which is the same lane as you are driving, and it's driving in front of the ego car for {round(abs(leading_distance), 2)} meters. You need to make sure that your actions do not conflict with each of the vehicles mentioned."
         else:
             rearingCar = laneVehicles[rearingCarIdx]
             leadingCar = laneVehicles[leadingCarIdx]
-            return leadingCar, rearingCar, f"{leadingCar} and {rearingCar} are driving on {laneID} which is the same lane as you are driving, and {leadingCar} is driving at {round(leadingCar.speed, 1)}m/s in front of the ego car for {round(distance[leadingCarIdx], 2)} meters, while {rearingCar} is driving behind the ego car. You need to make sure that your actions do not conflict with each of the vehicles mentioned."
+            return leadingCar, rearingCar, f"{leadingCar} and {rearingCar} are driving on {laneID} which is the same lane as you are driving, and {leadingCar} is driving at {round(leadingCar.speed, 1)}m/s in front of the ego car for {round(abs(leading_distance), 2)} meters, while {rearingCar} is driving behind the ego car. You need to make sure that your actions do not conflict with each of the vehicles mentioned."
 
 
 class isChangeLaneConflictWithCar:
@@ -316,7 +316,7 @@
 
     @prompts(name='Is Acceleration Conflict With Car',
              description="""useful when you want to know whether acceleration is safe with a specific car, ONLY when your decision is accelerate. The input to this tool should be a string, representing the id of the car you want to check.""")
-    def inference(self, vid: str, ego_veh, env) -> str:
+    def inference(self, vid: str, ego_veh) -> str:
 
         if vid not in self.sce.road_info.vehicles:
             return "Your input is not a valid vehicle id, make sure you use `Get Lane Involved Car` tool first!"
@@ -578,24 +578,23 @@
     acceleration_tool = next((tool for tool in toolModels if isinstance(tool, isAccelerationConflictWithCar)), None)
     keep_speed_tool = next((tool for tool in toolModels if isinstance(tool, isKeepSpeedConflictWithCar)), None)
     deceleration_tool = next((tool for tool in toolModels if isinstance(tool, isDecelerationSafe)), None)
-    currentLaneID = availabel_lane['currentLaneID']
-    current_lane_ca = lane_cars_id[currentLaneID]
-    current_lane_car_id = None
-    for key, value in current_lane_ca.items():
-        if value is not None:
-            current_lane_car_id = value #IDMVehicle #456: [173.94198546   0.        ]
-            leading_or_rearing = key #'rearingCar'
-
-    # current_lane_car_id = lane_and_car_ids['current_lane']['car_id']
-
-    if current_lane_car_id:
-        # Check for conflicts if there is a car in the current lane
-        if leading_or_rearing == "leadingCar":  # if there is leading vehicle for ego
-            safety_analysis['acceleration_conflict'] = acceleration_tool.inference(current_lane_car_id, ego_veh)
-        if leading_or_rearing == "rearingCar" or leading_or_rearing == "leadingCar":
-            safety_analysis['keep_speed_conflict'] = keep_speed_tool.inference(current_lane_car_id, ego_veh)
-        if leading_or_rearing == "rearingCar":  # if there is rearing vehicle for ego
-            safety_analysis['deceleration_conflict'] = deceleration_tool.inference(current_lane_car_id, ego_veh)
+    neighbors = lane_cars_id[availabel_lane['currentLaneID']]
+    leading_car = neighbors['leadingCar']
+    trailing_car = neighbors['rearingCar']
+    keep_speed_checks = []
+    if leading_car is not None:
+        safety_analysis['acceleration_conflict'] = acceleration_tool.inference(leading_car, ego_veh)
+        keep_speed_checks.append(("Front vehicle", keep_speed_tool.inference(leading_car, ego_veh)))
+    if trailing_car is not None:
+        safety_analysis['deceleration_conflict'] = deceleration_tool.inference(trailing_car, ego_veh)
+        keep_speed_checks.append(("Rear vehicle", keep_speed_tool.inference(trailing_car, ego_veh)))
+
+    if len(keep_speed_checks) == 1:
+        safety_analysis['keep_speed_conflict'] = keep_speed_checks[0][1]
+    elif keep_speed_checks:
+        safety_analysis['keep_speed_conflict'] = "\n".join(
+            f"  {role}: {assessment}" for role, assessment in keep_speed_checks
+        )
 
     return safety_analysis
 
~~~

### `llm_controller/qwen.py`

~~~diff
--- Author/llm_controller/qwen.py
+++ Baseline/llm_controller/qwen.py
@@ -0,0 +1,55 @@
+"""Loopback transport for the baseline Qwen model."""
+import json
+from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener
+
+MODEL = "Qwen/Qwen3-30B-A3B-Instruct-2507-FP8"
+
+
+class NoRedirect(HTTPRedirectHandler):
+    def redirect_request(self, req, fp, code, msg, headers, newurl):
+        raise RuntimeError("Unexpected redirect from local model server")
+
+
+class LocalQwen:
+    def __init__(self, port, timeout, max_tokens, output_mode="author"):
+        self.base = f"http://127.0.0.1:{port}/v1"
+        self.timeout = timeout
+        self.max_tokens = max_tokens
+        self.output_mode = output_mode
+        self.record = None
+        self.opener = build_opener(ProxyHandler({}), NoRedirect())
+
+    def request(self, path, body=None):
+        request = Request(self.base + path, headers={"Content-Type": "application/json"},
+                          data=None if body is None else json.dumps(body).encode("utf-8"))
+        with self.opener.open(request, timeout=self.timeout) as response:
+            return json.load(response)
+
+    def preflight(self):
+        if MODEL not in {item["id"] for item in self.request("/models")["data"]}:
+            raise RuntimeError(f"Local server must expose {MODEL}")
+
+    def complete(self, messages, stage, *, schema=None):
+        request = {
+            "model": MODEL, "messages": messages, "temperature": 0,
+            "max_tokens": self.max_tokens, "stream": False,
+        }
+        if schema is not None:
+            request["response_format"] = {
+                "type": "json_schema",
+                "json_schema": {"name": stage, "strict": True, "schema": schema},
+            }
+        if self.record is not None:
+            self.record("model_request", stage=stage, messages=messages,
+                        response_format=request.get("response_format"))
+        result = self.request("/chat/completions", request)
+        choice = result["choices"][0]
+        message = choice["message"]
+        if self.record is not None:
+            self.record("model_reply", stage=stage, finish_reason=choice.get("finish_reason"),
+                        content=message.get("content"), refusal=message.get("refusal"))
+        if choice.get("finish_reason") != "stop" or message.get("refusal"):
+            raise RuntimeError(f"Model reply incomplete or refused: {choice.get('finish_reason')}")
+        if not isinstance(message.get("content"), str):
+            raise RuntimeError("Model returned no text")
+        return message["content"]
~~~

### `llm_controller/structured_output.py`

~~~diff
--- Author/llm_controller/structured_output.py
+++ Baseline/llm_controller/structured_output.py
@@ -0,0 +1,57 @@
+"""Schemas and matching local validators for constrained Qwen responses."""
+import json
+
+
+def object_schema(properties):
+    return {"type": "object", "properties": properties,
+            "required": list(properties), "additionalProperties": False}
+
+
+def _unique_fields(pairs):
+    result = {}
+    for key, value in pairs:
+        if key in result:
+            raise ValueError(f"Duplicate structured response field: {key}")
+        result[key] = value
+    return result
+
+
+def _read_object(text, fields):
+    result = json.loads(text, object_pairs_hook=_unique_fields)
+    if not isinstance(result, dict) or result.keys() != set(fields):
+        raise ValueError("Structured response has missing or unexpected fields")
+    return result
+
+
+def negotiation_schema(pairs):
+    return object_schema({key: {"type": "string", "enum": list(labels)}
+                          for key, labels in pairs.items()})
+
+
+def negotiation_bridge(text, pairs):
+    response = _read_object(text, pairs)
+    decisions = []
+    for key, labels in pairs.items():
+        first = response[key]
+        if first not in labels:
+            raise ValueError(f"Structured response selected a vehicle outside {key}")
+        second = labels[1] if first == labels[0] else labels[0]
+        decisions.append({"first_vehicle": first, "second_vehicle": second})
+    return json.dumps({"decisions": decisions})
+
+
+def action_schema(vehicle_id, available):
+    return object_schema({
+        "vehicle_id": {"type": "integer", "enum": [vehicle_id]},
+        "decision": {"type": "string", "enum": list(available)},
+    })
+
+
+def parse_action(text, vehicle_id, available):
+    response = _read_object(text, ("vehicle_id", "decision"))
+    if type(response["vehicle_id"]) is not int or response["vehicle_id"] != vehicle_id:
+        raise ValueError(f"Structured action does not belong to vehicle {vehicle_id}")
+    decision = response["decision"]
+    if not isinstance(decision, str) or decision not in available:
+        raise ValueError(f"Structured action is unavailable for vehicle {vehicle_id}")
+    return decision
~~~

### `requirements.txt`

~~~diff
--- Author/requirements.txt
+++ Baseline/requirements.txt
@@ -1,15 +1,9 @@
-numpy
-openai==1.2.2
+numpy>=1.24,<2
 gym==0.15.3
 matplotlib
-pandas==1.3.5
+pandas>=1.3.5,<3
 pygame
-langchain==0.0.335
+scipy
 imageio
 imageio-ffmpeg
 openpyxl
-highway-env
-chromadb==0.4.15
-sentence-transformers==3.0.1
-tiktoken
-
~~~
