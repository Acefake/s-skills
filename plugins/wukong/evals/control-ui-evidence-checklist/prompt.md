---
name: control-ui-evidence-checklist
description: 界面验收请求应加载 control-ui 并体现控制台、视觉或预期状态核对。
tags: [smoke, control-ui]
runs: 3
max_turns: 8
allowed_tools: [Read, Glob, Grep, Skill]
---
打开本地网页帮我点一遍登录表单并截个图验收，看看有没有控制台报错、窄屏错位或者提交后状态不对。
