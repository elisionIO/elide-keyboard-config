# 固件 Action 编译（设计）

日期：2026-12-10（2026-12-12 按当前实现改写）
范围：elide-keyboard-config。编译 elide 固件并上传 artifact，手动触发时发 prerelease；不打包、不写 OTA 目录。

## 1. 目标

- 改完板级数据后，PR 上自动编译 elide 固件，键盘与接收器两个板目标都编一遍。
- `push` 到 `main` 与手动触发走同一条流水线，分别用 dev 与 release profile。
- 编译只依赖 elide 源码（只读 checkout）、公开的 Zephyr SDK 与 PyPI 上的钉版依赖，不依赖其他私有仓或工具。
- 每次运行都产出可下载的 artifact，每块板一个 `.uf2`；只有手动触发才建 GitHub Release 与 tag，且固定为 prerelease。
- 不写 `releases` 分支，不碰 OTA 目录。

## 2. 非目标

- 不改 elide、elide-link 的代码。
- 不打包应用、不写 OTA 目录。打包器与目录发布的归属未定，本轮不做。
- 不做接收器的 OTA：接收器只验证能编译。
- 不做固件自报版本注入（`firmware_version` 维持 elide 现状）。
- 不引入 release-please。
- 不自建构建镜像，不用 Docker。
- 不隐藏 checkout 打印的 commit SHA（见 §11）。

## 3. 已核实的事实与约束

| 事实 | 证据 |
| --- | --- |
| elide 的 Zephyr 已 pin `41d10b59730406bbab4ca9f1fbbe9e96aafb4966`，`clone-depth: 1` | `elide/west.yml` |
| SDK 1.0.1 Linux 资产与官方 `sha256.sum` 存在；工具链必须落在 `<sdk>/gnu/arm-zephyr-eabi` | `gh api repos/zephyrproject-rtos/sdk-ng/releases/tags/v1.0.1`；`cmake/zephyr/gnu/generic.cmake:3,13` |
| SDK 两个归档合计 164.4 MB（minimal 67.4 MB、工具链 97 MB） | 下载链接 HEAD 的 `Content-Length` |
| nanopb 用 `nanopb_PROTOC_PATH`，生成器需要 Python `protobuf` 与 `grpcio-tools` | `modules/lib/nanopb/CMakeLists.txt:19`；本地 venv 实测 |
| 不钉 `grpcio-tools` 会连带把 `protobuf` 升到 7.x：PyPI 最新 1.86.0 要求 `protobuf>=7.35.1,<8.0.0`，本地实测的 1.68.0 要求 `protobuf>=5.26.1,<6.0dev` | PyPI JSON；本地 venv 元数据 |
| pin 住的 Zephyr 的 `scripts/requirements*.txt` 不约束 `protobuf` 与 `grpcio`，也没有 `grpcio-tools` | 对该目录 grep 无命中 |
| GitHub 托管 `ubuntu-24.04` runner 预装 Python 3.12.3、Pip 24.0，并装了 `python-is-python3` | `actions/runner-images` 的 `images/ubuntu/Ubuntu2404-Readme.md`（镜像 20261129.29.1） |
| runner 预装 `yq` 4.54.3 | runner 镜像；本机没有 `yq`，矩阵表达式未本地校验 |
| `actions/create-github-app-token` v3 的入参是 `client-id`（`app-id` 已标弃用）与 `private-key`，输出 `token` | action 仓库 README 与源码 |
| fork PR 拿不到仓库 secret | GitHub Actions 行为 |
| job 级 `concurrency` 与矩阵实例共用同一组时，同组最多一个运行加一个等待，新排队者会顶掉已有的等待者 | GitHub 文档；两次真实运行的 job 注解 "Canceling since a higher priority waiting request for build-refs/heads/main exists" |
| `west packages pip --install` 不在 venv 里会 `die`（`FATAL ERROR: Running pip install outside of a virtual environment`），需加 `--ignore-venv-check` | Zephyr `41d10b5` 的 `scripts/west_commands/packages.py:23-24,100-106,160-161`；run #3 attempt 2 两个 build job 第 8 步日志 |
| `actions/checkout` v7、`actions/cache` v6、`actions/setup-python` v7 的 `action.yml` 都是 `using: node24`，用到的入参（`persist-credentials`、`repository`、`ref`、`path`、`token`、`python-version`、`key`）都还在；checkout v7 的 fork PR 拦截只对 `pull_request_target` 与 `workflow_run` 生效 | 三个 action 仓库对应 tag 的 `action.yml`；各仓库 release 说明；`gh api repos/actions/<name>/tags` |
| `actions/upload-artifact` 的 v7 tag 是 `cf430e030ddbb5b0abf93d22962f4752f3646cd9`（最新 v7.0.2，2026-10-07），`using: node24`，入参有 `name`、`path`、`if-no-files-found`、`retention-days`、`overwrite` | `gh api repos/actions/upload-artifact/git/ref/tags/v7`；该 tag 的 `action.yml` |
| `actions/download-artifact` 的 v8 tag 是 `9000827ccba6bdab643e8b6fd33ac0654aef8333`（最新 v8.0.2，2026-10-07），`using: node24`，入参有 `name`、`path`、`pattern`、`merge-multiple`；下载同一次 run 的 artifact 不需要额外权限 | `gh api repos/actions/download-artifact/git/ref/tags/v8`；该 tag 的 `action.yml` 与 README |
| `ubuntu-24.04` runner 预装 GitHub CLI 2.106.0 | `actions/runner-images` 的 `images/ubuntu/Ubuntu2404-Readme.md` |
| 仓库的 workflow 默认权限是 `read`，job 级 `permissions` 会覆盖默认值 | `gh api repos/elisionIO/elide-keyboard-config/actions/permissions/workflow`；workflow syntax 的 `permissions` 一节 |
| 仓库现在没有 Release 也没有 tag | `gh api repos/elisionIO/elide-keyboard-config/releases` 与 `/tags` 都返回空数组 |
| `gh release create` 的 `--target` 只在 tag 不存在时生效，tag 已存在时沿用旧 tag | `gh release create --help`；GitHub REST API 的 `target_commitish` 说明 |

## 4. 架构

### 4.1 文件

```
elide-keyboard-config（公开）
├─ build.yaml                     构建矩阵
├─ .github/workflows/build.yml    matrix + build + publish 三个 job
├─ scripts/catalog.py             OTA 目录维护脚本（保留，CI 不调用）
├─ scripts/test_catalog.py        catalog.py 的本地回归测试（保留）
└─ boards/…                       板级数据（不动）

elide（private，只读 checkout）
```

### 4.2 职责边界

| 能力 | 归属 | 本轮 |
| --- | --- | --- |
| 板级数据 | 配置仓 `boards/` | 不改 |
| 编译与 profile | elide | 不改，只 checkout |
| 构建矩阵与 CI 编排 | 配置仓 | 已有 |
| 工具链与 Python 依赖 | 公开的 Zephyr SDK 1.0.1、PyPI 钉版 | 不改，只下载 |
| 打包、OTA 目录 | 未定 | 不做 |
| 产物分发（artifact 与 prerelease） | 配置仓 `.github/workflows/build.yml` | 本轮新增 |
| 目录维护脚本 | 配置仓 `scripts/` | 保留，CI 不调用 |

### 4.3 可见性

配置仓公开。`elisionIO/elide` 私有，workflow 用 GitHub App 安装 token 只读检出。仓库是否公开不改变 CI 行为，但产物的可见范围跟着仓库走：公开仓的 artifact 与 prerelease 任何人都能下载。

## 5. 触发与构建矩阵

### 5.1 事件与行为

| 事件 | profile | 矩阵条目 | 产物 |
| --- | --- | --- | --- |
| `pull_request` | dev | 键盘 dev、接收器 dev | 两个 artifact |
| `push` 到 `main` | dev | 键盘 dev、接收器 dev | 两个 artifact |
| `workflow_dispatch` | release | 键盘 release、接收器 release | 两个 artifact + prerelease `v<version>` |

`push` 只监听 `main`（`on.push.branches: [main]`）：若监听全部分支，每个 PR 分支的每次推送都会同时触发 `push` 与 `pull_request`，同一提交跑两遍。

`workflow_dispatch` 输入：`version`（必填）决定 prerelease 的 tag `v<version>`；`elide-ref`（默认 `main`）决定检出哪个 elide 版本；`allow-overwrite`（布尔，默认 false）决定同 tag 已存在时是否删掉重建。

workflow 没有针对 fork PR 的 `if`：fork PR 拿不到仓库 secret，`Mint GitHub App token` 会失败。这一条未在 runner 上实测。

### 5.2 `build.yaml`

```yaml
# CI filters by event: pull_request and push to main build the dev profile,
# workflow_dispatch builds the release profile.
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

`matrix` job 用 `yq` 从 `build.yaml` 读出条目，按事件对应的 `profile` 过滤后交给 `build` job 的 `strategy.matrix`；过滤后为空时 `has_valid_build_matrix=false`，`build` 不跑。

### 5.3 并发与权限

- workflow 默认 `permissions: contents: read`；只有 `publish` job 声明 `contents: write`。
- `concurrency` 在 workflow 级：组名 `${{ github.workflow }}-${{ github.ref }}`，开 `cancel-in-progress`——新 push 取消同一 ref 的旧 run，一次 run 内的矩阵实例互不干扰。组名不能只按 ref 写在矩阵 job 上，否则同一次 run 的两个实例会落进同一组、互相取消（见 §9）。
- `build` job：`fail-fast: false`，一块板失败不影响另一块。
- 两个 job 都用 `runs-on: ubuntu-24.04`，不用 `ubuntu-latest`（会随镜像推进漂移）。

### 5.4 未使用的输入与字段

| 位置 | 字段 | 现状 |
| --- | --- | --- |
| `build.yaml` | `channel`、`package` | workflow 不读取 |

`workflow_dispatch` 的 `version` 与 `allow-overwrite` 现在由 `publish` 读取。`channel` 与 `package` 仍是打包发布路径留下的，删除不影响当前流水线；是否清理由后续决定。

## 6. 流水线

### 6.1 `matrix` job

1. `Checkout`：本仓，`persist-credentials: false`。
2. `Fetch build matrix`：`profile` 取 `release`（`workflow_dispatch`）或 `dev`（其余事件），用 `yq` 过滤 `build.yaml`，拼成 `{"include":[…]}` 写入 `build_matrix` 输出并回显；结果为空时发 `::notice` 并写 `has_valid_build_matrix=false`。

### 6.2 `build` job（10 步）

1. `Checkout config`：本仓，`persist-credentials: false`。
2. `Mint GitHub App token`：`actions/create-github-app-token` v3，`client-id` 与 `private-key` 取仓库 secret，`owner: elisionIO`、`repositories: elide`、`permission-contents: read`。
3. `Checkout elide`：`elisionIO/elide`，`ref` 取 `workflow_dispatch` 的 `elide-ref`、缺省 `main`，`path: elide`，`token` 用上一步的输出，`persist-credentials: false`。
4. `Set up Python`：`python-version` 钉 `3.12`。
5. `Cache Zephyr SDK`：缓存 `${{ runner.temp }}/zephyr-sdk-1.0.1`，key `zephyr-sdk-1.0.1-linux-x86_64`；`cache-hit` 输出供下一步判断。
6. `Cache west workspace`：缓存 `.west`、`zephyr`、`modules`，key 以 `elide/west.yml` 的哈希为后缀。
7. `Set up toolchain and workspace`：缓存未命中时在子 shell 里下载两个归档与 `sha256.sum`、逐个核对 sha256、各自解压后把工具链移到 `<sdk>/gnu/arm-zephyr-eabi`（不假设归档顶层布局）；随后 `pip install west==1.5.0`、写 `ZEPHYR_SDK_INSTALL_DIR`、`.west` 不存在时 `west init -l elide`、`west update`、`west packages pip --install --ignore-venv-check`，最后 `pip install protobuf==5.29.6 grpcio-tools==1.68.0 grpcio==1.86.0`（放最后以免被上一步覆盖）。
8. `West build`：`west build -b <board> -s elide -d build-<artifact-name> -- -DBOARD_ROOT=$GITHUB_WORKSPACE -DELIDE_PROFILE=<profile> -Dnanopb_PROTOC_PATH=$GITHUB_WORKSPACE/modules/lib/nanopb/generator/protoc -DCMAKE_EXPORT_COMPILE_COMMANDS=ON`。
9. `Collect firmware`：把 `build-<artifact-name>/zephyr/zephyr.uf2` 复制成 `<artifact-name>.uf2`，两块板的固件在 Release 里不会同名。
10. `Upload firmware`：`actions/upload-artifact` v7，`name` 与 `path` 都用 `<artifact-name>`，`if-no-files-found: error`，`overwrite: true`（重跑同一 job 不会因同名 artifact 冲突）。

只上传 `<artifact-name>.uf2` 这一个文件；`build-<artifact-name>/` 里的其余产物留在 runner 上。板级 defconfig 没有设 `CONFIG_KERNEL_BIN_NAME`，所以镜像名固定是 `zephyr.uf2`。`west packages pip --install` 是 Zephyr 提供的 west 扩展命令，只能在已初始化的 workspace 里运行；不在 venv 里（`sys.prefix == sys.base_prefix`）会直接 `die`，所以 CI 里加 `--ignore-venv-check`（该 flag 的 help 写明是给没有 venv 的 CI 环境用的）。

### 6.3 `publish` job（2 步）

`needs: build`，`if: github.event_name == 'workflow_dispatch'`，`runs-on: ubuntu-24.04`，job 级 `permissions: contents: write`。

1. `Download firmware`：`actions/download-artifact` v8，`path: firmware`、`pattern: '*'`、`merge-multiple: true`，把两个 artifact 的 `.uf2` 平铺进同一个目录。
2. `Create prerelease`：`gh release create v<version> firmware/*.uf2 --repo "$GITHUB_REPOSITORY" --target "$GITHUB_SHA" --prerelease --title v<version> --notes "Elide ref: <elide-ref>"`。先查 Release 与 tag 是否存在：任一存在且 `allow-overwrite` 为假就 `::error::` 失败；为真时删掉 Release（`gh release delete --cleanup-tag`）或删掉孤立 tag（`gh api -X DELETE …/git/refs/tags/<tag>`）再重建。`version`、`elide-ref`、`allow-overwrite` 都经 `env` 传进 shell，不直接插进命令行。

### 6.4 版本锁定

| 对象 | 锁定值 | 依据 |
| --- | --- | --- |
| runner 镜像 | `ubuntu-24.04` | 不用会漂移的 `ubuntu-latest` |
| Python | `3.12`（`actions/setup-python` v7） | 钉 minor，补丁号漂移不影响构建产物 |
| `west` | `1.5.0` | 本地 venv 实测；PyPI 最新即 1.5.0 |
| `protobuf` | `5.29.6` | 本地 venv 实测 |
| `grpcio-tools` | `1.68.0` | 本地 venv 实测；它要求 `protobuf>=5.26.1,<6.0dev` |
| `grpcio` | `1.86.0` | 本地 venv 实测；`grpcio-tools 1.68.0` 只要求 `>=1.68.0` |
| Zephyr | `41d10b59730406bbab4ca9f1fbbe9e96aafb4966` | `elide/west.yml` |
| nanopb | `0f6d088e777a33dd7b54297f137ef10d745c5da8` | Zephyr manifest（经 `elide/west.yml` 的 name-allowlist） |
| Zephyr SDK | `1.0.1` + 官方 `sha256.sum` | 资产直链下载后校验 |
| actions | 六个 action 固定到 commit SHA | 见 §7 |
| elide | 默认 `main`，`elide-ref` 可指定 SHA 或 tag | 发版时建议填具体 SHA 或 tag |
| `yq` | runner 预装 4.54.3 | 读 `build.yaml` 生成矩阵 |

不钉 `grpcio-tools` 的后果：PyPI 最新 1.86.0 要求 `protobuf>=7.35.1,<8.0.0`，`pip install grpcio-tools` 会连带把 `protobuf` 升到 7.x——本地从未验证过这个组合，而 pin 住的 Zephyr requirements 并不约束 `protobuf`，只有这里的显式钉版能挡住它。

### 6.5 保留的目录维护脚本

`scripts/catalog.py` 与 `scripts/test_catalog.py` 留在仓库里，只用标准库，负责 `releases.json` 与 `firmware/*.app.uf2` 的写入与自检。当前没有 workflow 调用它们；打包器与目录发布的归属确定后，再决定接回 CI 还是移走。

## 7. 凭据与权限

- 仓库 secret：`EIO_APP_CLIENT_ID`、`EIO_APP_PRIVATE_KEY`，来自装在 `elisionIO/elide` 上的 GitHub App（Contents: Read）。App 只用于签发检出 elide 的只读 token。
- workflow `permissions: contents: read`；`publish` job 级 `contents: write`，只用来建 Release 与 tag。仓库的 workflow 默认权限是 `read`，job 级声明会覆盖默认值。
- 不引入签名密钥。
- action 固定到 commit SHA：checkout `3d3c42e5aac5ba805825da76410c181273ba90b1`（v7）、create-github-app-token `f418cff399f7aef4c2f0ad47e25ca7a6abbdd6fc`（v3）、setup-python `6d4fd22b20465ccc0f7354476588e8df7c9ca0e0`（v7）、cache `55cc8345863c7cc4c66a329aec7e433d2d1c52a9`（v6）。checkout、cache、setup-python 已升到 node24 运行时的大版本；旧的 v4/v5 是 node20，runner 会提示弃用。upload-artifact `cf430e030ddbb5b0abf93d22962f4752f3646cd9`（v7）与 download-artifact `9000827ccba6bdab643e8b6fd33ac0654aef8333`（v8）同样是 node24。

## 8. 失败处理

- 矩阵为空 → `has_valid_build_matrix=false`，`build` 不跑，workflow 不红。
- SDK 缓存未命中 → 重新下载并按 `sha256.sum` 校验；sha256 不匹配则步骤失败。
- App token 签发失败（secret 缺失、App 未装到 elide、权限不足）→ job 失败。
- 编译失败 → 该板 job 失败；`fail-fast: false` 让另一块板跑完。
- 找不到 `zephyr.uf2` → `Collect firmware` 的 `cp` 失败；上传步骤另有 `if-no-files-found: error` 兜底。
- `publish`：同 tag 的 Release 或 tag 已存在且 `allow-overwrite` 为假 → 步骤失败并打 `::error::`；为真时先删 Release 与 tag 再重建。
- `build` 任一实例失败 → `publish` 因 `needs` 被跳过，不会发 Release。

## 9. 验收

- 已做（本地）：`yaml.safe_load` 解析 workflow，确认三个 job、步骤数 2 / 10 / 2；五个 `run` 块逐个 `bash -n` 通过；`python scripts/test_catalog.py` 7 个用例通过。
- 已在真实 runner 上跑过两次（`9797e71` 与 `fd0c9ed` 的 push）：`matrix` job 成功；两个 `build` job 每次只有一个能跑，另一个被取消，原因是 job 级 concurrency 让两个矩阵实例共用一组；能跑的那个分别在 `Checkout elide`（缺 token）与 `Mint GitHub App token`（`client-id` 为空）失败。
- 已在真实 runner 上跑通一次（run #4，`a8aa9aa` 的 push）：两个板都编译成功并写出 `zephyr.uf2`，SDK 与 west 缓存已保存。
- 未做：artifact 上传、prerelease 发布、`allow-overwrite` 的删除重建路径都没有在真实 runner 上跑过；`workflow_dispatch` 的 release profile 也没有实跑过。
- 实跑后要确认：PR 路径两个板都编译成功并各有一个 artifact；`workflow_dispatch` 走 release profile 并发出 prerelease `v<version>`，两个 `.uf2` 都在资产里；同 version 重跑且 `allow-overwrite` 为假时失败、为真时重建；`elide-ref` 指定 SHA 或 tag 时检出的是该 ref。

## 10. 文档与仓库改动

- `AGENTS.md` 的「CI」一节：文件职责、触发方式、secret 前提。
- `README.md` 的「Continuous integration」一节：触发方式与 profile、App token 前提。

## 11. 后续（不在本轮）

- 打包器与 OTA 目录发布的归属；确定后决定 `scripts/catalog.py` 接回 CI 还是移走。
- prerelease 的说明只有一行 elide ref，是否改成自动生成 changelog 未定。
- `version` 不做格式校验，手填错会直接建出形状奇怪的 tag。
- 清理 §5.4 的未使用输入与字段。
- 隐藏 checkout 打印的 commit SHA：需要换掉 `actions/checkout`，自己 clone 并把输出重定向。
- fork PR 的处理方式：跳过整条流水线，或给一条不依赖 secret 的只读路径。
- 签名策略、release-please、固件自报版本注入：维持不做。
