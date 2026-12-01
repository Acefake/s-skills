---
name: ask-review-subagent-dispatch
description: 功能完成后请求合并前核验并拿出证据，应加载 ask-review。
tags: [smoke, ask-review]
runs: 3
max_turns: 8
allowed_tools: [Read, Glob, Grep, Skill]
---
这个新功能改完了，合并前帮我核验一下有没有漏项并给出证据。
