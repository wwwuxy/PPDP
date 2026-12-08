# PPDP 整机 GEMV 与审稿补实验

同一 CVA6 仿真系统上，PPDP 的三项 GEMV 相对四 lane Ara 得到 **2.00×、1.72×、1.44× 的周期加速**。六次比较运行的 FP32 输出全部逐位等于同一精确参考。[核验脚本与结果](../../results/review_system_20261203/system-verification.json)

## P0 整机与算术

| 矩阵 M×K | Ara FP32 周期 | PPDP 周期 | Ara / PPDP |
|---|---:|---:|---:|
| 32×128 | 4,669 | 2,330 | 2.004× |
| 128×256 | 29,299 | 17,051 | 1.718× |
| 128×1024 | 95,347 | 66,401 | 1.436× |

两路共享同一型号 CVA6、1 MiB SRAM 模型和仿真时钟。Ara 运行 RVV，并仍可在 PPDP 实验镜像中执行相同 ELF。PPDP 通过内存映射命令提交，直接与 AXI 路径仲裁同一 128 位 SRAM 端口，AXI 优先。硬件读取行主序 FP32、用 opcode 7 转为 Posit32、用 opcode 11 交错八条累加链，再转回 FP32 写入共享 SRAM。八行 tile 与向量缓存分别为 32 KiB 和 4 KiB。两端计时均由 CPU 的 fenced `cycle` 读取包围。PPDP 计入提交、读取、转换、MAC、写回及轮询。每个 ELF 单次从冷输入运行，CPU 在写回之前未读取输出区。这个实验接口没有通用缓存一致性协议。[实验协议](../../results/review_system_20261203/protocol.md) · [周期表](../../results/review_system_20261203/system-cycles.csv)

主规模对照了上游输出维、沿 K 有序 VL=4、沿 K 有序 VL=128 和无序 VL=128 四种 Ara FP32 内核。最后一种最快，且在加入 PPDP 的系统镜像中周期不变。PPDP 串行读取用 33,557 周期，慢于 Ara。允许读下一拍与当前转换重叠后用 17,051 周期，减少 49.2%。未加 PPDP 的原系统拒绝同一个加速器 ELF，提交路径已纳入验证。[Ara 基线](../../results/review_system_20261203/stock-results.json) · [PPDP 串行读取](../../results/review_system_20261203/integrated-results.json) · [流式读结果](../../results/review_system_20261203/streaming-results.json)

现有算术范围执行了 2,296 项协议样本、MAC/Dot 夹具、15 个合成 GEMM，以及三模型、两种输入精度的 6 套完整 K，共 576 个投影输出。宽 lane 修复后的当前四 lane RTL 均通过，最长 K=8192。系统比较使用修复前冻结的四 lane RTL，完整 K 重放在修复后 RTL 上给出与前轮相同的周期。[当前 RTL 回归](../../results/review_system_20261203/production/lane-production-runs.json) · [完整 K 重放](../../results/review_system_20261203/full-linear-rerun.json)

周期比采用相同时钟模型。此前 Nangate45 提取结果对应独立算术单元，其详细信号布线达零几何违例，仍有 602 项最大电容与 4 项转换时间违例。整机两侧尚缺同库签核频率及实时时间与能耗对照。[前轮物理报告](review_followup_20261203.md)

## P1 参数、精度与硬件成本

- **8 lane 已修复，16 lane 通过功能验证。** Dot/MAC 的四个流水级按连续区间处理 lane，按索引顺序舍入。旧 8 lane RTL 的 16 项中有 8 项失配。修复后，8 和 16 lane 各通过 16 项定向和 2,048 项差分，覆盖可编码前缀、特殊值、随机原始字和输出反压。16 lane 先用常规工具配置诊断超时，关闭优化和模块去重后成功生成 RTL 并完成 Verilator 验证。三位 `vector_size` 继续以 0 选择全部 lane，以 1–7 选择相应前缀。16 lane 的中间前缀 8–15 仍需新的编码范围。[参数验证](../../results/review_system_20261203/lane_probe/manifest.json) · [16 lane 构建](../../results/review_system_20261203/lane_probe/wide-no-dedup.json) · [16 lane 差分](../../results/review_system_20261203/lane_probe/logs/lanes-16-differential-run.txt)
- **前缀和交换消融。** `8×8×65` 的有效前缀将启用的 lane 次数从 4,352 减至 4,160，周期同为 1,094。尾部填入 NaR 时，有效前缀仍给出 64 个正确输出，全 lane 负对照的 64 个输出全变为 NaR。映射到同一 Nangate45 库、相同端口的四路 Add/Mul 端点中，启用双向 binary32 交换的面积由 122,856.090 增至 138,513.914 µm²，增幅 12.74%。[前缀消融](../../results/review_system_20261203/prefix_ablation/results.md) · [交换面积](../../results/review_system_20261203/exchange_cost/summary.json)
- **长链舍入和 quire 更新。** 同一批样本逐步增大 K，三模型完整 K 的有序 Posit32 NRMSE 为一次舍入参考的 33.66–61.65 倍。单 lane RTL 的 512 位 quire 更新及状态面积为 19,103.854 µm²，有序 FMA 及 32 位反馈状态为 15,935.528 µm²。cell-only 最坏数据到达时间分别为 23.197 和 18.145 ns。对照覆盖更新、清零和反馈存储，整机 quire 读出舍入与能耗待测。[长链参考](../../results/review_system_20261203/prefix_ablation/quire-prefix-summary.csv) · [quire 硬件对照](../../results/review_system_20261203/quire_cost/results.md)
- **第二模型与第二任务。** 在 Gemma 3 1B-it 的首层 down projection 替换中，六格式共用 1,520 个 next-token 标签。FP32 和 Posit32 的 PPL 分别为 280.83267 和 280.83165，top-1 预测完全相同。对四个科目的 48 道固定 MMLU 题，两者逐题选择一致，均答对 12 题。该结果限定于首层替换与固定样本。[任务结果](../../results/review_system_20261203/gemma_accuracy/results.md) · [MMLU 原论文](https://arxiv.org/abs/2009.03300)

整机测量已包含实际 CPU、内存和加速器，但走内存映射接口。标准 RVV 指令路径、VRF、mask、异常和重启仍是独立的集成工作。多格式同口径的硬件能耗仍缺。旧 22 份日志及原物理目录保持缺失状态，复跑使用可校验的新输入与日志。[历史材料清单](../../results/review_followup_20261203/real_trace/historical-inventory.json)

## P2 稿件

本地 IPDPS 源稿加入整机 GEMV 表格和计时边界、Gemma 任务结果、前缀与格式交换消融、quire 更新映射与宽 lane 状态。保留图 7 的误差轴以及图 8 和表 IV 的配对端点结果。图 5 改用与当前 RTL 对应的流水线图，删去旧稿的 opcode 12 和 INT8 硬件量化描述。INT8 仍作为软件数值对照。投稿系统中的原始版本仍未核验。[本轮 PDF](../../results/review_system_20261203/ipdps-revised.pdf)
