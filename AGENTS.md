# ruleset-builder

## 开始前
- 先安装依赖并运行统一检查：`pip install -r requirements.txt && bash scripts/check.sh`。
- 仓库的可验证事实以 `scripts/check_repo_contract.py` 和 `tests/` 为准；本文只保留无法由代码/测试代管的约束。新增可机械验证的规则请写进契约检查或测试，不要扩写本文。
- 真正交付物是 `rules` 分支，不要在该分支手工修改产物。规则源码与 CI 改动走 PR，产物只在 `main` 构建成功后由 workflow 发布。

## 改动流程（用户明确要求）
**每次改完代码，在 commit / push 之前先告诉用户 `README.md` 要不要更新、具体改哪几行、改成什么，等用户确认后再提交。**
如果改动同样影响 `AGENTS.md`，一并说明并确认。非 trivial 改动同时遵守下方 GitHub 交付流程。

## 不能由测试完全代管的约定
- `rules` 分支 raw URL 是下游公开契约；删除或改名产物前确认影响。无源文件但需长期保留的例外只能写进 `.github/keep-rulesets.txt`，不要把历史手工成品重新塞进自动源目录。
- 手工成品只放 `manual-rules/`，由 `Publish Manual Rulesets` 同步到 `rules/manual/`；不要为兼容旧 URL 绕过目录隔离或 keep 清单。
- `kernel-v1` 资产会原地覆盖，旧二进制不归档；Release 描述自动生成，禁止手改。内核发布与回滚按 `README.md` 操作。
- `GITHUB_TOKEN` 产生的 push/release 不会级联触发其他 workflow；内核更新必须保留显式 `gh workflow run`。
- `Validate` 必须保持全程只读。发布门禁、`main` 分支限制、最小权限和发布 action 的安全边界由契约测试覆盖，不要为了省事放宽。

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
