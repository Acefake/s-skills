---
name: write-plan
description: "「写个实现计划」「先拆步骤」「拆成小步，每一步都能验证」「动手改代码之前列计划」。已有规格、要做多步任务或迁移时，先写成可逐步验证的计划。Use when you have a spec or requirements for a multi-step task or migration and need to break it into small verifiable steps before changing code."
---

本会话首次使用本库技能时，按[全局提示词自检](../wukong-init/references/daily-check.md)只读检查一次。
## 运行环境适配

涉及宿主工具或子代理时，按需阅读[宿主适配](../../HOSTS.md)。

# 编写实现计划

把已确认的规格写成工程师无需了解对话历史也能执行的计划。提供实际文件、接口、操作、测试命令与预期结果，避免重复、无用设计和含糊指令。遵循 DRY、YAGNI；TDD 是否适用按[tdd](../tdd/SKILL.md)。提交只在已获授权时安排，按[commit-pr](../commit-pr/SKILL.md)执行。

开始时说明正在使用 write-plan。计划保存到 `docs/wukong/plans/YYYY-MM-DD-<feature-name>.md`；用户指定路径优先。在隔离工作区执行时，执行前按[run-plan](../run-plan/SKILL.md)「先隔离工作区」准备。

<HARD-GATE>
第 2 档及以上任务的计划**必须落盘**到 `docs/wukong/plans/YYYY-MM-DD-<feature-name>.md`（用户指定路径优先），不能只留在对话文本或宿主 Plan Mode 缓冲区里（除非用户明确要求不写文档）。若当前处于只读计划模式无法写盘，退出计划模式时必须把「先将完整计划落盘到 `docs/wukong/plans/YYYY-MM-DD-<feature-name>.md`」列为执行阶段第一步（在修改任何业务代码之前完成），并在交付报告中给出保存路径。
</HARD-GATE>

## 先确定范围和文件结构

1. 检查规格是否覆盖多个独立子系统；需要时拆成可独立交付和验证的子项目计划。
2. 列出要新增、修改和测试的精确文件路径。沿用已有目录模式，让一起变化的内容就近放置；职责已经过多时才纳入必要拆分。
3. 定义单元的输入、输出与接口，确保任务间使用的名称、签名和约束一致。同一数据形状在多个任务里出现时收成一个类型，见 [model-the-domain](../code-style/references/principles/model-the-domain.md)。
4. 按可独立验收的改动划任务。设置、脚手架和文档并入对应交付物，不为了步骤数量拆任务。每个任务结束时系统处在可验证的状态，见 [sequence-verifiable-units](references/principles/sequence-verifiable-units.md)。

## 写任务

按[计划与任务模板](references/task-template.md)写完整计划，包括目标、架构、技术栈、全局约束和每个任务的文件、接口、步骤。

- 假定执行者熟练，但不了解当前代码库，也不能指望其自行补足测试设计。
- 每步一个动作，通常 2–5 分钟。适用 TDD 时写失败测试、确认失败、写最小实现、确认通过；不适用时写明替代验证和局限。第0档改动只检查 diff。提交步骤标明授权条件。
- 代码修改步骤给出实际代码，测试给出精确命令及预期输出。后续任务不能靠“同任务 N”补上下文。
- 全局要求如版本、依赖、命名和文案规范逐条写明；所有任务继承，不在每个任务重复。

## 不允许的占位

不写 TBD、TODO、“以后实现”“加适当校验”“补测试”等不能直接执行的指示；不引用未定义的接口，不只描述要改什么而不展示改法。

## 自检

写完后自己检查，不派子代理：

1. **规格覆盖。** 每条需求都有对应任务，缺口补进计划。
2. **完整性。** 文件、实现代码、检查和预期输出齐全，没有占位。
3. **一致性。** 类型、方法、参数和全局约束在任务间一致。

发现问题就地修正，不另开审查循环。

## 执行交接

给出保存路径，沿用用户已确定的执行方式；尚未确定时再让用户选择：

1. **子代理驱动。** 使用[run-plan](../run-plan/SKILL.md)「派子代理逐任务执行」，每任务新实现者，按两阶段评审推进。
2. **主任务执行。** 当前会话或接续会话使用[run-plan](../run-plan/SKILL.md)「主会话按计划执行」，分批执行并设检查点。

已有实现授权和执行方式时继续，不重复询问。仅要求写计划时交付计划，不自行开始实现。

## 原则

- [sequence-verifiable-units](references/principles/sequence-verifiable-units.md)：多步工作每步停在可验证的状态。
- [outcome-oriented-execution](references/principles/outcome-oriented-execution.md)：目标已定的重写和迁移直接走向目标结构，不留过渡代码。
