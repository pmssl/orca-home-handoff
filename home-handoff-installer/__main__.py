"""Portable, local-only installer for the Orca Codex Home skill."""
import argparse
import contextlib
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
from uuid import UUID, uuid4
from datetime import datetime, timezone
import zipfile

VERSION = "1.1.1"
SELFTEST_COUNT = 56
V1_FILES = ("SKILL.md", "handoff.py", "test_handoff.py")
FILES = (*V1_FILES, "worker.py", "test_worker.py", "WORKER.md")
STATE = "install.json"
BACKUPS = ".home-handoff-backups"
LOCK = ".home-handoff.lock"
START = b"<!-- orca-home-handoff:begin -->"
END = b"<!-- orca-home-handoff:end -->"
ROOT = Path(__file__).resolve().parent


def require(ok, why):
    if not ok:
        raise ValueError(why)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def load_json(data):
    result = json.loads(data.decode("utf-8-sig"))
    require(isinstance(result, dict), "需要 JSON 对象")
    return result


def encode(data):
    return (json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode()


def bundle():
    names = ["payload/" + n + ".in" for n in (*FILES, "SOUL.md")]
    if ROOT.is_file():
        with zipfile.ZipFile(ROOT) as z:
            manifest = load_json(z.read("manifest.json"))
            require(manifest["version"] == VERSION, "安装包版本不一致")
            expected = manifest["files"]
            require(sorted(z.namelist()) == sorted([*expected, "manifest.json"])
                    and set(names) <= expected.keys()
                    and all(digest(z.read(k)) == v for k, v in expected.items()), "安装包内容校验失败")
            raw = {k: z.read(k) for k in names}
    else:
        raw = {k: (ROOT / k).read_bytes() for k in names}
    return {Path(k).stem: v.decode("utf-8-sig").replace("\r\n", "\n") for k, v in raw.items()}


def threshold(n):
    require(type(n) is int and n >= 11, "阈值至少为 11，以便提前 10 次准备")
    return n


def render(payload, identity, limit, nl):
    threshold(limit)
    require(str(UUID(identity)) == identity, "bot ID 不是规范的 UUID")
    tokens = {"__BOT_ID__": identity, "__LIMIT__": str(limit), "__PREPARE__": str(limit-10),
              "__URGENT__": str(limit+5), "__RECOVERY__": str(limit+10)}
    def fill(name):
        text = payload[name]
        for token, value in tokens.items():
            text = text.replace(token, value)
        return (text.rstrip() + "\n").encode()
    block = nl*2 + START + nl + fill("SOUL.md").replace(b"\n", nl) + END + nl
    files = {name: fill(name) for name in FILES}
    files[STATE] = encode(dict(schema=1, version=VERSION, botId=identity, threshold=limit,
                               block=digest(block), files={k: digest(v) for k, v in files.items()}))
    return block, files


def local(path):
    if os.path.lexists(path):
        info = path.lstat()
        require(not path.is_symlink() and not (getattr(info, "st_file_attributes", 0)
                & stat.FILE_ATTRIBUTE_REPARSE_POINT), f"不操作链接或重解析点 {path}")
    return path


def read(path):
    require(local(path).is_file(), f"缺少文件 {path}")
    return path.read_bytes()


def identity(home):
    meta = load_json(read(home / "bot.json"))
    uid, name = meta.get("id"), meta.get("name")
    require(isinstance(uid, str) and str(UUID(uid)) == uid and isinstance(name, str) and name.strip(),
            f"bot.json 缺少有效的 id 或 name，目录 {home}")
    return uid, name, meta.get("agent")


def targets(args):
    if args.bot:
        root = local(Path(args.root).expanduser().absolute())
        possible = []
        for p in root.iterdir():
            if not p.is_dir() or not (p / "bot.json").is_file():
                continue
            try:
                uid, name, _ = identity(local(p))
            except (ValueError, OSError):
                continue
            possible.append((p, uid, name))
        result = []
        for key in args.bot:
            hits = [p for p, uid, name in possible if uid == key or name == key]
            require(len(hits) == 1, f"无法唯一定位 {key}，请核实名称、ID 或 --home")
            result.append(hits[0])
    else:
        require(args.home or args.here, "请指定 --bot 名称或ID、--home 主目录或 --here")
        result = [local(Path(d).expanduser().absolute()) for d in (args.home or [Path.cwd()])]
    result = [p.resolve(strict=True) for p in result]
    require(len(set(result)) == len(result), "同一目标指定了多次")
    return sorted(result, key=str)


def snapshot(home):
    local(home)
    uid, name, agent = identity(home)
    require(agent == "codex", f"{name} 并非 Codex bot，无法使用 Codex 计数")
    soul = read(home / "SOUL.md")
    text = soul.decode("utf-8-sig")
    require("\0" not in text, "SOUL.md 需要 UTF-8 编码")
    folder = local(local(home / "skills") / "home-handoff")
    old, block, meta = {}, b"", {}
    if folder.exists():
        require(folder.is_dir(), f"{name} 目标技能目录有同名文件")
        entries = {p.name for p in folder.iterdir()}
        if "__pycache__" in entries and local(folder/"__pycache__").is_dir():
            entries.remove("__pycache__")
    else:
        entries = set()
    if entries:
        require((folder / STATE).is_file(),
                f"{name} 已有非本安装包管理的 home-handoff，已保护原版")
        metadata = read(folder / STATE)
        meta = load_json(metadata)
        expected = V1_FILES if meta.get("version") == "1.0.0" else FILES
        require(entries == {*expected, STATE}, f"{name} 技能文件有新增或缺失，保留现场")
        old = {k: read(folder / k) for k in expected}
        old[STATE] = metadata
        require(meta["schema"] == 1 and meta["botId"] == uid, "管理记录的 bot 身份或格式不匹配")
        threshold(meta["threshold"])
        require(meta["files"] == {k: digest(old[k]) for k in expected},
                f"{name} 的已安装技能有手工修改，停止覆盖")
        require(soul.count(START) == soul.count(END) == 1, "SOUL.md 管理标记缺失或重复")
        begin = soul.index(START)
        nl = b"\r\n" if soul.startswith(START+b"\r\n", begin) else b"\n"
        block = soul[max(0,begin-2*len(nl)):soul.index(END)+len(END)+len(nl)]
        require(block.startswith(nl*2+START) and block.endswith(END+nl) and digest(block) == meta["block"],
                "SOUL.md 管理段已修改，保留现场")
    else:
        require(not any(k in text for k in ("orca-home-handoff:", "skills/home-handoff",
                                             "收到主聊替换通知时立即核验", "主聊（Home）续接")),
                "SOUL.md 已含交接规则，保留原配置，避免重复安装")
    return dict(home=home, uid=uid, name=name, soul=soul, block=block, old=old, meta=meta)


def plan(home, action, requested, payload):
    before = snapshot(home)
    old, soul, block, meta = (before[k] for k in ("old", "soul", "block", "meta"))
    if action == "status":
        return before, soul, old, "installed" if old else "absent"
    if action == "uninstall":
        return before, soul.replace(block, b"", 1) if old else soul, {}, "uninstall" if old else "absent"
    require(action != "upgrade" or old, f"{before['name']} 尚未安装")
    if old:
        require(tuple(map(int, meta["version"].split("."))) <= tuple(map(int, VERSION.split("."))),
                "目标已安装更高版本，拒绝降级")
    limit = requested if requested is not None else meta.get("threshold", 80)
    nl = b"\r\n" if b"\r\n" in (block or soul) else b"\n"
    rule, files = render(payload, before["uid"], limit, nl)
    new_soul = soul.replace(block, rule, 1) if old else soul + rule
    operation = "upgrade" if old else "install"
    if old == files and soul == new_soul:
        operation = "unchanged"
    return before, new_soul, files, operation

def selftest(files):
    # Only execute newly rendered payloads, never code read from an installed bot.
    with tempfile.TemporaryDirectory(prefix="orca-handoff-") as tmp:
        root = Path(tmp) / "skills" / "home-handoff"
        root.mkdir(parents=True)
        for k in ("handoff.py", "test_handoff.py", "worker.py", "test_worker.py"):
            (root / k).write_bytes(files[k])
        code = ("import sys,unittest,os\nsys.path.insert(0,os.getcwd())\n"
                "suite=unittest.defaultTestLoader.discover(os.getcwd())\n"
                "result=unittest.TextTestRunner().run(suite)\nsys.exit(not result.wasSuccessful())")
        run = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", "-c", code],
                             cwd=root, capture_output=True, timeout=60)
        log = run.stderr.decode("utf-8", "replace")
        require(run.returncode == 0 and f"Ran {SELFTEST_COUNT} tests" in log and log.rstrip().endswith("OK"),
                "离线自检未通过\n" + log[-1600:])


@contextlib.contextmanager
def lock(home):
    path = home / LOCK
    try:
        f = path.open("x", encoding="utf-8")
    except FileExistsError:
        raise ValueError(f"存在安装锁 {path}，请先核对进程和备份")
    with f:
        f.write(str(os.getpid()))
    try:
        yield
    finally:
        path.unlink()


def atomic(path, data):
    temp = path.with_name("." + path.name + "." + uuid4().hex + ".tmp")
    with temp.open("xb") as f:
        try:
            if path.exists():
                os.chmod(temp, stat.S_IMODE(path.stat().st_mode))
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        except BaseException:
            f.close()
            temp.unlink(missing_ok=True)
            raise
    try:
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def backup(before):
    parent = local(before["home"] / BACKUPS)
    parent.mkdir(mode=0o700, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    dest = parent / (stamp + "-" + uuid4().hex[:10])
    dest.mkdir(mode=0o700)
    copies = {"SOUL.md": before["soul"]}
    if before["old"]:
        (dest / "home-handoff").mkdir()
        copies.update({"home-handoff/"+k: v for k, v in before["old"].items()})
    for name, data in copies.items():
        (dest / name).write_bytes(data)
        require(read(dest / name) == data, "备份回读不一致")
    return dest


def revert(path, prior, written):
    now = read(path) if path.exists() else None
    if now == prior:
        return
    require(now == written, f"回滚时发现并发修改 {path}")
    if prior is None:
        path.unlink()
    else:
        atomic(path, prior)


def mutate(job, undo):
    before, soul, files, _ = job
    home, old = before["home"], before["old"]
    folder = home / "skills" / "home-handoff"
    require(snapshot(home) == before, "准备期间目标发生变化，停止修改")
    if not old and not folder.exists():
        if not folder.parent.exists():
            folder.parent.mkdir()
            undo.append(folder.parent.rmdir)
        folder.mkdir()
        undo.append(folder.rmdir)

    def change(path, prior, after):
        if prior == after:
            return
        require((read(path) if path.exists() else None) == prior, f"写入前文件已改变 {path}")
        undo.append(lambda: revert(path, prior, after))
        if after is None:
            path.unlink()
        else:
            atomic(path, after)

    if not files:
        change(home/"SOUL.md", before["soul"], soul)
    for k in (*FILES, STATE):
        change(folder/k, old.get(k), files.get(k))
    if files:
        change(home/"SOUL.md", before["soul"], soul)
    elif not (folder/"__pycache__").is_dir():
        folder.rmdir()
        undo.append(folder.mkdir)
    current = snapshot(home)
    require(current["uid"] == before["uid"] and current["soul"] == soul and current["old"] == files,
            "安装后回读与计划不一致")


def commit(jobs):
    failures, undo, saved = [], [], {}
    with contextlib.ExitStack() as stack:
        for before, *_ in jobs:
            stack.enter_context(lock(before["home"]))
        for before, *_ in jobs:
            require(snapshot(before["home"]) == before, "检查后目标已变更")
            saved[before["uid"]] = str(backup(before))
        try:
            for job in jobs:
                mutate(job, undo)
        except BaseException as exc:
            for action in reversed(undo):
                try:
                    action()
                except Exception as error:
                    failures.append(str(error))
            for before, *_ in jobs:
                try:
                    require(snapshot(before["home"]) == before, "回滚后内容与原版不一致")
                except Exception as error:
                    failures.append(str(error))
            status = "回滚核验通过" if not failures else "请核查回滚 " + repr(failures)
            raise RuntimeError(f"{exc}。{status}。备份 {list(saved.values())}") from exc
    return saved


def main(argv=None):
    parser = argparse.ArgumentParser(description="Orca Codex 主聊和子任务自动续接 · 本地安装器")
    parser.add_argument("--version", action="version", version=VERSION)
    parser.add_argument("action", choices=["install", "upgrade", "status", "uninstall", "test"])
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--bot", action="append", help="名称或完整 UUID，多目标重复传入")
    group.add_argument("--home", action="append", help="明确指定 bot 主目录，可重复")
    group.add_argument("--here", action="store_true", help="当前工作目录是目标 bot 主目录")
    parser.add_argument("--root", default=str(Path.home()/".orca"/"bots"), help="--bot 的本地搜索根目录")
    parser.add_argument("--threshold", type=int, help="首次默认 80，更新默认保持原值")
    parser.add_argument("--dry-run", action="store_true", help="仅检查，预览改动")
    a = parser.parse_args(argv)
    require(sys.version_info >= (3,11), "需要 Python 3.11 或更高版本")
    if a.threshold is not None:
        require(a.action in ("install", "upgrade", "test"), "该操作不接受 --threshold")
        threshold(a.threshold)
    payload = bundle()
    if a.action == "test":
        require(not (a.bot or a.home or a.here), "test 仅在隔离目录自检，无需目标")
        for n in ([a.threshold] if a.threshold is not None else [80, 60]):
            selftest(render(payload, str(uuid4()), n, b"\n")[1])
            print(f"阈值 {n} · {SELFTEST_COUNT} 项离线测试通过")
        return
    homes = targets(a)
    jobs = [plan(d, a.action, a.threshold, payload) for d in homes]
    require(len({j[0]["uid"] for j in jobs}) == len(jobs), "多个目录指向同一 bot ID")
    for _, _, files, _ in jobs:
        if files and a.action in ("install", "upgrade"):
            selftest(files)
    changes = [j for j in jobs if j[3] in ("install", "upgrade", "uninstall")]
    saved = commit(changes) if changes and not a.dry_run else {}
    for before, _, files, operation in jobs:
        cfg = load_json(files[STATE]) if files else {}
        print(json.dumps(dict(bot=before["name"], botId=before["uid"], action=operation,
                              dryRun=a.dry_run, version=cfg.get("version"), threshold=cfg.get("threshold"),
                              backup=saved.get(before["uid"])), ensure_ascii=False))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        main()
    except (ValueError, OSError, RuntimeError, KeyError, TypeError, zipfile.BadZipFile,
            subprocess.TimeoutExpired) as error:
        print(json.dumps({"error": str(error)}, ensure_ascii=False))
        sys.exit(1)
