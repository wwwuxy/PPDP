# 单 lane 累加状态更新的硬件代价

两种 RTL 接收同样的原始 Posit32 乘数和每拍更新控制。`Ordered32Accumulator` 用现有 `Posit32MulAdd` 逐次舍入并保存 32 位结果。`Quire512Accumulator` 重用现有 Posit32 解码，精确对齐 56 位无符号乘积，再加到 512 位有符号状态。每个状态单位为 2⁻²⁴⁰，NaR 和溢出按标准 quire 表示处理。两个设计都有同步清零和写入使能。[Posit Standard 2022 §3.4、§5.11](https://posithub.org/docs/posit_standard-2.pdf#page=7) · [RTL](update.sv)

| 单 lane 状态更新 | 标准单元数 | DFF 数 | 映射面积 µm² | 关键 setup 路径数据到达 ns | 反馈路径数据到达 ns |
|---|---:|---:|---:|---:|---:|
| 有序 Posit32 FMA 更新 | 14,616 | 32 | 15,935.528 | 18.145409 | 16.941591 |
| 512 位 `qMulAdd` 更新 | 16,671 | 512 | 19,103.854 | 23.196547 | 3.545520 |

综合使用同一份 Nangate45 typical 库、Yosys-Slang、时钟周期 45 ns 的 ABC 目标和一致的触发器映射规则。面积包含更新逻辑、状态触发器、同步清零和使能。OpenSTA 使用相同的理想时钟和零 I/O 延迟，数据到达时间仅含标准单元延迟。两种设计的最差 setup 路径均由原始操作数输入发起，裕量分别为 26.819229 ns 和 21.761189 ns。精确方案在该边界的映射面积增加约 19.9%，状态反馈更短，操作数到状态的关键路径更长。硬件 quire 读出舍入 `qToP`、多 lane 调度、布线和负载活动功耗尚未测量。[映射与时序记录](measurement.json) · [有序时序](logs/Ordered32Accumulator-timing.txt) · [精确时序](logs/Quire512Accumulator-timing.txt)

Verilator 测试比较了两种更新的每位结果。2,025 项定向测试覆盖最小与最大绝对值、零、NaR、符号抵消及 quire 状态的溢出边界。16,384 项随机测试逐项使用已有独立整数解码和 FMA 舍入参考。三模型保存的完整 K 投影各取首个固定坐标，重放 18,176 个乘积，逐拍检查两个反馈状态及停顿保持。最后的 32 位舍入结果和 512 位精确积和均与原记录一致。[验证输出](logs/verify.txt) · [产物核验](verification.json)

从 DFPVU 项目根目录运行 `OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python3 results/review_system_20261203/quire_cost/run.py`。实验目录需具有可写的独立日志和本地构建产物空间。
