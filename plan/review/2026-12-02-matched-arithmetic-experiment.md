# Common FP32 算术边界实验：源码核对与实施契约

日期：2026-12-02。性质：实验设计及静态源码核对，**没有新增仿真、下载或性能结果**。依照 `AGENT.md`、`2026-12-02-priority-experiments` 任务包、设计与实施计划；本轮仅新增本文件。使用 experiment-results-planning、peer-review 和 verification 的证据边界；using-research-writing 明确允许被派发子代理跳过其控制器流程。

核对对象为 `results/review_supplement_20261202/local/ara/` 中指定的 Ara `34bd3bc152421b4601a7bf3d6e8e91ffb545c99e` 源码，以及当前 DFPVU 源码。审查期间控制器补齐 `hardware/deps/` 八个源树；终稿已补读锁定 FPnew 的 pkg/top/FMA/rounding/operation-group、相关manifest及CVA6定义，并核对 `ara-dependencies.json` 的修订记录。**仍未执行编译闭包、实际握手/延迟或新的FP32数值仿真**。后续执行者必须保存 Ara 归档哈希、各依赖实际 revision、DFPVU 源文件与生成 RTL 哈希，不能只记录分支名称；本轮没有重新下载或独立重验归档哈希。

## 选择与结论

最小可复现路线是：先为 DFPVU 的现有 FP32 add/mul 模式完成独立逐位正确性门，再以四个显式配置的 `fpnew_top` 32-bit scalar 实例构成 `FPnew32x4`，在两边同样的四元素、直接供数、ready/valid 边界测量。它是 **DFPVU 与锁定 FPnew 的共同 FP32 算术实验**，不能命名为“完整 Ara 加速比”，也不能宣称保留了 Ara 原始 lane 配置。若这些 FP32 门失败，先保存最小反例并按已有调试授权定位；不得只选择能通过的整数/幂次输入来产生性能主表。

后续用四个未经修改的 Ara `vmfpu` 做第二层实验，观察真实 Ara 单元的队列与指令成本；完整 Ara kernel 保留为第三层系统实验。这三层的数值不能合成一个“同边界 Ara 比值”。

| 边界 | 包含内容与供数 | 公平性用途 | 尚需准备 | 允许名称 |
|---|---|---|---|---|
| 四个 `fpnew_top`，32-bit scalar、FP32-only | FPU 与明确记录的薄握手封装；C++ 直接供给四对 FP32，不含 VRF/LSU/指令译码 | 最小共同操作、共同有效数据带宽和共同数值语义；FPnew 配置与 Ara 原实例不同 | 锁定依赖；内部操作数/握手审查；两边逐位正确性与 backpressure 门 | `FPnew32x4 arithmetic baseline` |
| 四个真实 `vmfpu`，`NrLanes=4, VLEN=4096` | 原有宏指令队列、结果队列、FPU、整数/固定点及局部控制；由外部队列直接供数，结果写回 grant | 去掉完整系统供数成本，保留 Ara 算术执行单元开销；操作/资源覆盖仍不同 | typed wrapper、每 lane VL/打包、valid/grant、依赖闭包；四 lane 是八 FP32 数据槽 | `Ara VMFPU4 execution boundary` |
| 完整 Ara/CVA6 RTL kernel | RVV issue、VRF、LSU、内存及系统控制 | 独立解释应用 kernel、VL 与调度成本 | 工具链、全依赖、真实输入、汇编、优化 kernel 和停顿计数 | `Ara system kernel` |

**不能把“同为四 lane”视为相同 FP32 宽度。** `vmfpu.sv:847–869` 配置 FPnew 为 `Width=64, EnableVectors=1, EnableNanBox=1`；实例 `vectorial_op_i=1`（1103），EW32 issue 每次消费两个元素（1536–1552），另见两个 32-bit sign 字段（1508–1511）。四个 VMFPU 因而有八个 FP32 SIMD 数据槽，而 DFPVU 的四 lane 是四个 32-bit 元素。此处是配置/发射宽度证据，尚不是实测 II 或峰值证明。

第二层至少分别报告：相同外部供数上限为四元素/周期的带宽受限实验；以及各自全部数据槽均可供给的饱和实验（DFPVU 四、VMFPU4 八，明确输入/输出带宽不同）。后一实验用 elements/cycle 和各自容量利用率报告，不暗示同资源。不能把 VMFPU 高半字永久填零后得到的半载结果称为 Ara 峰值；如需四 FP32 槽对齐，可另增两个原始 64-bit FPnew 或两个 VMFPU，但必须另行标注实例数，不能冒充 VMFPU4。

## 1. DFPVU FP32 当前能证明什么

现有接口允许 `Isposit=false, Outposit=false, float_mode=3`，将原始 32-bit 输入写入 `float_i/float_i2`，op1/op2/op3 分别选择 add/sub/mul；`src_posit_width=dst_posit_width=32` 固定，避免运行时选择含糊。源码 `PvuTop.scala:775–805` 将 FloatDecode 的字段送入通用 PIR 算术；`1558–1607` 经 FloatEncode 返回 float；`1688` 把结果放入流水 payload。该模式并非先调用软件 Posit 转换，实验不得在主机隐式转换输入。

现有 `main_pvu_protocol_regression.cpp:586–603` 仅为 FP32 add/sub 设置了两组简单手写期望值，包含 1、2、3、4 的符号变化；浮点除法另有专门的有限数、特殊值和 subnormal 用例（720 行起）。这不能覆盖普通 FP32 add/mul 的任意有效尾数、指数差、RNE ties 或长流。当前源中未找到针对 FP32 mul 的独立广泛逐位 oracle 门。控制器已报告的 Posit FMA 修复和协议通过也不能自动证明这项语义。

尤其需要预验证：

- `FracNorm.scala:56–64` 以 sticky 形式缩减到通用 PIR 尾数；`PvuTop.scala:1256–1279` 采用各操作自己的归一化参数。
- `PvuTop.scala:1344–1349` 将普通 float 结果截取为 `pir_frac_normed(i)(float_frac_width,0)`；`FloatEncode.scala:55–81` 主要拼接符号、指数和尾数，没有在编码处出现通用的 GRS/RNE 舍入逻辑。不能仅因有 FP32 端口就认定最终结果满足 FP32 RNE。
- 特殊值、负零、overflow/underflow、subnormal 的契约还需分开测量；`FloatEncode` 的 NaN payload 不必与 FPnew 的 canonical NaN 相同，不能忽略后再声称全 IEEE 754 等价。

这些是需要测试的源码风险点，**本文没有运行新测试，未把它们写成已经复现的 bug 或指定修法**。

### G0：共同数值语义门

先限定主实验为独立 FP32 add 和 FP32 mul，round-to-nearest ties-to-even，普通有限正常数输入与有限正常数非零结果。比较 raw result bits；不比较不存在于 DFPVU 接口中的 fflags。记录 FPnew flags（包括 NX），但不把“结果位等价”升级为完整异常语义等价。sub、zero/subnormal/Inf/NaN 为单独 correctness 分层，未通过时不纳入主性能结论。FP32 Dot/MAC/FMA 不在最小主实验：DFPVU Posit32 op11 与 FPnew FMADD 没有由相同位宽自动建立共同累加语义。

golden 建议由 raw bits 解码成有符号整数 significand 与二进制指数，用 Python 大整数完成精确加法/48-bit 精确乘积，再独立执行一次 FP32 ties-to-even 打包；生成文件保存输入、期望值及域分类。此参考按数学精确值实现，不复制 PIR/RTL 的位移路径，也不以另一个 DUT 的输出作为 golden。可再以固定版本 SoftFloat 交叉校验；该新依赖的 revision 本轮未取得，不得填造 SHA。禁止仅用当前 `pvu_float_reference.h` 的 Posit 转换辅助函数代替 FP32 add/mul oracle。

最先加入 raw-bit smoke cases，并由独立 golden 再核对：

| op | a | b | 期望 FP32 bits | 检查点 |
|---|---|---|---|---|
| add | `0x3fc00000` | `0x3fa00000` | `0x40300000` | 1.5+1.25 的非零尾数 |
| add | `0x3f800000` | `0x33800000` | `0x3f800000` | even 下界的 half-ULP tie |
| add | `0x3f800001` | `0x33800000` | `0x3f800002` | odd 下界的 half-ULP tie |
| mul | `0x3fc00000` | `0x3fc00000` | `0x40100000` | 非平凡乘积 2.25 |

然后覆盖确定性 raw-bit 尾数随机、指数差、强抵消、不同符号、round-up carry；至少三个固定 seed，每操作至少 4096 个四元素请求。主域输入由 raw exponent/fraction 直接生成，例为 unbiased exponent -32…32 与全范围随机 fraction；是否属于主域依据独立 golden **预先**分类并保存所有排除项。不能根据 DFPVU 是否通过筛选输入。边界语义测试另外记录 ±0、最小正常数、subnormal、最大有限数、overflow、Inf、quiet/signaling NaN。只对主域逐位全过且后述握手全过的操作测量主表；其余结果保留 FAIL。

## 2. FPnew 实例化处已核对的契约与待核对项

来源均为 Ara `hardware/src/lane/vmfpu.sv`：

| 项目 | 源码事实 | 执行要求 |
|---|---|---|
| add/mul 映射 | `VFADD -> ADD`（896–898），`VFMUL -> MUL`（907）；`fpnew_fma.sv:183–204` 确认ADD以A=1计算B+C，MUL以A×B并强制C为零 | 直接FPnew wrapper对ADD连接 `[1]=a,[2]=b,[0]=0`；MUL连接 `[0]=a,[1]=b,[2]=0`；仍用不对称canary确认wrapper位序 |
| rounding / format | `fp_rm=vinsn_issue_q.fp_rm`（884–885）；EW32 且无 resize 时 src/dst=FP32（1052–1057） | 固定 RNE、FP32、`op_mod_i=0`；不接受当前 rounding CSR 隐含默认 |
| 注册配置 | `PipeRegs.ADDMUL[FP32]=LatFCompEW32=4`；ADDMUL PARALLEL、PipeConfig DISTRIBUTED（856–869、`ara_pkg.sv:88–98`）；`fpnew_fma.sv:74–88`给出input/mid/output寄存器数1/2/1 | 初始scalar baseline用原生 `fpnew_pkg::RV32F` Features（pkg:249–255），ADDMUL=PARALLEL、其他opgroup=DISABLED，FP32 PipeRegs=4、DISTRIBUTED；没有测量前不写“wrapper延迟=4”或实测II=1 |
| ready/valid | `fpnew_top.sv:83`的 `in_ready_o=in_valid_i & selected_ready`，opgroup:85同样门控；FMA:134–145、673–694为可停顿valid/tag流水 | **先呈现valid再等待ready**，不能等ready才拉valid；上升沿两者为1才计接受。阻塞时保持payload；输出检查result/tag/status稳定 |
| tag | 原实例 `TagType=strb_t`，是8-bit byte mask/归约标记，不是 DFPVU 的32-bit事务编号（825–832、1092） | FPnew32x4 显式配置 `TagType` 为32-bit实验ID；这是wrapper配置变化，须记录。VMFPU4 的宏指令ID另用 `vid_t`（3 bit），不得把内部 tag 当事务号 |
| mask | `EnableSIMDMask=1`，`simd_mask_i=vfpu_simd_mask`（874、1080–1106） | scalar baseline 采用1个有效槽；原64-bit向量实例保留其mask打包并用不对称高低32-bit canary验证，不以字节mask直接当element mask |
| reset/flush | 原实例 reset active-low，`flush_i=0`，`hart_id_i=0`（1096–1099） | 对两边做等价复位/清空，排除复位周期；同次试验不混入 flush 行为 |

锁定FPnew的内部静态证据已补齐：`fpnew_pkg.sv:120–155`定义ADDMUL操作及RNE；`:249–255`提供原生RV32F scalar配置；`fpnew_top.sv:85–102`仅在宽度需要且scalar时检查NaN boxing，32-bit FP32没有高位boxing需求。FMA:121、145、435、660、681、691显示tag随流水传递，top:168–190用rr_arb_tree仲裁并返回result/status/tag。`fpnew_rounding.sv:82–87`的RNE规则明确使用round/sticky及结果LSB，不能把DFPVU通用截位直接视为等价。上述源码事实不替代仿真；G1仍要先编译单实例并验证raw-bit canary、tag、reset、输入/输出stall，再扩成四实例。

四实例应是同一四元素逻辑请求，不能简单把 `all_ready` 接到广播 valid 后重复接受已 ready 的实例。实施者可采用逐 lane sent bitmap 与完成 bitmap（每 lane 保存已握手状态）或经过证明的原子 fan-out/fan-in；不添加无限队列。为对齐 DFPVU 响应，按 tag 收集四个结果并原子退休。记录 wrapper 寄存器、缓冲深度与周期；如果增加结果缓冲导致可见延迟，必须计入，另可记录内部 FPU 完成点作归因。单操作 homogeneous stream 先完成，混合 op 的乱序/仲裁另测，不依赖默认输出顺序。

## 3. VMFPU4 必须保留的真实控制契约

`vmfpu.sv:10–69` 的外部接口不是一个可直接用 DFPVU request 替换的单 ready/valid 通道：它有独立 macro-op valid/ready、三个 operand valid/ready、VRF result req/grant、mask 和 reduction 通道。原指令队列深度4（`ara_pkg.sv:105`），result queue深度2（`vmfpu.sv:148`），这些成本均需保留。

wrapper 在实验目录独立定义与 `lane.sv:157–185` **完全一致**的 `vfu_operation_t`，并保存逐字段对照。`vaddr_t` 按 `lane.sv:27–33` 用同样 VLEN/lane 参数计算，不能随意给1 bit类型。将每 lane 的 `lane_id_i` 设为0…3。对未掩码 add/mul 固定 `vfu=VFU_MFpu, vm=1, vtype.vsew=EW32, vstart=0, fp_rm=RNE, cvt_resize=ara_pkg::CVT_SAME`（`ara_pkg.sv:232–236`定义SAME为01）；`use_vd=1`，固定合法 `vd`，ID不得在退休前重复使用。

ADD 使用 B+C：`operand_a=mfpu_operand_i[1]`，`operand_b=mfpu_operand_i[0]`，`operand_c=mfpu_operand_i[2]`（1436–1442）。必须复现 sequencer 把 vs2 路由到 C 的协议；结合 `lane_sequencer.sv:463–505`，使用 `swap_vs2_vd_op=1, use_vs1=1,use_vs2=1,use_vd_op=0`，把两有效输入送[0]与[2]，不用的[1]确定为0。MUL 无 swap，使用[0]/[1]，`use_vs1=use_vs2=1,use_vd_op=0`。这些连接仍需 G1 canary 验证，特别是 source ready 的重映射（1445–1456），不能只依赖可交换运算掩盖连错。

`vfu_operation.vl` 是每个 lane 的元素数：`lane_sequencer.sv:351–355` 对全局 VL 按 NrLanes 分配，不能把全局128直接写给四个 lane。预定 mapping 为按真实 Ara striping：lane `l` 的本地位置 `j` 对应全局 `l+4*j`，每64-bit operand低/高字分别放本地 `2*k/2*k+1`。用不同lane/半字的 raw canary 与独立期望值确认该映射；tail依每lane剩余数生成 byte enable。

握手的高风险事项：

- 宏指令只有在 `vfu_operation_valid_i && mfpu_ready_o` 接受；`mfpu_ready_o=!vinsn_queue_full`（1389–1391），且 vfu 必须合法（2275–2276）。
- 三个 operand 流各自只在 valid&&ready 消费；没有 ready 就保持 operand和valid，禁止所有队列同时自增。用每lane/per-source游标记录。
- **`mfpu_result_gnt_i` 必须为 `mfpu_result_req_o && sink_ready`，不能恒绑1。** 2189–2203 产生 req，而2203–2216在grant时直接弹结果队列。空队列grant会破坏计数。
- result ID/addr/byte-enable 与完成的 instruction 位图共同映射到实验ID。`mfpu_vinsn_done_o[id]` 在commit完成置位（2226–2229），不是每个64-bit结果的tag。初版只保持一个宏指令/每lane在飞，再逐步允许原队列深度。
- 普通 add/mul 不需要跨lane归约；SLDU输入valid保持0、数据0；mask输入确定为全1且vm=1，不依赖未初始化mask值。所有非使用输出也观测不出现非法请求；不可修改原VMFPU去删除其状态机或其他算术路径来方便仿真。

## 4. 固定依赖与获取清单

以下逐字来自本地 Ara `Bender.lock`；不能以 `Bender.yml` 的较宽版本约束重新解析最新版，也不要执行会改写 lock 的 `bender update -f`。本轮不下载。

| 包 | Git repository | 精确 revision | 最小 FPnew32x4 | VMFPU4 / 完整 Ara |
|---|---|---|---|---|
| fpnew | pulp-platform/cvfpu | `e5aa6a01b5bbe1675c3aa8872e1203413ded83d1` | 必须 | 必须 |
| fpu_div_sqrt_mvp | pulp-platform/fpu_div_sqrt_mvp | `86e1f558b3c95e91577c41b2fc452c86b04e85ac` | 先取完整闭包；关闭非ADDMUL后依据真实manifest裁剪 | 必须 |
| common_cells | pulp-platform/common_cells | `c27bce39ebb2e6bae52f60960814a2afca7bd4cb` | 必须 | 必须 |
| tech_cells_generic | pulp-platform/tech_cells_generic | `7968dd6e6180df2c644636bc6d2908a49f2190cf` | 保留manifest所需闭包 | 必须，含clock gating |
| common_verification | pulp-platform/common_verification | `9c07fa860593b2caabd9b5681740c25fac04b878` | 保留manifest所需闭包，测试target可排除 | 按target闭包 |
| cva6 | pulp-platform/cva6 | `99eac9a649001bdf5b8f9da52e0ca73d5c48db1c` | 不需要CVA6执行系统 | VMFPU仍需其config包与serdiv；完整Ara需要 |
| axi | pulp-platform/axi | `853ede23b2a9837951b74dbdc6d18c3eef5bac7d` | 无系统AXI需求 | 保留CVA6声明依赖，完整Ara需要 |
| apb | pulp-platform/apb | `77ddf073f194d44b9119949d2421be59789e69ae` | 无需求 | 全仓依赖闭包，完整系统按target |

**准确的获取单位是这些修订的完整源树**，包括 `Bender.yml`、include headers、license和依赖声明，而不是凭记忆手抄几个 `.sv`。终检时八项均已由控制器落地，`ara-dependencies.json`记录revision和archive SHA256；本轮确认修订字段与lock对应，没有重验归档。新机器复现应取同样源树，使用Bender锁定checkout或等价离线固定path配置，不改变上游源码。下面给出已存在的候选最小文件顺序；仍需编译证明，不能称已验证完整filelist。

必取/必产出的文件清单：

1. 锁定 Ara 的 `Bender.yml`、`Bender.lock`、`hardware/Makefile`、`config/default.mk`，以及下列原文件：
   - `hardware/include/rvv_pkg.sv`、`hardware/include/ara_pkg.sv`。
   - `hardware/src/lane/vmfpu.sv`、`simd_mul.sv`、`simd_div.sv`、`fixed_p_rounding.sv`；其递归RTL依赖由Bender解析。
   - `hardware/src/lane/lane.sv`、`lane_sequencer.sv` 作为typed接口、operand mapping和lane条带分配的核对依据；**不必为了定义一个struct而实例化完整lane/VRF**。
2. 最小FPnew32x4候选文件顺序（以下均相对 `hardware/deps/`，实际文件已存在）：`common_cells/src/cf_math_pkg.sv`、`common_cells/src/lzc.sv`、`common_cells/src/rr_arb_tree.sv`、`fpnew/src/fpnew_pkg.sv`、`fpnew/src/lfsr_sr.sv`、`fpnew/src/fpnew_classifier.sv`、`fpnew/src/fpnew_rounding.sv`、`fpnew/src/fpnew_fma.sv`、`fpnew/src/fpnew_opgroup_fmt_slice.sv`、`fpnew/src/fpnew_opgroup_block.sv`、`fpnew/src/fpnew_top.sv`，最后实验wrapper；include目录为 `common_cells/include`。ADDMUL-only且PARALLEL使其他opgroup/merged路径不展开（opgroup_block:97、155–157）；若工具对未展开module仍要求定义，则采用 `fpnew/Bender.yml:12–53` 的完整source清单加锁定依赖，保存实际采用列表，不生成stub。完整manifest含 `fpnew_cast_multi`、`fpnew_divsqrt_*`、`fpnew_fma_multi`、`fpnew_sdotp_multi*`、`fpnew_noncomp`、`fpnew_opgroup_multifmt_slice`及vendor OpenE906/OpenC910；不得误认为最小candidate已经涵盖所有功能。
3. 对VMFPU额外保留CVA6的 `core/include/config_pkg.sv`、`core/include/cv64a6_imafdcv_sv39_config_pkg.sv`（其包名是cva6_config_pkg）、`core/include/ariane_pkg.sv`、`core/serdiv.sv`及其Bender依赖；`simd_div.sv:12,312`即使不发除法也需要其类型和module定义，`serdiv.sv:19`还import ariane_pkg。保留 `common_cells/include/common_cells/registers.svh`、`common_cells/src/cf_math_pkg.sv`、`spill_register.sv`、`spill_register_flushable.sv`、`lzc.sv`与 `tech_cells_generic/src/rtl/tc_clk.sv:31` 的`tc_clk_gating`定义，不能同时混编FPGA/ASIC两个同名实现。不要把这些算术/队列模块换成空stub；完整VMFPU/系统优先采用原target产生的manifest闭包。
4. 产出 `resolved-sources.f`、`resolved-includes.txt`、`dependency-revisions.tsv`、每源SHA256与完整 elaboration command。这四项经文件存在性及重复/顺序检查后才算依赖门通过。

Ara原生Verilator target参考 `hardware/Makefile:109–114`：`NR_LANES=4,VLEN=4096,ARIANE_ACCELERATOR_PORT=1,COMMON_CELLS_ASSERTS_OFF`；target包含 `rtl,cv64a6_imafdcv_sv39,tech_cells_generic_include_tc_sram,tech_cells_generic_include_tc_clk,exclude_first_pass_decoder,ara_test,cva6_test,verilator,tech_cells_generic_exclude_deprecated`。最小FPU实验不需要整套test/system target；全Ara实验须保留原生target和typed配置。生成filelist后核对实际命中的CVA6配置包，不混用另一个64位profile。

## 5. 同供数实验、计时和通过门

主表只比较通过G0/G1的操作。相同输入文件包含连续row ID、op、四对FP32 raw bits、active-prefix、golden bits和domain；little-endian uint32，lane按0…3排列。short tail用零填充且仅计active项，不能把填充算有效运算。FPnew32x4的未激活实例不发请求，其结果由wrapper确定为0；原有接口不改。

两边使用同一个 C++ event-loop规则：在下降沿后准备并稳定输入，在上升沿采样握手；每个逻辑请求四元素，只有对应输入已经接受才前进；sink对整个逻辑响应采用同一确定性ready日历；主机文件读取、golden计算及软件检查都在RTL计时之外，且两边一致。外部source遇到backpressure保持payload，仍保留日历相位，不能因某DUT慢就重新抽取更有利的随机序列。

长度至少为元素总数 `1,2,3,4,5,7,8,15,16,31,32,63,64,127,128,256,1024,4096`。这在直接算术层是stream length/批大小，并非RVV CSR `vl`；VMFPU层另写global VL及各lane局部长度，完整Ara层才由RVV vsetvl分块。`VLEN=4096` 对LMUL=1、SEW=32的VLMAX为128；大于128的系统stream必须strip-mine并记录每条指令实际VL。

三种供数模式：饱和source/sink；输入每4周期发3次且sink无阻塞；输入饱和而sink每5周期停2次。另加固定seed的ready/valid随机压力，只检查协议和正确性，不用机械重复相同确定性周期制造置信区间。每种模式报告输入未供给、DUT input stall、sink stall、输出空闲周期的原始计数，注明它们可能重叠，不能直接相加当因果分解。

统一计时从首个逻辑输入握手的上升沿（含）至最后逻辑输出握手的上升沿（含），`cycles=end-start+1`；同时保存无歧义的edge ID。另报首次输入到首次输出的edge差延迟、稳定段接受/退休率、每请求各lane接受时刻和完成时刻。不要直接复用历史C++“requests+6”的常数估算；实际wrapper与fan-in带来的填充/排空均计入。

| 门 | 必要证据 | 不通过时 |
|---|---|---|
| G0：DFPVU common semantics | 原始bits与独立golden；所有规定normal-domain add/mul零失配；边界失败独立保留 | 不产生该操作性能优势；定位再重跑 |
| G1：FPnew/封装 | 锁定source闭包；canary、tag、reset、输入阻塞、输出阻塞、每项只接受/退休一次 | 修wrapper或记录dependency blocker，不能用软件FP32替代RTL |
| G2：两边同输入同日历 | 输入/预期hash一致、相同外部事件规则、全结果逐位通过、输出计数与active work一致 | 保留失败，禁止ratio进入主表 |
| G3：VMFPU4 | 原RTL、正确typed请求及lane打包、无空队列grant、各结果BE/ID可追溯、4/8槽容量明确 | 保留FPnew层结果，不能宣称Ara层已完成 |
| G4：频率 | 同库、同物理阶段、明确wrapper边界、setup/hold与DRC质量门 | 仅报告elements/cycle和诊断时序，不推usable frequency/MAC/s |

结果文件建议列：`boundary, rtl_hash, wrapper_hash, dependency_manifest_hash, operation, dtype, rounding, domain, seed, element_count, active_elements, scalar_slots, supply_mode, accept_first_edge, retire_last_edge, kernel_cycles, first_latency_edges, useful_elements_per_cycle, input_stall_cycles, sink_stall_cycles, mismatches, protocol_errors, exit_code`。FPnew status及VMFPU done/BE流作为单独逐事件文件。主表不使用MAC/cycle来描述独立ADD/MUL；FLOP计数每个有效ADD/MUL为1。

## 6. 后续具体文件及本轮核查记录

后续实施建议把封装和运行器留在实验边界，不改DFPVU顶层接口：

- `results/review_supplement_20261202/matched_fp32/manifest.json`：边界、参数、源码/依赖/输入hash、工具版本、命令。
- `.../matched_fp32/rtl/fpnew32x4.sv`，后续 `.../rtl/ara_vmfpu4.sv` 与typed包；上游算术RTL不复制改写。
- `.../matched_fp32/reference/generate_fp32_vectors.py`：大整数golden与raw-bit分类；`.../inputs/`保留输入、期望和排除索引。
- `csrc/main_matched_fp32_workload.cpp` 和相应Kconfig/isolated-config选择，或保持现有main选择机制的实验目录C++驱动；通过现有Verilator+C++路径执行，不加Scala/ChiselTest。具体实现由控制器决定，不能碰用户当前`.config`。
- `.../matched_fp32/cases.tsv`、`events/*.txt`、`stdout/*.txt`、`summary.csv`：完整成功与失败记录，`.txt`避免被`*.log`忽略。

这是未来文件清单，**本轮没有创建这些实现或数据**。本轮完成的检查为读取AGENT/任务包/设计、Ara锁定manifest、VMFPU与lane/sequencer、补读并行落地的FPnew/CVA6依赖、DFPVU float路径与协议用例；只运行文件存在性、行号读取、文本定位及文档检查。尚缺实际编译闭包、共同FP32数值与握手正确性证据，未访问外部文献/网络，未运行RTL或物理流程。该方案支持下一步实现和证据门，不代表共同FP32实验已通过。
