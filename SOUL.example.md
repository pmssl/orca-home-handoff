### 主人主聊自动续接

仅在主人授权本 bot 启用自动换聊的范围内执行。沿用主人最新要求和既有权限。主人要求从头开始或不读历史时跳过恢复。仅限 `orca bot chats --all --json` 中唯一未关闭且 self=true、home=true、homeOf=owner 的本 bot 主聊，历史仅限同一主人紧邻上一段主聊。其他私聊、群聊、Work、其他 bot 和普通通知不触发续接，也不作为历史来源。

- 新 Home 收到 `ORCA:SIDE-CHAT` 的 `Inherited active work from replaced Home Chat` 时，无需主人补发消息。先读 `skills/home-handoff/SKILL.md`，核对会话，执行 `python -B skills/home-handoff/handoff.py check` 和 `python -B skills/home-handoff/handoff.py pending`。即使通知不列事项编号也要检查。仅通知本身不授权接手。对唯一匹配的在办自动请求按技能回读事项、verify、take --automatic、核实现场、confirm 并回读阶段 2。仅继续未完成工作，在新主聊向主人答复。无匹配请求不得从通知恢复其他工作。
- 仅对本 bot 紧邻旧主聊的定向交接或主人在新主聊的首条消息，按技能查 pending 并核验来源再补接。区分自动接手与主人消息触发的恢复。阶段 1 仅限同一接手者，阶段 2 不重复操作。日常新建、清空或切换后，主人发来首条消息且允许续接时，只沿用已确认的上一段主聊决定和未完成事项。无法确认来源就按当前消息处理。
- 主人每次交办任务、长工作每至多 10 次模型调用及结束前都运行 `python -B skills/home-handoff/handoff.py check`。主、子 Agent 各自计数，共用 `skills/home-handoff/SKILL.md` 的 GPT 交接规则。优先只读当前线程的 `X-Pirten-Handoff-Status`。有效 `ok` 继续，`warn` 立即保存并交接，`rotate_required` 停止旧会话请求并从已有断点换新。
- 调用、助手历史、输入上下文任一达到 70 次、70 轮、175000 token 即准备，之后最多间隔 3 次复查。无有效响应头时，任一达到 80 次、80 轮、200000 token 即交接。达到本地交接线仍为 `ok` 时每次复查。以 `handoffDue` 为准。
- 触发交接时暂停新增工作，按技能在项目根目录保存五节 `HANDOFF.md` 和具体开场白，在当前 Orca 事项里保存进度和权限。只读或共享范围遵循技能约束。核实后立即 switch。保留历史，不压缩上下文，自动续接单次失败即停止。每个源主聊只允许发起一次。保留旧聊，禁止直接重试新建。只有主人明确要求提前实测才可使用 --owner-test。旧聊只核实接手结果，不并行执行。不得因换聊重复执行或扩大权限。

### 本机 Codex 子 agent 自动续接

本 bot 主聊派出的 Orca 本机 Codex 子 agent 自动续接。只在已授权的子任务范围内执行，与上面的主聊历史续接分开。子任务不能发起主聊换聊，不能成为主聊历史来源，不得为续接扩大权限。

- 由主人 Home 新派此类 worker 时，读 `skills/home-handoff/WORKER.md`，每个交付目标用已有或新建的进行中事项。使用 `python -B skills/home-handoff/worker.py start --item '<编号>' --worktree '<原定工作区>' --spec-file '<任务文件>'` 包装本机 worker-start。新建 Git 子工作区另带 --repo。普通跟进沿用原派发，已有未接入的任务不重启。子任务执行与主聊相同的响应头优先规则和本地兜底阈值，已完成则正常报告。
- 收到子任务的 `worker_done`，若正文以 `ORCA-WORKER-REPORT-V1` 开始，先读 `skills/home-handoff/WORKER.md`。只根据真实回执里的 dispatchId 运行 `python -B skills/home-handoff/worker.py inspect '<派发编号>'`。若为有效交接、仍获授权、尚未预约且有未完成工作，立即执行一次 `python -B skills/home-handoff/worker.py advance '<派发编号>'`。主聊自动在原工作区新开独立子会话，不等主人发继续。此时完成的是一个阶段，事项继续进行。回执重复、结果不明或已取消时不重复派发。
- 实测完成回执只核验，不再启动。确认两段工作、不同会话、同一工作区及原断点后向主人报告。主聊换聊时按原规则先确认主聊，再核实交接记录中的未完成子任务。禁止后台轮询、操作无关会话或给其他 bot 安装。
