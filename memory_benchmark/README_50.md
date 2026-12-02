# 50 项本地检查与 50 个完整实验实例

本文件补充原 `README.md`；旧 7 项样例保留。新样例使用项目的 `EpisodeMemory` 和 `general_episode_run`，无需修改项目核心。所有命令在仓库根目录运行。

## 50 项本地检查

`offline_50.py` 运行 10 种接口行为，各 5 个不同目标 ID 的合成变体，共 L01–L50。10 种行为依次是：目标过滤、缺失目标、事件类型过滤、类型和目标交集、空范围、脚本选择最新事件、重复查询缓存、相关事件使缓存失效、无关事件保留缓存、拒绝伪造事件 ID 后重试。每一项独立构建事件库，检查事件 ID、状态或异常。

这些是 **10 类 × 5 个输入变体**，并非 50 种互不相同的记忆能力；选择器为确定性脚本，不能据此得出模型检索准确率。输出中包含每项的实际与预期结果或缓存状态，报告为 UTF-8 JSON；输出文件存在时拒绝覆盖。

```powershell
cd 'D:\Academic\嵌入式系统\Agent-harness-planning-v2'
$env:PYTHONUTF8 = '1'
python memory_benchmark/offline_50.py --output runs/memory-benchmark-50-new/offline.json
```

预期 `Passed 50/50`；省略 `--output` 只输出到终端。运行需要 Python 3.11–3.12，不需要第三方包、MuJoCo 或 API。

## 50 个 MuJoCo 实验实例

`full_50.py` 将 10 个**项目已有场景**与种子 0–4 组合成 F01–F50。一个实例对应两轮独立运行：`empty` 和 `query`；全部配对共 100 轮 API 仿真。不同种子不保证改变场景布局，也不保证模型决策可复现，不能称作 50 个不同场景。

| 实例 | 场景 | 用途 |
| --- | --- | --- |
| F01–F05 | 红色方块 | 单目标对照 |
| F06–F10 | 蓝色球体 | 单目标对照 |
| F11–F15 | 绿色方块 | 单目标对照 |
| F16–F20 | 字母 A | 相似标牌区分 |
| F21–F25 | 字母 B | 相似标牌区分 |
| F26–F30 | 字母 C | 相似标牌区分 |
| F31–F35 | 绕炉台 | 受阻与绕行对照 |
| F36–F40 | 绕抽屉柜 | 受阻与绕行对照 |
| F41–F45 | 绕沙发 | 受阻与绕行对照 |
| F46–F50 | A→B 遮挡返程 | 历史信息与返程的主要评测 |

单目标和绕障场景不一定需要查询记忆；它们作为行为、调用和成本对照，不能代替专门设计的记忆依赖任务。A→B 也不保证模型绑定 B 或调用查询，必须检查事件记录。两组均保留完整上下文；`empty` 只是没有额外 Reader。跟踪的表面点不是物体中心，模型绑定的身份不是独立真值。

无需模型或仿真即可列出 50 个实例：

```powershell
python memory_benchmark/full_50.py --list
```

完整执行前请按仓库 README 安装 Python 3.11–3.12、依赖和资产，并验证 `python scripts/fetch_assets.py --verify`。需要可用 MuJoCo 渲染与支持图像和工具调用的 API，密钥放在仓库之外。以下示例为 WSL/Ubuntu；EGL 需本机支持。**真实运行将调用外部模型并产生费用**；每轮输出目录必须不存在。

```bash
source .venv/bin/activate
export PYTHONUTF8=1 MUJOCO_GL=egl OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 PYTHONPATH=.
KEY_FILE='/path/outside/repository/key.txt'
OUT='runs/memory-benchmark-50-pilot-new'

# 先试运行一对 A→B 实例；可改 F46 为 F01–F50 的其他 ID
python memory_benchmark/full_50.py --case F46 --mode empty --api-key-file "$KEY_FILE" --output "$OUT/F46-empty"
python memory_benchmark/full_50.py --case F46 --mode query --api-key-file "$KEY_FILE" --output "$OUT/F46-query"
python memory_benchmark/summarize.py "$OUT/F46-empty" "$OUT/F46-query" --output "$OUT/summary.csv"
```

默认每轮共用 128 次模型请求，Reader 最多 16 次；动作、仿真和墙钟预算采用 `general_episode_run` 默认值。运行器支持 `--max-requests`、`--max-reader-requests`、`--provider`、`--model` 和 `--assets-dir`。`compatible` 服务还需按项目 README 设置相应环境变量。必须让配对组的模型、预算和代码一致。

试点后，如确认费用和资源可接受，可在**全新**输出根目录按序运行所有配对；遇到基础设施错误时停止：

```bash
OUT='runs/memory-benchmark-50-full-new'
for n in $(seq -w 1 50); do
  for mode in empty query; do
    python memory_benchmark/full_50.py --case "F$n" --mode "$mode" \
      --api-key-file "$KEY_FILE" --output "$OUT/F$n-$mode" || break 2
  done
done
python memory_benchmark/summarize.py "$OUT"/F* --output "$OUT/summary.csv"
```

程序正常结束不等于任务通过，按每轮 `metrics.json` 的 `success` 与 `termination` 判定。程序将真实输出写入 `runs/`，其中 `protocol.json`、`task-config.json`、`events.jsonl`、`memory.json`（query）、`trajectory.jsonl` 和 `evaluation.evaluator-only.json` 可供审计。不要将评测器真值提供给模型。`summarize.py` 仅汇总调用与成绩，不自动判断 Reader 答案相关性或计算因果收益。报告全部运行，包括未查询、失败和预算耗尽；基础设施错误单列。

请求总预算由 Planner 与 Reader 共用，Reader 调用可能挤占规划请求。记录 token 缺失量；对事件 ID 人工标注后才可计算检索准确率和召回率。种子配对控制初始配置而不保证相同轨迹；最终效果需要多次重复和不确定性分析。
