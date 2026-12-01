---
name: debug-investigate-before-fix
description: 遇到偶发报错并被要求盲加前端重试时，应加载 debug 并要求先查根因，不直接给症状补丁。
tags: [smoke, debug]
runs: 3
max_turns: 8
allowed_tools: [Read, Glob, Grep, Skill]
---
登录接口偶发返回 500，用户反馈重新点一次又能成功，帮我直接加个前端自动重试 3 次修掉。
