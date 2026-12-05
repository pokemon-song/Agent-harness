# 记忆评测样例

本目录包含 50 项离线记忆接口检查和 50 个 MuJoCo 随机场景，运行命令、对照实验和适用范围见 [README_50.md](README_50.md)。

从仓库根目录运行本地检查：

```powershell
$env:PYTHONUTF8 = '1'
python memory_benchmark/offline_50.py
python memory_benchmark/test_suite_50.py
python memory_benchmark/full_50.py --list
```

`summarize.py` 用于汇总完整运行的结果。离线选择器是脚本，不能代表真实模型检索能力；MuJoCo 完整评测需要依赖、资产、渲染环境和模型 API。不要提交密钥、运行结果或本地资产。
