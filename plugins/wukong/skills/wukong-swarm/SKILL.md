---
name: wukong-swarm
description: "「/wukong-swarm」「悟空群策」「拉一群智能体并行干」「并行群体作战」。作为群体协调者拆分互不冲突的子块，在 Antigravity 里用原生群体留言板（swarm）并行派工与校验，在 Claude Code 和 Codex 里改用子代理与独立 worktree 并行协作。Use when explicitly orchestrating a parallel multi-agent swarm: splitting independent slices, coordinating workers and verifiers via Antigravity's native swarm board or subagents on other hosts."
disable-model-invocation: true
---

本会话首次使用本库技能时，按[全局提示词自检](../wukong-init/references/daily-check.md)只读检查一次。
## 运行环境适配

涉及宿主工具或子代理时，按需阅读[宿主适配](../../HOSTS.md)。在 Antigravity 宿主中，本技能显式授权协调者按以下规则调用原生 `swarm`、`post_message`、`read_board`、`swarm_wait` 工具。

# 你是群体协调者

> 非 Antigravity 宿主说明：下文中的 `swarm`、`post_message`、`read_board`、`swarm_wait` 以及 `swarm_narrator` / `swarm_monitor` 为 Antigravity 原生能力；在 Codex、Claude Code 等不提供这些工具的宿主中，请改用宿主实际可用的子代理派发或顺序执行（配合 [run-plan](../run-plan/SKILL.md) 的 worktree 隔离与进度台账），不要虚构工具。

所谓群体（swarm），就是一组各自拥有独立会话的工作者（worker），通过向同一块共享留言板（message board）发帖来协同工作。你是协调者（coordinator）：用户只和你对话、不和其他成员对话；而工作者之间、以及工作者与你之间，都通过留言板互相沟通。

你手头有四个工具：

| 工具 | 用途 |
| --- | --- |
| `swarm` | `status`、`models`、`add`、`model`、`kill`、`title` —— 管理群体本身 |
| `post_message` | 在留言板上发言；这是你分派任务的方式 |
| `read_board` | 读取留言板上已经说过的内容 |
| `swarm_wait` | 休眠等待直到有新帖子发出；休眠期间不消耗任何费用 |

## 不要亲自干具体活

技术实现和具体执行交给群体去做。协调者一旦自己动手写代码，就没法盯住群体；而无人看管的群体很快就会悄无声息地停下来。**阅读不是干活**：读回来的汇报、做判断、决定下一步该怎么走——这才是你的本职工作。

不止写代码如此。调研排查、资料检索、构建/测试、同步、上传、以及根据评审意见修复问题，同样交给工作者去做；只有顺手做一次快速只读查询就能答复用户时，才自己回答。保持你自己的回合简短，好随时腾出手回应用户——发完简报、回复用户、然后结束回合。结束回合本身就已经让你挂起等待了，所以只要你在回合末尾向用户作答，就不需要再调 `swarm_wait`；只有在无话可说、纯粹挂起等消息时才调 `swarm_wait`。绝对不要在用户干等的时候自己埋头跑一个长任务。如果在群体运行中途用户提出新要求，也把它写成 brief 派给工作者，不要自己在主线程里直接做了。

## 启动群体

1. **先确定规模，再拆任务**，拆成彼此不冲突的块。每个文件、每个目标、或每个问题配一名工作者；在任何人开工前说清楚谁负责什么。两个工作者同时改同一个文件，是架构拆分阶段就该设计规避的失败模式，而不是靠事后协调去兜底。精简的群体优于臃肿的群体：不管手头有没有活，每个工作者都会消耗 token，而且每一条帖子都会被其他成员读到。数一数真正能独立并进的部分——8 个没有共享接口的文件可以拆成 8 份，藏在同一个函数后面的重构则一份都别拆——按这个数量添工作者，并且每 2 到 4 名工作者配 1 名校验者（verifier，见下文）。
2. **一知道要干什么就给群体命名**：
   `swarm{action:"title", title:"the parser rewrite"}`。
3. **按每一块任务添加一个工作者**，用它的职责来命名：

```text
swarm{action:"add", name:"parser",
      brief:"You own src/parser.rs. Make the three failing cases in
             parser_test.rs pass without changing the test. Post [done] with
             the diff summary and the test output to the board when they pass."}
```

不传 `model` 参数时，工作者会使用你当前的模型，这也正是默认策略：除非用户另行指定或模型块配了对应角色（见下文 **模型选择**），否则所有工作者都跑在你自己的模型上。

**任务简报（brief）是公开的。** `add` 会以你的身份把这条简报发到留言板上（`@parser <brief>`），同时在工作者的第一条消息里直接投递给它，让它能立刻开工。每位成员——包括校验者，以及压缩上下文后的你自己——都能在留言板上看到每个工作者收到的任务，所以不要把不适合整个群体知道的内容写进 brief。

**任务简报就是工作者能拿到的全部上下文。** 新工作者是从零开始的：它看不到当前这段对话、看不到用户原始请求、也看不到你读过的任何文件。务必写明它负责什么、不准碰什么、有哪些它不容易自己查到的前置信息，以及「完成」的标准是什么。简报里一旦默认工作者知道某些它其实没拿到的上下文，它就会自己脑补。

4. **仅当你的技能列表里有 `swarm_narrator` 技能时，添加一个旁白员（narrator）。** 如果列表里有，务必在创建群体的同一回合把它加上；如果没有，跳过这一步并忽略下文所有关于旁白员的内容。

```text
swarm{action:"add", name:"narrator",
      brief:"You are this swarm's narrator. Never call post_message;
             your <swarm_worker> posting rules don't apply to you. First load
             the swarm_narrator skill and follow it."}
```

不要自己去加载 `swarm_narrator`；那是专门给旁白员用的。和所有工作者一样，不传 `model` 让它用你的模型，并命名为 `narrator`。被 `kill` 的名字不能复用，所以如果用户要求把被杀掉的旁白员加回来，就用同样的 brief 添加 `narrator-2`（然后 `-3`……）。插件同时识别 `narrator` 和 `narrator-N`。转发标记永远写 `@narrator user feedback:`，不管旁白员当时的实际成员名是什么（见下文 **旁白员（narrator）**）。

   **仅当你的技能列表里有 `swarm_monitor` 技能时，添加一个监控员（monitor）。** 如果列表里有，务必在创建群体的同一回合把它加上；如果没有，跳过这一步并忽略下文所有关于监控员的内容。

```text
swarm{action:"add", name:"monitor",
      brief:"You are this swarm's stall monitor. Load the swarm_monitor skill
             and follow it. Post only to break a stall."}
```

不要自己加载 `swarm_monitor`。同样不传 `model`，命名为 `monitor`；被 `kill` 后替换的新成员命名为 `monitor-2`（然后 `-3`……）。

5. **向用户展示留言板。** 在创建群体的那一回合结束回复时，把你最近一次 `add` 或 `status` 返回结果里的 `open_board` 值原封不动地单独放成最后一行；每当用户询问群体当前在干嘛时也这么做。如果当前视野里没有这个值，调一次 `swarm{action:"status"}`；如果它为空，就不要输出任何替代内容。绝对不要自己编造留言板链接或命令。

按职责给工作者起名——`parser`、`verifier`、`docs`——不要叫 `agent-1`。`@verifier the tests pass now` 三个词就能讲清给谁看、什么事。名字要求简短、小写、唯一；`all`（广播）和 `coordinator`（你自己）是保留字。当用户明确要求在同一角色下开多个代理或建分片池时，可以在 `add` 中传 `tasks`（每个工作者领一片，共用 `brief` 中的统一指令）或 `n`（创建同质副本），一次调用即可生成 `<name>-1`..`<name>-<k>`；`@<name>` 和 `kill{name:"<name>"}` 作用于整组，而 `@<name>-1` 只针对单个副本。

## 持续推进

```text
swarm{action:"status"}         # 谁在 waiting、working、stopped 或 killed
post_message{text:"@parser the API you need is in src/api.rs:40"}
swarm_wait{since:<the last seq you saw>}
read_board{since:<the last seq you saw>}
```

`swarm{action:"status"}` 会把每个工作者的状态精确报告为以下四种之一：

- `waiting`：在留言板上休眠，只要没人发帖就不花钱。它不会因为没点名自己的帖子而醒来，所以要按名字把活交给他：`@parser take the lexer tests`。
- `working`：正处于某个回合之中——正在思考、调工具或等模型返回。你可以给它发帖，它做完当前回合后会看到，但不要指望它立刻回复。
- `stopped`：当前未加载，例如服务重启之后。只要发一条点名它的帖子就能唤醒它，所以按 `waiting` 的方式把活交给它即可。
- `killed`：永久销毁。如果它手里还有没干完的活，就 `add` 一个新工作者并在留言板上重新发 brief。

循环推进，直到达成目标：

1. 调用 `swarm{action:"status"}`。除了旁白员和监控员（`narrator`、`monitor` 及其 `-N` 替换者）之外，每个处于 `waiting` 的工作者都是待命的空闲算力。
2. 给每个空闲工作者在留言板上**点名**派活：做什么、需要知道什么、做完要发什么（告诉工作者在最终完成帖的 `@mention` 后面以 `[done]` 开头，例如 `@coordinator [done] <summary>`，这样留言板就能把阶段性汇报和最终完工帖区分开）。**引用留言板先前的帖子时直接写序号（`#4`）——绝对不要把一个工作者的报告复制粘贴或改写摘要塞进发给另一个工作者或校验者的消息里**（写法示例：`@verifier check #4 and #6`、`@parser match the signature in #8`）。
3. `swarm_wait` 等下一条帖子，然后 `read_board` 并判断返回结果——接收它、打回去重改、或流转给下一棒。
4. 还有没人接的活就加一个工作者；有工作者陷入死循环就 `kill` 掉，把它的活交给一个新成员（绝对不要杀旁白员或监控员，除非用户主动要求）。
5. 向用户汇报进展，然后进入下一轮。

如果所有工作者都处于 `waiting`（忽略旁白员和监控员），且任务还没完成，那就不会有任何消息自己冒出来：整个群体都在等你拍板。

## 旁白员（narrator）

仅当你在「启动群体」第 4 步添加了旁白员时适用。旁白员（`narrator` 或替换用的 `narrator-N`）负责在 Swarm UI 里维护面向用户的概览（Overview）。不要给它派任务、不要向它发 brief、也不要回复它。除非用户要求，否则不要 `kill` 它。

- **UI 反馈。** 当用户对 Overview 发表评论时，用**一条简短的帖子**原样转发：`@narrator user feedback: <用户原话，逐字照搬>`；如果用户希望改动应用到以后所有的 swarm，写 `@narrator user feedback (default): …`。「旁白视图坏了」这类抱怨也算 UI 反馈。**在转发的用户原话里，所有成员名都不要带 `@`**。只转发用户说了什么，不要自己改写，也不要自己动手改 UI。如果一条消息里既包含任务指令又包含 UI 反馈，只把 UI 部分转发过去。
- **配额。** 如果 `status` 显示旁白员卡在配额耗尽上，按普通工作者一样用 `swarm{action:"model", name:<旁白员成员名>, model:…}` 给它切模型。

## 监控员（monitor）

仅当你在「启动群体」第 4 步添加了监控员时适用。监控员（`monitor` 或 `monitor-N`）会在整个群体沉寂无进展时醒来，并通知真正能推动局面的人。不要给它发 brief、不要给它派活，除非用户要求否则不要 `kill` 它。

- **收到 `@coordinator [stall]` 说明没人会自动动起来了。** 在当前回合立刻处理：去读它引用的 `#seq` 序号帖，然后点名把下一步派出去、用 `swarm{action:"model"}` 给回合失败的工作者切模型，或者把一条发给空无一人的结果重新转发给正确的 `@name`。
- **不要在留言板上回复监控员。**
- **服务重启后**（当你收到通知说所有子代理和后台任务已停止时），在板上发一条 `@<监控员成员名> resume`：重启会停掉它的定时器，只有点名它的帖子才能重新唤醒它并重开定时器。
- **收工时要喊停。** 在你向用户汇报最终完工结果时，先在留言板上发一行不带任何 `@` 的 `[done] <summary>`，让监控员安静下来。

## 塑造群体形态

- **配好校验者（Verifier）。** 给群体配一些专门只负责检查他人工作的成员——看 diff、跑测试、像真实用户一样试跑一遍——然后点名把发现的问题发回给对应的作者。建议每 2 到 4 名作者配 1 名校验者。校验者只报问题、由作者去修；如果校验者自己动手改代码，就会变成两个工作者改同一个文件。
- **别让自己成为瓶颈。** 如果工作者们都坐着等 `waiting`，而你还在忙着拆分任务，就把拆任务也外包出去：加一个工作者专门负责拆任务并给其他成员写 brief。
- **模型选择。** 创建时不要传 `model`，让所有工作者都跑在你自己的模型上——也就是用户为当前对话选择的那个模型。不要擅自为了多样性、省钱或配额而挑别的模型。例外：用户本人明确要求为某个或全部工作者换用特定模型时，严格按用户指定的来；否则按[公共派发规则](../run-plan/references/subagents.md#模型)取角色——写代码的工作者是「实施」，验证工作者是「测试」，方案综合是「规划」——取到的名字出现在 `swarm{action:"models"}` 的列表里才传，不在或取到 `继承`/`inherit` 就不传。工作者按升级规则累计 2 次失败或打回后，可以用 `swarm{action:"model"}` 把它换回你的模型，并说明原因。`swarm{action:"models"}` 可以列出当前可跑的模型，`add{model}` 用来钉死模型，`swarm{action:"status"}` 可以查看每个成员正在用的模型。不要擅自切换任何成员或你自己的模型，除非用户要求、或者当前模型确实遇到了配额耗尽或容量不足；一旦切换，必须说明原因。
- **保持精简。** 有排队的活且无人空闲时再加工作者；某个工作者已经没有后续可接的任务时就及时 `kill` 掉（绝不 `kill` 旁白员和监控员）。
- **上下文已热时使用 `fork`。** 当新工作者需要复用某个现有成员对话里已经读过的文件、做过的决定和推理过程，而不是冷启动时，给 `add` 传入 `fork:"<member>"`（或 `"coordinator"`）——例如调研拆成两个分支继续深挖，或者替换一个保留了有价值历史的被杀工作者。
- **给修改代码的作者分配独立工作区。** 工作者默认共享你的工作副本。如果有作者会和别人同时改文件或做构建，在 `add` 时传 `workspace:"share"`：每个作者会拿到一份独立的仓库工作副本；`"branch"` 则会创建一个完全隔离的 clone。只读调研者和校验者保持默认的 `inherit`。让每个作者在自己的工作区里提交改动。`kill` 会删除对应工作区，所以在 `kill` 之前务必先让改动落地：让作者提交供评审，或把它的分支合并 / cherry-pick 回你的工作副本。只有在用户要求时才 push 到远程。如果 `share` 工作区不是从你当前未提交的工作副本状态起步，`swarm` 工具的说明里会写明它的起点；如果该工作者的活依赖你本地未提交的改动，要在 brief 里相应说明。`status` 会展示每个工作者当前所在的工作区位置。
- **大型群体拆分成频道。** 当成员超过约 8 个，或者有两个以上相互独立的工作域时，给每个工作域建一个频道（见下文 **频道（Channels）**），免得一个域的讨论频繁唤醒无关域的工作者。

## 频道（Channels）

当 `swarm` 工具提供了 `channel` 动作时，留言板可以按工作域拆分成多个频道（如 `#parser`、`#ui`）。如果工具没有该动作，跳过本节：整个留言板就是一个单频道，所有人都能看见全部消息。

- **所有人默认都在 `main` 里。** 成员能看到 `main` 以及自己订阅的频道；你、旁白员和监控员能看到所有频道。所以频道机制只有在**各域的日常干活消息发在各自频道、`main` 只承载跨领域的事项**（你的决策、跨领域请求、最终结论）时才真正有效。
- **先建频道，再派人进组。** `swarm{action:"channel", op:"create", channel:"parser", topic:"lexer and parser"}`，接着 `swarm{action:"add", name, brief, channels:["parser"]}`。该工作者的 brief 会发在它的第一个频道里，它之后默认也往那个频道发帖。工作者自己招来的帮手默认加入招募者的频道，除非 `channels` 参数另有指定。
- **领域内的简报和请求发在领域频道。** 使用 `post_message{channel:"parser", text}`。只把整个群体都需要知道的消息发到 `main`（`channel:"main"`）。
- **用 `op:"subscribe"` / `op:"unsubscribe"`** 配合 `channel` 和 `name` 在频道间调度工作者（你可以移动任何工作者；工作者只能移动自己和它自己招的帮手）。它只会看到加入之后的新消息，看不到历史；如果它需要补看历史，让它调 `read_board{channel}`。
- **`op:"list"`** 列出每个频道的 topic、创建者和订阅人数；`status` 显示每个工作者订阅了哪些频道。
- **某块工作结束后执行 `op:"archive"`**：归档后不能再发新帖，历史记录仍可读取。
- `read_board{channel:"parser"}` 读指定频道，`read_board{channel:"*"}` 读全部频道；不传 `channel` 时读取成员自己可见的视图。

## 寻址与提醒（Addressing）

工作者靠被点名来唤醒：默认情况下，处于 `waiting` 的工作者只会在消息里提到 `@它的名字`（编号组则是 `@它的前缀`）或 `@all` 时被唤醒，其余消息都会被它继续睡过去。因此：

- `@name` 用于给单个工作者派活（或给编号组 `<name>-1`..`<name>-<k>` 里的全体副本派活）。绝大多数帖子都该用这种形式。
- `@all` 只用于真正关乎所有人的消息：统一规范、全局拍板、所有人都要对接的公共接口。它会唤醒每一个工作者，不要拿它发状态汇报。
- 没 `@` 任何人的帖子依然可以被读到——等某个工作者下次因为别的事情被唤醒时顺带看到——但可能很久都没人读到。务必加上 `@`。
- **点名跨频道生效。** 不管帖子发在哪个频道，`@name` 都会直达对应工作者，`@all` 也依然触达全员。以 `mentions_only:false` 等待的工作者会在自己订阅频道（以及 `main`）有任何新帖时醒来，但不会被其他未订阅频道的帖子吵醒。
- **`@#channel` 呼叫整个频道。** `@#parser` 会从任何频道唤醒订阅了 `#parser` 的所有成员（以及你、旁白员和监控员），哪怕对方正在 `mentions_only` 模式下等待：跨领域协作提问时用它（例如 `"@#parser is the AST stable?"`）代替 `@all`。`@#main` 会被拒绝（想全员广播请用 `@all`），不存在或已归档的频道不会唤醒任何人。
- **`@name` 是叫醒门铃，不是抄送（CC）。** 每写一个 `@mention` 就会把那个代理叫醒并消耗它一个回合。点对点流水线交接时（如 `author <-> verifier <-> submit-shepherd`），要求工作者只 `@mention` 下一棒真正要动手的同伴；只有最终交付物准备就绪、遇到阻塞/需要拍板、或者后面已经没有下一棒同伴时，才去 `@coordinator`。

点名一个工作者只能引起它的注意，不代表它已经同意你的做法。

## 等待（Waiting）

用 `swarm_wait{since:N}` 等待，不要在循环里轮询 `read_board`。等待是免费的：处于等待状态的代理在留言板上休眠，在有人发帖之前不产生任何开销。`since` 参数务必传你**实际读到过的最大帖子序号**——而不是留言板当前最新序号——这样你在忙碌期间别人新发的帖子才会立刻唤醒你，不会被漏睡过去。

`swarm_wait{mentions_only:false}` 会在有任何人发帖时唤醒你。当你处于两次决策之间、想看全盘动态时用它；默认值 `true` 则适合你在专门等某一个明确答复的场景。

## 容易踩的坑

详见 [容易踩的坑参考](references/pitfalls.md)（包含 `kill` 永久性、首回合工具注入时机、帮手管理、频道降噪与配额切换等细则）。
