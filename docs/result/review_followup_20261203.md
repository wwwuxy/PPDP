# DFPVU 审稿问题修复与追加实验

本轮采用共享商余数的除法实现。整机在 45 ns 真实时钟约束下的全局布线 setup 裕量由 −27.42 ns 提高到 +25.48 ns。详细信号布线经检查点续跑达到零 DRV，提取后 45 ns 的 setup 和 hold 裕量均为正。另完成 Ara 整机 GEMV、同库 Add/Mul 面积和时序比较、调度消融及六种格式的模型任务实验。[前轮补实验报告](review_supplement_20261202.md)

| 优先级 | 原审稿缺口 | 新证据与当前状态 |
|---|---|---|
| P0 | 算术正确性 | 前轮定位 FMA 丢失低位和上游 SoftPosit 的独立舍入问题。最终 RTL 上，三模型两种捕获精度的 150 项、2,296 项协议、MAC/Dot 夹具及 18,432 项新旧除法对照均通过。历史 trace 原文件仍缺失。 |
| P0 | Ara 性能比较边界 | 保留同外部供数日历的 480 次 Posit32/FPnew32×4 实验。新 128×256 GEMV 在 Ara 整机上跑通六个内核，在 DFPVU 算术接口重放相同的 FP32 输入。两种计数各有独立边界。 |
| P0 | 实际时间 | 详细信号布线和天线检查均报告零违例，45 ns 提取后 setup 与 hold 裕量分别为 +24.82 ns 和 +0.0724 ns。提取后电气超限、完整供电网络与双方同边界的实际时间仍待闭合。 |
| P1 | Posit 在共同任务上的收益 | 同一 Qwen3 checkpoint 和 1,520 个标签验证六种格式。替换七个首层 Linear 后，Posit32 与有序 FP32 的 PPL 相差约 0.00005，top-1 预测全部一致。精确累加的局部误差参考保留。Add/Mul 端点同库映射补足面积参照。 |
| P1 | 创新与消融 | 论文逐项对照 Crespo、PERCIVAL 和 Big-PERCIVAL。增加同输入的在飞请求上限消融，并比较三种除法实现的面积和延迟。 |
| P1 | RVV 和参数 | 最终 RTL 复跑三模型、两种捕获精度的完整投影 K，最多 8192，576 个输出全部通过。1/2/4 lane 有通过记录，8 lane 超过四项的归约有反例，16 lane 两次展开超时。宽 lane 修复范围需按项目约定确认。 |
| P1 | 覆盖和复现 | 新增 74 案例、2,845 个输出和 1,033,968 项 MAC，涵盖两种新分布、三组 seed 和不同尾长。22 份历史日志和两处原始物理工作目录仍缺失。新增运行具有命令、输入来源、工具和输出哈希。 |
| P2 | 稿件与图表 | 找到标题和审稿描述相符的本地 IPDPS 源稿。重做图 7 的误差轴与单位，给图 8 加 Posit32/FPnew 成对柱，表 IV 对齐供数日历和周期。相关章节同步更新，重新编译为八页。 |

## 除法修复与物理验证

| 四路组合除法模块 | Nangate45 cell area（µm²） | 组合 cell delay（ns） |
|---|---:|---:|
| 原有 / 和 % | 131,415.172 | 77.749245 |
| 共享 radix-4，55 个小数位 | 91,467.292 | 28.150864 |
| 共享 radix-4，29 个显式位与精确 sticky | 52,686.620 | 15.199387 |

对有效规格化输入，初值满足 D≤N<2D。商的首位为 1，余数从 N−D 开始。每步将余数左移两位，取最大的非负减法结果，生成下一组商位并保留精确余数。最终的非零余数给低于有效位的全部信息提供 sticky。原 P32 路径需要最多 29 个商小数位，PIR 路径的归一化器需要更少的显式位，并归约剩余位。采纳方案保留两条路径需要的位与舍入点。

三种实现对相同的 18,432 个 Verilator 请求给出逐位相同的结果和相同等待拍数。输入涵盖两种输出宽度、Posit 与 IEEE 输入/输出、非规约数、特殊值、活跃前缀和输出反压。新源码生成的 RTL 与候选逐字节相同。正向协议 2,296 项及两个工作负载夹具均为零失配。[逐项对照](../../results/review_followup_20261203/division/probe-comparison.json) · [整机回归](../../results/review_supplement_20261202/followup-division-production-runs.json)

复用前轮有哈希的模型捕获文件。最终 RTL 的 150 个回归包括 42 项直接运算、90 项 GEMM、12 项注意力完整 K 和 K−1、6 项完整线性投影。完整线性投影按每个首层投影自身的 K 重放 4×4 输出 tile，共 576 个输出，全部与修正参考逐位一致，各组周期与改除法前相同。核对了直接运算和矩阵六套输入清单的哈希一致性，以及六组完整线性投影清单引用的 1,152 个文件哈希。[150 项回归索引](../../results/review_followup_20261203/real_trace/summary.json) · [完整 K 实测](../../results/review_followup_20261203/real_trace/full-linear-k-runs.json)

新整机映射为 374,967 个标准单元、428,684 µm²。布局后、CTS 后、GRT 的 45 ns setup 最差裕量依次为 +26.03、+26.02、+25.48 ns，GRT hold 最差裕量为 +0.0759 ns。GRT 寄存器路径最小周期估计为 19.52 ns，固定网表的 20 ns 复核 setup 裕量约 +0.485 ns。该阶段报告 54 项电容超限。后端使用 Nangate45 typical 库、实际时钟和 20% 输入/输出延迟。[物理阶段索引](../../results/review_followup_20261203/physical/runs.json) · [45 ns GRT 日志](../../results/review_followup_20261203/logs/physical-grt.txt)

以同一个 GRT 检查点为起点，显式绑定 45 ns，设置 15% 电容修复裕量，再合法化和增量全局布线。报告的电容、slew、fanout 违例均为零，setup 和 hold 最差裕量为 +25.792566 ns、+0.075964 ns，寄存器路径最小周期估计为 19.21 ns。电气修复后的全局布线检查点已保存。首次筛查采用默认 10 ns，日志中仍有 1 项电容超限，45 ns 的结论取自另一次完整运行。[45 ns 电气修复](../../results/review_followup_20261203/physical/grt-electrical-repair-45ns.json) · [45 ns 日志](../../results/review_followup_20261203/logs/physical-grt-electrical-repair-45ns.txt)

详细信号布线从电气修复前的 GRT 检查点独立启动，四轮结束的 DRV 依次为 82,262、21,421、17,384 和 378，936 秒内保存检查点。OpenROAD 从该检查点读取 378 个 marker，续跑的三轮报告 294、5、0，在 91 秒内写出最终信号布线数据库。连通性检查通过，天线网和引脚违例均为零。历史 43,770 项来自不同流程。信号布线结果还需与供电网络和签核验证整合。[四轮路由记录](../../results/review_followup_20261203/physical/route-repair.json) · [续跑结果](../../results/review_followup_20261203/physical/route-resume.json) · [续跑日志](../../results/review_followup_20261203/logs/physical-route-resume.txt)

对零 DRV 检查点提取 Nangate45 typical 寄生参数，得到 407,026 个网的 SPEF。45 ns 下 setup 最差裕量为 +24.823418 ns，hold 为 +0.072432 ns。固定布线在 20 ns 下仍有 −0.176582 ns 的 setup 裕量，寄存器路径最小周期估计为 20.18 ns。两组时钟约束均报告 602 项最大电容和 4 项最大转换时间违例。提取结果对应详细信号布线分支，GRT 电气修复结果来自另一分支。达到可用频率还需消除提取后的电气超限，并验证完整供电网络及工艺角。[提取记录](../../results/review_followup_20261203/physical/route-extracted.json) · [提取后 STA](../../results/review_followup_20261203/logs/physical-route-extracted.txt)

## 精度、面积与调度消融

六种数值方案分别替换 Qwen3-0.6B 的首层 MLP down projection 或首层全部七个 Linear。每种运行完整模型，使用同一批 WikiText-2 和 Tiny Shakespeare 标签，INT8 激活尺度来自不相交的校准区间。全部 Linear 替换时，FP32 与 Posit32 各预测正确 408/1,520，且每项 top-1 预测相同。BF16、FP16、FP8 E5M2、INT8 的 PPL 分别为 96.99854、96.99660、96.89005、96.66462。后两者的预测相对 FP32 各改变 98、106 项。平均似然与 top-1 衡量不同方面，结论限于这批固定文本和替换范围。[任务实验结果](../../results/review_followup_20261203/task_accuracy/results.md)

在三模型、18 个投影、最高 K=8192 的 4,608 个相同坐标上，逐项 Posit32 FMA 的合并 NRMSE 为 4.71×10⁻⁸，先精确累加相同 Posit32 乘积、最后舍入一次的 NRMSE 为 2.68×10⁻⁹。17.58 倍的差距量化本样本的逐项舍入代价。精确累加用软件执行，硬件 quire 的面积、时序和能耗仍无对应实验。[精确累加对照](../../results/review_supplement_20261202/quire_reference/results.md)

同一库和 Add/Mul 映射流程中，四路 DFPVU 端点为 100,150 cells、117,915.938 µm²，四路 FPnew 端点为 55,372 cells、72,604.168 µm²。输入操作限制为 Add/Mul，沿用两侧各自的握手和缓冲。面积包含这些逻辑，可结合 4,096 元素饱和流都需要 1,030 cycles 的观察阅读。任务级其他格式尚缺同口径硬件实现成本。[DFPVU 映射](../../results/review_followup_20261203/addmul/dfpvu-stat.json) · [FPnew 映射](../../results/review_followup_20261203/addmul/fpnew-retry-stat.json)

两侧使用同一约束、布局策略和 Nangate45 库完成 45 ns GRT。下表的最小周期估计只针对寄存器路径，实际可用周期仍需详细布线和提取后验证。当前数据支持相同 45 ns 目标上的等周期观察，FPnew 的寄存器路径估计更短。[DFPVU GRT](../../results/review_followup_20261203/addmul/dfpvu-physical-design.txt) · [FPnew GRT](../../results/review_followup_20261203/addmul/fpnew-retry-physical-design.txt)

| 四路 Add/Mul 端点 | GRT setup 裕量（ns） | GRT hold 裕量（ns） | 寄存器路径最小周期估计（ns） | 电容超限 |
|---|---:|---:|---:|---:|
| DFPVU Posit32 | +26.804081 | +0.100038 | 7.83 | 0 |
| FPnew FP32 | +26.707026 | +0.097974 | 3.67 | 1 |

同一 16×16×64 GEMM 将在飞请求上限依次设为 1、2、4、6 和默认容量，实测周期为 28,672、14,337、7,171、4,784、4,102。1×1×256 仅有一条依赖链，五种设置均为 448 周期。交错调度的收益取决于可重叠输出链数量。扩大分布和调度消融在本轮最终 RTL 重放 74 项，全部零失配，调度周期与基线一致。默认 Kconfig 运行保留原语料及 CSV 列，新条件通过命令行选择。[最终 RTL 实验明细](../../results/review_followup_20261203/production_gemm/gemm-results.csv)

## 同输入的 GEMV 与 Ara 系统对照

构造非全 1 的有符号二进分数 GEMV。矩阵为 128×256，向量长度 256，精确整数参考确认每个中间和落在 FP32 可精确表示的范围内。将相同的 FP32 输入和参考输出按现有 trace 格式送入 DFPVU，128 个结果与精确参考及有序 FP32 比较均为零失配。直接供数测得 8,198 周期和 32,768 个有效 MAC。[DFPVU 重放](../../results/review_followup_20261203/ara_kernel/dfpvu-dyadic-run.json)

Ara 在四 lane、VLEN=4096 的整机 RTL 上执行六个 bare-metal 程序。以下周期从内核前后的 fenced `cycle` CSR 获得，包含标量发射、RVV 指令、寄存器和访存。每个程序的 128 项均通过精确比较，`vlenb` 均为 512，实测 VL 与请求一致。INT32 使用同一输入的整数分子。[逐内核运行记录](../../results/review_followup_20261203/ara_kernel/small-memory-sram-rtl-results.json) · [构建与复现](../../results/review_followup_20261203/ara_kernel/reproduction.md)

| Ara 内核 | 实测 VL | FP32 周期 | INT32 周期 |
|---|---:|---:|---:|
| 上游输出维 GEMM 内核，单列输出 | 1 | 252,714 | 253,438 |
| RVV 沿 K 归约 | 4 | 234,477 | 215,788 |
| RVV 沿 K 归约 | 128 | 153,579 | 25,454 |

在这组输入与 Ara 系统上，FP32 沿 K 的 VL=128 比 VL=4 少 34.5% 周期。DFPVU 的 8,198 周期只计算直接供数窗口。端点服务率仍以 480 次同日历实验为准。同系统的加速比和实时时间比较需要可执行 DFPVU 内核的完整系统和双方物理时序。

## 论文与文献

工作区的 paper-latex/ipdps 含 LaTeX、图源和参考文献。原有图 7 和图 8 分别替换为带无量纲对数误差轴的六格式图和配对吞吐图。表 IV 使用同一 4096 元素协议，正文补充任务干预范围、准确性、调度、除法结果和时序阶段。相关工作表引用作者全文，并按格式、接口、累加状态和评估边界比较。投稿系统原文件未恢复，已核查的是本地对应源稿。[文献与稿件审计](2026-12-03-literature-and-manuscript-followup.md) · [八页修订稿](../../results/review_followup_20261203/ipdps-revised.pdf)

## 复查入口

本轮用项目 make verilog 生成 RTL，使用隔离配置执行 Verilator/C++ 协议与工作负载。工具测试 47 项通过。实验目录包含基线与最终 RTL 对照、逐运行日志、同库映射源表、真实时钟约束、布线检查点哈希、任务 token 及 LaTeX 标签。原始产物中的失败退出和中间计数仍可核对。[核验记录](../../results/review_followup_20261203/verification.json) · [历史材料缺失索引](../../results/review_followup_20261203/real_trace/historical-inventory.json)
