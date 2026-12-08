# Ara 对照与 DFPVU 物理实现复验

本轮在共同的 CVA6/SRAM 仿真平台上复跑了三个整机 GEMV，重建了完整四 lane DFPVU 的物理网表，并对匹配操作范围的 Posit32 与 binary32 端点做了门级功耗估计。

## Ara 对照与周期来源

每个尺寸均选 Ara 最快的逐字验证通过版本。Ara 和 DFPVU 使用相同内存中的 FP32 输入与精确 FP32 输出参考，计时覆盖提交、访存、计算和写回。Ara 使用 RVV，DFPVU 使用 MMIO 和共享 SRAM 的专用接入。差异反映两条执行路径，不能用于推算数制本身的速度差。

| 矩阵 M×K | Ara 周期 | DFPVU 周期 | Ara / DFPVU | 共同 45 ns 时长 Ara / DFPVU（µs） |
|---|---:|---:|---:|---:|
| 32×128 | 4,103 | 2,330 | 1.76× | 184.635 / 104.850 |
| 128×256 | 18,585 | 17,051 | 1.09× | 836.325 / 767.295 |
| 128×1024 | 53,484 | 66,401 | 0.81× | 2,406.780 / 2,988.045 |

主尺寸中，Ara 无序归约在 VL 128 下将 153,587 周期降到 29,299。将输入向量驻留在 VRF 并展开四行后，Ara 向量读 beat 从 16,384 降到 8,256，总周期降到 18,585。DFPVU 的串行读取用 33,557 周期，流式重叠读取和转换后降到 17,051。新计数记录了 8,237 个读和转换重叠周期。长 K 时，两路各读取 33,024 个操作数 beat，DFPVU 的装载转换和 MAC 分阶段执行，Ara 的读和计算流水可以重叠。完整计数以及失败候选保留在原始记录。[整机报告](system/results.md) · [周期和时长数据](system/system-comparison.csv) · [计数和验证](system/verification.json)

## 45 ns 与运行时间

45 ns 对应 22.22 MHz，是绑定到完整四 lane PvuTop 时钟端口的实现约束。旧综合前端将 28×28 无符号乘积的输出缩成 55 位，遗漏了原 RTL 使用的第 56 位。独立回归覆盖 56 个 Add、Mul、Dot、MAC 输出字。旧网表 33 个失配，修正后 0 个。修正的全核映射面积为 0.42955 mm²，包含 375,736 个标准单元。[乘积宽度审计](full_core/product-widths.json) · [旧门级回放](full_core/gate-legacy-dot5.txt) · [修正门级回放](full_core/gate-corrected-dot5.txt) · [修正补丁](area_power/slang-unsigned-mul.patch)

修正后的独立核从 20,729 项几何违规的检查点恢复布线，几何和天线违规均清零。在 Nangate45 typical corner 下提取 407,636 个网的寄生参数，45 ns 的最差 setup/hold 裕量为 +24.695/+0.096 ns。扫描中 20.5 ns（48.78 MHz）是通过 setup/hold 的最短周期，20.25 ns 的 setup 裕量为 −0.055 ns。关键寄存器路径穿过除法器。提取后仍有 617 项最大电容和 8 项最大转换时间违规。额外电气修复替换 8 个单元并插入 16 个缓冲器，增量详细布线在 280 个网上报 DRT-0218，因而无后续提取结果。[恢复布线](timing/corrected-resume-route.log) · [频率扫描](timing/corrected-timing-sweep.csv) · [电气复验](timing/corrected-electrical-route.log)

整机时间需要两个整机的工作频率。如果沿用本实验的周期模型，DFPVU 达到等时所需的 DFPVU/Ara 频率比分别为 0.568、0.917、1.242。上表采用共同 45 ns 的假定，完整核时序不包含 CVA6、仲裁、SRAM、DFPVU 的两个 GEMV 缓冲区或供电网络。实际整机频率、时长和功耗仍无签核或硅测数据。[整机时长表](system/system-comparison.csv)

## 同操作面积、精度和能耗

面积口径为同工具、同 Nangate45 典型库、四 lane、32 位操作数和输出、带 tag 与 ready/valid 的标准单元面积。正负整数等精确值可同时用 Posit32（es=2）及 FP32 表示。实际 trace 由各自数制的参考实现验证，有效精度、舍入网格和特殊值语义随数制变化。

| 启用操作 | DFPVU Posit32（mm²） | FPnew binary32（mm²） |
|---|---:|---:|
| Add | 0.043397 | 0.069077 |
| Mul | 0.042402 | 0.062812 |
| Add + Mul | 0.071948 | 0.068842 |

双操作端点面积比为 1.045。另有同端口的 DFPVU 消融，加入双向 IEEE binary32 交换后映射面积由 0.072000 增至 0.136267 mm²，确认了 2,048 个双向转换输出。两组面积各有自己的映射边界，均未计入完整 CVA6、Ara 的 VRF 与控制、GEMV 引擎和 SRAM，不能用于推导整机面积比。[配对面积](area_power/summary.json) · [交换消融](area_power/corrected-exchange-with-exchange.run.json)

| 双操作端点工作负载 | 检查结果数 | 共同周期数 | 45 ns 功耗 DFPVU / FPnew（mW） | 45 ns 能量 DFPVU / FPnew（pJ/结果） |
|---|---:|---:|---:|---:|
| 精确 Add | 4,096 | 1,030 | 2.954 / 3.068 | 33.43 / 34.72 |
| 精确 Mul | 4,096 | 1,030 | 2.962 / 3.097 | 33.52 / 35.04 |
| 真实数值 trace 混合 | 6,144 | 1,542 | 4.480 / 3.783 | 50.60 / 42.72 |

两端点的信号布线几何检查为零，45 ns 下 setup/hold 均通过，仍有 26 和 11 个电气违规。能耗使用提取 RC、零延迟功能网表活动与 1.1 V、25°C 的典型库模型，活动注入覆盖 99.91% 和 99.86% 的引脚。估计包含内部、开关和漏电功耗。对同一周期活动重新以 20 ns 计时，两个端点仍通过 setup 和 hold，混合 trace 的能量为 39.62 和 32.73 pJ/结果。实际功耗还取决于延迟导致的毛刺、供电和芯片实现。当前结果覆盖算术端点，不包含系统 GEMV 的 CPU、SRAM、缓冲和转换活动。[45 ns 能耗数据](area_power/summary.json) · [20 ns 复核](area_power/clock20.json)
