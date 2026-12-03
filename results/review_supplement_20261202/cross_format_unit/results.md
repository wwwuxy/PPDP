# Cross-format arithmetic-unit observation

2026-12-03（Asia/Shanghai）。本实验比较冻结 DFPVU 的 raw Posit32/es2 ADD/MUL 与 pinned FPnew32x4 的 FP32 RNE ADD/MUL，各自使用独立逐位参考。**它保留用户选择 A；旧 native-FP32 G0_FAIL 和范围决定没有改变。** 这里没有 Ara 完整处理器、同位结果、同资源、频率或能效比。

## 正确性与边界

60 组输入共 9092 个逻辑请求、36340 个有效元素，分别在 saturated、source 3/4、sink 3/5、固定 seed 随机日历执行。两边合计 **480 次 native Verilator/C++ 运行，结果失配 0、协议错误 0**。尾部前缀 1…4 与 padding 零均检查；长度覆盖 1、2、3、4、5、7、8、15、16、31、32、63、64、127、128、256、1024、4096。原项目 RTL、配置和共享参考库未修改。

- 共同 exact 域：非零有符号整数 [-127,127]，三个固定 seed、每操作/seed 256 个四元素请求，以及定向符号/抵消/tail 流，共 17908 个有效元素。每个输入及其数学 ADD/MUL 结果均经有理数解码确认在两格式精确可表示；这是精确值条件，所有输入、舍入及总误差为 0。
- 实际 trace：Qwen3-0.6B、Gemma3-1B、Phi-4-mini 的明确 `float32-le` 快照，每 profile/操作三个 seed、每 seed 256 个四元素请求；共 18432 个有效 trace 元素。ADD 来自捕获 lhs/rhs，MUL 来自激活 `[token,k]` 和权重 `[output,k]`。保存实际文件 hash、模块及坐标；排除项 0。结果只描述这些独立算术采样，不是完整推理或任务精度。
- Oracle：无宿主 Float/Double 构造输入或 golden。独立 `uint512_t`/标准虚拟 U1 审计确认 **72680 次 P32 输入编码及 36340 个 ADD/MUL golden，分歧 0**；FP32 整数 RNE 与独立有理数/编码二分舍入一致。literal tests 包括 even/odd ties、符号、NaR、minpos 与指数缺位 U1 阈值。

DFPVU 使用冻结四 lane RTL SHA256 `be51845931df14f5d7c06d5a1d1b59cfda223ed1fa80fe386a95eaaf3758db51`。FPnew revision 为 `e5aa6a01b5bbe1675c3aa8872e1203413ded83d1`，RV32F scalar×4、ADDMUL PARALLEL、4 个 DISTRIBUTED pipeline registers，其余 group 关闭。adapter 含 1 个输入寄存 slot、逐 lane sent bits、8-entry 有界 tag/result ring；buffer、收集和退休周期全部计入。FPnew 的标志位单独记录；DFPVU 没有对应 fflags 比较。

DFPVU 保留完整既有多操作顶层；FPnew 仅启用 ADDMUL。这里比较供数边界上的有效元素和周期，不能据此暗示功能覆盖或面积相同。

Verilator 5.028 对上游数组 index0 连续赋值、index1…N 时序赋值报 BLKANDNBLK；确认元素不重叠后使用 `-Wno-BLKANDNBLK`，不修改上游源码。初始失败、完整源表、实际编译选项及成功日志保留。没有用 stub 删除算术路径。

## 实测周期

计时为首个逻辑输入 handshake 到最后输出 handshake 的含端点周期，active elements/cycle 不计 padding；单请求 latency 为两 handshake edge 之差。下表是 **4096 个 exact ADD 元素**，两边都为四元素事务且采用同一外部日历：

| 日历 | DFPVU cycles | FPnew32x4 cycles | DFPVU elements/cycle | FPnew32x4 elements/cycle | 首响应 latency（两边） |
| --- | ---: | ---: | ---: | ---: | ---: |
| saturated | 1030 | 1030 | 3.976699 | 3.976699 | 6 edges |
| source 3/4 | 1371 | 1371 | 2.987600 | 2.987600 | 6 edges |
| sink 3/5 | 1712 | 1712 | 2.392523 | 2.392523 | 6 edges |
| 固定 seed 随机 | 1576 | 1437 | 2.598985 | 2.850383 | 6 edges |

固定日历中的填充/排空成本随长度变化，不能只取上述长流数字解释短请求。随机日历下 adapter 的缓冲行为不同：该例 input-stall 计数为 DFPVU 229、FPnew 82，sink-stall 为 334、323。它是完整实验边界的观察，不能将差异单独归因于算术核心。重复固定日历不构成统计置信区间。每请求实际接受/退休 edge、内部 FPnew lane tag、结果与 flags 均在事件 CSV。

## 相对捕获 FP32 数值的局部误差

每个 tuple 保存原始实数 a/b 及真值 `T=op(a,b)`、编码后 `A/B`、`Q=op(A,B)` 和已验证的输出值 R。报告输入编码误差 A−a/B−b、输入对结果的影响 Q−T、运算舍入 R−Q、总误差 R−T；逐行精确验证 `(Q−T)+(R−Q)=R−T`。以下为 3 seed 合计 **每 profile/操作 3072 元素** 的绝对总误差均值，与 FP32 快照精确实数运算比较：

| Profile | ADD P32 | ADD FP32 | MUL P32 | MUL FP32 |
| --- | ---: | ---: | ---: | ---: |
| Qwen3-0.6B | 1.450153e-9 | 4.980841e-8 | 1.119785e-11 | 7.757241e-11 |
| Gemma3-1B | 3.508160e-8 | 6.460541e-7 | 9.401069e-11 | 1.343514e-9 |
| Phi-4-mini | 1.860248e-10 | 1.692275e-8 | 3.817508e-12 | 1.768534e-11 |

FP32 输入直接复用原始 bits，输入编码误差为 0。P32 ADD 采样与 Qwen MUL 采样输入也全部精确；Gemma/Phi MUL 的平均绝对输入结果影响分别为 `1.581128e-19` / `9.769113e-20`，已保留且计入总误差。多数采样数值在 P32 的高精度区间，这不证明 P32 对其他尺度、分布、累加或完整模型总是更准。[完整误差分解](inputs/errors.csv) 与 [误差汇总](error-summary.json) 包含每个分量；这些结果不回填为旧 accuracy 实验。

## 复现及证据

```bash
python3 results/review_supplement_20261202/cross_format_unit/run.py --rebuild --regenerate
python3 results/review_supplement_20261202/cross_format_unit/verify.py
```

主运行和核验预期退出 0；每条子命令有 timeout，runner 总预算 600 秒。构建产物与冻结副本在忽略的 `local/`。参见 [protocol](protocol.md)、[manifest](manifest.json)、[逐次 CSV](summary.csv)、[完整 JSON](summary.json)、[命令及退出码](commands.json)、[源文件与 trace 哈希](inputs/source-files.json)、[tuple 坐标](inputs/tuples.jsonl)、[核验结果](verification.json)。原 native-FP32 失败目录未写入；通过本实验不替代该门。
