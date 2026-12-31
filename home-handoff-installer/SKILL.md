---
name: home-handoff-installer
description: 为指定的本地 Orca Codex bot 安装、批量更新、配置、检查或卸载主人主聊自动续接。仅用于管理安装包，处理实际换聊时使用目标 bot 自己的 home-handoff。
---

# 管理主聊续接安装包

在本 bot 主目录用 `python -B skills/home-handoff-installer` 执行。对主人指定的目标使用完整名称或 UUID。目标不明确时先用 `orca bot list` 确认范围。安装启用后仅适用于该 bot 自己的主人 Home。用户只询问方案或要求制作安装包时，不替其部署、换聊或发布。

- `test` 离线自检，不触碰真实会话。
- `install --bot '<名称>' --dry-run` 预演。核对目标 ID、阈值与用户授权后去掉 `--dry-run` 执行。多目标重复传入 `--bot`。首次阈值默认 80。
- `upgrade --bot '<名称>' --threshold '60'` 更新并改为 60 次，省略阈值保留原值。
- `status --bot '<名称>'` 回读校验，`uninstall --bot '<名称>'` 仅卸载包管理的内容。
- 目标已手工部署或规则冲突时保留现场。安装与自检不等于新主聊实测成功。只有主人明确要求才可实测换聊，须由目标 bot 在其主人 Home 执行。

分发版用 `python -B skills/home-handoff-installer/build.py` 生成。交付前运行 `python -B skills/home-handoff-installer/test_install.py -v` 和成品 ZIP 的 `test`。需要离线分发、恢复说明时读 `README.md`。只分发生成的 ZIP，勿包含本机配置、备份或会话。
