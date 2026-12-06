# ruleset-builder

## 这是什么
一个 CI 驱动的规则集**编译器 + 分发仓库**：手工维护的规则清单（`mihomo/` 下 YAML、`singbox/rules/` 下 JSON）由 GitHub Actions 用固定内核编译成 `.mrs` / `.srs`，再 push 到孤儿分支 `rules` 供客户端拉取；无需编译的 `.mrs` / `.srs` 位于 `manual-rules/`，由独立 workflow 同步到 `rules/manual/`。真正的产物是那个 `rules` 分支，不是源码树。入口是 5 个 workflow：`build-mihomo.yml`、`build-singbox.yml`（编译+发布）、`publish-manual-rules.yml`（手工成品发布）、`update-kernel.yml`（内核同步）、`validate.yml`（只读校验），另有复合 action 与三个脚本（没有应用代码）。

## 技术栈
- YAML：mihomo rule-provider 源（`behavior` + `payload`），用 `python3` + `pyyaml` 校验
- JSON：sing-box 规则集源，`{"version": 5, "rules": [...]}`
- GitHub Actions（ubuntu-latest）：`actions/checkout@v4`、`upload-artifact@v4`、`download-artifact@v4`、本地复合 action `.github/actions/publish-rules`
- 固定内核：Release tag `kernel-v1` 上的**固定名资产** `mihomo-linux-amd64` / `sing-box-linux-amd64`，由 `update-kernel.yml` 每周从上游自动刷新，当前生效版本记在 Release 内的 `kernel-manifest.json`（含 SHA256）
- 依赖：只有 `requirements.txt`（pyyaml），无 package.json / 包管理器；`scripts/` 下是纯 bash + python3
- 测试：没有单测框架，等价物是 `validate.yml`（lint + 语义 + 契约）、`scripts/validate_rules.py` 与 `scripts/validate_manual_rules.py`

## 常用命令
- 安装依赖：`pip install -r requirements.txt`
- 校验规则（本地，退出码 1 = 有 error）：`python3 scripts/validate_rules.py -v`
- 校验手工成品：`python3 scripts/validate_manual_rules.py -v`
- 校验 workflow：`actionlint .github/workflows/*.yml`（装 shellcheck 时会连带检查 run 脚本；CI 用 1.7.12 固定版本 + SHA256）
- 单独取内核（不上传，产物落 `dist/`）：`bash scripts/fetch-kernel.sh mihomo` / `sing-box`
- 构建：无本地构建脚本，直接调内核二进制
  - mihomo：`./mihomo-bin convert-ruleset <behavior> <fmt> <input> output/<name>.mrs`（`fmt` 为 `yaml` 或 `txt`，`behavior` 为 `domain` 或 `ipcidr`）
  - sing-box：`./sing-box rule-set compile -o output/<name>.srs <input.json>`
- 交付：在特性分支上 `git add … && git commit -m … && git push` 后创建 PR；PR 只运行 `Validate`（不会编译或发布产物）。
- 发布：PR 合并到 `main` 后才由构建 workflow 编译，并由 CI 把产物 push 到 `rules` 分支；也可在 Actions 手动 "Run workflow"（只有 `refs/heads/main` 会发布，特性分支仅编译测试）。
  - 内核升级：不手工。Actions → "Update Kernel" → Run workflow（可指定 kernel / `force`），或等周一 UTC 02:00；跨 minor / major 默认被定时任务挡住，需手动 dispatch + `force`
  - 校验流水线：Actions → "Validate" → Run workflow（会连带跑契约与 URL 可达性检查）

## 改动流程（用户明确要求）
**每次改完代码，在 commit / push 之前先告诉用户 `README.md` 要不要更新、具体改哪几行、改成什么，
等用户确认后再提交。** README 里的部署方式、配置项、API 端点、可靠性行为都可能随改动过期。

同理，`AGENTS.md` 本身记录的环境事实（部署方式、凭据状态、已知坑）如果被改动影响，也要一并更新。

非 trivial 改动同时遵循下方“GitHub 交付流程”：Issue → 短生命周期分支 → Draft PR → `Validate` 检查 → Review → 用户明确确认合并。规则产物仍只在合并到 `main` 后由构建 workflow 发布到 `rules` 分支，不在 PR 阶段写入；手工 dispatch 特性分支只编译测试，发布步骤要求 `github.ref == refs/heads/main`。

## 部署与 CI
5 个 workflow + 1 个复合 action + 3 个脚本。三个写 `rules` 的 workflow 共用 concurrency group `push-to-rules`（`cancel-in-progress: false`，串行）；`update-kernel.yml` 用独立的 `update-kernel` 组（否则会被自己触发的构建堵住）；`validate.yml` 用 `validate-<ref>` 且 `cancel-in-progress: true`。

- `.github/workflows/build-mihomo.yml`（name "Build mihomo Ruleset"）：`push` 到 main 且改动 `mihomo/**/*.yaml|txt`；`schedule 0 3 * * 1`；`workflow_dispatch`（`behavior`=all/domain/ipcidr、`build_all`）。job `detect`（`fetch-depth: 0`，用 `github.event.before..HEAD` 全区间 diff 算 behavior 矩阵，base commit 不可用时全量）→ `build`（矩阵：下载内核 + SHA256 校验 + 语法校验 + 编译，上传 `mrs-<behavior>`）→ `commit`（`if: needs.build.result == 'success'`，不合并 artifact 并检测跨 behavior 同名产物，调 `publish-rules` 发布）。权限按 job 最小化：detect/build `contents: read`，commit `contents: write`。commit job 额外要求 `github.ref == refs/heads/main`，避免手工 dispatch 特性分支时发布未合并产物。
- `.github/workflows/build-singbox.yml`（name "Build sing-box Ruleset"）：`push` 到 main 且改动 `singbox/**/*.json`；`schedule 10 3 * * 1`（错峰）；`workflow_dispatch`（`files` / `build_all`）；单 job `build` 内完成选择目标 → 下载内核 + SHA256 → 校验 → 编译 → 调 `publish-rules` 发布。`contents: write`。发布步骤要求 `github.ref == refs/heads/main`，特性分支只能编译测试。
- `.github/actions/publish-rules/action.yml`（复合 action，入参 `dir` / `source-dir` / `source-patterns` / `ext` / `artifact-dir` / `message` / `token`）：自己 `git clone --depth 1`（或初始化）`rules` 分支 → 拷产物 → 同步 `rules-README.md` 为分支 README → 按源文件集合删孤儿（keep 清单豁免）→ 缺产物只 warning → `git add -A` + commit → push 失败时 rebase 重试 3 次。
- `.github/workflows/update-kernel.yml`（name "Update Kernel"）：`schedule 0 2 * * 1` + `workflow_dispatch`（`kernel`、`force`）。job `prepare`（读 manifest，缺失视为无基线；生成 matrix）→ `fetch`（矩阵 `mihomo`/`sing-box`，`fail-fast: false`：版本比对 + 同 minor 闸门 → `scripts/fetch-kernel.sh <name> --upload` → 写 `results/<name>.json` 并上传 artifact `kernel-result-<name>`；因为是矩阵，结果只能靠 artifact 汇总，不能用 job outputs）→ `publish`（合并结果、写 manifest、重渲染 Release 描述、按需 `gh workflow run`、step summary）。
- `.github/workflows/publish-manual-rules.yml`（name "Publish Manual Rulesets"）：`push` 到 main 且改动 `manual-rules/**`（或发布 action / README）/ dispatch。先跑 `scripts/validate_manual_rules.py`，再分别调用 `publish-rules` 同步 `manual/mihomo` / `manual/singbox`；仅 `refs/heads/main` 发布，`allow-empty` 让删除最后一个成品时也能清理孤儿。
- `.github/workflows/validate.yml`（name "Validate"）：`pull_request` / push 到 main（`mihomo/**`、`singbox/**`、`manual-rules/**`、`rules-README.md`、`.github/**`、`scripts/**`）/ `schedule 0 4 * * *` / dispatch，全程 `contents: read`。job：`lint-workflows`（actionlint 固定版本 + 全 YAML/JSON 可解析）→ `validate-rules`（语义校验 + 手工成品格式/大小/魔数校验）→ `contract`（仅定时/手动：自动源 ↔ `rules` 产物双向比对、`manual-rules` ↔ `rules/manual` 双向比对 + 每个产物 raw URL 必须 200）。
- 产物去处：孤儿分支 `rules` 上的 `mihomo/*.mrs`、`singbox/*.srs`（自动编译）和 `manual/mihomo/*.mrs`、`manual/singbox/*.srs`（手工成品）；分支 `README.md` 每次发布都会从 `rules-README.md` 同步。没有规则集 Release，唯一的 Release 是放内核的 `kernel-v1`。
- **产物可追溯**：`publish-rules` 每次发布把源 commit SHA（`GITHUB_SHA`）追加进提交信息（形如 `chore: update mihomo rulesets [skip ci] (src bd4e31e)`），并维护 rules 分支根目录的 `source-manifest.json`（`{mihomo|singbox: {source_sha, updated_at}}`，两侧独立、谁发布谁更新自己那一项）。反查"某次产物对应哪个 main 版本"看这两处。

## 改这个项目时的坑
- **发布只在 main 上构建成功时发生**：`build-mihomo.yml` 的 `commit` job 要求 `needs.build.result == 'success'` 且 `github.ref == refs/heads/main`；`build-singbox.yml` 的发布步骤同样要求 main。别改回 `always()` 或移除分支门禁——矩阵里一条腿失败、或手工 dispatch 特性分支时都可能把未合并/半新半旧的产物推上去。
- **commit job 里必须先 checkout 再 download-artifact**：`actions/checkout@v4` 默认 `clean: true`（`git clean -ffdx`），顺序反了会把已下载的 `artifacts/` 清掉。曾导致"run 绿灯但什么都没发"（`find: 'artifacts': No such file or directory` → 旧逻辑静默 exit 0）。现在 `publish-rules` 找不到产物目录/产物会 `::error::` 红灯。
- **矩阵 job 之间传数据只能靠 artifact**：`update-kernel.yml` 里 `fetch` 是矩阵，GitHub 不支持把多个矩阵腿的 outputs 聚合给下游；所以每条腿写 `results/<name>.json` 上传，`publish` 用 `download-artifact pattern: kernel-result-*` 汇总。想加字段就改两边一起改。
- **孤儿产物会被自动清理**：`publish-rules` 会把 `rules` 分支上"没有同名源文件"的产物删掉（`mihomo/domain|ipcidr/*.yaml|txt` → `mihomo/<name>.mrs`，`singbox/rules/*.json` → `singbox/<name>.srs`，`manual-rules/{mihomo,singbox}/*.{mrs,srs}` → `manual/{mihomo,singbox}/<name>.*`）。自动构建的例外写进 `.github/keep-rulesets.txt`（每行一个名字，`#` 注释，对自动两侧同时生效）。手工发布显式传 `honor-keep-list: false`，不继承自动构建的 keep 豁免。自动源文件集合解析为空时只报错不删；手工目录通过 `allow-empty: true` 允许空集合并清理最后一个成品。删除靠 `git add -A <dir>/` 记录。
- **手工成品不能放进自动目录**：`manual-rules/` 发布到 `rules/manual/`，与 `mihomo/` / `singbox/` 自动产物完全隔离。不要为了兼容旧 URL 把手工 `.mrs` / `.srs` 塞进自动目录或用 keep 清单绕过覆盖，同目录同名仍会被下一次构建覆盖。
- **手工成品只做发布级校验**：`validate_manual_rules.py` 检查 `.mrs` 的 zstd 魔数、`.srs` 的 `SRS` 魔数、非空、95 MiB 上限、文件名安全性和大小写冲突；不解析规则语义。来源、版本和 SHA256 由 PR 描述或制品清单记录。
- **跨 behavior 同名产物直接失败**：`mihomo/domain/x.yaml` 与 `mihomo/ipcidr/x.yaml` 都会产出 `x.mrs`。现在 `commit` job 会检测并 `::error::` 退出（不再静默覆盖），`validate_rules.py` 也会报 error。
- **`v2fly-google.srs` 是特例**：main 的 git 历史里从未有过 `singbox/rules/v2fly-google.json`（早期手工上传），所以写在 keep 清单里保留。同类遗留不要靠"再手工传一次"绕过清理。
- **内核资产原地覆盖、不可回溯**：`gh release upload --clobber` 会替换固定名资产，旧二进制不在 Release 里留档（只存在于上游）。回滚要重新从上游下载旧版覆盖并同步 manifest；追溯靠 `kernel-manifest.json` 的 SHA256。
- **上游资产命名是硬约定**：mihomo 取 `mihomo-linux-amd64-v1-<tag>.gz`（GOAMD64 v1，避免 v2/v3 在部分 runner 上 SIGILL），sing-box 取 `sing-box-<ver>-linux-amd64.tar.gz`（默认变体，不是 `-glibc`/`-musl`）。命名变更时脚本 `::error::` 退出且不覆盖内核，先人工确认再改 `scripts/fetch-kernel.sh` 的 `asset_name`。
- **sing-box tar 里还有 `libcronet.so`**：不是 `DT_NEEDED`（1.14.4 实测 NEEDED 只有 `libdl/libpthread/libc`），只在 cronet 传输时 dlopen，所以只分发单文件二进制可行。`fetch-kernel.sh` 的 verify/canary 刻意把单文件拷进干净临时目录，就是为了持续验证"只有单文件时也能跑"。
- **`kernel-v1` 的 Release 描述是自动生成的**：`publish` 每次都按 manifest 整体重渲染（`gh release edit --notes-file`，顶部有自动生成标记）。手工改会被下次运行冲掉，要改就改模板。
- **`GITHUB_TOKEN` 不能靠 push/release 事件级联**：更新资产后必须显式 `gh workflow run`（需要 `actions: write`）。改成"push 触发"会静默不生效。
- **变更检测用 base commit**：`github.event.before..HEAD` 全区间 diff；`before` 缺失或对象不存在（force-push/rebase）时按全量重建。别再改回 `HEAD~1`。
- **`gh` 在没有 checkout 的 job 里要设 `GH_REPO`**：`update-kernel.yml` 的 `prepare` 就是这种场景，缺了会解析不到仓库。
- **`README.md` 的目录树要靠人跟**：2026-10 删掉 `direct.*` / `test.*`、新增 `custom_fakeip_filter.*` / `custom_direct_ip.yaml` 后曾长期不符（已修）。改文件名时同步改目录树；示例 URL 也要指向现存的产物（`direct.mrs` / `direct.srs` 已随源文件删除被清理）。
- **MyClash 目录里已经搜不到对 `rules` 分支产物的引用**（`grep -rn "ruleset-builder\|custom_.*\.mrs"` 无命中），旧记录里 `mihomoScript.js:1725` 那条已过期；但下游客户端配置仍可能引用这些 raw URL，删产物前要按"公开契约"对待。
- **`singbox/rules/*.json` 的 `version` 全是 5**；新增文件照抄现有文件头，`validate_rules.py` 会拦非 5。
- **`custom_lanip.json` 里 `192.168.0.0/8` 是笔误**（应为 `/16`），`validate_rules.py` 目前只对"主机位不为 0"给 warning 不阻塞，待确认后修。
- **actionlint 版本写死在 `validate.yml`**（1.7.12 + tarball SHA256）：升级要同时改 `VERSION` 与 `SHA256`，否则 `sha256sum -c` 失败。

<!-- github-delivery-workflow:start -->
## GitHub 交付流程

本管理区块适用于所有非 trivial 代码改动。纯 typo、格式化或单行文档修正可以跳过 Issue，但仍需创建 PR。不确定是否 trivial 时按非 trivial 处理。

1. 开发前先搜索是否已有相关 Issue；没有则先创建 Issue。
2. 禁止直接 push 到默认分支。创建 `<type>/<issue-number>-<short-slug>` 分支。
3. 首次有效提交后创建 Draft PR。
4. PR 使用 `Closes #<issue-number>` 关联 Issue，并包含摘要、验证结果、风险与回滚。
5. 关键决策、测试结果和阻塞项写入 PR 描述或评论，不能只留在聊天记录里。
6. 完成前运行相关测试、检查完整 diff、更新 PR 描述并处理所有 review comments。
7. 未经用户明确确认不得合并 PR。
8. 没有 Issue 和 PR 链接，不得报告任务完成。

### Issue 最低内容

- 背景或问题
- 目标
- 范围内
- 范围外
- 验收标准
- 风险

### PR 最低内容

- `Closes #<issue-number>`
- 变更摘要
- 验证方式
- 风险与回滚
- Codex review 状态（已请求 / 已完成 / 用户豁免 / 不可用）
- 检查状态（CI 检查名与结果，或本地命令与结果）
- review threads 是否全部解决

### Code Review Rules

- 优先检查正确性、边界条件、错误处理、数据一致性和回归风险。
- 只报告可能导致错误、安全问题、数据丢失或接口破坏的问题。
- 新行为必须有对应测试；测试必须验证真实行为，不能只验证 mock 调用。
- 不评论纯格式问题，格式交给 CI。
- 不把个人偏好当成阻塞问题。
- 发现 breaking change 时，必须明确标注。

### 合并门禁

- GitHub-native Codex Review 可用时，必须实际请求并等待完成；本地自审、Copilot review 或 PR 评论不能替代它。
- 修改 review finding 后默认重新请求 review；只有用户明确豁免本次改动时才可跳过，并在 PR 中记录豁免。
- 配置了 PR 检查时，必须全部通过当前 head。
- 没有配置 PR 检查时，必须运行并记录本地验证；仓库已有测试命令时至少运行该命令。
- 必须明确说明 GitHub CI 未运行，不得把本地验证描述成 GitHub CI 通过。
- 所有 review threads 必须解决，PR 描述必须与最终 diff 一致。
- 合并确认中必须明确 head branch 是删除还是保留。
<!-- github-delivery-workflow:end -->

- **手工成品发布也必须走 PR**：`manual-rules/` 只由 main 上的 `Publish Manual Rulesets` 同步；特性分支手动 dispatch 只校验。新增或替换成品时 PR 描述应记录来源、内核/格式版本和 SHA256。

## 相关
- 详细档案：`/Users/liujiaming/Documents/deepseek-harness/default-workspace/project-kb/ruleset-builder.md`
- 项目总索引：`/Users/liujiaming/Documents/deepseek-harness/default-workspace/project-kb/INDEX.md`
