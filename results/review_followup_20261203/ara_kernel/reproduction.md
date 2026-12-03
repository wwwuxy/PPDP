# Ara GEMV 的整机重放

使用 Ara `34bd3bc152421b4601a7bf3d6e8e91ffb545c99e`、四 lane 和 VLEN=4096。`gemv.c` 在内核两侧执行 `fence` 和读取 `cycle`，在计时窗口之后逐位比较 128 项输出。FP32 对应矩阵整数分子除以 16、向量整数分子除以 8。INT32 使用两个整数分子本身。生成器验证归约过程中所有部分和的位宽上界，记录输入、期望值和校验和。[输入清单](inputs.json) · [编译指令和关键 RVV 指令](elf-manifest.json)

Verilator 5.028 构建使用私有源文件副本。在已受界限检查的 AXI 上下行索引处添加 `int'(...)`，使其通过 Verilator 的动态索引宽度推断。应用 Ara 自带的 `0001-tech-cells-generic-sram.patch` 以启用 C++ ELF 加载器需要的 SRAM DPI。仿真 DRAM 基址维持 `0x80000000`，容量设置为上游 ELF 加载器注册的 1 MiB，所有 ELF 的可加载段均在该区域内。保存了源文件原始和私有哈希、补丁哈希以及编译命令。[构建记录](small-memory-sram-runs.json) · [内存范围核验](small-memory-elf-fit.json)

当前工作区重新编译 ELF 与整机时，使用 `build_elf.py`、`retry_index_width.py --small-memory --sram-patch` 和 `run_elf.py`。后两者以独占模式创建日志和构建目录，复跑时可在新的实验副本中保留原始证据。RTL 源文件顺序与定义由 `resolve_sources.py` 和固定版本 Ara 的 Bender 清单确定。构建脚本使用 `noexpand-runs.json` 中保存的 Verilator 命令骨架，加载其 `-f` 指定的源列表，替换私有文件并移除诊断阶段的 `-fno-expand`。需要还原本地源列表时，使用清单中的 `targets` 和 `defines`，并将固定的 HPDcache 解包到 `local/hpdcache`。完整 Verilator 和 make 命令位于两个构建日志首行。[依赖与源哈希](source-manifest.json) · [Verilator](small-memory-sram-verilate.txt) · [原生构建](small-memory-sram-native.txt)

六个程序均正常退出，校验了实际 VLEN、VL、逐位失配数和独立校验和。结果含每次执行命令及 ELF、仿真器、日志的 SHA256。[Ara 结果](small-memory-sram-rtl-results.json) · [DFPVU 同输入重放](dfpvu-dyadic-run.json)
