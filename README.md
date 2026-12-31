# Orca Home Handoff

**让 Orca 的主人主聊和本机 Codex 子任务接着做未完成的工作。** 1.1.1 修复了没有活跃任务时换聊可能无法唤醒新 Home 的问题。主聊在换聊前登记一项交接核验任务，新 Home 核实进度并接手后将其完成。整个过程无需额外启动子任务。

A local Python installer for Orca Codex bots. Version 1.1.1 registers a verification task before switching Home chats so Orca can notify the new Home even when no other tasks are active. Local Codex workers launched through `worker.py start` can also resume in their original workspace.

[下载 main 源码 ZIP](https://github.com/pmssl/orca-home-handoff/archive/refs/heads/main.zip) · [安装与恢复](home-handoff-installer/README.md) · [子任务流程](home-handoff-installer/payload/WORKER.md.in) · [MIT 许可](LICENSE)

## 快速开始

需要 Python 3.11 或更高版本和 Orca CLI。目标 bot 需要能读取本机 Codex 会话日志、Orca 主聊迁移通知及子任务回执。已在 Windows 上测试。

下载并解压上方源码 ZIP，在包含 `home-handoff-installer` 的目录打开 PowerShell。把“目标名称”替换成你授权的 bot 名称或完整 ID。如需单文件安装包，可按下文从源码构建 1.1.1。[v1.1.0 的安装包](https://github.com/pmssl/orca-home-handoff/releases/download/v1.1.0/home-handoff-1.1.0.zip) 支持子任务续接，但未包含本次唤醒修复。[v1.0.0 的安装包](https://github.com/pmssl/orca-home-handoff/releases/download/v1.0.0/home-handoff-1.0.0.zip) 仅支持主聊续接。

```powershell
# 离线测试不会换聊或派发真实任务
python -B home-handoff-installer test

# 首次安装，先预演并核对目标
python -B home-handoff-installer install --bot '目标名称' --dry-run
python -B home-handoff-installer install --bot '目标名称'
python -B home-handoff-installer status --bot '目标名称'
```

已使用 1.0.0 或 1.1.0 安装的 bot 可直接升级。省略 `--threshold` 会保留原有阈值。

```powershell
python -B home-handoff-installer upgrade --bot '目标名称' --dry-run
python -B home-handoff-installer upgrade --bot '目标名称'
python -B home-handoff-installer status --bot '目标名称'
```

安装器在指定 bot 的 `SOUL.md` 中管理一段带标记的规则，并写入 `skills/home-handoff`。备份保存在该 bot 的 `.home-handoff-backups`。请等交接和使用本技能的任务结束后再升级或卸载。主聊下次加载规则后生效。

## 哪些子任务会接力

只有安装新版技能的 bot，在主人 Home 通过 `worker.py start` 新派的本机 Orca Codex 任务会接入。已有任务、普通 `worker-start`、远程任务、嵌套 worker 和 Codex 内置子线程都不受影响。其他 bot 需要分别安装。

1. 主聊把任务关联到进行中的 Orca 事项。每个子会话独立计数，完成任务时照常报告。
2. 达到阈值仍有工作时，子会话记录已完成内容、下一步和权限边界，发送一次 `worker_done` 后停止。
3. 主聊核对真实回执、派发记录、会话计数、工作区和当前授权。确认仍有待办后，先在事项中登记下一段，再在同一工作区启动新会话。重复回执不会重复派发。取消、记录冲突或启动结果不明时，保留现场供核查。

## 何时交接

主聊和每段子任务共用所在 bot 的阈值。默认从第 70 次开始整理，在检测到达到 80 次时发起交接。计数按当前 Codex 会话的响应 ID 去重，属于本地观测下限。检查由各会话在工作时执行，没有后台监控。检查间隔、请求重试、日志延迟和通知中断都可能影响进度，**无法保证在服务商计满 100 次前完成交接**。

## 主聊如何换聊

1. 旧主聊在当前任务的 Orca 事项中记录需求、进度、下一步和权限，登记交接核验任务，确认任务就绪后写入定向请求，再执行一次换聊。
2. 新主聊验证当前 bot、紧邻旧主聊、唯一新增的主人 Home、事项版本和作者，并核对收件箱中的迁移凭据、运行编号和核验任务。
3. 新主聊登记唯一接手者，核对任务现场后确认接手。此时只完成交接核验任务，原事项保持进行中。遇到目标不唯一或证据缺失时保留现场，避免重复换聊或重复执行任务。

只有自动登记前没有主人补发消息、触发来源为 `orca-replacement` 且交接已到阶段 2，才算自动接手成功。缺少迁移通知时，主人下一条消息可触发恢复核验。主人要求从头开始或不读历史时跳过恢复。

## 管理多个 bot

```powershell
python -B home-handoff-installer install --bot '目标一' --bot '目标二'
python -B home-handoff-installer upgrade --bot '目标一' --threshold '60'
python -B home-handoff-installer uninstall --bot '目标一'
```

可用 `--home` 指定非默认目录。再次安装相同版本会保留现有阈值和规则。升级或卸载前检查文件是否经过手工编辑。批量写入异常时会尝试回滚，并报告备份位置。

## 构建单文件安装包

在仓库根目录运行以下命令。生成的 `home-handoff-1.1.1.zip` 可以用 Python 直接运行，无需解压。安装器测试使用临时目录，交接测试模拟 Orca，不触发真实换聊。

```powershell
python -B home-handoff-installer/test_install.py -v
python -B home-handoff-installer/build.py
python -B home-handoff-installer/dist/home-handoff-1.1.1.zip test
```

[安装器入口](home-handoff-installer/__main__.py) · [交接脚本模板](home-handoff-installer/payload/handoff.py.in) · [子任务脚本模板](home-handoff-installer/payload/worker.py.in) · [主聊测试](home-handoff-installer/payload/test_handoff.py.in) · [子任务测试](home-handoff-installer/payload/test_worker.py.in) · [安装测试](home-handoff-installer/test_install.py)

## 使用边界

- 安装包不包含真实 bot 数据。交接时会通过 Orca CLI 读取本 bot 的会话、事项和收件箱，并在事项及子任务回执中记录进度。请勿把密钥写进交接内容或公开本地备份。
- 实际交接依赖 Orca 的原生迁移通知和 Codex 的本地日志格式。安装自检只能验证本地安装和模拟流程。真实换聊会中断旧主聊，子任务实测会派发两段固定算术任务。仅在主人明确要求时实测，提前交接的结果不能证明自然达到阈值时的成功率。
- 本项目为独立工具，与 Orca 或 OpenAI 无官方隶属关系。分发软件时请同时保留 [MIT 许可证](LICENSE)。
