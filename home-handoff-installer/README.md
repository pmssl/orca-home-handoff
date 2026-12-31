# Orca 主聊和子任务自动续接安装包 1.1.1

1.1.1 在主聊换聊前登记并核对待办的交接核验任务。即使本来没有活跃的编排任务，Orca 也有真实工作需要迁移。新主聊核验来源和现场后完成该任务。此过程不会启动额外工作者。若确认后收尾失败，仅由同一接手会话按 SKILL.md 的 finish 步骤核实。

适用于本机已有的 Orca Codex bot，使用 Python 3.11 及以上版本和标准库。目标 bot 需要能使用 Orca CLI、读取本机 Codex 会话日志、核对主聊迁移通知和子任务回执。其他引擎的计数方式尚未适配。

## 快速使用

下文的 `home-handoff-1.1.1.zip` 由 `python -B build.py` 在安装器目录的 `dist` 下生成。可直接在 ZIP 所在目录用 PowerShell 运行，无需解压。使用源码时，在仓库根目录把命令中的 ZIP 文件名替换为 `home-handoff-installer` 即可。把“目标名称”替换成你授权启用自动续接的 bot 名称或完整 ID。先预览，再安装并回读。

```powershell
python -B home-handoff-1.1.1.zip install --bot '目标名称' --dry-run
python -B home-handoff-1.1.1.zip install --bot '目标名称'
python -B home-handoff-1.1.1.zip status --bot '目标名称'
```

也可以把 ZIP 交给目标 bot 并告诉它“在你自己的主目录使用这个包的 install --here，启用主人主聊和本机子任务自动续接，安装后检查状态，不做真实换聊或派发”。由 bot 在自己的主目录通过 ZIP 的实际路径执行。

- `--bot` 在当前用户的 `.orca/bots` 下按 `bot.json` 精确匹配。重名用完整 ID。非默认目录可加 `--root '本机 bots 根目录'`，或者用 `--home '目标 bot 主目录'` 代替 `--bot`。
- 运行安装命令即为指定 bot 配置主人授权的主聊和子任务自动续接。只向本机明确授权的目标部署。更新或卸载前先让交接和使用该技能的子任务结束。现有对话可能仍使用旧指令，以下次加载 SOUL.md 的主聊为准。
- 成功会显示目标、版本、阈值和本机备份目录。初装默认为 80 次，从第 70 次开始准备。统计当前 Codex 会话中不同的响应 ID，属于本地观测下限，非用户消息数。由 bot 在工作时检查，无常驻进程。
- 只追加带边界标记的 SOUL.md 规则和 `skills/home-handoff`。保留原有权限，不读取其他 bot 的对话。安装、自检和预演都不会新建主聊或触发真实交接。

## 子任务如何接力

1. 目标 bot 的主人 Home 加载新规则后，使用 `skills/home-handoff/worker.py start` 派发本机 Orca Codex 新任务，关联对应的进行中事项。安装不会重启已有任务。其他 bot、远程任务、嵌套任务、直接使用 `worker-start` 的任务和 Codex 内置子线程不受影响。
2. 主聊和每段子任务使用该 bot 的同一阈值，各自从自己的会话日志计数。子任务到达阈值且仍有工作时保存进度，发出一次 `worker_done` 后停止。已完成的任务照常报告结果。
3. 主聊核验回执、原派发、工作区、会话计数、事项和授权，登记下一段后，在同一工作区新开 Codex 会话继续。遇到取消、重复回执或启动结果不明时，先核对记录，避免重复派发。详细流程见安装后的 `skills/home-handoff/WORKER.md`。

检查由各会话主动执行。检查间隔、请求重试、日志延迟或通知中断都可能影响时机。即使阈值设为 80，也无法保证在服务商计满 100 次前完成交接。

## 从 1.0.0 或 1.1.0 升级

用新版安装器升级原先由 1.0.0 或 1.1.0 管理的 bot，无需先卸载。省略 `--threshold` 可保留原值。预演只显示计划，实际升级才会备份并写入。最后检查 `status` 返回的版本为 `1.1.1` 且阈值符合预期。

```powershell
python -B home-handoff-1.1.1.zip upgrade --bot '目标名称' --dry-run
python -B home-handoff-1.1.1.zip upgrade --bot '目标名称'
python -B home-handoff-1.1.1.zip status --bot '目标名称'
```

## 自检、批量操作及卸载

```powershell
python -B home-handoff-1.1.1.zip test
python -B home-handoff-1.1.1.zip install --bot '目标一' --bot '目标二'
python -B home-handoff-1.1.1.zip upgrade --bot '目标一' --threshold '60'
python -B home-handoff-1.1.1.zip upgrade --bot '目标一' --bot '目标二'
python -B home-handoff-1.1.1.zip uninstall --bot '目标一'
```

安装和升级会先在临时目录做离线测试。重复执行相同安装不会重复追加规则。使用新版 ZIP 执行 upgrade 可统一更新已管理的 bot，省略阈值会保留各自的设置。自定义阈值至少 11 次以容纳提前 10 次准备的窗口，建议给新主聊留足接手和工作的调用次数。所有修改命令都支持 `--dry-run`。

## 核验和恢复

- `test` 默认在阈值 80 和 60 下分别模拟主聊和子任务交接，`status` 校验本地安装内容。目标 bot 可在自己的主人 Home 运行 `python -B skills/home-handoff/handoff.py check` 和 `python -B skills/home-handoff/handoff.py pending`，只读验证身份和计数。
- 真实换聊会中断原会话。仅在主人明确要求实测时，由目标 bot 按其技能说明执行。只有新主聊自行完成登记及现场确认，阶段 2、触发来源 orca-replacement 且接手前主人消息为零，才算自动接手成功。子任务实测另需主人明确授权。两段算术实测使用提前交接，不能证明自然达到阈值时的成功率。
- 批量操作会先检查所有目标。修改前在每个目标自己的 `.home-handoff-backups` 中备份原 SOUL.md 和已有托管文件。卸载会保留备份和管理段外的内容。备份可能包含私有规则，请保留在本机。
- 发现手工版、目标身份不符、管理段或技能文件有修改时停止，不强行覆盖。卸载保留用户产生的 Python 缓存目录。写入异常时尝试回滚并核验。遇到断电、并发修改或遗留锁，先确认安装进程已停，检查目标和对应备份。按差异还原 SOUL.md 的管理段及同次备份中的 home-handoff 目录。首次安装的备份没有旧技能目录。保留其他编辑，确认现场后再清理该目标的遗留锁并检查状态。
- ZIP 内的 manifest.json 用于检查内容一致性。只运行来源可信的安装包。
