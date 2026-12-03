# Native FP32 支持范围：已选择 A

2026-12-02。**用户已明确选择 A：保持 Posit 算术与 IEEE 数据交换范围，先完成现有功能的实验。没有扩充原生 FP32 算术 RTL，也没有产出 FP32 性能比。** 下文保留实测证据与原方案，以便审阅范围决定。

## 已有证据

[README](../../../README.md) 的功能清单承诺逐元素 Posit 运算及 IEEE 浮点交换/转换，没有明确承诺原生 FP32 ADD/SUB/MUL 的标准 RNE 值语义。现有端口能选择浮点算术路径，并不足以证明该语义。

本轮以 `Isposit=false, Outposit=false, float_mode=3, src/dst_posit_width=32, vector_size=4`，直接向冻结 `PvuTop` 供给原始 FP32 bits。每操作三个固定 seed、每 seed 1000 个四元素请求，另加定向用例，共 6004 请求、24016 个正常有限非零结果。整数精确计算后单次 RNE 打包的 golden 与独立 Fraction/编码二分查找逐项一致。四种供数日历全部为 **ADD 12008/12008、MUL 12008/12008 个标量结果失配，协议错误 0**。这是失败即止的初筛，未完成原设计每 seed/操作 4096 请求的通过门，更不能视为全部 IEEE 边界测试。

| 复现 | 输入 a / b | 期望 raw bits | 冻结 RTL 实际 raw bits |
| --- | --- | --- | --- |
| ADD 非零尾数 | `3fc00000 / 3fa00000` | `40300000` | `00000000` |
| ADD even tie | `3f800000 / 33800000` | `3f800000` | `00000000` |
| ADD odd tie | `3f800001 / 33800000` | `3f800002` | `00000000` |
| MUL 非平凡乘积 | `3fc00000 / 3fc00000` | `40100000` | `3c000000` |
| 历史简单 ADD | `3f800000 / 3f800000` | `40000000` | `00000000` |

清理重复 LZC 编译输入后的 native Verilator 构建退出 0，以上失败仍复现。最小单请求的接受/退休 edge 为 1/7；这些周期仅用于定位，不构成有效算术吞吐证据。[汇总](summary.json)、[逐结果日志](events/g0-sat-events.csv)、[历史路由夹具](events/routing-sat-events.csv)、[manifest](manifest.json) 保存计数、配置、命令、工具和哈希；最初重复资源的构建日志单独保留。

源码定位表明问题不限于 RNE ties：`PvuTop.scala` 中 `float_rst_data.isZero` 默认 true，只有 op3 分支清为 false，导致 ADD/SUB 编码为带符号零。冻结 RTL 的 `FloatEncode_1.io_isZero` 中可见 `~_GEN_33`，其中 `_GEN_33` 为 `op==3`。MUL 的浮点 significand 直接进入 Posit/PIR 定标和低位截取；对 `1.5×1.5`，48-bit 精确乘积为 `900000000000`，68-bit 归一化的 leading-zero count 为 20，`DECIMAL_POINT=14` 给出指数调整 -7；28-bit 结果 `9000000` 再截低 24 位得到 0，解释实际 `3c000000`。这是针对该输入的实现推导，不声称已枚举所有缺陷。

既有协议回归的浮点路由夹具存在独立的检查盲点：`PvuRequest.float_to_posit` 默认 true，`matches()` 据此比较默认零的 Posit 输出，跳过 `expected.floating`。本实验直接比较完整 64-bit 浮点输出，要求 FP32 高位为零。主任务负责修复该 matcher；它不等于授权扩展硬件浮点算术能力。

## 两个可选范围

| 项目 | A：保持 Posit 运算与 IEEE 交换范围 | B：增加明确的原生 FP32 RNE 值语义 |
| --- | --- | --- |
| 对外契约 | 明示当前 native FP32 ADD/SUB/MUL 不受支持；保留现有 Posit 运算与独立验证的转换能力 | 在现有 `!Isposit && !Outposit && float_mode==3` 下，为 op1/2/3 定义标准 FP32 ADD/SUB/MUL 结果值 |
| 数据流 | 不改运算路径；修正测试盲点、文档和论文支持范围，保存失败证据 | 已接受请求的 raw FP32 → 分类/解码 → 精确 ADD/SUB 或 48-bit MUL → 一次 RNE 及 FP32 打包 → 现有流水 payload/响应缓冲；输出零扩展到 64 bit |
| 实现与所有权 | 文档及 C++ 检查器；不把现有错误值包装成有意义的共同算术基线 | 新增局部 FP32 exact cores/packing，在 `PvuTop.scala` 接入现有级间寄存及使能；修改 Chisel 后重新生成 RTL，不手改生成文件 |
| 需保持的行为 | 原有已验证操作、格式转换及协议 | Posit 路径、op5/11、转换、tags、ready/valid、五级算术流水和响应缓冲行为；不增顶层端口、不增 fflags |
| 比较与 PPA | 不生成 matched-FP32 ratios；后续比较只能采用另行建立的共同语义 | 正确性与共同供数门全部通过后才继续 FPnew32x4；新电路必须重跑资源、时钟与物理质量门 |

建议在用户选择前执行 A 的证据边界：停止原生 FP32 性能主张，继续不依赖该能力的已授权 Posit 实验。B 是功能范围选择，不能作为 Posit32 修复自动实施。两项都没有新增面积、时序、功耗或加速比估计。

## 若选择 B，需确认的值契约与验收

B 固定 RNE，不把当前运行时模式推广到其他 IEEE 格式。ADD/SUB 共用符号处理和精确对齐路径，MUL 保留完整乘积，直到最终一次舍入；禁止经 Posit 转换或宿主浮点计算代替原生结果。

拟定值策略：保留有符号零，RNE 精确抵消产生 +0、两个有效负零相加产生 -0，乘法零符号取 XOR；支持 gradual underflow/subnormal 舍入、溢出至带符号 infinity；任一 NaN 输入或无效运算输出固定 quiet NaN `7fc00000`，包括 signaling NaN 的 quieting，不承诺传播 payload。不新增异常状态端口，因此只声明结果值语义，不能宣称完整 IEEE 异常环境一致。上述特殊值策略须随 B 一并确认并固定参考来源。

验收至少包括：

1. 修正 matcher 后，已保存的历史路由夹具与本轮所有失败 tuple 必须逐位通过；原 Posit/转换/协议回归保持通过。
2. ADD/SUB/MUL 各三个固定 seed、每 seed 至少 4096 个四元素请求；正常输入/正常非零输出的主域全部通过独立整数 oracle。覆盖全指数范围、尾数、强抵消、指数差、even/odd ties、round carry，保留所有按域预分类的排除项。
3. 独立边界分层逐位验证 ±0、最小/最大 subnormal、最小 normal、最大有限值、underflow/overflow、±Inf、quiet/signaling NaN、Inf 抵消及 `0×Inf`；扩展并独立审核 reference，不能复用未经验证的 PIR 舍入逻辑。
4. 保持现有五级划分和可见事务顺序；无 stall 的对应单请求延迟与原协议契约一致，反压时完整响应稳定，每项只接受/退休一次。运行饱和、3/4 source、3/5 sink、固定 seed 随机压力及 active-prefix 1…4/tails；不因某 DUT stall 改日历相位。
5. 在相同 inputs/hash/calendar 下通过 FPnew32x4 的独立 correctness/adapter 门后，才允许元素/周期比；频率与有效工作/秒另过同库同阶段 PPA 门。当前冻结硬件的失败周期不得进入性能主表。

## 复现与确认边界

从仓库根目录完整重建：

```bash
python3 results/review_supplement_20261202/matched_fp32/run_g0.py
```

预期当前退出 1，状态 `G0_FAIL`。已构建环境的两个最小失败可单独重放：

```bash
/tmp/dfpvu-matched-fp32-20261202/VPvuTop results/review_supplement_20261202/matched_fp32/inputs/first-add.bin /tmp/matched-first-add sat
/tmp/dfpvu-matched-fp32-20261202/VPvuTop results/review_supplement_20261202/matched_fp32/inputs/first-mul.bin /tmp/matched-first-mul sat
```

[AGENT.md 第 5 条](../../../AGENT.md) 要求：“Before changing top-level I/O, opcode or mode meanings, Posit/float encodings, runtime width semantics, vector-lane behavior, test-vector formats, or source/generated-file ownership, describe the data flow and ownership and wait for user confirmation.” 本文给出数据流和所有权；选择 B 前需由主任务取得一次明确确认。本子任务未实现 B，也未向用户额外发起确认。
