"""Local tests. Every Orca operation is replaced by an in-memory host."""
from copy import deepcopy
from io import StringIO
from types import SimpleNamespace
from tempfile import TemporaryDirectory
from uuid import uuid4
from unittest import TestCase, main
from unittest.mock import patch
import json
import handoff as h


class TransferTest(TestCase):
    def setUp(self):
        self.tid = "one"
        self.local = h.LIMIT
        self.made = self.sent = 0
        self.run = "run_test"
        self.tasks = []
        self.updates = []
        self.native = False
        self.events = []
        self.inbox = []
        self.prompts = []
        self.failure = ""
        self.rows = [dict(id="old", home=True, homeOf="owner", closed=False, self=True)]
        h.bot_id.cache_clear()
        self.addCleanup(h.bot_id.cache_clear)
        self.identity = dict(id=str(uuid4()), name="验收 bot", agent="codex")
        self.active = [dict(self.identity, self=True)]
        self.enterContext(patch.object(h, "local_meta", lambda: self.identity))
        who = dict(name=self.identity["name"], botId=self.identity["id"])
        self.item = dict(number=1, uid="test", description="已完成第一步，接续第二步", doneMeans="两步验证",
                         chat=dict(id="old", kind="home"), status="in_progress",
                         version=1, owner=who, assignee=who)
        self.enterContext(patch.dict(h.os.environ, ORCA_AGENT_SESSION_ID="old"))
        self.enterContext(patch.object(h, "thread", lambda: self.tid))
        self.enterContext(patch.object(h, "count", lambda: self.local))
        self.enterContext(patch.object(h, "cli", self.fake))

    def fake(self, *args, content=None):
        if args[:2] == ("orchestration", "task-list"):
            self.assertEqual(args[2:], ("--run", self.run, "--full"))
            return dict(tasks=deepcopy(self.tasks))
        if args[:2] == ("orchestration", "task-create"):
            self.assertEqual(args[3], self.run)
            key = f"task_{len(self.tasks)}"
            row = dict(id=key, status="ready", run_id=self.run, task_title=args[5], spec=args[7])
            self.tasks.append(row)
            if self.failure == "create-timeout":
                raise TimeoutError()
            if self.failure == "not-active":
                row.update(status="completed")
            return dict(taskId=key, status="ready")
        if args[:2] == ("orchestration", "task-update"):
            self.assertEqual(args[3], self.run)
            row = next(r for r in self.tasks if r["id"] == args[5])
            self.assertEqual(row["status"], "ready")
            if self.failure == "update-refused":
                raise ValueError("update refused")
            row.update(status=args[7])
            self.updates.append(args[5])
            if self.failure == "update-timeout":
                raise TimeoutError()
            return dict(taskId=args[5], status=args[7])
        if args[:2] == ("orchestration", "run-current"):
            return dict(runId=self.run)
        if args[:2] == ("orchestration", "run-create"):
            self.assertIsNone(self.run)
            self.run = "run_passive"
            return {}
        if args[:2] == ("orchestration", "inbox"):
            self.assertEqual(args[3], "orca_session_id:"+self.rows[-1]["id"])
            return dict(messages=deepcopy(self.inbox))
        if args[:2] == ("agent", "read"):
            self.assertEqual(args[2], self.rows[-1]["id"])
            return dict(orcaSessionId=args[2], entries=[dict(role="user", text=s) for s in self.prompts])
        if args[:2] == ("bot", "list"):
            return dict(bots=self.active)
        if args[:2] == ("bot", "chats"):
            return dict(bot=self.identity["name"], chats=deepcopy(self.rows))
        if args[:3] == ("bot", "item", "list"):
            if "--chat" in args and args[args.index("--chat")+1] != self.item["chat"]["id"]:
                return dict(items=[])
            if self.failure == "second-page" and "--cursor" not in args:
                return dict(items=[], cursor="next")
            return dict(items=[deepcopy(self.item)])
        if args[:3] == ("bot", "item", "show"):
            return dict(item=deepcopy(self.item), events=deepcopy(self.events))
        if args[:3] == ("bot", "item", "set"):
            if args[5] != self.item["version"]:
                raise ValueError("stale")
            if "--status" in args:
                self.assertEqual(args[args.index("--status")+1], "in-progress")
                self.item.update(status="in_progress", question=None)
            self.item.update(version=self.item["version"] + 1,
                             description=content if self.failure != "truncated" else "truncated")
            self.item.update(lastEventId="e"+str(self.item["version"]), updatedAt=1798689498687)
            self.events.append(dict(id=self.item["lastEventId"], kind="edited", at=self.item["updatedAt"],
                                    actor=dict(kind="bot", botId=h.bot_id(), chatId=h.os.environ["ORCA_AGENT_SESSION_ID"]),
                                    data=dict(fields=dict(description=dict(to=content)))))
            return {}
        if args == ("bot", "new-chat"):
            self.made += 1
            if self.native:
                active = any(r.get("run_id") == self.run and r["status"] == "ready" for r in self.tasks)
                if not active:
                    self.inbox.clear()
                    self.prompts.clear()
            if self.failure == "timeout":
                raise TimeoutError()
            self.rows[-1].update(home=False, closed=True)
            self.rows.append(dict(id="new" if self.made == 1 else "next", home=True,
                                  homeOf="owner", closed=False, self=False))
            if self.failure == "source-interrupted":
                raise InterruptedError("old Home stopped after replacement")
            return {}
        if args[:2] == ("orchestration", "send"):
            self.assertEqual(args[2:8], ("--to", "bot:"+h.bot_id(), "--chat", "new", "--type", "handoff"))
            self.sent += 1
            if self.failure == "no-delivery":
                raise ValueError("refused")
            return {}
        self.fail(str(args))

    def enter_new(self):
        for row in self.rows:
            row.update(self=False)
        self.rows[-1].update(self=True)
        h.os.environ["ORCA_AGENT_SESSION_ID"] = self.rows[-1]["id"]
        self.tid = "two" if self.made == 1 else "three"

    def test_thresholds(self):
        self.assertEqual([h.stage(h.LIMIT+n) for n in (-12,-11,-10,-1,0,4,5,9,10,20)],
            ["normal","normal","prepare","prepare","handoff","handoff",
             "switch-now","switch-now","recovery-only","recovery-only"])
        self.local = h.LIMIT-1
        with self.assertRaises(ValueError):
            h.transfer(self.item)
        self.assertEqual(self.made, 0)
        self.local = h.LIMIT+3
        self.assertEqual(h.transfer(self.item)["sent"], "new")

    def test_identity_change_during_handoff(self):
        self.assertEqual(h.bot_id(), self.identity["id"])
        changed = str(uuid4())
        self.identity["id"] = self.active[0]["id"] = changed
        with self.assertRaises(ValueError):
            h.transfer(self.item)
        self.assertEqual(self.made, 0)

    def test_invalid_bot_id(self):
        for value in ("", None, 5, "invalid"):
            with self.subTest(value=value), patch.dict(self.identity, id=value), self.assertRaises(ValueError):
                h.bot_id()

    def test_bound_identity(self):
        self.assertEqual(h.validate_bot(), self.identity["name"])
        for meta in (self.identity, self.active[0]):
            for key, bad in (("id", "wrong"), ("name", "other"), ("agent", "other")):
                with patch.dict(meta, {key:bad}), self.assertRaises(ValueError):
                    h.transfer(self.item)
        self.active.append(dict(self.active[0]))
        with self.assertRaises(ValueError):
            h.validate_bot()
        self.assertEqual(self.made, 0)

    def test_different_owner_id_same_name(self):
        with patch.dict(self.item["owner"], botId="different"), self.assertRaises(ValueError):
            h.show(1)
        self.assertEqual(self.made, 0)

    def test_wrong_record_even_on_fallback(self):
        h.transfer(self.item)
        self.enter_new()
        self.item["description"] = self.item["description"].replace(h.bot_id(), "wrong")
        self.assertEqual(h.pending()["pending"], [])
        with self.assertRaises(ValueError):
            h.receive(self.item)

    def test_owner_test(self):
        self.local = 12
        h.transfer(self.item, True)
        self.assertTrue(h.state(self.item)["test"])

    def test_not_home(self):
        for field, value in [("home",False), ("homeOf","other"), ("closed",True), ("self",False)]:
            with self.subTest(field=field), patch.dict(self.rows[0], {field:value}):
                with self.assertRaises(ValueError):
                    h.transfer(self.item, True)
        self.assertEqual(self.made, 0)

    def test_single_receiver(self):
        h.transfer(self.item)
        with self.assertRaises(ValueError):
            h.receive(self.item)
        self.enter_new()
        stale = deepcopy(self.item)
        self.assertEqual(h.receive(self.item)["phase"], 1)
        for previous in (stale, self.item):
            with self.assertRaises(ValueError):
                h.receive(previous)
        self.tid = "third"
        with self.assertRaises(ValueError):
            h.receive(self.item, True)
        self.tid = "two"
        self.assertEqual(h.receive(self.item, True)["phase"], 2)
        with self.assertRaises(ValueError):
            h.receive(self.item, True)
        self.assertEqual((self.made, self.sent), (1, 1))

    def test_wrong_successor(self):
        h.transfer(self.item)
        self.enter_new()
        self.rows.append(dict(id="intervening", closed=True))
        with self.assertRaises(ValueError):
            h.receive(self.item)

    def test_not_saved(self):
        self.failure = "truncated"
        with self.assertRaises(ValueError):
            h.transfer(self.item)
        self.assertEqual(self.made, 0)

    def test_ambiguous(self):
        self.failure = "timeout"
        with self.assertRaises(TimeoutError):
            h.transfer(self.item)
        with self.assertRaises(ValueError):
            h.transfer(dict(self.item, number=2, description="另一事项"))
        self.assertEqual((self.made, self.sent), (1, 0))

    def test_failed_wakeup_first_message(self):
        self.failure = "no-delivery"
        with self.assertRaises(ValueError):
            h.transfer(self.item)
        self.enter_new()
        self.assertEqual(h.receive(self.item)["phase"], 1)
        self.assertEqual((self.made, self.sent), (1, 1))

    def pause_after_interruption(self):
        self.failure = "source-interrupted"
        with self.assertRaises(InterruptedError):
            h.transfer(self.item)
        self.enter_new()
        self.item["chat"].update(kind="chat", wasHome=True)
        self.item.update(status="needs_you", version=self.item["version"]+1,
                         question=dict(text="未收到定向交接。" + h.PAUSE,
                                       asked=dict(actor=dict(kind="bot", chatId="new", botId=self.identity["id"]))))

    def test_interruption_then_owner_resume(self):
        self.pause_after_interruption()
        before = deepcopy(self.item)
        pending = h.pending()["pending"]
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["phase"], 0)
        with self.assertRaises(ValueError):
            h.receive(self.item)
        self.assertEqual(self.item, before)
        version = pending[0]["version"]
        record = h.receive(self.item, resume_version=version)
        self.assertEqual((record["phase"], record["recovery"]), (1, "owner-message"))
        self.assertEqual((self.item["version"], self.item["status"]), (version+1, "in_progress"))
        self.assertEqual(h.pending()["pending"][0]["phase"], 1)
        self.tid = "other"
        self.assertEqual(h.pending()["pending"], [])
        self.tid = "two"
        with self.assertRaises(ValueError):
            h.receive(self.item, resume_version=version)
        self.assertEqual(h.receive(self.item, True)["phase"], 2)
        self.assertEqual(h.pending()["pending"], [])
        self.assertEqual((self.made, self.sent), (1, 0))

    def test_recovery_respects_owner_decisions_and_version(self):
        self.pause_after_interruption()
        version = self.item["version"]
        question = self.item["question"]
        for obj, field, value in [(self.item, "version", version+1), (question, "text", "请确认其他决定"),
                                  (question["asked"]["actor"], "chatId", "another"),
                                  (question["asked"]["actor"], "botId", "different")]:
            with self.subTest(field=field), patch.dict(obj, {field:value}):
                before = deepcopy(self.item)
                with self.assertRaises(ValueError):
                    h.receive(self.item, resume_version=version)
                self.assertEqual(self.item, before)

    def test_unclosed_source_rejected(self):
        self.pause_after_interruption()
        self.rows[0]["closed"] = False
        self.assertEqual(h.pending()["pending"], [])
        with self.assertRaises(ValueError):
            h.receive(self.item, resume_version=self.item["version"])

    def test_next_home_reuses_old_item_without_retry_after_timeout(self):
        h.transfer(self.item)
        self.enter_new()
        h.receive(self.item)
        h.receive(self.item, True)
        self.failure = "timeout"
        with self.assertRaises(TimeoutError):
            h.transfer(self.item)
        self.failure = "second-page"
        another = dict(self.item, number=2, uid="different", description="本轮其他事项",
                       chat=dict(id="new", kind="home"))
        with self.assertRaisesRegex(ValueError, "禁止再次新建"):
            h.transfer(another)
        self.assertEqual((self.made, self.sent), (2, 1))

    def test_consecutive_successors_of_same_item(self):
        h.transfer(self.item)
        self.enter_new()
        h.receive(self.item)
        h.receive(self.item, True)
        self.failure = "source-interrupted"
        with self.assertRaises(InterruptedError):
            h.transfer(self.item)
        self.enter_new()
        self.assertEqual(h.pending()["pending"][0]["source"], "new")
        self.assertEqual(h.receive(self.item)["target"], "next")
        self.assertEqual(h.receive(self.item, True)["receiver"], "three")
        self.assertEqual(h.pending()["pending"], [])
        self.assertEqual((self.made, self.sent), (2, 1))

    def prepare_auto(self, interrupt=True):
        dest = "orca_session_id:new"
        self.inbox = [dict(id="msg_test", type="status", from_handle="orca:side-chat",
                           to_handle=dest, thread_id=f"side-chat-handover:{dest}:old",
                           created_at="2026-12-31T03:58:19Z",
                           payload=json.dumps(dict(sideChatHandover="old", botId=h.bot_id(),
                                                   reason="replaced", runIds=[self.run or "run_passive"])))]
        self.prompts = ["──── From: ORCA:SIDE-CHAT (orca:side-chat) (status) ────\nSubject: " +
                        h.MIGRATION + "\nYour previous Home Chat (chat:old) was replaced."]
        if interrupt:
            self.failure = "source-interrupted"
            with self.assertRaises(InterruptedError):
                h.transfer(self.item)
        else:
            outcome = h.transfer(self.item)
            self.assertEqual(outcome["receipt"], "msg_test")
            self.assertFalse(outcome["verified"])
        self.enter_new()
        self.item["chat"].update(kind="chat", wasHome=True)
        self.rows[-1]["lastAsked"] = self.prompts[0].replace("\n", " ")[:200]

    def test_auto_without_old_process_or_owner_message(self):
        self.prepare_auto()
        before = deepcopy(self.item)
        self.assertTrue(h.pending()["pending"][0]["automatic"])
        proof = h.verify(self.item)
        self.assertEqual(self.item, before)
        self.assertEqual(proof["ownerMessagesBeforeTake"], 0)
        entry = h.receive(self.item, automatic=True)
        self.assertEqual((entry["phase"], entry["trigger"]), (1, "orca-replacement"))
        self.assertEqual(entry["sourceEvent"], before["lastEventId"])
        self.assertEqual(h.receive(self.item, True)["phase"], 2)
        self.assertEqual(h.pending()["pending"], [])
        with self.assertRaises(ValueError):
            h.receive(self.item, automatic=True)
        self.assertEqual((self.made, self.sent), (1, 0))

    def test_migration_suppresses_second_delivery(self):
        self.prepare_auto(interrupt=False)
        self.assertEqual((self.made, self.sent), (1, 0))
        self.assertEqual(h.receive(self.item, automatic=True)["phase"], 1)

    def test_run_when_unbound(self):
        self.run = None
        self.prepare_auto()
        self.assertEqual(h.state(self.item)["run"], "run_passive")
        self.assertEqual(h.receive(self.item, automatic=True)["phase"], 1)

    def test_untrusted_wrong_and_old_notices(self):
        self.prepare_auto()
        message = self.inbox[0]
        for field, value in [("from_handle","someone"), ("to_handle","orca_session_id:other"),
                             ("thread_id","other"), ("created_at","2026-12-31T03:58:17Z"),
                             ("created_at","2026-12-31T04:03:18Z"), ("type","question")]:
            with self.subTest(field=field), patch.dict(message, {field:value}):
                with self.assertRaises(ValueError):
                    h.receive(self.item, automatic=True)
        for field, value in [("sideChatHandover","another"), ("botId","other"), ("reason","unrelated")]:
            data = json.loads(message["payload"])
            data[field] = value
            with self.subTest(field=field), patch.dict(message, payload=data):
                with self.assertRaises(ValueError):
                    h.receive(self.item, automatic=True)
        self.inbox.append(deepcopy(message))
        with self.assertRaises(ValueError):
            h.receive(self.item, automatic=True)
        self.inbox.clear()
        with self.assertRaises(ValueError):
            h.receive(self.item, automatic=True)
        self.assertEqual(h.state(self.item)["phase"], 0)

    def test_owner_input_takes_priority(self):
        self.prepare_auto()
        with patch.dict(self.rows[-1], lastAsked="不读历史"):
            with self.assertRaises(ValueError):
                h.receive(self.item, automatic=True)
        for text in ["继续", "从头开始", "不读历史"]:
            self.prompts.append(text)
            with self.assertRaises(ValueError):
                h.receive(self.item, automatic=True)
            self.prompts.pop()
        self.assertEqual(h.state(self.item)["phase"], 0)

    def test_wrong_author_version_or_inactive_item(self):
        self.prepare_auto()
        for obj, field, value in [(self.events[-1]["actor"],"chatId","someone"),
                                  (self.events[-1]["actor"],"botId","different"),
                                  (self.item,"version",999), (self.item,"status","done"),
                                  (self.item,"status","needs_you")]:
            with self.subTest(field=field), patch.dict(obj, {field:value}):
                with self.assertRaises(ValueError):
                    h.receive(self.item, automatic=True)
        self.assertEqual(h.state(self.item)["phase"], 0)


    def test_empty_run_wakes_without_owner_or_worker(self):
        self.run = None
        self.native = True
        self.prepare_auto()
        self.assertEqual(len(self.tasks), 1)
        self.assertEqual(self.tasks[0]["status"], "ready")
        self.assertEqual(h.receive(self.item, automatic=True)["ownerMessagesBeforeTake"], 0)
        self.assertEqual(self.tasks[0]["status"], "ready")
        self.assertEqual(h.receive(self.item, True)["phase"], 2)
        self.assertEqual(self.tasks[0]["status"], "completed")
        self.assertEqual(self.updates, ["task_0"])
        self.assertEqual((self.made, self.sent), (1, 0))

    def test_finished_run_wakes_and_only_own_task_settles(self):
        prior = dict(id="task_other", status="completed", run_id=self.run, spec="other")
        self.tasks.append(deepcopy(prior))
        self.native = True
        self.prepare_auto()
        h.receive(self.item, automatic=True)
        h.receive(self.item, True)
        self.assertEqual(self.updates, ["task_1"])
        self.assertEqual(self.tasks[0], prior)

    def test_wrong_receipt_run(self):
        self.prepare_auto()
        data = json.loads(self.inbox[0]["payload"])
        for bad in [[], ["wrong"], self.run, None]:
            self.inbox[0]["payload"] = json.dumps(dict(data, runIds=bad))
            with self.assertRaises(ValueError):
                h.receive(self.item, automatic=True)
        self.assertEqual(self.updates, [])

    def test_task_tampering(self):
        self.prepare_auto()
        for key in ("run_id", "spec", "id", "task_title", "status"):
            with patch.dict(self.tasks[0], {key:"other"}), self.assertRaises(ValueError):
                h.receive(self.item, automatic=True)
        self.assertEqual(self.updates, [])

    def test_lost_create_reply_no_duplicate(self):
        self.failure = "create-timeout"
        h.transfer(self.item)
        self.assertEqual((len(self.tasks), self.made), (1, 1))

    def test_wrong_status_refuses_switch(self):
        self.failure = "not-active"
        with self.assertRaises(ValueError):
            h.transfer(self.item)
        self.assertEqual(self.made, 0)

    def test_failed_save_releases_only_new_task(self):
        self.failure = "truncated"
        with self.assertRaises(ValueError):
            h.transfer(self.item)
        self.assertEqual((self.tasks[0]["status"], self.made), ("failed", 0))

    def test_lost_confirm_reply_is_reconciled(self):
        self.prepare_auto()
        h.receive(self.item, automatic=True)
        self.failure = "update-timeout"
        h.receive(self.item, True)
        self.assertEqual(h.finish(self.item)["status"], "completed")
        self.assertEqual(self.updates, ["task_0"])

    def test_failed_close_can_only_be_repaired_by_receiver(self):
        self.prepare_auto()
        h.receive(self.item, automatic=True)
        self.failure = "update-refused"
        with self.assertRaises(ValueError):
            h.receive(self.item, True)
        self.assertEqual(h.state(self.item)["phase"], 2)
        self.failure = ""
        self.tid = "wrong"
        with self.assertRaises(ValueError):
            h.finish(self.item)
        self.tid = "two"
        h.finish(self.item)
        self.assertEqual(self.updates, ["task_0"])

    def test_previous_request_without_task_is_supported(self):
        self.prepare_auto()
        baseline = h.state(self.item)
        baseline.pop("checkTask")
        self.item["description"] = h.MARK + json.dumps(baseline) + h.END
        self.events[-1]["data"]["fields"]["description"]["to"] = self.item["description"]
        self.tasks.clear()
        h.receive(self.item, automatic=True)
        self.assertEqual(h.receive(self.item, True)["phase"], 2)
        self.assertEqual(self.updates, [])


class SkillDirectoryTest(TestCase):
    def test_uses_owning_bot_directory(self):
        with TemporaryDirectory() as folder:
            root = h.Path(folder).resolve()
            script = root / "skills" / "home-handoff" / "handoff.py"
            meta = dict(id=str(uuid4()), agent="codex", name="demo")
            with patch.object(h, "HOME", root), patch.object(h, "__file__", str(script)):
                with self.assertRaises(FileNotFoundError):
                    h.local_meta()
                (root / "bot.json").write_text(json.dumps(meta), encoding="utf-8-sig")
                self.assertEqual(h.local_meta(), meta)
                with patch.object(h, "__file__", str(root / "other" / "home-handoff" / "handoff.py")):
                    with self.assertRaises(ValueError):
                        h.local_meta()


class CountTest(TestCase):
    def test_count(self):
        lines = [dict(type="session_meta", payload=dict(id="self", cwd=str(h.HOME)))]
        for kind, tid, rid in [("token_usage_record","self","A"), ("token_usage_record","self","A"),
                               ("token_usage_record","self","B"), ("token_usage_record","other","C"),
                               ("event_msg","self","D")]:
            lines.append(dict(type=kind, payload=dict(thread_id=tid, response_id=rid)))
        path = SimpleNamespace(open=lambda **kw: StringIO("\n".join(map(json.dumps, lines))))
        self.assertEqual(h.count_log(path, "self"), 2)
        with self.assertRaises(ValueError):
            h.count_log(path, "other")


if __name__ == "__main__":
    main()
