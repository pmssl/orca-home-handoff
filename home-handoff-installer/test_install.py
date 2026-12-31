"""Only disposable local homes and an in-memory Orca host. No live Orca writes."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import uuid
import zipfile

from build import manager as m, build, MEMBERS


def write_meta(folder, name, uid=None, agent="codex"):
    uid = uid or str(uuid.uuid4())
    (folder/"bot.json").write_bytes(m.encode(dict(id=uid, name=name, agent=agent)))
    return uid


def tree(folder):
    return {p.relative_to(folder).as_posix():p.read_bytes() if p.is_file() else None
            for p in folder.rglob("*")}


def run(args, cwd, ok=True):
    done = subprocess.run([sys.executable, "-B", "-X", "utf8", *map(str,args)], cwd=cwd,
                          capture_output=True, timeout=60, encoding="utf-8")
    if (done.returncode == 0) != ok:
        raise AssertionError((done.returncode, done.stdout, done.stderr))
    return done.stdout


class InstallTest(unittest.TestCase):
    def setUp(self):
        area = tempfile.TemporaryDirectory(prefix="orca test ")
        self.addCleanup(area.cleanup)
        self.root = Path(area.name).resolve()
        self.a = self.root/"bot-a"
        self.b = self.root/"bot-b"
        self.orig = b"\xef\xbb\xbf" + "# 私有设定\r\n\r\n仅限本地".encode()
        for d, name in [(self.a, "测试 bot"), (self.b, "test-b")]:
            d.mkdir()
            write_meta(d, name)
            (d/"SOUL.md").write_bytes(self.orig)
        self.skill = self.a/"skills"/"home-handoff"
        self.zip = build(self.root/"安装包 v1.zip")
        self.data = m.bundle()

    def cmd(self, *args, ok=True):
        return run([self.zip, *args], self.a, ok)

    def install(self):
        return json.loads(self.cmd("install", "--here"))

    def test_zip_idempotent_upgrade_uninstall(self):
        initial = tree(self.root)
        self.assertTrue(json.loads(self.cmd("install","--here","--dry-run"))["dryRun"])
        self.assertEqual(tree(self.root),initial)
        result = self.install()
        self.assertEqual((result["action"], result["threshold"]), ("install",80))
        self.assertEqual((Path(result["backup"])/"SOUL.md").read_bytes(), self.orig)
        before = tree(self.root)
        self.assertEqual(self.install()["action"], "unchanged")
        self.assertEqual(tree(self.root),before)
        extra = "\r\n## 后续新增的规则\r\n".encode()
        path = self.a/"SOUL.md"
        self.assertTrue(path.read_bytes().startswith(self.orig))
        self.assertNotIn(b"\n",path.read_bytes().replace(b"\r\n",b""))
        path.write_bytes(path.read_bytes()+extra)
        info = json.loads(self.cmd("upgrade","--home",self.a,"--threshold","60"))
        self.assertEqual(info["threshold"],60)
        backup = Path(info["backup"])
        self.assertEqual((backup/"home-handoff"/"handoff.py").read_bytes(),
                         before["bot-a/skills/home-handoff/handoff.py"])
        self.assertEqual(path.read_bytes().count(m.START),1)
        self.assertIn("达到 60 次", path.read_text(encoding="utf-8-sig"))
        self.assertIn("50 次起", (self.skill/"SKILL.md").read_text(encoding="utf-8"))
        self.assertEqual(self.install()["threshold"],60)
        self.assertEqual(json.loads(self.cmd("status","--here"))["action"],"installed")
        self.assertEqual(json.loads(self.cmd("uninstall","--here"))["action"],"uninstall")
        self.assertEqual(path.read_bytes(), self.orig+extra)
        self.assertFalse(self.skill.exists())
        self.assertEqual(json.loads(self.cmd("uninstall","--here"))["action"],"absent")
        self.assertEqual(json.loads(self.cmd("status","--here"))["action"],"absent")

    def test_two_bots_distinct_config(self):
        (self.b/"SOUL.md").write_bytes(b"# local\n")
        uid = m.identity(self.a)[0]
        keys = ("--bot",uid,"--bot","test-b","--root",self.root)
        self.cmd("install", *keys)
        self.cmd("upgrade","--root",self.root,"--bot","测试 bot","--threshold",95)
        self.cmd("upgrade",*keys)
        rows = [json.loads(s) for s in self.cmd("status",*keys).splitlines()]
        self.assertEqual({s["bot"]:s["threshold"] for s in rows},{"测试 bot":95,"test-b":80})
        self.assertIn(uid, (self.skill/"handoff.py").read_text(encoding="utf-8"))
        self.assertNotIn(uid,(self.b/"skills/home-handoff/handoff.py").read_text(encoding="utf-8"))
        self.cmd("uninstall", *keys)
        self.assertEqual((self.b/"SOUL.md").read_bytes(), b"# local\n")

    def test_upgrade_from_original_three_files(self):
        uid = m.identity(self.a)[0]
        with patch.object(m, "VERSION", "1.0.0"), patch.object(m, "FILES", m.V1_FILES):
            m.commit([m.plan(self.a, "install", 60, self.data)])
        old = m.snapshot(self.a)
        self.assertNotIn("worker.py",old["old"])
        out = json.loads(self.cmd("upgrade", "--here"))
        self.assertEqual((out["action"], out["threshold"], out["version"]), ("upgrade", 60, m.VERSION))
        self.assertEqual((Path(out["backup"])/"home-handoff"/"install.json").read_bytes(),
                         old["old"]["install.json"])
        self.assertEqual(m.snapshot(self.a)["meta"]["botId"], uid)
        self.assertIn("到 60 次", (self.skill/"worker.py").read_text(encoding="utf-8"))
        self.assertIn("50 次起", (self.skill/"WORKER.md").read_text(encoding="utf-8"))
        self.assertEqual(self.install()["action"], "unchanged")
        self.cmd("uninstall", "--here")
        self.assertEqual((self.a/"SOUL.md").read_bytes(), self.orig)

    def test_upgrade_new_release(self):
        self.install()
        major, minor, patchlevel = m.VERSION.split(".")
        new_version = f"{major}.{minor}.{int(patchlevel) + 1}"
        with patch.object(m,"VERSION",new_version):
            job = m.plan(self.a, "upgrade", None, self.data)
            self.assertEqual(job[-1], "upgrade")
            m.commit([job])
        self.assertEqual(m.snapshot(self.a)["meta"]["version"], new_version)
        self.cmd("install", "--here", ok=False)
        self.assertEqual(m.snapshot(self.a)["meta"]["version"], new_version)

    def test_real_rendered_module(self):
        self.install()
        done = run([self.skill/"test_handoff.py"], self.a)
        self.assertIsInstance(done, str)
        s = importlib.util.spec_from_file_location("rendered",self.skill/"handoff.py")
        h = importlib.util.module_from_spec(s)
        s.loader.exec_module(h)
        row = dict(id="self", home=True, homeOf="owner", closed=False, self=True)
        meta = h.local_meta()
        def fake(*args, **kwargs):
            if args == ("bot","list"):
                return {"bots":[dict(meta,self=True)]}
            if args == ("bot","chats","--all"):
                return dict(bot=meta["name"],chats=[row])
            self.fail(args)
        with patch.object(h,"cli",fake), patch.object(h,"count",return_value=70), \
                patch.object(h,"thread",return_value="x"), patch.dict(h.os.environ,ORCA_AGENT_SESSION_ID="self"), \
                patch.object(sys,"argv",["handoff.py","check"]):
            self.assertEqual(h.main()["stage"],"prepare")
            meta["name"]="renamed"
            write_meta(self.a, meta["name"], meta["id"])
            self.assertEqual(h.validate_bot(),"renamed")
            write_meta(self.a, meta["name"])
            with self.assertRaises(ValueError):
                h.validate_bot()

    def test_protect_manual_install_and_conflicts(self):
        self.skill.mkdir(parents=True)
        (self.skill/"handoff.py").write_bytes(b"# custom")
        prior = tree(self.root)
        for op in ["install","upgrade","uninstall"]:
            self.cmd(op,"--here",ok=False)
        self.assertEqual(tree(self.root),prior)
        (self.b/"SOUL.md").write_bytes(b"# skills/home-handoff/handoff.py")
        self.cmd("install","--home",self.b,ok=False)
        self.assertFalse((self.b/"skills").exists())

    def test_detect_user_modifications(self):
        self.install()
        for path in (self.skill/"handoff.py", self.a/"SOUL.md", self.skill/"extra"):
            with self.subTest(file=path.name):
                prior = path.read_bytes() if path.exists() else None
                path.write_bytes(prior.replace(m.START,m.START+b"edited") if path.name == "SOUL.md"
                                 else b"do not remove")
                edited = tree(self.root)
                for op in ("upgrade","uninstall"):
                    self.cmd(op,"--here",ok=False)
                self.assertEqual(edited,tree(self.root))
                if prior is None:
                    path.unlink()
                else:
                    path.write_bytes(prior)

    def test_python_cache_survives_update_uninstall_reinstall(self):
        self.install()
        cache = self.skill/"__pycache__"
        cache.mkdir()
        data = cache/"untouched.pyc"
        data.write_bytes(b"untouched")
        self.cmd("upgrade","--here","--threshold",65)
        self.cmd("uninstall","--here")
        self.assertEqual(data.read_bytes(),b"untouched")
        self.assertEqual(json.loads(self.cmd("status","--here"))["action"],"absent")
        self.assertEqual(self.install()["action"],"install")
        self.assertEqual(data.read_bytes(),b"untouched")

    def test_bad_targets_and_threshold(self):
        write_meta(self.b,"测试 bot")
        prior = tree(self.root)
        for flags in [[],["--bot","测试 bot","--root",self.root],["--home",self.a,"--home",self.a],
                      ["--bot","unavailable","--root",self.root],["--here","--threshold",10],
                      ["--home",self.root]]:
            self.cmd("install",*flags,ok=False)
        self.assertEqual(tree(self.root),prior)

    def test_incompatible_preflight_cancels_batch(self):
        write_meta(self.b,"unavailable",agent="other")
        prior = tree(self.root)
        self.cmd("install","--home",self.a,"--home",self.b,ok=False)
        self.assertEqual(tree(self.root),prior)

    def test_stale_data_and_lock(self):
        job = m.plan(self.a, "install", None, self.data)
        (self.a/m.LOCK).write_text("in use")
        with self.assertRaises(ValueError):
            m.commit([job])
        self.assertEqual((self.a/m.LOCK).read_text(),"in use")
        (self.a/m.LOCK).unlink()
        (self.a/"SOUL.md").write_bytes(b"newer")
        with self.assertRaises(ValueError):
            m.commit([job])
        self.assertEqual((self.a/"SOUL.md").read_bytes(),b"newer")
        self.assertFalse(self.skill.exists())

    def test_rollback_both_targets(self):
        for action in ("install", "upgrade", "uninstall"):
            with self.subTest(action=action):
                if action == "upgrade":
                    m.commit([m.plan(p,"install",80,self.data) for p in (self.a,self.b)])
                before = [m.snapshot(d) for d in (self.a,self.b)]
                jobs = [m.plan(d,action,60,self.data) for d in (self.a,self.b)]
                atom = m.atomic
                def interrupt(path,data):
                    if path == self.b/"SOUL.md":
                        raise OSError("simulated interruption")
                    return atom(path,data)
                with patch.object(m,"atomic",interrupt), self.assertRaisesRegex(RuntimeError,"回滚核验通过"):
                    m.commit(jobs)
                self.assertEqual(before,[m.snapshot(d) for d in (self.a,self.b)])
                for d in (self.a,self.b):
                    self.assertFalse((d/m.LOCK).exists())

    def test_rollback_after_partial_removal(self):
        self.install()
        before = m.snapshot(self.a)
        job = m.plan(self.a,"uninstall",None,self.data)
        real = Path.unlink
        def fail(p,*args,**kwargs):
            if p == self.skill/"test_handoff.py":
                raise PermissionError("simulated open file")
            return real(p,*args,**kwargs)
        with patch.object(Path,"unlink",fail),self.assertRaisesRegex(RuntimeError,"回滚核验通过"):
            m.commit([job])
        self.assertEqual(before,m.snapshot(self.a))

    def test_package_reproducible_no_personal_data(self):
        second = build(self.root/"other.zip")
        self.assertEqual(self.zip.read_bytes(), second.read_bytes())
        with zipfile.ZipFile(second) as archive:
            self.assertEqual(set(archive.namelist()), {*MEMBERS,"manifest.json"})
            for name in archive.namelist():
                content = archive.read(name).decode("utf-8")
                for private in (str(m.ROOT), str(self.root), m.identity(self.a)[0], m.identity(self.b)[0]):
                    self.assertNotIn(private,content)
                self.assertNotRegex(content, r"(?i)\b[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\b")
        broken = self.root/"broken.zip"
        with zipfile.ZipFile(second) as src,zipfile.ZipFile(broken,"w") as out:
            for key in src.namelist():
                data = src.read(key)
                out.writestr(key, data+b"!" if key == "payload/SKILL.md.in" else data)
        self.assertIn("校验失败",run([broken,"install","--here"],self.a,ok=False))
        self.assertFalse(self.skill.exists())

    def test_failed_self_check_does_not_write(self):
        invalid = dict(self.data)
        invalid["handoff.py"] = "raise ValueError('bad runtime')"
        before = tree(self.a)
        with patch.object(m,"bundle",return_value=invalid),self.assertRaises(ValueError):
            m.main(["install","--home",str(self.a)])
        self.assertEqual(before,tree(self.a))

    def test_late_conflict_preserves_external_edits(self):
        jobs = [m.plan(d,"install",None,self.data) for d in (self.a,self.b)]
        real = m.atomic
        def concurrent(path,data):
            if path == self.b/"skills/home-handoff/handoff.py":
                (self.b/"SOUL.md").write_bytes(b"another writer")
            return real(path,data)
        with patch.object(m,"atomic",concurrent),self.assertRaisesRegex(RuntimeError,"请核查回滚"):
            m.commit(jobs)
        self.assertEqual((self.b/"SOUL.md").read_bytes(),b"another writer")
        self.assertEqual((self.a/"SOUL.md").read_bytes(),self.orig)
        self.assertFalse(self.skill.exists())


if __name__ == "__main__":
    unittest.main()
