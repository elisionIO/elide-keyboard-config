# elide-keyboard-config 开发约定

elisionIO（绎零）的 Zephyr 板级描述仓库，只放 DTS、默认键位、物理配列和板级 Kconfig，不放应用代码。仓库曾名 ph_eio_config，`west build -b` 的目标名仍是 `ph_eio_config/nrf52840` 和 `ph_lite_receiver/nrf52840`。每次迭代先核实 `git rev-parse --show-toplevel` 指向本仓库，并检查工作树。

## 项目关系

- elide 是应用固件，经 `-DBOARD_ROOT` 读取本仓库。elide 自己不定义分区：应用 `0x26000`、设置 `0xEC000–0xF4000`、引导 `0xF4000–0x100000` 都来自这里的 DTS。
- elide 的 `scripts/generate_led_map.py` 读取 `boards/phdesign/ph_eio_config/layout.json` 生成 `elide_led_map.h`。
- elide-link 不读取本仓库，它维护自己的配列副本 `src/protocol/layouts/ph_eio_config.json`。改 `layout.json` 后要手动同步那份副本。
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

## CI

`.github/workflows/build.yml` 编译 elide 固件，每次运行都把每块板的 `.uf2` 上传成 artifact；手动触发时再发一个 prerelease：

| 文件 | 职责 |
| --- | --- |
| `build.yaml` | 构建矩阵：板、profile、artifact 名 |
| `.github/workflows/build.yml` | `matrix` 按事件选 profile 读矩阵；`build` 逐条编译并上传 artifact；`publish` 在手动触发时发 prerelease |
| `scripts/catalog.py` | 维护 `releases.json` 与 `firmware/`（包策略固定 `open`），只用标准库；当前没有 workflow 调用它 |
| `scripts/test_catalog.py` | `catalog.py` 的本地回归测试，`python scripts/test_catalog.py` |

触发方式：`pull_request` 与 `push` 到 `main` 编 dev profile 并上传 artifact，不发 Release；`workflow_dispatch` 编 release profile，上传 artifact 后发 tag `v<version>` 的 prerelease。`allow-overwrite` 为真时先删掉同 tag 的 Release 与 tag 再重建，否则已存在就失败。

前提：仓库 secret 里有 `EIO_APP_CLIENT_ID` 与 `EIO_APP_PRIVATE_KEY`（GitHub App，装在 `elisionIO/elide` 上，Contents: Read），`build` 用它签发的只读 token 检出 elide。`publish` 只用 workflow 自带的 `GITHUB_TOKEN`，job 级 `contents: write`，不引入签名密钥或 PAT。

本仓仍然是板级数据仓库：上面这几个文件是 CI 编排与目录维护，不放应用逻辑。

## AI 注意点

- 这些是 vibe coding 项目，不需要为旧版本保留兼容。键位、配列和板级配置可以直接改，不留旧版本的分支或别名。代价是改完一次收干净：elide 的生成物、Link 的配列副本和文档里只留一条路径。
- 最终仓库必须结构化。这里只放板级数据，应用逻辑留在 elide；两个板目标各自一个目录，互不引用。
- 分区边界在两个 DTS 里各写一次，必须一致。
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
