# Orca Home Handoff

**在 Orca 的 Codex bot 换主聊时，让新会话自动接上未完成的任务。** 旧主聊先保存进度，随后即使被 Orca 中断，新主聊仍可以通过原生迁移通知核验并接手，无需主人再发「继续」。

A local installer for automatic handoff between consecutive owner Home chats in Orca. It uses the Orca CLI and Python's standard library. Each Codex bot has its own identity, threshold, and handoff records.

[下载 v1.0.0](https://github.com/pmssl/orca-home-handoff/releases/download/v1.0.0/home-handoff-1.0.0.zip) · [版本与校验值](https://github.com/pmssl/orca-home-handoff/releases/tag/v1.0.0) · [安装与恢复说明](home-handoff-installer/README.md) · [MIT 许可](LICENSE)

## 快速开始

适用于本机的 Orca Codex bot。需要 Python 3.11 或更高版本、可用的 Orca CLI，以及目标 bot 对自身 Codex 会话日志和 Orca 主聊通知的访问权限。已在 Windows 上测试。

下载发行版中的 `home-handoff-1.0.0.zip`，无需解压。GitHub 自动生成的 Source code 压缩包用于查看和构建源码。在下载目录打开 PowerShell，把“目标名称”替换成你的 bot 名称或完整 ID。

```powershell
# 在临时目录运行模拟测试，不操作真实主聊
python -B home-handoff-1.0.0.zip test

# 先预演，再安装并回读状态
python -B home-handoff-1.0.0.zip install --bot '目标名称' --dry-run
python -B home-handoff-1.0.0.zip install --bot '目标名称'
python -B home-handoff-1.0.0.zip status --bot '目标名称'
```

安装会给指定 bot 的 `SOUL.md` 追加一段带标记的规则，并写入 `skills/home-handoff`。旧配置备份保存在该 bot 自己的 `.home-handoff-backups`。仅向你授权自动换聊的目标安装，避开正在交接的会话。现有会话可能要在下一次加载规则时才生效。

## 什么时候会换聊

默认按当前 Codex 会话的响应 ID 去重计数。从 70 次开始整理，在检测到达到 80 次时发起交接。计数是本地观测下限，检查由 bot 在工作期间执行，没有后台定时器。

1. 旧主聊在当前任务的 Orca 事项中记录需求、进度、下一步和权限，先写入定向请求，再执行一次换聊。
2. 新主聊验证当前 bot、紧邻旧主聊、唯一新增的主人 Home、事项版本、作者和实际收件箱中的迁移凭据。
3. 新主聊登记唯一接手者，核对任务现场后确认接手。遇到目标不唯一或证据缺失时保留现场，避免重复换聊或重复执行任务。

只有自动登记前没有主人补发消息、触发来源为 `orca-replacement` 且交接已到阶段 2，才算自动接手成功。缺少迁移通知时，主人下一条消息可触发恢复核验。主人要求从头开始或不读历史时跳过恢复。

## 管理多个 bot

```powershell
python -B home-handoff-1.0.0.zip install --bot '目标一' --bot '目标二'
python -B home-handoff-1.0.0.zip upgrade --bot '目标一' --threshold '60'
python -B home-handoff-1.0.0.zip uninstall --bot '目标一'
```

可用 `--home` 指定非默认目录。再次安装相同版本会保留现有阈值和规则。升级或卸载前检查文件是否经过手工编辑。批量写入异常时会尝试回滚，并报告备份位置。

## 从源码构建

在仓库根目录运行以下命令。安装器测试使用临时目录，交接测试模拟 Orca，不触发真实换聊。

```powershell
python -B home-handoff-installer/test_install.py -v
python -B home-handoff-installer/build.py
python -B home-handoff-installer/dist/home-handoff-1.0.0.zip test
```

[安装器入口](home-handoff-installer/__main__.py) · [交接脚本模板](home-handoff-installer/payload/handoff.py.in) · [交接测试](home-handoff-installer/payload/test_handoff.py.in) · [安装测试](home-handoff-installer/test_install.py)

## 使用边界

- 安装包不包含真实 bot 数据。交接时会通过 Orca CLI 读取本 bot 的会话、事项和收件箱，并把进度写入 Orca 事项。请勿把密钥写进交接内容或公开本地备份。
- 实际交接依赖 Orca 的原生迁移通知和 Codex 的本地日志格式。安装自检只能验证本地安装和模拟流程。真实换聊会中断当前主聊，仅在主人明确要求实测时进行。
- 本项目为独立工具，与 Orca 或 OpenAI 无官方隶属关系。分发软件时请同时保留 [MIT 许可证](LICENSE)。
