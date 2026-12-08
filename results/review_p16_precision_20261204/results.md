# Posit16 精度对照

在同一 checkpoint、同一批 WikiText-2 test token 上比较 FP32、Posit16（es=2）、FP16 和 BF16。对每个模型的唯一二维权重做独立舍入，再解码为 FP32 执行完整前向。权重共享关系保持一致。评估使用按位置固定的、不重叠的文本窗。[实验协议](protocol.md)

## GPT-2

源 checkpoint 为 FP32，32 个 256-token 窗共有 8,160 个 next-token 目标。KL 为每个 token 上 FP32 输出分布到各格式输出分布的平均散度。

| 权重格式 | 权重 NRMSE | PPL | 平均 KL vs FP32 | top-1 变化数 / 8,160 |
| --- | ---: | ---: | ---: | ---: |
| FP32 | 0 | 44.28360 | 0 | 0 |
| Posit16（es=2） | 1.06933e-4 | 44.28335 | 4.44818e-6 | 12 |
| FP16 | 2.07025e-4 | 44.29507 | 1.60736e-5 | 26 |
| BF16 | 1.69000e-3 | 44.13384 | 6.49154e-3 | 465 |

在相同位宽下，Posit16 的权重 NRMSE 比 FP16 低 48.3%，平均 KL 低 72.3%。Posit16 与 FP32 的 top-1 一致率为 99.853%，两组均预测正确 2,797 个目标。BF16 在当前文本上的平均 NLL 较低，同时相对 FP32 的输出分布偏差较大。[汇总](gpt2/summary.csv) · [逐窗结果](gpt2/windows.csv) · [运行配置](gpt2/manifest.json)

## Qwen3-0.6B

源 checkpoint 为 BF16，16 个 128-token 窗共有 2,032 个 next-token 目标。四组的 PPL 保留四位小数均为 42.2917，top-1 预测逐项一致。BF16 在原权重精度上进行舍入，权重 NRMSE 为零。Posit16 与 FP16 的权重 NRMSE 分别为 3.88309e-10 和 1.06786e-8。[汇总](qwen3/summary.csv) · [逐窗结果](qwen3/windows.csv) · [运行配置](qwen3/manifest.json)

## 校验与复现

用同宽、同 es 的 SoftPosit 位舍入接口对照了 196,596 个正负舍入边界及邻近值，全部匹配。两模型在 GB10 上独立重跑，按字节核对了运行配置、输入 token、逐窗表和汇总表。[校验记录](verification.json)

从 DFPVU 目录运行以下命令。选用新的输出目录以保存独立复跑记录。

```bash
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 PYTHONDONTWRITEBYTECODE=1
run_dir=results/review_p16_precision_20261204
replay_dir=$(mktemp -d)
python3 "$run_dir/run_precision.py" gpt2 --output "$replay_dir/gpt2"
python3 "$run_dir/run_precision.py" qwen3 --output "$replay_dir/qwen3"
python3 "$run_dir/verify_results.py"
```
