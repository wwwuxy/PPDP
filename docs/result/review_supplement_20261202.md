# 审稿补充实验：2026-12-02 起

本页保留上一轮测量。最新除法 RTL、GRT、任务指标和论文修改见[追加实验](review_followup_20261203.md)。

2026-12-03 更新。在 `research/review-supplement-20261202` 分支执行。用户已确认保持 **Posit 算术与 IEEE 数据交换** 范围，不扩充原生 FP32 加减乘。历史失败与新增结果分别保留。

## 正确性结果

| 实验 | 实测结果 | 证据（位于原始记录目录） |
|---|---|---|
| 两组强抵消反例 × 四个 MAC 位置及 Dot | 旧 RTL 十项全失败；修复后十项全通过 | `baseline-source-tool-protocol.txt`、`verified-protocol.txt` |
| 最终支持范围协议回归 | 2,296 项零失配，含新增 21 项独立舍入夹具 | `supported-scope-final-runs.json` |
| 三模型 direct（每模型七类） | BF16/显式 FP32 输入各 21/21 通过 | `corrected-reference-real-trace-results.csv` |
| 三模型矩阵（每模型十五形状） | 两种输入各 45/45 通过；各 84,570 个输出零失配 | 同上 |
| attention 完整 K 与 K−1 长链 | 两种输入各六项通过；K=1023/1024、1151/1152、3071/3072，每项 4×4 输出 | 同上 |
| 所有线性投影完整 K | 两种输入各三项通过；共 576 个输出；最长 MLP K=3072/6912/8192 | `full-linear-k-runs.json` |
| 十五个合成矩阵 | 十五项通过 | `corrected-runs.json` |
| MAC/Dot 夹具 | 均通过；K=2 lane 利用率从误报 1.0 改为 0.5 | `supported-scope-final-runs.json`、`corrected-mac-fixture-check.txt` |

“修正参考”指**本地修正的 SoftPosit，不是上游原库**。RTL 与参考程序分别发现了独立问题。

**RTL 乘积低位丢失。** `Posit32MulAdd` 原先在扩展到宽累加域之前合并归一化乘积低位，强抵消会暴露丢失位。A=`49a13fd1`、B=`4d7ab15b`、C=`a7e323e1` 的精确结果是 `733259/2^52`，编码为 `003b304b`，旧 RTL 返回 `003b304a`。修复改为先保留完整乘积进入 128 位域再归一化，接口、操作码和逐 lane 融合累加顺序不变。

**原 SoftPosit FMA 的 sticky 舍入错误。** 官方修订 `17d5628185b31828b10c1f910c9bf65737e83640` 在部分输入上返回错误舍入值。固定 RTL 对原库仍复现历史 45 个矩阵行的失配计数：Qwen 787、Gemma 266、Phi 458，共 1,511/84,570（1.7867%）；不能将其直接归因于硬件。真实 Qwen Dot 的中间 FMA：A=`2c000000`、B=`e8700000`、C=`f964c614`，精确值 `−197054075/2^36`，正确编码 `f1104c61`，原库返回 `f1104c62`。硬件符合独立参考。

修正仅作用于参考库的独立复制，原库、失败日志和[补丁](../../results/review_supplement_20261202/reference/softposit-rne-correction.patch)均保留。新增整数验证器从 raw bits 精确计算 `A×B+C`，按 [Posit Standard 2022 §4.1](https://posithub.org/docs/posit_standard-2.pdf) 的虚拟 33 位 U1 阈值舍入，不调用 SoftPosit 决定期望值，也不以相邻数值的算术中点替代标准阈值。

| 独立整数验证 | 样本数 | 失配 |
|---|---:|---:|
| 原库，seed `0x20261202` | 264,007 | 1,898 |
| 修正版，同 seed | 264,007 | 0 |
| 修正版，seed `0xd07f32` | 264,007 | 0 |

每轮包含已知反例、边界、尾数和原始位分布，两轮固定边界用例有重叠。这是有限样本验证，不是全部编码组合的证明。详见[参考来源与验证](../../results/review_supplement_20261202/reference/reference-validation.json)。独立审查另以新 seed 验证 84,007 项，修正版零失配、原库 581 失配，记录于 `independent-review/`。三模型原库下的结果另存于 `pristine-real-trace-results.csv`；本地修正版下，BF16 与显式 FP32 两种输入各完成 21 direct、45 matrix 和六个长 K 案例，均零失配。

## 测试盲点与支持范围

旧协议 `matches()` 错用仅控制 op7 的 `float_to_posit`，导致两个非转换浮点用例比较默认零的 Posit 输出。新增比较器反例先真实失败，再修正为只在 op7 使用方向标志。修正后的完整诊断为 **2,298 项、2 项失败**，对应原生浮点 Add/Sub；`float-matcher-fixed-diagnostic-runs.json` 保留该失败。因此早期 2,277/2,298 项“通过”日志包含两项假阳性，不能用作原生浮点支持证据。

最终默认协议明确打印支持范围，检查其余 2,296 项。两项诊断未删除，可用 `--include-unsupported-fp-arithmetic` 重放。独立 native FP32 G0 的 Add/Mul 也失败，四种供数/反压日历每种各有 24,016 个标量失配，协议错误为零；没有生成 FP32 加速比。用户范围决定见[支持范围决策](../../results/review_supplement_20261202/matched_fp32/fp32-support-decision.md)。

已恢复 Ara 与依赖的固定源码。四个 64-bit `vmfpu` 可提供八个 FP32 元素槽，不能仅凭“四个实例”视作四个标量槽；完整处理器 kernel 和直接单元周期也属于不同边界。本轮不将历史周期比升级为共同数值语义下的性能结论。

其他修正：MAC 利用率按有效项数除以 `4×requests`，校正历史表十八个派生值，原周期和失配数不变；历史矩阵汇总为 20 PASS/25 FAIL。结构检查器现区分 SV 数字单引号与 Scala 字符字面量；Dot 夹具脚本改为实际七模块、28 向量、112 项。

## 来源与复现

三模型本地未找到后按官方固定修订下载，全部权重核对完整哈希：[模型清单](../../results/review_supplement_20261202/model-sources.json)。重导出层 0、128 token；direct 包含全部捕获线性模块及 Add，矩阵和长链使用单个 attention projection。旧原始 trace 未恢复，不能称与历史输入逐字节相同，尽管原库下十五形状的失配计数逐行复现。

`auto` 实际计算 dtype 为 **BF16**，`.f32` 只是存储格式。`reference-provenance.json` 记录捕获时 input/weight/output dtype。原驱动的 ordered FP32 参考只比较相同输入的累加误差，不能冒充 FP32 模型 forward。单独显式 FP32 forward 和其他格式的局部精度对照不等同于模型任务准确率。

- ARM64；Verilator 5.028 使用完整构建树；sbt 1.10.6、Scala 2.13.12、Chisel 6.2.0、firtool 1.62.0 经本地 QEMU 执行。sbt 仅编译/展开，功能回归使用 Verilator+C++。
- 根 `.config` 保留 SHA256 `c36b4ee397a27cdb9eec73583c6d6d605f6c6431329cfb18df6d5f807d423099`。隔离执行器冻结源码、配置、输入、参考及新鲜二进制哈希。
- 三模型两种输入共 150 个修正参考、长链及完整线性投影案例使用同一 RTL SHA256 `f3e228092aaf39ae411cd616a227ec4a719d0be9c17eb98881c8840bccdc97a1`；先前聚合发射变体 `be518459…` 的结果另有索引。
- 下载、执行器、exporter 共 47 项工具测试通过。第一次以错误模块路径启动的失败日志保留，随后设置工具目录 `PYTHONPATH` 正确执行。

从仓库根目录重跑：

```bash
python3 tools/run_review_correctness.py --phase new-supported-scope \
  --softposit-root results/review_supplement_20261202/local/SoftPosit-rne-corrected \
  --verilator ../software/verilator_src/bin/verilator \
  --suites protocol mac_fixture dot_fixture
python3 results/review_supplement_20261202/summarize_correctness.py
```

真实 trace 的完整命令和索引见各 `<profile>-rne-reference-runs.json`、`<profile>-long-k-runs.json`。汇总脚本核对配置、参考和输入 manifest 后生成[汇总](../../results/review_supplement_20261202/correctness-summary.json)及 CSV。硬件执行器不可并行共享临时参考库；精度及参数实验各用独立目录。

完整线性投影长链复用已冻结的 MAC 二进制和既有运行时参数 `trace-root 4 4 0`，其中 K=0 按每个模块的完整输入宽度重放，不对不同投影强行套用同一个 K。各模型所有捕获投影均执行 4×4 输出，包含 MLP。脚本为 `run_full_linear_k.py`，单独记录实际命令、输入和二进制哈希；不是把旧 K=16 的运行改名。

## 局部格式精度

显式 FP32 forward 捕获三个模型共十八个 layer-0 projection，各采 256 个相同坐标，每方案 4,608 个输出。golden 从捕获的二进制输入逐位构造整数精确 dot；不用框架输出作为真值。INT8 使用前 32 token 校准激活尺度，测试坐标来自后 96 token；权重按输出通道定标。

| 软件方案 | 全样本 pooled NRMSE | 最大绝对误差 |
|---|---:|---:|
| P32(es2) 逐项融合 MAC | 4.715e−8 | 4.125e−6 |
| FP32 逐项 FMA | 6.295e−7 | 5.919e−5 |
| BF16 输入 + FP32 FMA | 1.144e−3 | 4.623e−2 |
| FP16 输入 + FP32 FMA | 1.475e−4 | 7.465e−3 |
| E5M2 输入 + FP32 FMA（scale=1） | 5.366e−2 | 2.174 |
| 对称 INT8 + INT32 累加及反量化 | 4.620e−2 | 1.821 |

NRMSE 为 `sqrt(Σ误差²/Σ精确参考值²)`，按能量汇总，不是各 projection 比率的平均。P32 在这十八个投影上的 NRMSE 均低于该有序 FP32 FMA；没有额外将 P32 结果舍入回 IEEE32。结论限于这一提示、层、采样分布及串行累加顺序，不代表一般格式优劣或任务准确率。FP32 forward 也不能恢复原本低精度存储权重已丢失的信息。

共 27,648 行预测、误差、坐标、尺度和哈希可追溯。转换及输出异常计数已记录，未插桩的中间饱和事件不能宣称为零。INT8/E5M2 未调优，基线不采用 tensor-core 归约树。详见[精度协议](../../results/review_supplement_20261202/accuracy/protocol.md)、[按模型结果](../../results/review_supplement_20261202/accuracy/results.md)及[核验记录](../../results/review_supplement_20261202/accuracy/verification.json)。这组软件对照没有新增任何硬件格式支持。

## 精确累加、单次舍入的参考

复用同一 4,608 个坐标和 P32 输入编码，令 T 为原 binary32 输入的精确 dot，Q 为已编码 P32 输入的精确 dot。比较现有逐项融合、逐项舍入输出 O 与“精确累加 Q、最后一次 P32 RNE”的理想输出 I。所有 NRMSE 仍以 T 的能量归一化。

| 全样本误差 | NRMSE | 最大绝对误差 |
|---|---:|---:|
| 输入编码 Q−T | 1.3709e−16 | 8.1051e−15 |
| 现有 ordered P32 总误差 O−T | 4.7146e−8 | 4.1246e−6 |
| 理想精确累加总误差 I−T | 2.6815e−9 | 2.3557e−7 |

本样本的理想参考总 NRMSE 降低 17.58 倍，4,397 点改善、211 点相同。独立整数实现重算全部 Q、最终标准 U1 舍入、prefix/product 范围与误差分解，均一致；原六格式数据没有改写。该结果量化逐项舍入的精度代价，没有实现 quire，也没有其硬件容量、面积、时钟或能耗证据，不能据此得出完整架构取舍。详见[理想精确累加实验](../../results/review_supplement_20261202/quire_reference/results.md)。

## 同供数的跨格式单元观察

冻结的 P32 Add/Mul 与 `FPnew32x4` 分别按自身格式和独立 oracle 检查。共同精确域为非零有符号小整数，输入及数学结果在两格式均精确可表示；另有三模型的真实 FP32 快照。共 60 组数据、36,340 个有效元素，在四种外部 source/sink 日历、两个 DUT 上完成 480 次运行，数值及协议错误均为零。这里的共同日历指外部供数机会及 sink-ready 规则相同，实际接受时刻仍可因 DUT 反压不同。

4096 个精确 ADD 元素，饱和供数下两边均为 1030 cycles、3.976699 elements/cycle，首响应均为 6 edges。source 3/4 与 sink 3/5 日历下也分别同为 1371、1712 cycles。随机日历为 DFPVU 1576、FPnew 1437 cycles；观察到的在飞容量分别为 6、8，包含 adapter 缓冲差异，不能归因为算术核心加速。

独立复核检查 107,198 个外部 edge、145,360 个 FPnew lane 事务及 72,680 行精确误差分解，通过且未发现重复接受/退休。完整 tuple、输入编码误差、算术舍入误差、总误差及版本边界见[实验结果](../../results/review_supplement_20261202/cross_format_unit/results.md)。这补充了算术边界上的观察，不代表完整 Ara、等资源、一般数值等价或频率/能效优势，也没有改变旧 native-FP32 G0 失败。

## 参数边界

对现有 `MAX_VECTOR_SIZE=1/2/4/8/16` 在隔离副本实际展开，并对成功构建者使用精确整数 Dot/MAC 探针。

| 配置 | 实际工具结果 | 行为结果 |
|---|---|---|
| 1 / 2 / 4 lane | 展开和 Verilator 构建通过 | 合计 20 项全部通过 |
| 8 lane | 展开和构建通过 | 16 项中 8 项失败；active prefix 超过四项时被截到四项 |
| 16 lane | none/all 两种发射模式各达到 900 秒上限 | 未取得行为结果，不能称通过或硬件不可能展开 |

8 个 `1×1` 的 Dot 应为 `58000000`（8），实际 `50000000`（4）；初始累加值为 1 的 MAC 应为 `59000000`（9），实际 `52000000`（5）。另从源码可知三位 selector 在最大 16 时只能表达 1…7 和 0→16，不能表达 8…15 的尾前缀。没有擅自改变 lane 接口或累加语义。范围和逐项反例见[参数实验](../../results/review_supplement_20261202/lane_probe/protocol.md)、`combined_summary.json`。

## 物理与时序诊断

完整四 lane `PvuTop` 使用固定 Nangate45 typical 库、真实 `clock` 端口、45 ns 实现目标和 20% 输入/输出延迟。未移除除法、交换、控制或未验证的浮点路径。经导入标准单元端口定义，映射连接检查与通用单元清空检查通过：453,231 cells、508,852.148 µm²。这是有界 fast mapping 的原始成本，不能与旧优化流程直接计算面积改善比。

| 初始物理诊断阶段 | setup WNS（45 ns） | hold 最差裕量 | 寄存器路径最小周期估计 |
|---|---:|---:|---:|
| 映射、无线网 RC | −112.502 ns | +0.0968 ns | 82.14 ns |
| 合法布局、placement RC | −25.355 ns | +0.0983 ns | 70.36 ns |
| CTS 后、placement RC，未做 setup repair | −25.333 ns | +0.0799 ns | 70.33 ns |
| 全局布线 RC，未做 setup repair | −27.404 ns | +0.0832 ns | 72.40 ns |

最小周期是该阶段寄存器路径的诊断估计，不是可用/签核频率。全局布线仍有 max-capacitance 违例；关键 setup 路径从 `divisionRequest_posit_i2_1[2]` 到 `divisionCore_posit_o_1` 的结果寄存器。源码在请求有效后的下一拍捕获该结果，不能仅凭 `divisionBusy` 随意加多周期时序例外。45 ns 未闭合。旧流程中的 45 ns 目标不能当作当前版本已实现频率。

默认 ABC 超过四小时后终止，常规有界综合达到 1200 秒；后续从保留检查点完成结构映射。完整 CTS 的 setup repair 达到 900 秒，因此单独保留建树后未修复的检查点用于诊断。前两次详细布线分别遇到过时命令参数、缺少常量 tie-cell 映射，失败均保留。已另建[含标准 tie cell 的物理尝试](../../results/review_supplement_20261203_tied_ppa/physical/)，与初始结果分开记录。

含 tie cell 的新尝试完成映射、布局、CTS、GRT 及各阶段固定网表扫描。45 ns 下 GRT setup WNS 为 **−27.418711 ns**，hold 最差裕量 **+0.081602 ns**，寄存器路径最小周期估计 **72.42 ns**，报告 **93 项电气违例**。较宽松的 100 ns 扫描可出现正 setup 裕量，但这没有消除电气/布线/提取限制，不能被写为已闭合频率。

新 GRT 中另有零引脚、零 wire 的空 `zero_` GROUND 占位。严格断言它没有 ITerm/BTerm/SWire/普通 Wire 后仅将其标为 special，不改任何有连接网；独立复核确认该边界。之后实际进入详细路由，在 **900 秒预算内未完成（exit124）**，没有生成最终路由检查点和最终 DRV 数。日志中的迭代违例是中间值，不能当最终 DRC。完整正负阶段及空值语义见[自动物理汇总](../../results/review_supplement_20261202/physical/stage-summary.json)。

独立预审发现的约束检查问题已修复：真实 clock 绑定、非零寄存器路径、无约束端点和组合环均设为失败门；实际夹具验证旧 virtual-clock 检查会误放行，而新门拒绝 virtual clock、无约束输出及无寄存器路径。日志以独占方式创建，避免中断后覆盖失败记录。[原物理协议及阶段索引](../../results/review_supplement_20261202/physical/)保留工具哈希、检查点、负裕量和流程失败；没有工作负载功耗、能效或完整物理闭合结论。

## 尚未完成的证据

含 tie cell 的详细布线已按预算结束，当前不能宣称物理闭合。8 lane 的 Dot/MAC 扩展缺口未改动，16 lane 行为未验证。完整 RVV 系统集成、端到端模型任务质量、工作负载活动功耗、硬件 quire 成本，以及一般输入下共同数值语义的 Ara 性能比较仍未建立。[原始记录目录](../../results/review_supplement_20261202/)保留本轮成功与失败证据。
