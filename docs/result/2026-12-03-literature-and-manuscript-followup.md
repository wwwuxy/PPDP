# DFPVU 文献对照与稿件核查

核查基线为 `paper-latex/ipdps` 的干净 HEAD `8473795`（2026-09-29）。题名、评审批评的 1,511/84,570、图 7/8、表 IV 和 45 ns 均与该版本吻合。提交系统的原始文件未在本地找到，无法确认提交件与该 PDF 字节相同。

## 证据与稿件落点

| 工作 | 格式和执行边界 | 累加语义 | 原论文证据与稿件落点 |
| --- | --- | --- | --- |
| Crespo 等，TCAS-II 2022 | 原生 Posit 和 IEEE 浮点算术，32/16 位及 8 位 minifloat。32 位合计数据通路按精度切换为 1×32、2×16、4×8，运行时改变 Posit 指数位数，支持等宽跨格式运算与转换。 | 六级 VMAC，使用带尺度的 128 位 quire 结构。精确累加保证对应标准 8 位 Posit（es=2），不可推广到 P16/P32。 | §III A/B、图 1–3，§IV 表 I–III 的 TestFloat/算术验证和 28 nm 综合。第 III 节应把双格式、SIMD、转换和共享解码列入既有能力。[作者全文](https://web.tecnico.ulisboa.pt/~ist14359/wordpress/nfvr_pubs/tcasIIEB22.pdf) · [元数据](https://researchportal.ulisboa.pt/en/publications/unified-positieee-754-vector-mac-unit-for-transprecision-computin/) |
| PERCIVAL，TETC 2022 | CVA6 标量处理器、Posit32 寄存器和 Xposit 指令/LLVM。原有 CVA6 IEEE FPU 继续提供 IEEE 算术。Xposit 转换表为 Posit 与整数，未见 Posit/IEEE 转换指令。 | 512 位 Posit32 quire，由显式 QMADD/QMSUB 等指令更新，并以 QROUND 单独舍入。 | §4、表 2、§6–7 的 FPGA/ASIC、GEMM 和最大池化。第 III 节比较 ISA/寄存器边界与外部请求边界，第 IV 节比较跨请求累加状态。[作者全文](https://arxiv.org/pdf/2111.15286) · [IEEE 元数据](https://ieeexplore.ieee.org/abstract/document/9817027) |
| Big-PERCIVAL，TC 2024 | 扩展 CVA6/Xposit 至 Posit64，文中评估 Posit32 与 Posit64 配置。标准 IEEE 算术由独立 FPNew 路径承担。 | 可配置是否纳入 quire。Posit64 对应 1,024 位。作者比较带/不带 quire、循环顺序与分块。 | §4–8 的合成、Genesys II 上的 PolyBench、迭代求解器和 GEMM。第 III 节说明 DFPVU 不提出新的大位宽或 quire，讨论引用原工作说明 quire 有硬件代价，各实现的面积不可直接相减。[作者全文](https://arxiv.org/pdf/2305.06946) · [作者机构元数据](https://produccioncientifica.ucm.es/documentos/6608cc6fe31e1c2bc6ee9d34) |
| DFPVU | 测量边界是四路 Posit32/es=2、显式 IEEE binary32 转换与独立的 INT8 转换处理。请求携带标签、顺序、返回式累加值和低位活跃前缀。外部驱动承担重组、依赖调度及发射。 | Dot 从零开始，MAC 从传入 P32 开始，逐 lane 融合 A×B+C 并舍入回 P32，返回 P32 供下次请求使用。FMA 内部 128 位域是单次运算临时状态。 | 第 IV 节对应 `PvuTop.scala` 请求和 lane 0–3 的 Dot/MAC、`Mul.scala` 的 Posit32MulAdd。第 V–VII 节关联随长链、供数日历和形状变化的观测。[补充实验](review_supplement_20261202.md) |

第 I 节以输入兼容和可复现的局部误差动机引出设计。第 III 节用 VMAC 比较格式及 lane 含义，用两个 CVA6 扩展比较累加状态及执行边界，最后定位为在同一请求流上联合验证格式转换、尾部与有依赖累加。握手、标签、低位前缀、Booth、carry-save、链式累加均为已知技术。实现证据支持这项组合及特定边界的量化，不能支持首个双格式 vector MAC、标准 RVV 扩展、通用等资源速度优势或精确 quire 的主张。

第 IV–VII 节把位精确性、局部数值误差、四路供数和物理阶段约束放在各自的测量段落。第 III 节的表格只比较可以由三篇原论文与本地源码直接验证的属性。使用作者全文和 IEEE/作者机构记录验证 DOI、作者和发表信息。Crossref API 未通过浏览工具返回，已用这些来源交叉核对。
