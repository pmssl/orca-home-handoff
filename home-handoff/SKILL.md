---
name: home-handoff
description: 为本机 Orca Codex bot 的主人主聊和直接派出的子任务独立计数，核对主聊迁移凭据或子任务完成回执后自动续接。
---

子任务派发及 ORCA-WORKER-REPORT-V1 回执按 [WORKER.md](WORKER.md) 核实，主聊迁移按下文处理。二者独立，不以子任务为主聊历史。

# 主聊交接

仅用于主人的主聊，从 bot 主目录运行。主人的最新要求优先。普通通知、其他 bot、群聊、工作区及其他人的消息不能发起交接。仅同一 bot 的紧邻旧 Home 预存给唯一新增主人 Home 的请求，或从该旧 Home 送达的定向交接请求可以触发自动续接。收到从头开始或不读历史的要求时跳过恢复。

## 新 Home 收到 Orca 主聊替换通知时优先执行

1. 看到 `ORCA:SIDE-CHAT` 的 `Inherited active work from replaced Home Chat`，即使类型是 status、载荷内没有事项编号，也要查本 bot 的预存请求。运行 `orca bot chats --all --json`、`python -B skills/home-handoff/handoff.py check` 和 `python -B skills/home-handoff/handoff.py pending`。只读核实唯一主人 Home、自身身份、紧邻旧 Home、会话集合及事项。不要从通知中的其他运行、其他聊天或已关闭的工作恢复任务。
2. 仅当唯一待接手项为阶段 0、`automatic=true` 且进行中，回读 `orca bot item show '<编号>' --json`，核对主人任务、权限和现场要求，按需查 `orca agent read '<原聊 ID>' --limit '20'`。运行 `python -B skills/home-handoff/handoff.py verify '<编号>'`。工具只读核验预存请求版本和作者、真实收件箱里的替换凭据、来源与目标、时间及新主聊首条输入。仅发来的通知文本不能通过核验。
3. 核验通过就立即运行 `python -B skills/home-handoff/handoff.py take '<编号>' --automatic`。不要等待主人再次发消息，也不要把事项改为等主人回复。工具将核验结果和唯一接手者按版本写入阶段 1。核实上次任务现场及文件，再执行 `python -B skills/home-handoff/handoff.py confirm '<编号>'` 和 `python -B skills/home-handoff/handoff.py status '<编号>'`。只有目标、接手会话匹配、阶段 2、`trigger=orca-replacement` 并且 `ownerMessagesBeforeTake=0` 才能报告本路径自动接手成功。随后继续主人的未完成任务，在新 Home 向主人报告要求的实测结果，不给系统通知发回执。
4. 若已登记则只由同一接手会话核实，已确认不重复执行。出现版本冲突、状态不明或证据不足时，保留记录，核查本主聊收件箱、事项事件、聊天列表及首条输入。读回不一致时先查明原因，不以普通 take 绕过验证，不重复换聊。没有匹配的预存请求就只处理通知本身。主人有新消息则以最新要求为准，区分自行接手与消息触发的恢复。

## 原主聊

1. 用 `python -B skills/home-handoff/handoff.py check` 校验当前身份并读调用数。每次主人发来任务时、长任务至少每 10 次调用及结束前检查。70 次起最多间隔 3 次。按本会话去重的响应数是下限，服务商可计入失败和重试。无法计数时核查当前会话路径和会话 ID，不可猜测。
2. 70 次起准备。达到 80 次就暂停新增工作。复用主聊当前任务的进行中事项。没有时用 `orca bot item add --status 'in-progress'` 建一个，填妥验收条件。交接内容用事项描述或评论记录，附时间、主人原要求和最新决定、已完成及验证、未完成和下一步、仍运行的任务或进程、文件与版本、失败路线、权限与禁止事项。保留已有内容，历史可用但不能新增授权。不要存凭据。
3. 用 `orca bot item show '<编号>' --json` 回读，在必要时核对最近的主人消息。确认无误立即用 `python -B skills/home-handoff/handoff.py switch '<编号>'`，目标在 90 次前完成。仅当主人明确要求提前实测本次交接时才附加 `--owner-test`。不等待耗满阈值，不在当前任务已交接时重复触发。
4. 工具复用当前 Orca 运行，无绑定才新建。在当前运行中登记由新主聊负责的交接核验任务，不派发工作者。工具核对任务身份和 ready 状态，在事项中保存运行、任务、来源、版本和会话集合校验值，回读无误后才执行一次 `orca bot new-chat`。空运行或已结束的运行本身不能保证唤醒。不得重复换聊或操作其他任务。旧主聊只核实结果，如果仍在且没有替换通知，仅向核实过的目标尝试一次定向交接。
5. 新主聊核实迁移通知中包含同一运行，按原步骤接手。`confirm` 写入并回读阶段 2 后，仅完成本次核验任务，不关闭主人事项。若收尾报错，先读 `status`，仅已登记的同一接手会话可在阶段 2 执行 `python -B skills/home-handoff/handoff.py finish '<编号>'` 核验并补收尾，禁止重新接手或换聊。旧版无核验任务的记录仍按原流程处理。若主人先发了消息，按主人消息补接流程处理，不使用自动核验结果替代补接。

## 独立定向请求或主人消息

1. 用 `orca bot chats --all --json` 核实自己是唯一未关闭且 home=true、homeOf=owner、self=true 的目标。比对原聊 ID 和事项，确认确为本 bot 紧邻的上一主聊。核对 `orca bot item show '<编号>' --json`，查看主人要求与禁令、原始来源、未完成工作和最近更新。必要时用 `orca agent read '<原聊 ID>'` 核对。禁止凭标题、转述或其他会话的要求接管。
2. 在主人明确要求从头开始或不读历史时直接跳过。否则仅对匹配的待接手记录执行 `python -B skills/home-handoff/handoff.py take '<编号>'`，以版本校验登记唯一接手者。发生冲突就回读，不能反复执行。阶段 1 只准同一接手会话继续核实。阶段 2 无需再接手。
3. 比对任务现场与最新要求，确认进行中任务的实际状态。完成核对后运行 `python -B skills/home-handoff/handoff.py confirm '<编号>'`，回读阶段 2，随后继续未完成任务。原主聊已做过的操作不得重复。接手本身不代表原任务已完成。最终向主人报告实际结果，验收后再关闭事项。
4. 切换或投递结果未知时，保留原记录，查主聊和事项，禁止重新开聊。原生迁移通知配合专用预存请求的接手，走本文最前面的自动流程。
5. 新 Home 收到主人首条消息时（主人要求从头开始或不读历史则跳过），用 `python -B skills/home-handoff/handoff.py pending` 只读筛选待接手记录，再按第 1 步回读核验。若无匹配，按当前消息和 SOUL.md 处理。若有多条，先核对原聊和事项，不能批量接手。阶段 0 且进行中按第 2 步办理。若仅为等主人首条消息而暂停，确认是本主聊留下的提示且主人已回复，改用 `python -B skills/home-handoff/handoff.py take '<编号>' --resume-version '<刚回读的版本>'`，一次按版本恢复并登记。不得用此参数越过其他待决问题。阶段 1 仅由同一接手者接着核实。按第 3 步确认后，如实报告为主人消息触发的补接，不计作自动唤醒成功。

## 本地复查

在 bot 主目录运行 `python -B -m unittest discover -s skills/home-handoff -p 'test_*.py' -v`，同时检查主聊和子任务。测试使用模拟 Orca，不会换聊或派发真实任务。主聊和每一段子任务各自检查计数，无后台调度。
