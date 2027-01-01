"""Offline only. Never contact Orca, start a worker, or touch a project."""
from copy import deepcopy
from pathlib import Path
import json
import os
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, main
from unittest.mock import patch
from uuid import uuid4

import worker as w

T1, T2 = str(uuid4()), str(uuid4())
PROGRESS = dict(done="已处理 1..37，文件 a 版本 1", next="继续 38..100", limits="本机，不上传，无运行进程")


class WorkerTest(TestCase):
    def setUp(self):
        self.enterContext(patch.object(w.home, "bot_id", return_value=str(uuid4())))
        self.root = Path.cwd().resolve()
        self.ws = dict(id="folder:ABC", path=str(self.root), hostId="local")
        self.item = dict(number=3, uid="uid", owner=dict(name="demo", botId=w.home.bot_id()),
                         assignee=dict(botId=w.home.bot_id()), status="in_progress", chat=dict(kind="home", id="home"),
                         title="读取数据", version=1, description="保持原样", question=None, links=[])
        self.tasks, self.sent, self.started, self.workers = [], [], [], {}
        self.tid, self.n, self.run = T1, w.home.LIMIT, "run_one"
        self.args = SimpleNamespace(item=3, worktree="current", repo=None, title=None, model=None, effort=None,
                                    spec="只读核对\n保留目标。", spec_file=None, smoke=False)
        self.env = self.enterContext(patch.dict(os.environ, ORCA_AGENT_SESSION_ID="home",
                                                ORCA_TERMINAL_HANDLE=""))
        self.enterContext(patch.object(w.home, "cli", self.call))
        self.enterContext(patch.object(w.home, "validate_bot", return_value="demo"))
        self.enterContext(patch.object(w.home, "thread", lambda: self.tid))
        self.enterContext(patch.object(w.home, "count_session", lambda tid, cwd, **kw: self.n if tid == self.tid else w.home.LIMIT+5))

    def call(self, *args, content=None, **options):
        if args[:2] == ("bot", "chats"):
            return dict(bot="demo", chats=[dict(home=True, homeOf="owner", self=True, id="home", closed=False)])
        if args[:3] == ("bot", "item", "show"):
            return dict(item=deepcopy(self.item))
        if args[:3] == ("bot", "item", "set"):
            if args[args.index("--expected-version")+1] != self.item["version"]:
                raise ValueError("并发冲突")
            self.item.update(description=content, version=self.item["version"] + 1)
            return {}
        if args[:2] == ("worktree", "show"):
            return dict(worktree=self.ws)
        self.assertEqual(args[0], "orchestration")
        command = args[1]
        if command == "run-current":
            return dict(runId=self.run)
        if command == "worker-start":
            self.started.append(args)
            idx = str(len(self.started))
            did, taskid = "ctx_" + idx, "task_" + idx
            self.item["links"].append(dict(kind="dispatch", ref=did))
            self.tasks.append(dict(run_id=self.run, id=taskid, spec=content, status="in_progress"))
            d = dict(id=did, taskId=taskid, runId=self.run, hostScope=dict(kind="local"),
                     status="active", assigneeHandle="structworker_" + idx)
            self.workers[did] = dict(dispatch=d, worker=dict(dispatchId=did, worktreeId=self.ws["id"],
                                    startOptions=dict(agent="codex"), state="running"), projection={})
            return dict(dispatchId=did, taskId=taskid, runId=self.run)
        if command == "task-list":
            return dict(tasks=deepcopy(self.tasks))
        if command == "worker-show":
            return deepcopy(self.workers[args[args.index("--dispatch") + 1]])
        if command == "inbox":
            return dict(messages=deepcopy(self.sent))
        if command == "send":
            did = args[args.index("--dispatch-id")+1]
            info = self.workers[did]
            d = info["dispatch"]
            self.assertEqual(args[args.index("--task-id")+1], d["taskId"])
            self.assertEqual(args[args.index("--type")+1], "worker_done")
            d.update(completedAt=123, status="completed")
            self.tasks[-1]["status"] = "completed"
            info["projection"]["outcome"] = "succeeded"
            self.sent.append(dict(type="worker_done", from_handle=d["assigneeHandle"], to_handle="run:" + self.run,
                                  run_id=self.run, body=content, subject=args[args.index("--subject")+1], id="msg"+did,
                                  payload=w.compact(dict(dispatchId=did, taskId=d["taskId"], outcome="succeeded"))))
            return dict(messageId="msg"+did)
        raise AssertionError("Unexpected Orca call: " + repr(args))

    def send(self, did="ctx_1", action="yield", value=None):
        return w.report(w.segment(did), SimpleNamespace(action=action, value=value, note_file=None, **PROGRESS))

    def started_one(self):
        w.start(self.args)
        return w.segment("ctx_1")

    def ready(self):
        self.started_one()
        self.send()
        return w.segment("ctx_1")

    def test_before_limit(self):
        self.n = w.home.LIMIT - 1
        self.started_one()
        self.assertRaises(ValueError, self.send)
        self.assertEqual(self.sent, [])

    def test_at_limit_resume_and_no_repeat(self):
        s = self.ready()
        self.assertFalse(w.advance(s, True)["alreadyReserved"])
        self.assertEqual(len(self.started), 1)
        self.assertEqual(w.advance(s)["launch"]["dispatchId"], "ctx_2")
        self.assertTrue(w.advance(s)["alreadyReserved"])
        self.assertEqual(len(self.started), 2)
        self.assertIn("folder:ABC", self.started[-1])
        self.assertTrue(self.item["description"].startswith("保持原样"))
        new = w.segment("ctx_2")
        self.assertEqual(new["original"], self.args.spec)
        self.assertRaises(ValueError, w.worker_check, new)
        self.tid, self.n = T2, 1
        self.assertEqual(w.worker_check(new)["progress"], PROGRESS)
        self.assertEqual(w.worker_check(new)["calls"], 1)

    def test_three_generations(self):
        w.advance(self.ready())
        self.tid, self.n = T2, w.home.LIMIT + 1
        self.send("ctx_2")
        w.advance(w.segment("ctx_2"))
        self.assertEqual(w.segment("ctx_3")["meta"]["step"], 3)
        self.assertEqual(w.segment("ctx_3")["original"], self.args.spec)
        self.assertEqual(len(list(w.records(self.item))), 3)

    def test_smoke(self):
        self.args.spec, self.args.smoke, self.n = None, True, 2
        self.started_one()
        first = sum((i**2 + 3*i + 7) % 97 for i in range(1, 38))
        self.assertRaises(ValueError, self.send, "ctx_1", "yield", first+1)
        self.send(value=first)
        w.advance(w.segment("ctx_1"))
        self.tid = T2
        self.assertRaises(ValueError, self.send, "ctx_2", "yield", first)
        self.send("ctx_2", "test-finish", first+sum((i**2+3*i+7) % 97 for i in range(38, 101)))
        result = w.advance(w.segment("ctx_2"))
        self.assertTrue(result["finished"])
        self.assertEqual(result["previousThread"], T1)
        self.assertEqual(len(self.started), 2)

    def test_no_custom_smoke(self):
        self.args.smoke = True
        self.assertRaises(ValueError, w.start, self.args)

    def test_none_or_duplicate_mail(self):
        s = self.ready()
        self.sent *= 2
        self.assertRaises(ValueError, w.advance, s)
        self.sent.clear()
        self.assertRaises(ValueError, w.advance, s)
        self.assertEqual(len(self.started), 1)

    def test_wrong_sender_or_outcome(self):
        s = self.ready()
        for key, bad in [("from_handle", "someone"), ("run_id", "other"), ("payload", "{}"),
                         ("type", "status"), ("subject", "question"), ("to_handle", "run:other")]:
            with self.subTest(key=key), patch.dict(self.sent[0], {key: bad}):
                self.assertRaises(ValueError, w.advance, s)
        self.assertEqual(len(self.started), 1)

    def test_still_active_or_failed(self):
        s = self.ready()
        for state in ("active","failed","canceled"):
            with patch.dict(s["dispatch"],status=state):
                self.assertRaises(ValueError, w.advance, s)

    def test_original_changed(self):
        s = self.ready()
        s["task"]["spec"] += "恶意变更"
        self.assertRaises(ValueError, w.advance, s)

    def test_canceled_or_paused(self):
        s = self.ready()
        for kind in ("needs_you", "done", "canceled", "waiting"):
            self.item["status"] = kind
            self.assertRaises(ValueError, w.advance, s)

    def test_wrong_home_or_run(self):
        s = self.ready()
        with patch.dict(os.environ, ORCA_AGENT_SESSION_ID="other"):
            self.assertRaises(ValueError, w.advance, s)
        self.run = "run_two"
        self.assertRaises(ValueError, w.advance, s)

    def test_wrong_workspace(self):
        self.started_one()
        self.workers["ctx_1"]["worker"]["worktreeId"] = "elsewhere"
        self.assertRaises(ValueError, w.segment, "ctx_1")

    def test_bad_count_proof(self):
        s = self.ready()
        self.n = w.home.LIMIT - 2
        self.assertRaises(ValueError, w.advance, s)

    def test_stale_item(self):
        s = self.ready()
        old = deepcopy(self.item)
        self.item["version"] += 1
        with patch.object(w, "coordinator", return_value=old):
            self.assertRaises(ValueError, w.advance, s)
        self.assertEqual(len(self.started), 1)

    def test_unknown_launch_keeps_reservation(self):
        s = self.ready()
        other = w.orca
        def fail(command, *args, **kwargs):
            if command == "worker-start":
                raise TimeoutError("unknown")
            return other(command, *args, **kwargs)
        with patch.object(w, "orca", fail):
            self.assertRaises(TimeoutError, w.advance, s)
        self.assertTrue(w.advance(s)["alreadyReserved"])
        self.assertEqual(len(self.started), 1)

    def test_two_chains_independent(self):
        s = self.ready()
        w.start(self.args)
        w.advance(s)
        self.assertNotEqual(w.segment("ctx_2")["meta"]["chain"], s["meta"]["chain"])
        self.assertEqual(w.segment("ctx_3")["meta"]["chain"], s["meta"]["chain"])

    def test_link_missing_is_not_authorization(self):
        s = self.ready()
        self.item["links"].clear()
        self.assertRaises(ValueError, w.advance, s)
        self.assertEqual(len(self.started), 1)

    def test_recovery_must_be_same_task_and_stopped(self):
        s = self.ready()
        prior = deepcopy(self.workers["ctx_1"])
        prior["dispatch"].update(id="ctx_old", status="failed")
        prior["projection"].update(liveness=dict(verdict="live"))
        self.workers["ctx_old"] = prior
        self.workers["ctx_1"]["dispatch"]["retryOfDispatchId"] = "ctx_old"
        self.assertRaises(ValueError, w.segment, "ctx_1")
        prior["projection"]["liveness"]["verdict"] = "exited"
        with patch.dict(prior["dispatch"],taskId="other"):
            self.assertRaises(ValueError, w.segment, "ctx_1")
        self.assertEqual(w.segment("ctx_1")["meta"], s["meta"])

    def test_model_inherited_only_within_chain(self):
        w.advance(self.ready(), model="selected")
        self.assertIn("selected", self.started[-1])
        self.tid = T2
        self.send("ctx_2")
        w.advance(w.segment("ctx_2"))
        self.assertIn("selected", self.started[-1])
        w.start(self.args)
        self.assertNotIn("--model", self.started[-1])

    def test_no_smoke_commands_in_production(self):
        s = self.started_one()
        self.assertNotIn("test-finish", s["task"]["spec"])
        self.assertRaises(ValueError, self.send, "ctx_1", "test-finish", 4612)

    def test_activated_handoff_preserves_home_proof(self):
        proof = dict(item="uid", phase=2, target="home", thread=T1)
        self.item["description"] += "\n" + w.home.MARK + w.compact(proof) + w.home.END
        w.advance(self.ready())
        self.assertEqual(w.home.state(self.item), proof)
        self.assertEqual(len(list(w.records(self.item))), 2)

    def test_worker_cannot_claim_foreign_log(self):
        with TemporaryDirectory() as name:
            root = Path(name).resolve()
            log = root / "test.jsonl"
            lines = [dict(type="session_meta", payload=dict(id=T1, cwd=name))]
            for prompt in ("ctx_wrong task_one chain", "ctx_right task_other chain"):
                lines.append(dict(type="response_item",payload=dict(type="message",role="user",
                             content=[dict(text=prompt)])))
            log.write_text("\n".join(map(json.dumps,lines)),encoding="utf-8")
            self.assertRaises(ValueError, w.home.count_log, log,T1,root,
                              worker_markers=("ctx_right", "task_one", "chain"))
            self.assertEqual(w.home.count_log(log,T1,root,
                             worker_markers=("ctx_right", "task_other", "chain")),0)

    def test_only_unique_responses_in_worker_workspace(self):
        with TemporaryDirectory() as name:
            root = Path(name).resolve()
            log = root / "test.jsonl"
            lines = [dict(type="session_meta", payload=dict(id=T1, cwd=name))]
            for i in list(range(80)) + [1, 2]:
                lines.append(dict(type="token_usage_record",payload=dict(thread_id=T1,response_id=str(i))))
            lines.append(dict(type="token_usage_record", payload=dict(thread_id=T2, response_id="different")))
            log.write_text("\n".join(map(json.dumps,lines)),encoding="utf-8")
            self.assertEqual(w.home.count_log(log,T1,root),80)
            self.assertRaises(ValueError, w.home.count_log, log,T1, w.home.HOME)


if __name__ == "__main__":
    main()
