# elide-keyboard-config 开发约定

elisionIO（绎零）的 Zephyr 板级描述仓库，只放 DTS、默认键位、物理配列和板级 Kconfig，不放应用代码。仓库曾名 ph_eio_config，`west build -b` 的目标名是 `eio_core_v1` 和 `elide_receiver`。每次迭代先核实 `git rev-parse --show-toplevel` 指向本仓库，并检查工作树。

## 项目关系

- elide 是应用固件，经 `-DBOARD_ROOT` 读取本仓库。elide 自己不定义分区：EVO 应用 `0x1000–0xD4000`（布局 `0x00020002`，仅保留 4 KiB MBR）、设置 `0xEC000–0xF4000`、引导 `0xF4000–0x100000` 都来自这里的 DTS。引导程序（elide.init）不读应用 DTS，而是解析 `boards/elisionio/eio_core_v1/eio_core_v1_bootloader.dtsi`：它把应用尾部拆成槽元数据与两个引导槽，把引导窗口拆成 selector、保留窗、MBR 参数页和 journal。
- 物理配列写在 `boards/shields/ph60_sc2_evo/ph60_sc2_evo_layout.dtsi`，用 elide 的 `elision,keyboard-layout` 系列绑定；elide 启动时解析，Link 直接读设备上报的描述。板级仓库不再有 JSON，也没有生成脚本；elide.init 的 CMake 直接解析 `*_bootloader.dtsi`，不经过任何生成器。
- 键位文件依赖 elide 的 `include/zephyr/dt-bindings/elide/keymap.h`（`ELIDE_KEY_*`）和 `dts/bindings/input/elision,keymap.yaml`。

## 结构

| 文件 | 职责 |
| --- | --- |
| `boards/elisionio/eio_core_v1/eio_core_v1.dts` | 主控 SoC、USB 与电源 |
| `boards/shields/ph60_sc2_evo/ph60_sc2_evo.overlay` | 矩阵、RGB、IMU 与配列入口 |
| `boards/shields/ph60_sc2_evo/bootloader.dtsi` | 引用主控片段，加键盘编号、修订、产品与恢复指示参数 |
| `boards/elisionio/eio_core_v1/eio_core_v1_bootloader.dtsi` | 主控编号、Flash 分区、USB 与复位参数 |
| `boards/shields/ph60_sc2_evo/ph60_sc2_evo.keymap` | 五层默认键位 |
| `boards/shields/ph60_sc2_evo/ph60_sc2_evo_layout.dtsi` | 按物理行的 62 键配列（宽度自增）、灯↔键的矩阵位置、按矩阵位置的层灯 |
| `boards/elisionio/eio_core_v1/` 其余文件 | 公共默认和 USB VID。产品名与 PID 在 shield 的 .conf |
| `boards/elisionio/elide_receiver/` | 2.4 GHz 接收器板 |

## 构建与验证

本仓库不单独构建。在 west 工作区里与 elide 并排放置，目录名按实际为准。

```powershell
$boardRoot = (Resolve-Path ./elide-keyboard-config).Path
west build -b eio_core_v1 -s elide -d build-evo -- -DSHIELD=ph60_sc2_evo "-DBOARD_ROOT=$boardRoot"
west build -b elide_receiver -s elide -d build-receiver -- "-DBOARD_ROOT=$boardRoot"
```

改完至少做一次 elide 的完整构建，确认矩阵、键位和 LED 映射能生成。

## CI

`.github/workflows/build.yml` 为每个目标上传一个 UF2。构建矩阵运行前解析一次 Elide 提交，键盘与接收器使用相同的源码版本。

| 文件 | 职责 |
| --- | --- |
| `build.yaml` | 构建矩阵包含主控板、键盘 shield、profile与 artifact 名 |
| `.github/workflows/build.yml` | `matrix` 固定源码、版本和目标，`build` 编译，`publish` 在所有目标成功后发布 |
| `scripts/release.py` | 生成设备版本、标签和供 Link 读取的 Release 正文。测试命令为 `python scripts/test_release.py` |
| `scripts/catalog.py` | 维护 `releases.json` 与 `firmware/`（包策略固定 `open`），只用标准库；当前没有 workflow 调用它 |
| `scripts/test_catalog.py` | `catalog.py` 的本地回归测试，`python scripts/test_catalog.py` |

PR 编译 dev，核对实际 UF2 后上传 artifact。Elide 源码由 `elide.lock.json` 锁定，候选分支仅允许 PR 按精确 Git 树验证，合并前必须固定完整提交并重新验证。跨仓联调保持 `publish: false`，固定提交后 main 只构建并验证，不发版。审核开放发布后，Config 的 main 推送使用 release 配置发布 `pre-<run>.<attempt>` 预览版。手动从 main 运行并填写 `MAJOR.MINOR.PATCH` 发布正式版 `v<version>`。两种渠道共用 15 字节设备版本限制。已存在的标签不可覆盖。

前提：仓库 secret 里有 `EIO_APP_CLIENT_ID` 与 `EIO_APP_PRIVATE_KEY`（GitHub App，装在 `elisionIO/elide` 上，Contents: Read），`build` 用它签发的只读 token 检出 elide。`publish` 只用 workflow 自带的 `GITHUB_TOKEN`，job 级 `contents: write`，不引入签名密钥或 PAT。

本仓仍然是板级数据仓库：上面这几个文件是 CI 编排与目录维护，不放应用逻辑。

## AI 注意点

- 这些是 vibe coding 项目，不需要为旧版本保留兼容。键位、配列和板级配置可以直接改，不留旧版本的分支或别名。代价是改完一次收干净：elide 的生成物、Link 的配列副本和文档里只留一条路径。
- 最终仓库必须结构化。这里只放板级数据，应用逻辑留在 elide；两个板目标各自一个目录，互不引用。
- EVO 的分区由 `eio_core_v1_bootloader.dtsi` 声明，应用与引导共用。键盘应用到 `0xD4000`，接收器独立到 `0xEC000`。
- `CONFIG_NVS_DATA_CRC=n` 是共享 PH60 SC2 EVO NVS 记录格式的前提，不要改。
- 配列按物理行写在 `rows`：全是 1u 的排用 `widths`（宽度自增），有非 1u 键（ISO Enter）、不接前一键或旋转键的排改用 `keys` 表格（每键一组 `<宽 高 x y 旋转 原点x 原点y>`，组间用逗号分隔，负值用括号写如 `(-3000)`，ZMK 物理布局的写法），`columns` 给矩阵列；坐标单位是 `unit`（百分之一键宽）；LED 按 strip 顺序在 `leds` 的 `keys` 里写矩阵位置（每颗灯一组 `<行 列>`，组间用逗号分隔），序号不是按行递增；键↔灯关系只在 `leds` 一侧声明；层灯按矩阵位置写。改配列时 `ph60_sc2_evo_layout.dtsi`、`.keymap` 和 DTS 里的 `actual-key-mask` 要一起改。
- 矩阵是 5 行 14 列的稀疏配列，不要按满格填充。
- USB VID/PID 在主控 defconfig 与键盘 shield 的 conf 里设置；elide 的默认值是 0，缺了 USB 不会启用。
- elide 只对 `ph60_sc2_evo` 自动合并 `boards/dual.conf`，接收器不要加。
- 板级数据改自 PH Design，保留 MIT 许可和来源说明。

## Git 提交

标题简洁，正文说明原因。普通提交在正文末尾加以下三个字段，合并提交不加。时间戳取提交时的实际时间，使用带时区的 ISO 8601 格式。填写实际执行环境，例如 Windows 与 Codex。

```text
Timestamp: 2026-11-25T14:30:00+08:00
System-Platform: Windows
Agent-Platform: Codex
```

改动先给产品负责人审阅，未经同意不提交、不推送。
