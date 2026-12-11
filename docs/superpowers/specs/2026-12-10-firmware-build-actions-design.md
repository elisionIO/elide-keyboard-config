# 固件 Action 编译与 OTA 目录（设计）

日期：2026-12-10
范围：eio-keyboard-config（子项目 A）。elide-link 侧的消费（catalog fetch、选择界面、实机 `checkFirmware`）是子项目 B，不在本规格内。

## 1. 目标

- 改完板级数据后，PR 上自动编译 elide 固件，并产出一个可安装的 PH Lite 应用包。
- 每个 PR 的 dev 包与手动指定版本的 release 包都能被键盘 OTA 取到并选择。
- Web 版与桌面壳用同一套代码、同一个 URL 取包，不为绕开 CORS 分叉。
- 不引入任何签名密钥；dev 与 release 都出 `open` 策略的包。

## 2. 非目标

- 不改 elide、elide-init、elide-link 的代码。
- 不写转发层服务，不引入对象存储，不引入签名或加密。
- 不做接收器的 OTA。
- 不做固件自报版本注入（`firmware_version` 维持 elide 现状）。
- 不引入 release-please；版本由 `workflow_dispatch` 手动输入。

## 3. 已核实的事实与约束

| 事实 | 证据 |
| --- | --- |
| elisionIO 四个仓都是 private，组织计划 free | `gh api repos/elisionIO/*` |
| 私有仓 raw 无凭据返回 404；公开仓 raw 带 `Access-Control-Allow-Origin: *` | 实测 `raw.githubusercontent.com/elisionIO/elide/main/README.md` → 404；`zmkfirmware/zmk` → 200 + ACAO `*` |
| GitHub Release 资产 302 到 `objects.githubusercontent.com`，响应无 ACAO | 实测 `cli/cli` 公开 Release 资产 |
| `api.github.com` 带 ACAO `*`，未认证限流 60 次/小时/IP | 实测响应头 `X-RateLimit-Limit: 60` |
| elide-init 的 `web/catalog.mjs` 与 elide-link 的 `src/dfu/package.mjs` 是同一套 `preflightUf2` | 两处实现逐字段一致 |
| `pack_app.py --mode open` 不需要密钥，输出 `.app.uf2` 与 sidecar | `elide.init/tools/pack_app.py` |
| `validateCatalog` 只校验必填字段，不拒绝未知键 | `elide.init/web/catalog.mjs` |
| 清单字段约束：`file` 匹配 `^firmware/[A-Za-z0-9][A-Za-z0-9_.-]*\.app\.uf2$`、`bytes` 为 512 倍数且 ≤ 3168×512、`sha256` 小写 64 位、`version` ≤ 64 字符且无控制字符、`releases` ≤ 128 条 | `elide.init/web/catalog.mjs` |
| 接收器打不出合法应用包 | `elide.init/boards/ph_lite/board.json` 与校验写死 boardId `0x50480001`、layoutId `0x10003`、hwRev 1、app `0x26000`–`0xEC000` |
| elide 的 Zephyr 已 pin `41d10b59730406bbab4ca9f1fbbe9e96aafb4966`，`clone-depth: 1` | `elide/west.yml` |
| SDK 1.0.1 Linux 资产与官方 `sha256.sum` 存在；工具链必须落在 `<sdk>/gnu/arm-zephyr-eabi` | `gh api repos/zephyrproject-rtos/sdk-ng/releases/tags/v1.0.1`；`cmake/zephyr/gnu/generic.cmake:3,13` |
| nanopb 用 `nanopb_PROTOC_PATH`，生成器需要 Python `protobuf` 与 `grpcio-tools` | `modules/lib/nanopb/CMakeLists.txt:19`；本地 venv 实测 |
| GitHub 托管 `ubuntu-24.04` runner 预装 Python 3.12.3、Pip 24.0、GitHub CLI 2.106.0，并装了 `python-is-python3`（`python` 与 `python3` 都可用） | `actions/runner-images` 的 `images/ubuntu/Ubuntu2404-Readme.md`（镜像 20261129.29.1） |
| 不钉 `grpcio-tools` 会连带把 `protobuf` 升到 7.x：PyPI 最新 1.86.0 要求 `protobuf>=7.35.1,<8.0.0`，本地实测的 1.68.0 要求 `protobuf>=5.26.1,<6.0dev` | PyPI JSON；本地 venv 元数据 |
| pin 住的 Zephyr 的 `scripts/requirements*.txt` 不约束 `protobuf`/`grpcio`，也没有 `grpcio-tools` | 对该目录 grep 无命中 |
| 固件自报版本 = `project(elide VERSION 0.1.0)` + profile 后缀（dev `0.1.0`、release `0.1.0-M5.1-A`），上限 16 字节含结尾 0 | `elide/CMakeLists.txt:32,53`、`elide/src/rpc/server.c:74-80`、`elide/protocol/device.options` |
| `.app.uf2` 内没有版本字段 | `elide.init/tools/swd_fixture.py` 的 `manifest()` |

## 4. 架构

### 4.1 仓库与分支

```
eio-keyboard-config（需设为 public）
├─ build.yaml                     构建矩阵
├─ .github/workflows/build.yml    编译 → 打包 → 双写发布
├─ scripts/catalog.py             目录维护 + 自检（只用标准库）
├─ scripts/test_catalog.py       catalog.py 的本地回归测试（只用标准库）
├─ boards/…                       板级数据（不动）
├─ releases 分支（单 commit，CI force-push）
│   ├─ releases.json
│   └─ firmware/*.app.uf2
└─ GitHub Releases（release：tag v<version>；dev：prerelease）

elide / elide-init（private，只读 checkout）
```

把 `eio-keyboard-config` 设为 public 由维护者在 GitHub 上手动完成；CI 只假设它已公开。公开前自查历史里没有不该公开的内容（`build/`、`build-*/` 已被 `.gitignore` 忽略）。

### 4.2 字节面与访问方式

- 清单：`https://raw.githubusercontent.com/elisionIO/eio-keyboard-config/releases/releases.json`
- 包：`https://raw.githubusercontent.com/elisionIO/eio-keyboard-config/releases/firmware/<name>.app.uf2`
- 包用不可变文件名，边缘缓存安全；`releases.json` 最多几分钟边缘缓存延迟，消费端用 `cache: 'no-store'`（只绕浏览器缓存，不绕边缘缓存）。
- Web 版与桌面壳走同一个 URL 与同一个 `fetch`；elide-link 的 `src/dfu/*` 不改。

### 4.3 职责边界

| 能力 | 归属 | 本轮 |
| --- | --- | --- |
| 板级数据 | 配置仓 `boards/` | 不改 |
| 编译与 profile | elide | 不改，只 checkout |
| 包格式与打包/校验工具 | elide-init | 不改，只调用 |
| 构建矩阵、CI 编排、目录维护 | 配置仓（新增） | 新增 |
| 产物分发（分支 + Releases） | 配置仓 `releases` 分支与 GitHub Releases | 新增 |
| 目录消费（fetch、选择、安装） | elide-link | 子项目 B，不改 |

## 5. 触发与构建矩阵

### 5.1 事件与行为

| 事件 | 编译 | 打包 | 写 `releases` 分支 | GitHub Release |
| --- | --- | --- | --- | --- |
| `pull_request`（同仓分支） | 键盘 `dev` + 接收器 `dev` | dev open 包 | 追加或替换 dev 条目（键为 PR 号） | prerelease `dev-pr<PR>-run<run>` |
| `pull_request`（fork） | 整条跳过（`build` job 报 skipped；拿不到只读 PAT） | — | — | — |
| `push` 到 `main` | 键盘 `dev` + 接收器 `dev` | dev open 包 | 追加或替换 dev 条目（键为 `main`） | prerelease `dev-main-run<run>` |
| `workflow_dispatch` | 键盘 `release` + 接收器 `release` | release open 包 | 追加 release 条目 | tag `v<version>` |

`push` 只监听 `main`（`on.push.branches: [main]`）：若监听全部分支，每个 PR 分支的每次推送都会同时触发 `push` 与 `pull_request`，同一提交跑两遍、写两条 dev 条目。

`workflow_dispatch` 输入：`version`（必填，`MAJOR.MINOR.PATCH`）、`elide-ref`（默认 `main`）、`allow-overwrite`（布尔，默认 false）。

### 5.2 `build.yaml`

```yaml
# 构建矩阵。CI 按事件筛选：pull_request 与 push 到 main 跑 profile: dev 的条目，
# workflow_dispatch 跑 profile: release 的条目。
include:
  - board: ph_eio_config/nrf52840
    profile: dev
    channel: dev
    package: true
    artifact-name: Elide-PH-Evo-dev
  - board: ph_eio_config/nrf52840
    profile: release
    channel: release
    package: true
    artifact-name: Elide-PH-Evo-release
  - board: ph_lite_receiver/nrf52840
    profile: dev
    package: false
    artifact-name: Elide-PH-Lite-Receiver-dev
  - board: ph_lite_receiver/nrf52840
    profile: release
    package: false
    artifact-name: Elide-PH-Lite-Receiver-release
```

矩阵由一个单独的 `matrix` job 用 `yq` 从 `build.yaml` 读出（沿用兄弟仓的 `yq -oj -I0` 写法），按事件对应的 `profile` 过滤后交给 `build` job 的 `strategy.matrix`；过滤后为空时 `has_valid_build_matrix=false`，`build` 与 `publish` 都不跑。

### 5.3 并发与权限

- workflow 默认 `permissions: contents: read`；只有 `publish` job 声明 `contents: write`。
- fork PR 整条跳过：`build` job 加 `if: github.event_name != 'pull_request' || github.event.pull_request.head.repo.full_name == github.repository`（fork PR 拿不到 `EIO_READ_TOKEN`，也不该写本仓）。
- `build` job：`concurrency: { group: build-${{ github.ref }}, cancel-in-progress: true }`。
- `publish` job：`concurrency: { group: releases-branch, cancel-in-progress: false }`，串行写分支。
- 两个 job 都用 `runs-on: ubuntu-24.04`（与 elide-init 的 workflow 一致），不用 `ubuntu-latest`（会随镜像推进漂移）。

## 6. 流水线

### 6.1 `build` job

1. checkout 本仓（`persist-credentials: false`）、`elisionIO/elide`（`ref` 默认 `main`，dispatch 可指定）、`elisionIO/elide-init`（`main`）；后两个用 `EIO_READ_TOKEN`。
2. 记录 `elideCommit`（`git -C elide rev-parse HEAD`）、`elideInitCommit`（`git -C elide-init rev-parse HEAD`）与 `configCommit`（`github.sha`）。PR 事件下 `github.sha` 是 `refs/pull/<PR>/merge` 的合并提交，不是 PR 分支头。
3. `actions/setup-python`（v5，SHA 见 §11）钉 `python-version: "3.12"` → `pip install west==1.5.0`。
4. 缓存 SDK（key `zephyr-sdk-1.0.1-linux-x86_64`）与 west 工作区（`.west`、`zephyr`、`modules`，key 含 `elide/west.yml` 哈希）。
5. SDK 未命中时从 `https://github.com/zephyrproject-rtos/sdk-ng/releases/download/v1.0.1/` 下载 `zephyr-sdk-1.0.1_linux-x86_64_minimal.tar.xz`、`toolchain_gnu_linux-x86_64_arm-zephyr-eabi.tar.xz`、`sha256.sum`，按 `sha256.sum` 逐个核对；两个归档各自解压到临时目录，用 `find` 定位 `arm-zephyr-eabi` 目录后移动到 `<sdk>/gnu/arm-zephyr-eabi`（不假设归档顶层布局）。`ZEPHYR_SDK_INSTALL_DIR=<sdk>` 由单独一步写入环境，缓存命中时也成立。
6. `west init -l elide`（`.west` 已存在则跳过）+ `west update`。
7. `west packages pip --install`（这是 Zephyr 提供的 west 扩展命令，只能在已初始化的 workspace 里运行）→ 最后 `pip install protobuf==5.29.6 grpcio-tools==1.68.0 grpcio==1.86.0`，放在最后以免被上一步覆盖。
8. `west build -b <board> -s elide -d build-<artifact-name> -- -DBOARD_ROOT=<本仓> -DELIDE_PROFILE=<profile> -Dnanopb_PROTOC_PATH=<west>/modules/lib/nanopb/generator/protoc -DCMAKE_EXPORT_COMPILE_COMMANDS=ON`。
9. `package: true` 的目标打包并独立复核：
   `python3 elide-init/tools/pack_app.py build-<name>/zephyr/zephyr.hex <out>.app.uf2 --mode open --board elide-init/boards/ph_lite/board.json --build-id <elideCommit>`
   然后 `python3 elide-init/tools/verify_app.py <out>.app.uf2 --mode open --original build-<name>/zephyr/zephyr.hex --board elide-init/boards/ph_lite/board.json --report build-<name>/verify-report.json`。报告写在上传目录之外，不随 artifact 发布；校验失败时 `verify_app.py` 以非零退出，job 照样失败。
10. 上传 artifact（`if-no-files-found: error`）：只有键盘的 `package`，内容是 `.app.uf2` + sidecar + `build-meta.json`。不传 `zephyr.uf2`、`footprint.json`、`verify-report.json`；接收器（`package: false`）不上传任何 artifact，只验证能编译。

`build-meta.json` 至少包含 board、profile、channel、elideCommit、elideInitCommit、configCommit、包文件名。

### 6.2 `publish` job

1. 三条触发路径都要发布，所以 `publish` 不设 `if`；fork PR 因 `needs: build` 被跳过。`actions/setup-python`（v5，SHA 见 §11）钉 `python-version: "3.12"`，不依赖 runner 预装版本，也不 `pip install` 任何包（`catalog.py` 只用标准库）。下载 `package` artifact。
2. release 事件先查 tag：`v<version>` 已存在且未开 `allow-overwrite` → job 失败；这一步还没 checkout 分支，`releases` 分支与已有 Release 都不动。dev 的 tag 不做这个检查（重跑同一 run 时 run 号不变，由第 5 步先删后建覆盖）。
3. 先把 `scripts/catalog.py` 拷到 `$RUNNER_TEMP`（切分支后工作树里就没有它了），再切到 `releases` 分支：已存在则 `git fetch --depth=1 origin releases:refs/remotes/origin/releases` + `git checkout -B releases`；不存在则 `git checkout --orphan releases` 并 `git rm -rf .`，让分支只含 `releases.json` 与 `firmware/`。跑 `catalog.py` 更新目录，从 stdout 读 `changed`、`tag` 与待删旧 tag 列表；`changed=false` 时跳过第 4–6 步并成功结束。
4. 单 commit 推送：分支已存在用 `git push --force-with-lease origin releases`，首次用 `git push -u origin releases`。
5. 建 Release（先删后建）：
   - 删旧：当前 tag 与第 3 步列表里的旧 tag 都先 `gh release delete <tag> --yes --cleanup-tag`，再 `git push origin --delete refs/tags/<tag>`，两步都容错（不存在就跳过）。
   - 打 tag：`git tag <tag> <github.sha>` + `git push origin refs/tags/<tag>`。不用 `gh release create --target`——PR 事件下的 `github.sha` 是 `refs/pull/<PR>/merge` 的合并提交，不在任何分支上，自己推 tag 比交给 API 解析更稳。
   - release：`gh release create v<version> --title v<version> --notes-file <notes> <包>`
   - dev：`gh release create <dev tag> --prerelease --title <标题> --notes-file <notes> <包>`；prerelease 不会成为 `releases/latest`。
   - Release 只挂 `.app.uf2` 一个附件（人工下载用），sidecar 不发布。OTA 不读 Release 资产（无 ACAO），只读 `releases` 分支。
   - notes 用模板写：版本、channel、profile、`elideCommit`、`elideInitCommit`、`configCommit`、`imageSha256`、`sha256`、`bytes`；不用 `--generate-notes`（那会列配置仓的提交，不是 elide 的）。
6. 对账：先比 `git ls-remote origin refs/heads/releases` 与本地 HEAD，确认推送落到了远端；再 `gh release download <tag> --pattern '*.app.uf2' --dir <tmp>` 取回资产，比对 size 与 sha256 与清单一致。分支上每个 `file` 的 size/sha256 已由 `catalog.py` 写盘前的自检覆盖。

### 6.3 `scripts/catalog.py` 职责

- 解析并校验现有 `releases.json`（schema 1 必填字段 + 本规格的扩展字段）；文件不存在视为空目录（首次运行）。
- dev 条目以来源为键（从 `version` 用 `^dev[.](?:([0-9]+)|(main))[.]([0-9]+)$` 解析来源与 run，来源是 PR 号或 `main`）：只有新 run ≥ 已有 run 时才替换，替换时删旧文件；新 run < 已有 run（重跑旧 workflow）时不改任何文件、不删任何东西，`changed=false` 并以 0 退出。
- release 条目以 `version` 为键：不存在则追加；已存在则要求 `--allow-overwrite`，替换时删旧文件。
- dev 淘汰：按 `createdAt` 保留最新 8 条（刚写入的这条不参与淘汰），超出删条目与文件。
- 待删 tag 列表含两类：同来源被替换的旧 run、dev 淘汰的 run；当前 run 的 tag 由 workflow 无条件先删后建，重跑同一 run 时自然覆盖。
- 自检：条目数 ≤ 128、每个 `file` 存在且 size/sha256 一致、`firmware/` 下没有清单外的孤儿文件；失败则非零退出且不写 `releases.json`。
- 输出：向 stdout 打印一行 JSON（`changed`、`dryRun`、`tag`、`deleteTags`、`entry`、`addFiles`、`removeFiles`）；`--dry-run` 只打印将做的改动，不写文件，便于本地验证。
- 只用标准库。

### 6.4 版本锁定

| 对象 | 锁定值 | 依据 |
| --- | --- | --- |
| runner 镜像 | `ubuntu-24.04` | 与 elide-init 的 workflow 一致；不用会漂移的 `ubuntu-latest` |
| Python | `3.12`（`actions/setup-python` v5，SHA 见 §11） | 钉 minor 与 elide-init 一致；补丁号漂移不影响构建产物 |
| `west` | `1.5.0` | 本地 venv 实测；PyPI 最新即 1.5.0 |
| `protobuf` | `5.29.6` | 本地 venv 实测 |
| `grpcio-tools` | `1.68.0` | 本地 venv 实测；它要求 `protobuf>=5.26.1,<6.0dev` |
| `grpcio` | `1.86.0` | 本地 venv 实测；`grpcio-tools 1.68.0` 只要求 `>=1.68.0` |
| Zephyr | `41d10b59730406bbab4ca9f1fbbe9e96aafb4966` | `elide/west.yml` |
| nanopb | `0f6d088e777a33dd7b54297f137ef10d745c5da8` | Zephyr manifest（经 `elide/west.yml` 的 name-allowlist） |
| Zephyr SDK | `1.0.1` + 官方 `sha256.sum` | 资产直链下载后校验 |
| actions | 五个 action 固定到 commit SHA | 见 §11 |
| elide / elide-init | 默认 `main`；实际提交记入 `elideCommit` / `elideInitCommit` | 发版时建议 `elide-ref` 填具体 SHA 或 tag |
| GitHub CLI | 用 runner 预装版本，不单独安装 | 用到的 `gh release create/delete/download` 参数已核实 |
| `yq` | runner 预装 4.54.3 | 读 `build.yaml` 生成矩阵，沿用兄弟仓写法 |

不钉 `grpcio-tools` 的后果：PyPI 最新 1.86.0 要求 `protobuf>=7.35.1,<8.0.0`，`pip install grpcio-tools` 会连带把 `protobuf` 升到 7.x——本地从未验证过这个组合，而 pin 住的 Zephyr requirements 并不约束 `protobuf`，只有这里的显式钉版能挡住它。

### 6.5 最终文件清单

每次运行的产出只有下面这些；`zephyr.uf2`、`footprint.json`、`verify-report.json` 不再上传，sidecar 不再进 Release。

| 位置 | 文件 | 用途 |
| --- | --- | --- |
| `releases` 分支 | `releases.json` | OTA 目录（必需） |
| `releases` 分支 | `firmware/<name>.app.uf2` | OTA 载荷（必需） |
| GitHub Release 附件 | `elide-ph-evo.app.uf2` | 人工下载；OTA 不读（资产无 ACAO） |
| artifact `package` | `elide-ph-evo.app.uf2` | publish 的输入，不发布 |
| artifact `package` | `elide-ph-evo.app.uf2.json` | `catalog.py` 生成条目用，不发布 |
| artifact `package` | `build-meta.json` | publish 取三个 commit 用，不发布 |

接收器矩阵（`package: false`）不上传任何 artifact，只验证能编译。

## 7. 目录格式

```json
{
  "schema": 1,
  "releases": [
    {
      "version": "0.2.0",
      "channel": "release",
      "policy": "open",
      "boardId": 1346895873,
      "hwRev": 1,
      "layoutId": 65539,
      "bytes": 568320,
      "sha256": "<uf2 文件 sha256>",
      "file": "firmware/elide-ph-evo-0.2.0.app.uf2",
      "imageSha256": "<应用镜像 sha256>",
      "elideCommit": "<40 hex>",
      "elideInitCommit": "<40 hex>",
      "configCommit": "<40 hex>",
      "profile": "release",
      "createdAt": "2026-12-10T00:48:00+08:00"
    }
  ]
}
```

- 必填字段与约束来自 elide-init 的 `validateCatalog`；`boardId`、`hwRev`、`layoutId` 固定为 PH Lite v1。
- 扩展字段 `channel`、`imageSha256`、`elideCommit`、`elideInitCommit`、`configCommit`、`profile`、`createdAt` 用 camelCase 与现有字段一致；`validateCatalog` 不拒绝未知键，所以 elide-init 的旧更新器仍能读，但它不过滤 `channel`，dev 条目会一起出现在它的下拉里。
- `sha256` 取 sidecar 的 `uf2_sha256`，`imageSha256` 取 sidecar 的 `image_sha256`，`bytes` 取文件实际字节数。

## 8. 版本规则

- release：`version` 为 `MAJOR.MINOR.PATCH`（`^[0-9]+\.[0-9]+\.[0-9]+$`），tag 为 `v<version>`，文件名为 `firmware/elide-ph-evo-<version>.app.uf2`；同版本默认失败，`allow-overwrite` 才替换。
- dev（PR）：`version` 为 `dev.<PR>.<run>`，tag 为 `dev-pr<PR>-run<run>`（prerelease），文件名为 `firmware/elide-ph-evo-dev-pr<PR>-run<run>.app.uf2`。
- dev（main）：`version` 为 `dev.main.<run>`，tag 为 `dev-main-run<run>`（prerelease），文件名为 `firmware/elide-ph-evo-dev-main-run<run>.app.uf2`。
- 固件自报版本维持 elide 现状；识别已装版本靠 `imageSha256` 与 REC 报的 `image.digest` 比对。

## 9. 保留与淘汰

- dev：每个来源（PR 号或 `main`）只保留最新一次构建；dev 总量上限 8，超出按 `createdAt` 淘汰，同时删分支文件、清单条目与对应 prerelease（`gh release delete <tag> --yes --cleanup-tag`）。
- release：永久保留，不淘汰。
- 仓库体积：`releases` 分支保持单 commit（force-push），历史不留旧包。

## 10. 失败处理与对账

- 构建或打包失败 → `publish` 不运行（`needs: build`）。
- `catalog.py` 自检失败 → 非零退出，不 commit。
- 推送被拒（`--force-with-lease` 失败，说明分支被别处改动）→ job 失败，分支不变，重跑即可。
- release 事件的 tag 已存在且未开 `allow-overwrite` → 在写分支之前失败；dev 的 tag 由先删后建覆盖。
- Release 资产上传或对账失败 → job 失败；分支已是新版本，重跑时若 tag 已存在需带 `allow-overwrite`。
- fork PR 拿不到 `EIO_READ_TOKEN` → `build` job 被 `if` 跳过，`publish` 因 `needs: build` 一起跳过。

## 11. 凭据与权限

- `EIO_READ_TOKEN`：fine-grained PAT，只读 `elisionIO/elide` 与 `elisionIO/elide-init`（Contents: Read），用于这两个仓的 checkout。
- 写 `releases` 分支、建/删 Release 与 tag 用本仓默认 `GITHUB_TOKEN`（`contents: write`），不需要额外 secret。
- 不引入签名密钥。
- action 固定到 commit SHA：checkout `11d5960a326750d5838078e36cf38b85af677262`（v4）、setup-python `a26af69be951a213d495a4c3e4e4022e16d87065`（v5）、upload-artifact `ea165f8d65b6e75b540449e92b4886f43607fa02`（v4）、download-artifact `d3f86a106a0bac45b974a628896c90dbdf5c8093`（v4）、cache `0057852bfaa89a56745cba8c7296529d2fc39830`（v4）。

## 12. 验收

- 本地（已实跑）：用 `elide-ws/build-tri-dev/zephyr/zephyr.hex` 跑 `pack_app.py --mode open` 与 `verify_app.py --mode open`，包与 sidecar 生成（713,728 B）；`python scripts/test_catalog.py` 覆盖新增、main 来源、同来源替换、dev 淘汰、release 覆盖、自检失败与 dry-run 共 7 个用例。
- CI 第一次只跑 PR 路径：确认 build 成功、`releases` 分支出现 dev 条目与包、prerelease 建成、`curl -H 'Origin: …'` 能看到 raw 的 ACAO，并确认 §6.4 的版本组合在干净 runner 上可复现（与本地 venv 一致）。
- 合并到 `main` 后再确认一次 `dev.main.<run>` 条目与 `dev-main-run<run>` prerelease。
- release 路径在第一次真发版时验证，避免占用版本号。

## 13. 文档与仓库改动

- `AGENTS.md` 增一节「CI 与 releases 分支」：`build.yaml`、workflow、`scripts/catalog.py` 的职责；`releases` 分支只由 workflow 写；仓库公开的前提。
- `README.md` 增一节「固件产物与 OTA 目录」：如何触发 release、目录 URL、dev 与 release 两个通道、包策略为 open。
- 新增 `scripts/test_catalog.py`（标准库 `unittest`）：覆盖新增、main 来源、同来源替换、dev 淘汰、release 覆盖、自检失败与 dry-run，本地 `python scripts/test_catalog.py` 运行。

## 14. 后续（不在本轮）

- elide-link 的 catalog fetch、选择界面与实机 `checkFirmware`（子项目 B）。
- 国内 CDN：同一套目录格式与 URL 形态，换字节源。
- release-please：版本真源进 elide，自动更新 `project(VERSION)`。
- 签名策略：`signed` / `keyed` 需要密钥与分离签名流程。
- 固件自报版本注入：`firmware_version` 只有 16 字节，dev 后缀放不下。
