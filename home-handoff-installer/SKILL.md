---
name: home-handoff-installer
description: 为指定的本机 Orca Codex bot 安装、升级、检查或卸载主人主聊和子任务自动续接。处理实际交接时使用目标 bot 自己的 home-handoff。
---

# 管理主聊和子任务续接安装包

在本 bot 主目录用 `python -B skills/home-handoff-installer` 执行。对主人指定的目标使用完整名称或 UUID。目标不明确时先用 `orca bot list` 确认范围。安装后适用于该 bot 的主人 Home，以及从这个 Home 通过 `worker.py start` 新派的本机 Orca Codex 子任务。用户只询问方案或要求制作安装包时，不替其部署、换聊或发布。

- `test` 离线检查主聊和子任务，不触碰真实会话。
- `install --bot '<名称>' --dry-run` 预演。核对目标 ID、阈值与用户授权后去掉 `--dry-run` 执行。多目标重复传入 `--bot`。首次阈值默认 80。
- `upgrade --bot '<名称>'` 可从受管理的 1.0.0 升级，保留原阈值。需要调整时附加 `--threshold '60'`。主聊和每段子任务共用阈值，分别计数。
- `status --bot '<名称>'` 回读校验，`uninstall --bot '<名称>'` 仅卸载包管理的内容。
- 有交接或接入续接的子任务仍在运行时，暂缓更新和卸载。目标已手工部署或规则冲突时保留现场。只有主人明确要求才可实测换聊或子任务接力，由目标 bot 在其主人 Home 执行。

分发版用 `python -B skills/home-handoff-installer/build.py` 生成。交付前运行 `python -B skills/home-handoff-installer/test_install.py -v` 和成品 ZIP 的 `test`。需要离线分发、恢复说明时读 `README.md`。只分发生成的 ZIP，勿包含本机配置、备份或会话。
