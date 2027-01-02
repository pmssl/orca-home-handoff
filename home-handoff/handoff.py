"""Orca Codex Home handoff for the bot that owns this skill directory."""
import argparse
from contextlib import closing
from datetime import datetime, timezone
from functools import cache
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
from uuid import UUID

LIMIT = 80
PREPARE = LIMIT - 10
GPT_INPUT_LIMIT = 250_000
GATEWAY_WARN = 85
GATEWAY_LIMIT = 100
PIRTEN_HEADER = "x-pirten-handoff-status"
GATEWAY_STATES = (None, "ok", "warn", "rotate_required")
HTTP_LOGGER = "codex_http_client::client"
HTTP_HEADERS = re.compile(r'\bstatus=\d{3}\b[^{}\r\n]*?\bheaders=(?=\{)', re.I)
# Match complete fields in the HTTP client's debug map. A name in a CORS
# allowlist or an escaped string inside another header is not a field.
HTTP_FIELD = re.compile(r'\s*"([^"\\]+)"\s*:\s*(?:"((?:[^"\\]|\\.)*)"|Sensitive)\s*([,}])')
HOME = Path(__file__).resolve().parents[2]
MARK = "<!-- orca-home-transfer-v1 "
END = " -->"
STATES = ("等待接手", "已登记接手", "已核实接手")
PAUSE = "请在本 bot 的新主聊发「继续」。"
INTENT = "next-owner-home"
MIGRATION = "Inherited active work from replaced Home Chat"


def require(ok, problem):
    if not ok:
        raise ValueError(problem)


def cli(*args, content=None, timeout=35):
    result = subprocess.run([os.getenv("ORCA_CLI_COMMAND") or "orca", *map(str, args), "--json"],
                            input=content.encode("utf-8") if content is not None else None,
                            capture_output=True, timeout=timeout)
    if not result.stdout.strip():
        raise ValueError(result.stderr.decode("utf-8", "replace").strip()[:400] or "Orca 没有返回结果，先核实状态。")
    doc = json.loads(result.stdout)
    require(doc.get("ok") and result.returncode == 0,
            (doc.get("error") or {}).get("message", "Orca 请求未确认"))
    return doc["result"]


def local_meta():
    require(Path(__file__).resolve().parent == HOME / "skills" / "home-handoff",
            "请从目标 bot 的 skills/home-handoff 目录运行。")
    meta = json.loads((HOME / "bot.json").read_text(encoding="utf-8-sig"))
    require(isinstance(meta, dict), "无法读取本机 bot 身份。")
    return meta


@cache
def bot_id():
    """Pin the directory owner's ID for the duration of this command."""
    value = local_meta().get("id")
    require(isinstance(value, str) and str(UUID(value)) == value, "本机 bot ID 无效。")
    return value


def validate_bot():
    meta = local_meta()
    active = [b for b in cli("bot", "list")["bots"] if b.get("self") is True]
    require(len(active) == 1 and meta.get("id") == active[0].get("id") == bot_id()
            and meta.get("agent") == active[0].get("agent") == "codex"
            and meta.get("name") and meta["name"] == active[0].get("name"),
            "技能所属的 bot 与当前 Orca bot 不符。")
    return meta["name"]


def chats():
    data = cli("bot", "chats", "--all")
    require(data["bot"] == validate_bot(), "当前 bot 不匹配。")
    return data["chats"]


def owner(rows, here=True):
    homes = [r for r in rows if r.get("home") is True and r.get("homeOf") == "owner"
             and r.get("closed") is False]
    require(len(homes) == 1, "不能唯一确认主人的 Home。")
    row = homes[0]
    if here:
        require(row.get("self") is True and row["id"] == os.getenv("ORCA_AGENT_SESSION_ID"),
                "当前会话不是主人的 Home。")
    return row["id"]


def thread():
    return str(UUID(os.environ["CODEX_THREAD_ID"]))


def response_status(record):
    # Never search arbitrary log text, request headers, prompts or tool results.
    headers = record.get("response_headers")
    if isinstance(headers, dict):
        for name, value in headers.items():
            if name.lower() == PIRTEN_HEADER and isinstance(value, str):
                status = value.strip().lower()
                if status in GATEWAY_STATES:
                    return status
    return None


def response_field(line):
    """Return (is HTTP response, Pirten status). Never return the header map."""
    if not isinstance(line, str):
        return False, None
    start = HTTP_HEADERS.search(line)
    if not start:
        return False, None
    pos = start.end() + 1
    status = None
    while field := HTTP_FIELD.match(line, pos):
        if field[1].lower() == PIRTEN_HEADER:
            value = (field[2] or "").strip().lower()
            if value not in GATEWAY_STATES:
                return True, None
            status = max(status, value, key=GATEWAY_STATES.index)
        if field[3] == "}":
            return True, status
        pos = field.end()
    return True, None


def timestamp_us(value):
    if not isinstance(value, str):
        return None
    try:
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return int(stamp.timestamp() * 1_000_000) if stamp.tzinfo else None
    except (ValueError, OverflowError, OSError):
        return None


def http_status(root, tid, previous_usage, cutoff):
    """Consult only this rollout's Codex home, thread and observed time range."""
    if cutoff is None:
        return None, "missing-time"
    try:
        path = root / "logs_2.sqlite"
        if not path.is_file():
            return None, "missing-db"
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=0.25)) as db:
            db.execute("PRAGMA query_only=ON")
            rows = db.execute("""
                SELECT ts, ts_nanos, feedback_log_body
                FROM logs
                WHERE thread_id = ? AND target = ? AND ts <= ?
                  AND instr(feedback_log_body, 'headers=') > 0
                ORDER BY ts DESC, ts_nanos DESC, id DESC
            """, (tid, HTTP_LOGGER, cutoff // 1_000_000))
            best, fallback = None, "no-header"
            latest = True
            for seconds, nanos, text in rows:
                at = seconds * 1_000_000 + nanos // 1000
                if at > cutoff:
                    continue
                is_response, value = response_field(text)
                if not is_response:
                    continue
                # Warnings remain actionable for this thread. An old ok must
                # never suppress local fallback after a missing or stale header.
                if value == "rotate_required":
                    return value, None
                if value == "warn":
                    best = value
                elif latest and value == "ok":
                    if previous_usage is not None and at > previous_usage:
                        best = value
                    else:
                        fallback = "stale-ok"
                latest = False
            return best, None if best else fallback
    except (sqlite3.Error, OSError, ValueError, TypeError, OverflowError):
        return None, "db-unavailable"


def pending_tokens(item):
    """Approximate new request content after the last metered model response."""
    if item.get("type") == "message" and item.get("role") in ("user", "developer", "system"):
        data = item.get("content")
    elif item.get("type") in ("function_call_output", "custom_tool_call_output"):
        data = item.get("output")
    else:
        return 0
    # Local planning estimate only. Do not persist text or assume tokenizer access.
    text = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False)
    return (len(text.encode("utf-8", errors="replace")) + 2) // 3


def count_log(path, tid, workspace=HOME, *, worker_markers=(), details=False, through_lines=None):
    responses = set()
    matched = not worker_markers
    turns = pending = 0
    last_input = last_output = header = None
    with path.open(encoding="utf-8-sig") as f:
        first = json.loads(next(f))
        meta = first["payload"]
        require(first["type"] == "session_meta" and meta["id"] == tid
                and Path(meta["cwd"]).resolve() == workspace, "会话身份或工作目录不匹配。")
        previous_usage = None
        latest_usage = timestamp_us(first.get("timestamp") or meta.get("timestamp"))
        lines = 1
        for line in f:
            # A worker receipt covers only the prefix visible when it was sent.
            if lines == through_lines:
                break
            lines += 1
            if '"response_item"' not in line and '"token_usage_record"' not in line:
                continue
            entry = json.loads(line)
            p = entry.get("payload") or {}
            if entry.get("type") == "response_item":
                if p.get("thread_id", tid) != tid:
                    continue
                if not matched and p.get("type") == "message" and p.get("role") == "user":
                    prompt = "\n".join(c.get("text", "") for c in p.get("content", []) if isinstance(c, dict))
                    if all(marker in prompt for marker in worker_markers):
                        matched = True
                if p.get("type") == "message" and p.get("role") == "assistant":
                    turns += 1
                if details and last_input is not None:
                    pending += pending_tokens(p)
                continue
            if entry["type"] == "token_usage_record" and p.get("thread_id") == tid:
                require(p.get("response_id"), "本会话存在缺失响应标识的计数记录。")
                if p["response_id"] in responses:
                    continue
                responses.add(p["response_id"])
                if details:
                    previous_usage, latest_usage = latest_usage, timestamp_us(entry.get("timestamp"))
                    # Only the most recent record may provide ok. Do not forget alerts.
                    if header == "ok":
                        header = None
                    header = max(header, response_status(p), key=GATEWAY_STATES.index)
                usage = p.get("usage") or {}
                value = usage.get("input_tokens")
                if type(value) is int and value >= 0:
                    last_input, pending = value, 0
                    value = usage.get("output_tokens")
                    last_output = value if type(value) is int and value >= 0 else 0
    require(through_lines is None or lines == through_lines, "源会话日志短于交接记录。")
    require(matched, "当前 Codex 会话没有本次派发、任务及续接链的共同凭据。")
    if not details:
        return len(responses)
    estimate = None if last_input is None else last_input + last_output + pending
    return dict(calls=len(responses), observedLines=lines, assistantTurns=turns, lastInputTokens=last_input,
                previousUsageUs=previous_usage, latestUsageUs=latest_usage,
                estimatedInputTokens=estimate, gatewayStatus=header)


def count_session(tid, workspace, *, worker_markers=(), through_lines=None, through_us=None):
    roots = {Path.home()/".codex"}
    if os.getenv("CODEX_HOME"):
        roots.add(Path(os.environ["CODEX_HOME"]))
    logs = {p.resolve(): root.resolve() for root in roots
            for p in (root/"sessions").glob(f"*/*/*/rollout-*-{tid}.jsonl")}
    require(len(logs) == 1, "当前会话日志缺失或不唯一，不能确定计数。")
    path, root = logs.popitem()
    values = count_log(path, tid, workspace, worker_markers=worker_markers,
                       details=True, through_lines=through_lines)
    previous = values.pop("previousUsageUs")
    latest = values.pop("latestUsageUs")
    now = int(datetime.now(timezone.utc).timestamp() * 1_000_000)
    # Older worker receipts have only a JSONL prefix. Never use today's HTTP
    # records to decide whether a legacy receipt qualified at the time.
    if through_lines is not None and through_us is None:
        return values
    cutoff = now if through_us is None else through_us
    require(type(cutoff) is int and 0 < cutoff <= now and
            (through_us is None or latest is None or cutoff >= latest), "回执的响应时间范围无效。")
    status, fallback = http_status(root, tid, previous if latest else None, cutoff)
    embedded = values["gatewayStatus"]
    if embedded and GATEWAY_STATES.index(embedded) > GATEWAY_STATES.index(status):
        status, source = embedded, "response_headers"
    else:
        source = "logs_2.sqlite" if status else "local"
    values.update(observedThroughUs=cutoff, gatewayStatus=status, decisionSource=source)
    if not status:
        values["fallbackReason"] = fallback
    return values


def count():
    return count_session(thread(), HOME)


def stage(n):
    return ("normal" if n < PREPARE else "prepare" if n < LIMIT else "handoff" if n < LIMIT+5
            else "switch-now" if n < LIMIT+10 else "recovery-only")


def assess(reading):
    """One GPT policy for Home and workers. Keep predictions separate from receipts."""
    # A legacy call count carries no information about history or headers.
    values = dict(calls=reading) if type(reading) is int else dict(reading)
    calls = values["calls"]
    turns = values.get("assistantTurns")
    inputs = [values.get(k) for k in ("lastInputTokens", "estimatedInputTokens")]
    tokens = max((v for v in inputs if v is not None), default=None)
    status = values.get("gatewayStatus")
    pressure = dict(calls=calls, assistantTurns=turns or 0,
                    inputTokens=(tokens or 0) * 100 // GPT_INPUT_LIMIT)
    reason = max(pressure, key=pressure.get)
    level = pressure[reason]
    # The next request reserves one slot. Never add it to the observed count.
    projected = max(level, calls + 1)
    local_phase = stage(level)
    if status == "rotate_required":
        phase = "rotate-required"
    elif status == "warn":
        phase = "switch-now"
    elif status == "ok":
        # Local pressure can prompt preparation, never override a current ok.
        phase = "prepare" if level >= PREPARE else "normal"
    elif projected >= GATEWAY_LIMIT:
        phase = "rotate-required"
    elif projected >= GATEWAY_WARN:
        phase = stage(max(level, GATEWAY_WARN))
    else:
        phase = local_phase
    if status in ("warn", "rotate_required"):
        reason = PIRTEN_HEADER
    due = phase not in ("normal", "prepare")
    return dict(values, nextRequestCalls=calls + 1, inputTokens=tokens, stage=phase, localStage=local_phase,
                handoffDue=due, handoffReason=reason if due else None)


def show(number):
    item = cli("bot", "item", "show", number)["item"]
    require(item["owner"]["name"] == validate_bot() and item["assignee"]["botId"] == item["owner"]["botId"] == bot_id()
            and item["number"] == number, "事项不属于本 bot。")
    return item


def state(item):
    description = item.get("description") or ""
    if MARK not in description:
        return None
    data = description.rsplit(MARK, 1)[1]
    require(END in data, "交接记录不完整。")
    return json.loads(data.split(END, 1)[0])


def save(item, record, status, resume_version=None):
    extra = ()
    if resume_version is not None:
        # Only an explicit owner-message recovery may release our own pause.
        question = item.get("question") or {}
        actor = (question.get("asked") or {}).get("actor") or {}
        require(status == 1 and item["status"] == "needs_you" and item["version"] == resume_version
                and actor.get("kind") == "bot" and actor.get("chatId") == record["target"]
                and actor.get("botId") == item["owner"]["botId"]
                and PAUSE in (question.get("text") or ""),
                "补接版本、暂停来源或事项状态不匹配，请回读事项。")
        extra = ("--status", "in-progress", "--comment", "主人在新主聊发来消息，已登记补接，待核实。")
        record = dict(record, recovery="owner-message")
    else:
        require(item["status"] == "in_progress", "事项已不在进行中。")
    data = dict(record, phase=status, updated=datetime.now(timezone.utc).isoformat(timespec="seconds"))
    raw = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    before = (item.get("description") or "").rstrip()
    note = ""
    if data.get("intent") == INTENT and status == 0:
        note = "定向请求本次换聊产生的唯一新主人 Home，在核验 Orca 原生迁移凭据后立即接手。无需等待主人再次发消息。\n"
    elif data.get("trigger") == "orca-replacement":
        note = "本次由已核验的 Orca 主聊迁移通知和原主聊预存请求触发。登记前主人未补发消息。\n"
    desc = f"{before}\n\n**主聊交接 · {STATES[status]}** {data['updated']}，源会话本地 {data['calls']} 次。\n{note}{MARK}{raw}{END}"
    cli("bot", "item", "set", item["number"], "--expected-version", item["version"],
        *extra, "--description-file", "-", content=desc)
    after = show(item["number"])
    require(after["uid"] == item["uid"] and after["description"] == desc
            and state(after) == data and after["status"] == "in_progress", "回读失败，暂停交接。")
    return after


def fingerprint(rows, omit=None):
    ids = sorted(r["id"] for r in rows if r["id"] != omit)
    return hashlib.sha256("\n".join(ids).encode()).hexdigest()


def check_target(rows, record, here=True):
    target = owner(rows, here)
    source = next((r for r in rows if r["id"] == record["source"]), None)
    require(target != record["source"] and source and source.get("closed") is True
            and fingerprint(rows, target) == record["previous"],
            "无法确认源主聊已关闭且这个 Home 是唯一新增会话。")
    return target


def transfers():
    # An item keeps its original chat id across multiple Home replacements.
    args = ("bot", "item", "list", "--all", "--limit", "100")
    page = cli(*args)
    while True:
        for other in page["items"]:
            if (other.get("owner") or {}).get("botId") != bot_id():
                continue
            record = state(other)
            if record and record.get("bot") == bot_id() and record.get("item") == other["uid"]:
                yield other, record
        if not page.get("cursor"):
            return
        page = cli(*args, "--cursor", page["cursor"])


def pending():
    """Only report matching handoffs. The caller still verifies the trigger and item."""
    rows = chats()
    target = owner(rows)
    previous = fingerprint(rows, target)
    closed = {r["id"] for r in rows if r.get("closed") is True}
    found = []
    for item, record in transfers():
        if (item["status"] not in ("in_progress", "needs_you")
                or record.get("phase") not in (0, 1)
                or record.get("source") not in closed or record.get("previous") != previous
                or record.get("thread") == thread()):
            continue
        if record["phase"] == 1 and (record.get("target"), record.get("receiver")) != (target, thread()):
            continue
        found.append(dict(number=item["number"], version=item["version"], status=item["status"],
                          phase=record["phase"], source=record["source"],
                          automatic=record.get("intent") == INTENT))
    return dict(home=target, pending=found)


def migration(source, target, bot_id, written_ms, run=None):
    """The inbox is authoritative. A quoted notification in a prompt is insufficient."""
    destination = "orca_session_id:" + target
    inbox = cli("orchestration", "inbox", "--terminal", destination, "--limit", "50", "--full")
    matches = []
    for message in inbox["messages"]:
        if not (message.get("from_handle") == "orca:side-chat"
                and message.get("to_handle") == destination and message.get("type") == "status"
                and message.get("thread_id") == f"side-chat-handover:{destination}:{source}"):
            continue
        data = message["payload"]
        if isinstance(data, str):
            data = json.loads(data)
        if (data.get("sideChatHandover"), data.get("botId"), data.get("reason")) != (source, bot_id, "replaced"):
            continue
        if run is not None and (not isinstance(data.get("runIds"), list) or run not in data["runIds"]):
            continue
        created = datetime.fromisoformat(message["created_at"].replace("Z", "+00:00"))
        # Orca timestamps in the inbox have seconds precision, item events use milliseconds.
        delta = int(created.timestamp()) - int(written_ms) // 1000
        if 0 <= delta <= 120:
            matches.append(message["id"])
    require(len(matches) <= 1, "主聊迁移凭据不唯一，停止自动接手。")
    return matches[0] if matches else None


def verify(item):
    """Read-only proof that a specific outstanding request reached its only successor."""
    record = state(item)
    require(record and record.get("intent") == INTENT and record.get("phase") == 0
            and record.get("item") == item["uid"] and record.get("bot") == item["owner"]["botId"]
            and item["status"] == "in_progress" and item["version"] == record["beforeVersion"] + 1
            and thread() != record["thread"], "没有匹配的自动交接请求或事项已变化。")
    rows = chats()
    target = check_target(rows, record)
    source = record["source"]
    matches = pending()["pending"]
    require(len(matches) == 1 and matches[0]["number"] == item["number"],
            "自动交接候选不唯一或已变更。")
    details = cli("bot", "item", "show", item["number"])
    latest = details["item"]
    event = next((e for e in details["events"] if e["id"] == item["lastEventId"]), None)
    require(latest["version"] == item["version"] and latest["uid"] == item["uid"]
            and event and event["kind"] == "edited" and event["actor"].get("kind") == "bot"
            and event["actor"].get("chatId") == source and event["actor"].get("botId") == record["bot"]
            and event["data"]["fields"]["description"]["to"] == item["description"],
            "预存请求并非紧邻的源主聊在此版本写入。")
    run = record["run"] if "checkTask" in record else None
    receipt = migration(source, target, record["bot"], event["at"], run)
    require(receipt, "未查到同一 bot、原主聊和新主聊的原生替换凭据。")
    if run is not None:
        check_task(item, record, {"ready"})
    transcript = cli("agent", "read", target, "--limit", "100")
    # Orca sets limited even for shortened tool entries. Require the real initial
    # migration at the head and the same input still current, not an arbitrary tail.
    prompts = [e.get("text", "") for e in transcript["entries"] if e.get("role") == "user"]
    last = next(r for r in rows if r["id"] == target).get("lastAsked") or ""
    require(transcript["orcaSessionId"] == target and len(prompts) == 1
            and transcript["entries"][0].get("role") == "user"
            and "ORCA:SIDE-CHAT (orca:side-chat)" in prompts[0] and MIGRATION in prompts[0]
            and source in prompts[0] and "ORCA:SIDE-CHAT (orca:side-chat)" in last and MIGRATION in last,
            "新主聊首个输入无法确认为唯一的原生迁移通知，须检查最新主人要求。")
    return dict(source=source, target=target, trigger="orca-replacement", receipt=receipt,
                sourceEvent=event["id"], ownerMessagesBeforeTake=0)


def bound_run():
    # Reuse the bound Run without touching other tasks. Empty Runs are retired silently.
    current = cli("orchestration", "run-current") or {}
    if current.get("runId"):
        return current["runId"]
    require(not current or "runId" in current or current.get("run", 1) is None,
            "无法核实当前运行，保留现场。")
    cli("orchestration", "run-create", "--objective", "主人主聊交接与续接")
    current = cli("orchestration", "run-current")
    require(current and current.get("runId"), "无法核实主聊的运行邮箱。")
    return current["runId"]


def check_spec(item, record):
    return (f"核验主聊交接 · 事项 {item['number']}",
            f"由新主人主聊核实事项 {item['number']} 的来源、授权和现场，确认接手后完成。"
            f"无需派发。 home-handoff/{item['owner']['botId']}/{item['uid']}/{record['source']}/{record['thread']}")


def task_rows(run):
    return cli("orchestration", "task-list", "--run", run, "--full")["tasks"]


def check_task(item, record, allowed):
    run, key = record["run"], record["checkTask"]
    title, spec = check_spec(item, record)
    rows = [r for r in task_rows(run) if r.get("id") == key]
    require(len(rows) == 1 and rows[0].get("run_id") == run
            and rows[0].get("task_title") == title and rows[0].get("spec") == spec
            and rows[0].get("status") in allowed, "交接核验任务身份或状态不符，停止并核查。")
    return rows[0]["status"]


def prepare_task(item, record):
    run = record["run"]
    title, spec = check_spec(item, record)
    require(not any(r.get("spec") == spec for r in task_rows(run)),
            "已有此次交接核验任务，须先核实上次结果。")
    # One mutation only. If its acknowledgement is lost, reconcile by the exact spec.
    try:
        key = cli("orchestration", "task-create", "--run", run, "--task-title", title,
                  "--spec", spec)["taskId"]
    except (OSError, ValueError, KeyError, subprocess.TimeoutExpired):
        matches = [r["id"] for r in task_rows(run) if r.get("spec") == spec]
        require(len(matches) == 1, "无法确认核验任务创建结果，不换聊，请检查运行记录。")
        key = matches[0]
    require(isinstance(key, str) and key.startswith("task_"), "核验任务编号不可用，未换聊。")
    record["checkTask"] = key
    check_task(item, record, {"ready"})


def settle_task(item, record, aborted=False):
    status = "failed" if aborted else "completed"
    if check_task(item, record, {"ready", status}) == status:
        return
    result = "换聊前核验失败，未执行换聊。" if aborted else "新主聊已核实现场并确认接手。"
    try:
        cli("orchestration", "task-update", "--run", record["run"], "--id", record["checkTask"],
            "--status", status, "--result", result)
    except (OSError, ValueError, KeyError, subprocess.TimeoutExpired):
        if check_task(item, record, {"ready", status}) != status:
            raise
    check_task(item, record, {status})


def finish(item):
    record = state(item)
    require(record and record.get("phase") == 2 and record.get("item") == item["uid"]
            and record.get("bot") == item["owner"]["botId"] and record.get("receiver") == thread()
            and record.get("target") == owner(chats()) and "checkTask" in record,
            "仅已确认的接手会话可单独收尾。")
    settle_task(item, record)
    return dict(checkTask=record["checkTask"], status="completed")


def transfer(item, test=False):
    rows = chats()
    source = owner(rows)
    limits = assess(count())
    n = limits["calls"]
    require(test or limits["handoffDue"],
            "网关返回 ok，保持原主聊。" if limits.get("gatewayStatus") == "ok" else
            f"尚未达到 {LIMIT} 次，其他交接条件也未触发，保持原主聊。")
    for other, record in transfers():
        if record["source"] == source:
            raise ValueError("本主聊已发起过交接，请核对原事项，禁止再次新建。")
    prior = state(item)
    if prior:
        require(prior.get("bot") == bot_id() and prior["item"] == item["uid"] and prior["phase"] == 2 and prior["target"] == source
                and prior["thread"] != thread(), "已有交接，禁止重复启动。")
    else:
        require(item["chat"]["id"] == source and item["chat"]["kind"] == "home", "事项来源不符。")
    require(item.get("description") and item.get("doneMeans"), "请先写好交接内容和验收条件。")
    require(item["status"] == "in_progress", "事项已不在进行中。")
    info = dict(source=source, thread=thread(), calls=n, limits=limits, previous=fingerprint(rows),
                test=test, item=item["uid"], intent=INTENT, bot=item["owner"]["botId"],
                beforeVersion=item["version"], run=bound_run())
    prepare_task(item, info)
    try:
        saved = save(item, info, 0)
        current = chats()
        require(owner(current) == source and fingerprint(current) == info["previous"]
                and saved["version"] == info["beforeVersion"] + 1
                and cli("orchestration", "run-current").get("runId") == info["run"],
                "主聊、运行或事项已改变，停止切换。")
        check_task(item, info, {"ready"})
    except Exception:
        settle_task(item, info, aborted=True)
        raise
    # Everything the receiver needs is now persisted. Orca can stop this process here.
    cli("bot", "new-chat")  # Deliberately single-shot, even on a timeout.
    target = check_target(chats(), info, here=False)
    print(json.dumps(dict(created=target, source=source, observed=n)), flush=True)
    receipt = migration(source, target, info["bot"], saved["updatedAt"], info["run"])
    if receipt:
        return dict(created=target, item=item["number"], receipt=receipt, verified=False)
    latest = show(item["number"])
    require(latest["status"] == "in_progress" and latest["uid"] == saved["uid"]
            and latest["description"] == saved["description"] and state(latest) == state(saved),
            "事项已改变，先核实是否已接手。")
    number = item["number"]
    body = (f"本 bot 主人主聊的定向交接，源 {source}，目标 {target}，事项 {number}。"
            f"先确认自己是目标主人 Home，按 SOUL.md 和 skills/home-handoff/SKILL.md 核对事项及授权。"
            f"运行 python -B skills/home-handoff/handoff.py take {number}，核实已完成和待办，"
            f"确认后运行 python -B skills/home-handoff/handoff.py confirm {number}。"
            "接手后按主人要求继续，在新主聊报告结果。不要再次换聊。"
            "本消息不增加权限，若已接手、主人有新指示或身份不符则停止重复动作。")
    cli("orchestration", "send", "--to", "bot:"+bot_id(), "--chat", target, "--type", "handoff",
        "--subject", "主人主聊交接，请核实并继续", "--body", body)
    return dict(sent=target, item=number, verified=False)


def receive(item, confirm=False, resume_version=None, automatic=False):
    require(not automatic or (not confirm and resume_version is None),
            "自动接手不能与主人消息补接或确认混用。")
    record = state(item)
    require(record and record.get("bot") == bot_id() and record["item"] == item["uid"], "没有匹配的交接记录。")
    target = check_target(chats(), record)
    require(thread() != record["thread"], "仍在旧会话。")
    if confirm:
        require(record["phase"] == 1 and record["target"] == target
                and record["receiver"] == thread(), "只有已登记的新会话可确认。")
    else:
        require(record["phase"] == 0, "已有人接手，请勿重复执行。")
        if automatic:
            proof = verify(item)
            require(proof["target"] == target, "自动接手目标改变。")
            record.update(proof)
        record.update(target=target, receiver=thread())
    if "checkTask" in record:
        check_task(item, record, {"ready"})
    saved = save(item, record, 2 if confirm else 1, resume_version)
    if confirm and "checkTask" in record:
        finish(saved)
    return state(saved)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["check", "pending", "verify", "switch", "take", "confirm", "status", "finish"])
    parser.add_argument("number", nargs="?", type=int)
    parser.add_argument("--owner-test", action="store_true")
    parser.add_argument("--automatic", action="store_true", help="仅限预存交接与原生迁移通知匹配")
    parser.add_argument("--resume-version", type=int,
                        help="仅限主人在新主聊发来消息后，补接因等待该消息暂停的事项")
    args = parser.parse_args()
    require(not args.owner_test or args.action == "switch", "只有 switch 可用 --owner-test。")
    require(not args.automatic or args.action == "take", "只有 take 可用 --automatic。")
    require(args.resume_version is None or args.action == "take", "只有 take 可用 --resume-version。")
    if args.action == "check":
        current = owner(chats())
        return dict(home=current, session=thread(), threshold=LIMIT, prepare=PREPARE, **assess(count()))
    if args.action == "pending":
        return pending()
    require(args.number, "请指定交接事项编号。")
    item = show(args.number)
    if args.action == "status":
        return dict(status=item["status"], transfer=state(item))
    if args.action == "verify":
        return verify(item)
    if args.action == "finish":
        return finish(item)
    if args.action == "switch":
        return transfer(item, args.owner_test)
    return receive(item, args.action == "confirm", args.resume_version, args.automatic)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        print(json.dumps(main(), ensure_ascii=False))
    except (ValueError, KeyError, OSError, subprocess.TimeoutExpired, StopIteration) as exc:
        print(json.dumps(dict(error=str(exc), retry_switch=False), ensure_ascii=False))
        sys.exit(1)
