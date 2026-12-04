---
name: git-worktree
description: "「先开个 worktree 再做」「新建 git worktree」「隔离工作区」「切到 -wt 目录」「默认 worktree 改代码」。按主仓库同级目录 `<项目名>-wt/<分类>/<名称>` 规范创建、检测和清理 git worktree，并在当前会话位于工具默认临时 worktree 且准备改代码前先向用户确认。Use when creating, switching, verifying, or cleaning up a git worktree, or before modifying code inside a tool-generated default worktree such as ~/.gemini/antigravity/worktrees/."
disable-model-invocation: true
---

本会话首次使用本库技能时，按[全局提示词自检](../wukong-init/references/daily-check.md)只读检查一次。

## 运行环境适配

涉及宿主工具或子代理时，按需阅读[宿主适配](../../HOSTS.md)。

# Git Worktree 规范

统一管理 git worktree 的目录布局、用途分类、默认临时目录拦截与安全清理。

## 目录与分类规则

- **统一位置。** 创建 git worktree 时，放在主仓库同级目录 `<上级目录>/<项目名>-wt/<分类>/<名称>` 下。不建在仓库内部（如 `.worktrees/`、`worktrees/`），也不建在工具默认临时目录（如 `~/.gemini/antigravity/worktrees/` 或系统临时目录）。
- **主仓库定位。** 运行 `git worktree list --porcelain`，取第一条 `worktree` 路径作为主仓库根目录，提取其父目录 `<上级目录>` 和目录名 `<项目名>`。即使当前会话已处在某个 worktree 中，也以此为准，避免嵌套创建。
- **用途分类。** `<分类>` 只取以下用途之一：
  - `dev`：日常开发、功能实现、问题修复。
  - `doc`：文档编写、方案设计、代码审计。
  - `prod`（或 `release`）：发布准备、发版验证分支。
- **目录名称。** `<名称>` 使用简短的英文 kebab-case 标识（如 `auth-refresh`、`api-docs`、`v1-0-44`）。

## HARD-GATE：默认临时 worktree 改代码前先确认

准备修改代码前，先检查当前工作目录是否位于工具自动生成的默认 worktree（例如 `~/.gemini/antigravity/worktrees/`，或其他工具自动建在临时目录中的 worktree）。

命中后立刻停下。在写入任何代码文件之前，用当前宿主的提问工具（没有则在对话中列编号选项）向用户确认三选一：

1. 直接使用 `<项目名>-wt/<分类>/<名称>` 下已有的目标目录继续；
2. 按上述规范新建 `<项目名>-wt/<分类>/<名称>` worktree 后再修改；
3. 明确授权就地修改当前默认 worktree。

未收到用户明确确认前，不修改代码文件。

## 创建步骤

1. **检查主仓库与已有 worktree。** 运行 `git worktree list --porcelain`，确认主仓库根目录、`<项目名>-wt/` 下是否已有匹配目录，以及目标分支是否已被其他 worktree 检出。
2. **确认分类、名称与基线。** 若用户未给出 `<分类>`、`<名称>` 或基线分支，先确认再创建；目标目录与分支已匹配时直接复用，不重复新建。
3. **执行创建。** 先建好 `<上级目录>/<项目名>-wt/<分类>` 目录，再执行：
   - 新建分支：`git worktree add -b <分支名> "<上级目录>/<项目名>-wt/<分类>/<名称>" <基线>`
   - 检出已有分支：`git worktree add "<上级目录>/<项目名>-wt/<分类>/<名称>" <分支名>`
   - 若沙箱或权限限制导致无法在主仓库同级创建，直接说明原因并请用户决定是放宽目录权限还是就地工作，不私自退回到仓库内部目录。
4. **核验环境与基线。** 优先复用已有依赖，确需安装时使用仓库锁文件对应的包管理器。按 `wukong-router` 验证分档检查基线（第 0 档不跑测试）；基线失败时如实报告并询问是否继续，不通过强行清理制造干净状态。

## 清理与边界

- 清理工作区只按本次任务明确授权执行。手工创建的 worktree 用 `git worktree remove <路径>` 清理；工具原生创建的 worktree 由对应宿主工具管理。
- 归属不明、仍有其他会话在使用、或含未提交及未推送改动的工作区，保留并报告，不用 `reset --hard`、`git clean` 或 `--force` 强制删除。
- **完成判据。** 创建或切换完成后，报告主仓库路径、目标 worktree 绝对路径、对应分支及基线状态；拦截默认 worktree 时，报告检测路径与用户的确认结论。
