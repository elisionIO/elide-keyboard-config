# eio-keyboard-config 开发约定

elisionIO（绎零）的 Zephyr 板级描述仓库，只放 DTS、默认键位、物理配列和板级 Kconfig，不放应用代码。仓库曾名 ph_eio_config，`west build -b` 的目标名仍是 `ph_eio_config/nrf52840` 和 `ph_lite_receiver/nrf52840`。每次迭代先核实 `git rev-parse --show-toplevel` 指向本仓库，并检查工作树。

## 项目关系

- elide 是应用固件，经 `-DBOARD_ROOT` 读取本仓库。elide 自己不定义分区：应用 `0x26000`、设置 `0xEC000–0xF4000`、引导 `0xF4000–0x100000` 都来自这里的 DTS。
- elide 的 `scripts/generate_led_map.py` 读取 `boards/phdesign/ph_eio_config/layout.json` 生成 `elide_led_map.h`。
- elide-link 不读取本仓库，它维护自己的配列副本 `src/protocol/layouts/ph_eio_config.json`。改 `layout.json` 后要手动同步那份副本。
- elide-init 的 `boards/ph_lite/board.json` 写了同样的槽位边界，分区改动要在两边一起改。
- 键位文件依赖 elide 的 `include/zephyr/dt-bindings/elide/keymap.h`（`ELIDE_KEY_*`）和 `dts/bindings/input/elision,keymap.yaml`。

## 结构

| 文件 | 职责 |
| --- | --- |
| `boards/phdesign/ph_eio_config/ph_eio_config_nrf52840.dts` | 矩阵、RGB、IMU、USB、分区 |
| `boards/phdesign/ph_eio_config/ph_eio_config.keymap` | 五层默认键位 |
| `boards/phdesign/ph_eio_config/layout.json` | 62 键物理配列、LED 序号、按层灯光 |
| `boards/phdesign/ph_eio_config/` 其余文件 | 板级默认、USB ID、产品名 |
| `boards/phdesign/ph_lite_receiver/` | 2.4 GHz 接收器板 |

## 构建与验证

本仓库不单独构建。在 west 工作区里与 elide 并排放置，目录名按实际为准（README 的命令仍写旧名 `ph_eio_config`）。

```powershell
$boardRoot = (Resolve-Path ./eio-keyboard-config).Path
west build -b ph_eio_config/nrf52840 -s elide -d build-ph-eio -- "-DBOARD_ROOT=$boardRoot"
west build -b ph_lite_receiver/nrf52840 -s elide -d build-ph-lite-receiver -- "-DBOARD_ROOT=$boardRoot"
```

改完至少做一次 elide 的完整构建，确认矩阵、键位和 LED 映射能生成。

## CI 与 releases 分支

`.github/workflows/build.yml` 编译 elide 固件并发布 OTA 目录，四件事分开：

| 文件 | 职责 |
| --- | --- |
| `build.yaml` | 构建矩阵：板、profile、是否打包、artifact 名 |
| `.github/workflows/build.yml` | `matrix` 读矩阵；`build` 编译并打包；`publish` 写 `releases` 分支并建 GitHub Release |
| `scripts/catalog.py` | 维护 `releases.json` 与 `firmware/`，只用标准库 |
| `scripts/test_catalog.py` | `catalog.py` 的本地回归测试，`python scripts/test_catalog.py` |

触发方式：`pull_request` 与 `push` 到 `main` 出 dev 包，`workflow_dispatch` 填 `MAJOR.MINOR.PATCH` 出 release 包并建 tag `v<version>`。fork PR 整条跳过。包策略固定 `open`，不涉及签名密钥。

`releases` 分支只由 workflow 写：单 commit、force-push，内容只有 `releases.json` 和 `firmware/*.app.uf2`。不要手动往这个分支提交。

前提：仓库必须是 public（键盘 OTA 走 `raw.githubusercontent.com` 取目录与包），并且仓库 secret 里有 `EIO_READ_TOKEN`（fine-grained PAT，只读 `elisionIO/elide` 与 `elisionIO/elide-init`）。

本仓仍然是板级数据仓库：上面这几个文件是 CI 编排与目录维护，不放应用逻辑。

## AI 注意点

- 这些是 vibe coding 项目，不需要为旧版本保留兼容。键位、配列和板级配置可以直接改，不留旧版本的分支或别名。代价是改完一次收干净：elide 的生成物、Link 的配列副本和文档里只留一条路径。
- 最终仓库必须结构化。这里只放板级数据，应用逻辑留在 elide；两个板目标各自一个目录，互不引用。
- 分区边界在三处重复：两个 DTS 和 elide-init 的 `board.json`，必须一致。
- `CONFIG_NVS_DATA_CRC=n` 是共享 PH Evo NVS 记录格式的前提，不要改。
- `layout.json` 的坐标单位是百分之一键宽，LED 序号不是按行顺序递增。改配列时 `layout.json`、`.keymap` 和 DTS 里的 `actual-key-mask` 要一起改。
- 矩阵是 5 行 14 列的稀疏配列，不要按满格填充。
- USB VID/PID 只在板级 defconfig 里设置；elide 的默认值是 0，缺了 USB 不会启用。
- elide 只对 `ph_eio_config` 自动合并 `boards/dual.conf`，接收器不要加。
- 板级数据改自 PH Design，保留 MIT 许可和来源说明。

## Git 提交

标题简洁，正文说明原因。普通提交在正文末尾加以下三个字段，合并提交不加。时间戳取提交时的实际时间，使用带时区的 ISO 8601 格式。填写实际执行环境，例如 Windows 与 Codex。

```text
Timestamp: 2026-11-25T14:30:00+08:00
System-Platform: Windows
Agent-Platform: Codex
```

改动先给产品负责人审阅，未经同意不提交、不推送。
