# 固件 Action 编译 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在 elide-keyboard-config 里维护一条只编译的 GitHub Actions 流水线：按事件选 profile，从 `build.yaml` 读矩阵，用 GitHub App 安装 token 只读检出 elide，在 ubuntu-24.04 runner 上装 Zephyr SDK 1.0.1 与 west，逐个板目标 `west build`。不打包、不发布。

**Architecture:** 两个 job。`matrix` 用 yq 读 `build.yaml` 生成矩阵；`build` 按矩阵逐条编译，共 8 步，工具链与 west 工作区走缓存，编译结果不上传。

**Tech Stack:** GitHub Actions、yq、Zephyr SDK 1.0.1、west 1.5.0、nanopb（protobuf 5.29.6 / grpcio-tools 1.68.0 / grpcio 1.86.0）、Python 3.12。

规格：`docs/superpowers/specs/2026-12-10-firmware-build-actions-design.md`。

**状态：** Task 1–3 的产物已推送（`fd0c9ed`）；Task 4 已实跑两次，都因凭据缺失失败，并暴露出 job 级 concurrency 让两个矩阵实例互相取消，现已改为 workflow 级；GitHub App 与两个 secret 还没建。

## Global Constraints

- 仓库只放板级数据与 CI 编排，不放应用逻辑；不改 elide / elide-link。
- 编译不依赖任何打包或目录工具；CI 不写 `releases` 分支、不建 Release 与 tag、不上传 artifact。
- 版本锁定（规格 §6.3）：`ubuntu-24.04`、Python `3.12`、`west==1.5.0`、`protobuf==5.29.6`、`grpcio-tools==1.68.0`、`grpcio==1.86.0`、Zephyr SDK 1.0.1、四个 action 固定到 commit SHA。
- `scripts/catalog.py` 与 `scripts/test_catalog.py` 保留在仓库里，CI 不调用。
- GitHub App 与 `EIO_APP_CLIENT_ID` / `EIO_APP_PRIVATE_KEY` 由维护者在 GitHub 上手动完成，CI 只假设它们已就绪。
- 改动先给产品负责人审阅，未经同意不提交、不推送。

---

### Task 1: 构建矩阵

**Files:**
- Modify: `build.yaml`

**Interfaces:**
- Produces: `include[]` 的 `board`、`profile`、`artifact-name`，供 `matrix` job 的 yq 表达式过滤。`channel` 与 `package` 当前不被 workflow 读取。

- [ ] **Step 1: 写 `build.yaml`**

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

- [ ] **Step 2: 校验过滤表达式**

```bash
profile=dev yq -oj -I0 '[.include[] | select(.profile == strenv(profile))]' build.yaml
profile=release yq -oj -I0 '[.include[] | select(.profile == strenv(profile))]' build.yaml
```

Expected: dev 两条、release 两条。本机没有 `yq` 时在 runner 上验。

- [ ] **Step 3: 经产品负责人同意后提交**

```bash
git add build.yaml
git commit -m "ci: build elide firmware for both boards"
```

### Task 2: 编译流水线

**Files:**
- Modify: `.github/workflows/build.yml`

**Interfaces:**
- Consumes: `build.yaml` 的 `board`、`profile`、`artifact-name`。
- Produces: `matrix` job 的 `build_matrix` 与 `has_valid_build_matrix` 输出；`build` job 在 runner 上留下 `build-<artifact-name>/`（不上传）。

- [ ] **Step 1: 写 workflow**

```yaml
name: Build firmware

on:
  pull_request:
  push:
    branches: [main]
  workflow_dispatch:
    inputs:
      version:
        description: Release version, MAJOR.MINOR.PATCH
        required: true
        type: string
      elide-ref:
        description: elide ref to build; default main, pin a SHA or tag for releases
        required: false
        default: main
        type: string
      allow-overwrite:
        description: Replace an existing release with the same version
        required: false
        default: false
        type: boolean

concurrency:
  group: ${{ github.workflow }}-${{ github.ref }}
  cancel-in-progress: true

permissions:
  contents: read

jobs:
  matrix:
    name: Fetch build matrix
    runs-on: ubuntu-24.04
    outputs:
      build_matrix: ${{ steps.fetch.outputs.build_matrix }}
      has_valid_build_matrix: ${{ steps.fetch.outputs.has_valid_build_matrix }}
    steps:
      - name: Checkout
        uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7
        with:
          persist-credentials: false
      - name: Fetch build matrix
        id: fetch
        env:
          profile: ${{ github.event_name == 'workflow_dispatch' && 'release' || 'dev' }}
        run: |
          set -euo pipefail
          entries=$(yq -oj -I0 '[.include[] | select(.profile == strenv(profile))]' build.yaml)
          matrix_content='{"include":'"$entries"'}'
          if printf '%s' "$matrix_content" | grep -qE '"include":[[:space:]]*\[\]'; then
            echo "::notice file=build.yaml,title=Empty build matrix::build.yaml has no entry with profile=$profile"
            echo "has_valid_build_matrix=false" >> "$GITHUB_OUTPUT"
          else
            echo "build_matrix=$matrix_content" >> "$GITHUB_OUTPUT"
            echo "has_valid_build_matrix=true" >> "$GITHUB_OUTPUT"
            echo "$matrix_content"
          fi

  build:
    name: Build ${{ matrix.artifact-name }}
    needs: matrix
    if: needs.matrix.outputs.has_valid_build_matrix == 'true'
    runs-on: ubuntu-24.04
    strategy:
      fail-fast: false
      matrix: ${{ fromJson(needs.matrix.outputs.build_matrix) }}
    steps:
      - name: Checkout config
        uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7
        with:
          persist-credentials: false

      - name: Mint GitHub App token
        id: app-token
        uses: actions/create-github-app-token@f418cff399f7aef4c2f0ad47e25ca7a6abbdd6fc # v3
        with:
          client-id: ${{ secrets.EIO_APP_CLIENT_ID }}
          private-key: ${{ secrets.EIO_APP_PRIVATE_KEY }}
          owner: elisionIO
          repositories: elide
          permission-contents: read

      - name: Checkout elide
        uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7
        with:
          repository: elisionIO/elide
          ref: ${{ inputs['elide-ref'] || 'main' }}
          path: elide
          token: ${{ steps.app-token.outputs.token }}
          persist-credentials: false

      - name: Set up Python
        uses: actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0 # v7
        with:
          python-version: "3.12"

      - name: Cache Zephyr SDK
        id: sdk
        uses: actions/cache@55cc8345863c7cc4c66a329aec7e433d2d1c52a9 # v6
        with:
          path: ${{ runner.temp }}/zephyr-sdk-1.0.1
          key: zephyr-sdk-1.0.1-linux-x86_64

      - name: Cache west workspace
        uses: actions/cache@55cc8345863c7cc4c66a329aec7e433d2d1c52a9 # v6
        with:
          path: |
            .west
            zephyr
            modules
          key: west-${{ hashFiles('elide/west.yml') }}

      - name: Set up toolchain and workspace
        run: |
          set -euo pipefail
          if [ "${{ steps.sdk.outputs.cache-hit }}" != 'true' ]; then
            (
            set -euo pipefail
            base=https://github.com/zephyrproject-rtos/sdk-ng/releases/download/v1.0.1
            sdk="$RUNNER_TEMP/zephyr-sdk-1.0.1"
            work="$RUNNER_TEMP/sdk-work"
            rm -rf "$work"
            mkdir -p "$work/sdk" "$work/tc"
            cd "$work"
            curl -fsSLO "$base/zephyr-sdk-1.0.1_linux-x86_64_minimal.tar.xz"
            curl -fsSLO "$base/toolchain_gnu_linux-x86_64_arm-zephyr-eabi.tar.xz"
            curl -fsSLO "$base/sha256.sum"
            for name in zephyr-sdk-1.0.1_linux-x86_64_minimal.tar.xz toolchain_gnu_linux-x86_64_arm-zephyr-eabi.tar.xz; do
              expected=$(awk -v n="$name" 'substr($2, length($2) - length(n) + 1) == n { print $1; exit }' sha256.sum)
              actual=$(sha256sum "$name" | cut -d' ' -f1)
              if [ -z "$expected" ] || [ "$expected" != "$actual" ]; then
                echo "sha256 mismatch for $name: expected $expected, got $actual" >&2
                exit 1
              fi
              echo "$name sha256 ok"
            done
            tar -xJf zephyr-sdk-1.0.1_linux-x86_64_minimal.tar.xz -C "$work/sdk"
            tar -xJf toolchain_gnu_linux-x86_64_arm-zephyr-eabi.tar.xz -C "$work/tc"
            zdir=$(find "$work/sdk" -type d -path '*/cmake/zephyr' -print -quit)
            test -n "$zdir"
            sdk_root=$(dirname "$(dirname "$zdir")")
            rm -rf "$sdk"
            mv "$sdk_root" "$sdk"
            tc=$(find "$work/tc" -type d -name arm-zephyr-eabi -print -quit)
            test -n "$tc"
            mkdir -p "$sdk/gnu"
            rm -rf "$sdk/gnu/arm-zephyr-eabi"
            mv "$tc" "$sdk/gnu/arm-zephyr-eabi"
            )
          fi
          pip install west==1.5.0
          echo "ZEPHYR_SDK_INSTALL_DIR=$RUNNER_TEMP/zephyr-sdk-1.0.1" >> "$GITHUB_ENV"
          if [ ! -d .west ]; then
            west init -l elide
          fi
          west update
          west packages pip --install --ignore-venv-check
          pip install protobuf==5.29.6 grpcio-tools==1.68.0 grpcio==1.86.0

      - name: West build
        run: |
          set -euo pipefail
          west build -b "${{ matrix.board }}" -s elide -d "build-${{ matrix.artifact-name }}" -- \
            -DBOARD_ROOT="$GITHUB_WORKSPACE" \
            -DELIDE_PROFILE="${{ matrix.profile }}" \
            -Dnanopb_PROTOC_PATH="$GITHUB_WORKSPACE/modules/lib/nanopb/generator/protoc" \
            -DCMAKE_EXPORT_COMPILE_COMMANDS=ON
```

- [ ] **Step 2: 校验 YAML 与 run 块语法**

```bash
python - <<PY
import pathlib
import yaml

data = yaml.safe_load(pathlib.Path(".github/workflows/build.yml").read_text(encoding="utf-8"))
print(list(data["jobs"]))
print([len(job["steps"]) for job in data["jobs"].values()])
PY
```

Expected: 两个 job 名 `matrix` 与 `build`，步骤数 2 与 8。再把每个 `run` 块单独喂给 `bash -n`（先把 `${{ … }}` 替换成占位符），Expected: 全部通过。

- [ ] **Step 3: 经产品负责人同意后提交**

```bash
git add .github/workflows/build.yml
git commit -m "ci: compile elide firmware with a read-only app token"
```

### Task 3: 仓库文档

**Files:**
- Modify: `AGENTS.md`（「CI」一节）
- Modify: `README.md`（「Continuous integration」一节）

**Interfaces:**
- Consumes: Task 1–2 的触发方式、profile 选择与 secret 前提。
- Produces: 无代码接口；只给人看。

- [ ] **Step 1: `AGENTS.md` 的「CI」一节**

```markdown
## CI

`.github/workflows/build.yml` 只编译 elide 固件，不发布任何产物：

| 文件 | 职责 |
| --- | --- |
| `build.yaml` | 构建矩阵：板、profile、artifact 名 |
| `.github/workflows/build.yml` | `matrix` 按事件选 profile 读矩阵；`build` 逐条编译 |
| `scripts/catalog.py` | 维护 `releases.json` 与 `firmware/`（包策略固定 `open`），只用标准库；当前没有 workflow 调用它 |
| `scripts/test_catalog.py` | `catalog.py` 的本地回归测试，`python scripts/test_catalog.py` |

触发方式：`pull_request` 与 `push` 到 `main` 编 dev profile，`workflow_dispatch` 编 release profile。

前提：仓库 secret 里有 `EIO_APP_CLIENT_ID` 与 `EIO_APP_PRIVATE_KEY`（GitHub App，装在 `elisionIO/elide` 上，Contents: Read），`build` 用它签发的只读 token 检出 elide。

本仓仍然是板级数据仓库：上面这几个文件是 CI 编排与目录维护，不放应用逻辑。
```

- [ ] **Step 2: `README.md` 的「Continuous integration」一节**

```markdown
## Continuous integration

`.github/workflows/build.yml` compiles Elide for both boards. It does not publish artifacts.

| Trigger | Profile |
| --- | --- |
| Pull request | dev |
| Push to `main` | dev |
| Manual `workflow_dispatch` | release |

Run a build from the Actions tab: open the workflow, choose **Run workflow**, fill in `version`
(`MAJOR.MINOR.PATCH`) and optionally `elide-ref` (default `main`; pin a SHA or tag to build a fixed
Elide revision). The `version` and `allow-overwrite` inputs are not used by the build.

The `build` job checks out `elisionIO/elide` with a read-only GitHub App installation token, so the
repository secrets `EIO_APP_CLIENT_ID` and `EIO_APP_PRIVATE_KEY` must exist.
```

- [ ] **Step 3: 经产品负责人同意后提交**

```bash
git add AGENTS.md README.md
git commit -m "docs: describe the compile-only firmware CI"
```

### Task 4: 首次运行与验收

**Files:**
- 无文件改动；只跑命令与看 CI。

**Interfaces:**
- Consumes: Task 1–3 的产物，以及维护者手动完成的 GitHub App 与两个 secret。
- Produces: 验收结论。

- [ ] **Step 1: 跑回归测试**

Run: `python scripts/test_catalog.py`
Expected: `Ran 7 tests ... OK`

- [ ] **Step 2: 在 GitHub 上完成前置条件**

建 GitHub App，装到 `elisionIO/elide`（Contents: Read）；把 client id 与 private key 存成仓库 Actions secret `EIO_APP_CLIENT_ID` 与 `EIO_APP_PRIVATE_KEY`。

- [ ] **Step 3: 开一个同仓 PR，触发 dev 路径**

Expected: `matrix` → `build`（两个板）全绿；没有 artifact、没有 Release、没有 `releases` 分支写入。

- [ ] **Step 4: 合并到 `main`，确认 push 路径**

Expected: 仍走 dev profile，两个板全绿。

- [ ] **Step 5: 手动触发一次 release 路径**

Actions → Run workflow，填 `version`（`MAJOR.MINOR.PATCH`），`elide-ref` 建议填具体 SHA 或 tag。Expected: 走 release profile，检出的是 `elide-ref` 指定的 ref；`version` 与 `allow-overwrite` 不影响构建。

- [ ] **Step 6: 确认缓存**

Expected: 第二次运行 `Cache Zephyr SDK` 命中（`cache-hit` 为 `true`），`Set up toolchain and workspace` 跳过下载与校验。
