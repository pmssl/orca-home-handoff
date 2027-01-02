# Orca Home Handoff

[home-handoff](home-handoff/SKILL.md) 让本机 Orca Codex bot 在切换主人主聊时接续未完成的工作。它也能让由主聊派出的本机 Codex 子任务在原工作区分段继续。两者独立计数，无需后台进程。

## 启用

需要 Python 3.11 或更高版本、可用的 Orca CLI 和本机 Codex 会话日志。脚本只用 Python 标准库。请先让正在交接的任务结束。

1. 从 [main 下载源码](https://github.com/pmssl/orca-home-handoff/archive/refs/heads/main.zip) 并解压。只需将其中的 `home-handoff` 文件夹复制到目标 bot 主目录的 `skills` 下。确认路径为 `skills/home-handoff/SKILL.md`。
2. 由主人确认允许自动换聊和本机子任务接力后，将 [SOUL.example.md](SOUL.example.md) 中相应的规则合并进该 bot 的 `SOUL.md`。保留原有规则，已有续接段落时更新该段，避免重复。
3. 在目标 bot 的主人 Home 加载规则后，从 bot 主目录运行下面的只读检查。核对当前主聊、计数和待接手记录。脚本会把同一目录的 `bot.json` 与 Orca 返回的当前 bot 身份进行比对，无需手填 ID。

```powershell
python -B skills/home-handoff/handoff.py check
python -B skills/home-handoff/handoff.py pending
```

已有可用的 `home-handoff` 可以继续使用。更新前请备份技能目录和对应规则，保留自己的阈值设置。停用时，等交接及相关子任务结束后，移除对应的规则段和技能目录即可。

## 交接机制

- **主聊**在准备期整理进度，触发交接时保存开发断点和当前事项并发起换聊。新主聊核对来源、接收目标、版本、迁移凭据和现场，确认后继续未完成的任务。只有同一主人紧邻的上一段主聊可以作为历史来源。详见 [主聊流程](home-handoff/SKILL.md)。
- **本机子任务**由主聊通过 `worker.py start` 派发。每一段独立计数，达到阈值且仍有工作时提交进度并停止。主聊核验回执后，在原工作区启动下一段。已有普通任务、远程任务和嵌套子任务不受影响。详见 [子任务流程](home-handoff/WORKER.md)。
- **主、子任务共用 GPT 规则**。每个会话的 `check` 优先只读本机 Codex 的 `logs_2.sqlite`，从当前线程的 HTTP 响应读取 `X-Pirten-Handoff-Status`，也支持用量记录中的结构化响应头。`ok` 继续，`warn` 立即收口交接，`rotate_required` 停止旧会话请求并使用已有断点换新。脚本按检查时点读取日志，不在后台拦截请求。
- **本地兜底**。无有效响应头时，按当前会话去重调用数、助手历史消息数、输入上下文估算值判断。默认任一达到 70 次、70 轮、175000 token 就准备，80 次、80 轮、200000 token 就交接。日志延迟、请求重试和分词差异会影响估算。查看 `decisionSource`、`gatewayStatus` 和 `handoffDue` 了解判断依据。不要分享原始 HTTP 日志。
- **交接记录**。开发任务按技能保存五节 `HANDOFF.md` 和开场白。已有权限保持不变，共享工作区避免并行覆盖，自动续接单次失败即停止。

## 离线测试

在解压后的仓库根目录运行以下命令。测试使用模拟的 Orca，不会换聊或派发真实任务。

```powershell
python -B -m unittest discover -s home-handoff -p 'test_*.py' -v
```

## 许可

[MIT](LICENSE)
