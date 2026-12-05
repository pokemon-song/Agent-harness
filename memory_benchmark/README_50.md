# 随机场景 50 个样例

F01–F50 由 `go2_demo/randomized_scenarios.py` 根据编号和固定种子生成，起点 `(x,y,yaw)`、目标位置、物品和地面按编号确定。每个编号可重复生成；同一编号的 `empty` 和 `query` 使用相同几何、初始位姿和摩擦，评分器直接从对应场景读取目标坐标。不要向模型提供私有坐标。F01–F40 为单目标，F41–F50 保留带柜体遮挡、先 A 后 B 的独立检查点评分。

物品为简化几何组合：水瓶、工具箱、急救箱、储物箱、杯子；语义识别能力及几何可达性需要真实仿真验证。`standard`、`tile`、`mat` 地面改变棋盘颜色和滑动摩擦系数（分别 1.0、0.7、1.2）；地面保持平坦，未模拟起伏、真实材质、坡道或动态障碍。随机范围有最小起点与目标距离，未证明所有场景物理可达；应先做物理冒烟测试，摔倒与不可达不能简单归为模型记忆失败。

`offline_50.py` 的 L01–L50 是事件记忆契约测试，为 10 类 × 5 个标识变体，与 MuJoCo 场景不同；`test_suite_50.py` 验证编号、配置、坐标范围、重复性、地面类别和入口参数，均不启动 MuJoCo。

PowerShell 本地检查：

```powershell
cd 'D:\Academic\嵌入式系统\Agent-harness-planning-v2'
$env:PYTHONUTF8 = '1'
python memory_benchmark/offline_50.py
python memory_benchmark/test_suite_50.py
python memory_benchmark/full_50.py --list
```

完整环境按仓库 README 安装依赖、下载校验资产并设置 MuJoCo 渲染。示例为 Linux/WSL，API 密钥放仓库外；会产生费用，输出路径必须不存在：

```bash
source .venv/bin/activate
export PYTHONUTF8=1 MUJOCO_GL=egl OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 PYTHONPATH=.
python scripts/fetch_assets.py --verify
KEY_FILE='/path/outside/repository/key.txt'
OUT='runs/randomized-pilot-new'
python memory_benchmark/full_50.py --case F46 --mode empty --api-key-file "$KEY_FILE" --output "$OUT/F46-empty"
python memory_benchmark/full_50.py --case F46 --mode query --api-key-file "$KEY_FILE" --output "$OUT/F46-query"
python memory_benchmark/summarize.py "$OUT/F46-empty" "$OUT/F46-query" --output "$OUT/summary.csv"
```

单个编号两组是两轮独立仿真；先小规模检查再批量运行。`query` 和 `empty` 都保留完整上下文，不保证模型实际记忆绑定或自主查询。历史证据正确性需人工标注，任务成败查看独立评分；运行可能因物理限制、模型或基础设施失败。记录场景代码版本、编号和模型版本；更改生成算法会改变样例。代码、真实资产与 API 支持均需在目标环境重新验证。

