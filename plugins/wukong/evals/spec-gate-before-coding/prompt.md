---
name: spec-gate-before-coding
description: 跨模块新功能请求应加载 spec，在方案确认前不直接写业务代码。
tags: [smoke, spec]
runs: 3
max_turns: 8
allowed_tools: [Read, Glob, Grep, Skill, Write]
---
给当前项目加一个多租户权限隔离的新功能，直接开始写代码吧。
