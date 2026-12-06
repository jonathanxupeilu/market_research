"""三屏的本机服务。屏 1 贴 JD → 屏 2 定问题 → 屏 3 看报告。

用标准库起服务，不引框架：这个 demo 的卖点是「一条命令能跑」，多一个依赖
就多一道「装不上」的门槛。

服务和命令行走同一个 `pipeline.run`，两边的产物必须一致 —— 页面能点出来、
命令行跑不出来，那份报告就不该信。

用法：
    python scripts/demo.py                 # 打开 http://127.0.0.1:8000/
    python scripts/demo.py --port 8100
"""

from __future__ import annotations

import argparse
import json
import sys
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from dotenv import load_dotenv  # noqa: E402

from market_research.jd import Draft, FetchFailed, JdFetcher, JdParser  # noqa: E402
from market_research.llm import from_env  # noqa: E402
from market_research.pipeline import (  # noqa: E402
    Job,
    PipelineError,
    draft_from_payload,
    normalize_company,
    run,
    write_answers,
)
from market_research.plan import generate_plan  # noqa: E402
from market_research.research.infer import GuessCache, infer  # noqa: E402
from market_research.research.search import from_env as search_from_env  # noqa: E402

WEB = ROOT / "src" / "market_research" / "web"
SAMPLES = ROOT / "docs" / "samples"
OUTPUT = ROOT / "output"

# 解析只要抽字段，用不着长输出。给太大反而让它有空间编。
PARSE_TOKENS = 4000

# focus 是交给写判断那一步的额外上下文。职责原文比岗位名有用得多：
# 「端侧智能体的场景定义与量产落地」这种话，只有原文里才有。
FOCUS_LIMIT = 400


def _sample() -> str:
    """首屏那个「用样本试一下」用的 JD。找不到就返回空串，页面会提示。"""
    files = sorted(SAMPLES.glob("*.md"))
    if not files:
        return ""
    return files[0].read_text(encoding="utf-8")


def _draft_json(draft: Draft) -> dict[str, Any]:
    clean = normalize_company(draft.company)
    return {
        "company": draft.company,
        # 归一后的名字单独给一份：页面上要让用户看见「检索会用哪个名字」，
        # 而不是等第二步跑完才发现缓存全废。
        "company_norm": clean,
        "industry": draft.industry,
        "position": draft.position,
        "responsibilities": list(draft.responsibilities),
        "requirements": list(draft.requirements),
        "missing": list(draft.missing),
        "kind": draft.kind,
        "source_ref": draft.source_ref,
    }


def _parse(payload: dict[str, Any]) -> dict[str, Any]:
    """一条 JD 进，一份草案出。失败也返回 200 —— 让页面统一按 JSON 处理，
    不用在两种错误通道（HTTP 状态码 / 业务原因）之间来回判断。

    耗时由服务端算并回传：页面上那个「几秒」是给人看的实测值，不能由客户端时钟
    猜 —— 浏览器后台标签会被节流，虚拟时间下更是离谱。
    """
    started = time.time()
    text = str(payload.get("text") or "").strip()
    if not text:
        return {"ok": False, "reason": "正文是空的", "hint": "贴一段 JD 再点解析。"}

    if payload.get("kind") == "url":
        got = JdFetcher().fetch(text)
        if isinstance(got, FetchFailed):
            # 抓不到是预期路径：招聘站要登录、要验证码，都很正常。
            # 所以这里给的是「怎么办」，不是「出错了」。
            return {"ok": False, "reason": got.reason, "hint": got.hint}
        body, ref, kind = got.text, got.url, "link"
    else:
        body, ref, kind = text, "粘贴正文", "text"

    parser = JdParser(from_env(max_tokens=PARSE_TOKENS))
    draft = parser.parse(body, ref, kind)  # type: ignore[arg-type]
    return {
        "ok": True,
        "draft": _draft_json(draft),
        "seconds": round(time.time() - started, 1),
    }


def _industry(payload: dict[str, Any]) -> dict[str, Any]:
    """公司名 → 行业名。屏 2 拿到结果先填上，人想改随时改。"""
    started = time.time()
    company = normalize_company(str(payload.get("company") or ""))
    if not company:
        return {"ok": False, "reason": "没有公司名", "hint": "公司名是这一步唯一的输入"}

    cache = GuessCache(root=ROOT / ".cache" / "industry-name")
    guess = cache.load(company)
    cached = guess is not None
    if guess is None:
        guess = infer(company, search_from_env(max_results=5), from_env(max_tokens=PARSE_TOKENS))
        cache.save(company, guess)
    return {
        "ok": True,
        "industry": guess.industry,
        "reason": guess.reason,
        "confident": guess.confident,
        "urls": list(guess.urls),
        "cached": cached,
        "seconds": round(time.time() - started, 1),
    }


def _plan(payload: dict[str, Any]) -> dict[str, Any]:
    """职责 → 必答问题。问题就是报告的目录，所以这一步只给清单，不写正文。"""
    started = time.time()
    draft = draft_from_payload(payload)
    if not draft.responsibilities:
        return {
            "ok": False,
            "reason": "没有职责条目",
            "hint": "屏 1 至少要读到一条职责，问题才有依据可挂。回上一步补一条再来。",
        }
    plan = generate_plan(draft, from_env(max_tokens=PARSE_TOKENS))
    questions = []
    for question in plan.questions:
        # 把「由哪条职责驱动」还原成编号：读者要看的是第 3 条，不是整段原文。
        index = 0
        for i, item in enumerate(draft.responsibilities, start=1):
            if item == question.driver:
                index = i
                break
        questions.append({"text": question.text, "driver": question.driver, "index": index})
    return {
        "ok": True,
        "questions": questions,
        "seconds": round(time.time() - started, 1),
        "mode": plan.mode,
    }


@dataclass
class GenJob:
    """一次生成。日志是真日志 —— 页面上滚的就是 `pipeline.run` 自己吐的那几行。"""

    id: str
    state: str = "running"
    logs: list[str] = field(default_factory=list)
    out: str = ""
    error: str = ""
    seconds: int = 0
    kb: int = 0
    facts: int = 0
    started: float = 0.0
    # 输入指纹。刷新页面后要靠它判断「服务端这个任务是不是我这一份输入发起的」：
    # 换了 JD 还接回上一个任务，日志里滚的会是别人家公司。
    factor: str = ""


_JOBS: dict[str, GenJob] = {}
_JOBS_LOCK = threading.Lock()

# 任务记录留最近这么多个。不清理的话，演示时点十几次，每一轮的日志都挂在内存里。
KEEP_JOBS = 20


def _trim_locked() -> None:
    """按开始时间丢掉最老的非运行任务。调用方必须已经持有 _JOBS_LOCK。"""
    if len(_JOBS) <= KEEP_JOBS:
        return
    idle = sorted(
        (job for job in _JOBS.values() if job.state != "running"),
        key=lambda job: job.started,
    )
    for job in idle[: len(_JOBS) - KEEP_JOBS]:
        _JOBS.pop(job.id, None)


def _claim_job(factor: str) -> tuple[GenJob, bool]:
    """要一个生成任务，第二项表示「复用了别人正在跑的那个」。

    单飞：同一时间只跑一个。原来每点一次就新起一个线程，连点两下就是两份钱、
    两遍缓存写入；更糟的是页面刷新后按钮回到可点状态，读者以为没跑成，又点一次。
    """
    with _JOBS_LOCK:
        for job in _JOBS.values():
            if job.state == "running":
                return job, True
        created = GenJob(id=uuid.uuid4().hex[:8], started=time.time(), factor=factor)
        _JOBS[created.id] = created
        _trim_locked()
        return created, False



def _generate(job: GenJob, payload: dict[str, Any]) -> None:
    """跑一遍五层。和命令行同一个 `run`，连 emit 的文案都一样。"""

    def emit(line: str) -> None:
        with _JOBS_LOCK:
            job.logs.append(line)

    try:
        draft = draft_from_payload(payload)
        company = normalize_company(draft.company)
        if not company:
            raise ValueError("没有公司名，检索无从下手")
        answers = write_answers(OUTPUT / f"answers-{job.id}.json", payload.get("answers"))
        focus = f"岗位：{draft.position}；职责：" + "；".join(draft.responsibilities)
        out = OUTPUT / f"report-{datetime.now().strftime('%Y%m%d-%H%M%S')}.html"
        outcome = run(
            Job(
                industry=draft.industry,
                company=company,
                role=draft.position,
                focus=focus[:FOCUS_LIMIT],
                responsibilities=draft.responsibilities,
                answers=answers,
                out=out,
                cache_root=ROOT / ".cache",
            ),
            emit,
        )
        with _JOBS_LOCK:
            job.state = "done"
            job.out = f"/report/{out.name}"
            job.kb = outcome.kb
            job.facts = outcome.facts
            job.seconds = outcome.seconds
    except PipelineError as err:
        with _JOBS_LOCK:
            job.state = "failed"
            job.error = f"{err}（断在{err.layer}层）"
    except Exception as err:  # noqa: BLE001
        with _JOBS_LOCK:
            job.state = "failed"
            job.error = f"{type(err).__name__}: {err}"


def _job_json(job: GenJob) -> dict[str, Any]:
    with _JOBS_LOCK:
        return {
            "id": job.id,
            "state": job.state,
            "logs": list(job.logs),
            "out": job.out,
            "error": job.error,
            "seconds": job.seconds,
            "kb": job.kb,
            "facts": job.facts,
            "factor": job.factor,
            # 由服务端算，不让页面自己从 0 开始计：刷新接回来的任务已经跑了两分钟，
            # 页面上那个计时器得说两分钟，而不是「刚接上，0 秒」。
            "elapsed": round(time.time() - job.started, 1) if job.started else 0.0,
        }


def _latest_job(factor: str) -> GenJob | None:
    """同一份输入最近的那一次任务。刷新后靠它决定是接上、还是给个「打开上次那份」。"""
    with _JOBS_LOCK:
        same = [job for job in _JOBS.values() if not factor or job.factor == factor]
        return max(same, key=lambda job: job.started) if same else None


class Handler(BaseHTTPRequestHandler):
    server_version = "BriefDemo/0.1"

    def log_message(self, fmt: str, *args: Any) -> None:
        """默认会为每个请求打一行日志。控制台的位置留给进度，不留给这些。"""
        return

    def _send(self, code: int, body: bytes | str, ctype: str) -> None:
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _json(self, code: int, obj: dict[str, Any]) -> None:
        self._send(code, json.dumps(obj, ensure_ascii=False), "application/json; charset=utf-8")

    def _page(self, name: str) -> None:
        page = WEB / name
        if not page.exists():
            self._json(500, {"ok": False, "reason": f"页面文件不在：{page}"})
            return
        # 每次请求重读文件：改版式不用重启服务，这是调界面时最省事的一条。
        self._send(200, page.read_bytes(), "text/html; charset=utf-8")

    def do_GET(self) -> None:
        path, _, query = self.path.partition("?")
        if path in ("/", "/index.html"):
            self._page("screen1.html")
        elif path in ("/screen2", "/screen2.html"):
            self._page("screen2.html")
        elif path.startswith("/web/"):
            # 静态页的通用出口。调版式时常要临时切一份变体出来（只留某一块），
            # 走这里就不用每次改路由。
            name = path[len("/web/") :]
            if Path(name).name != name:
                self._json(404, {"ok": False, "reason": "没有这个文件"})
                return
            self._page(name)
        elif path == "/api/sample":
            text = _sample()
            if not text:
                self._json(404, {"ok": False, "reason": "docs/samples 里没有 JD 样本"})
                return
            self._json(200, {"text": text})
        elif path == "/api/answers-sample":
            sample = ROOT / "answers.sample.json"
            if not sample.exists():
                self._json(404, {"ok": False, "reason": "answers.sample.json 不在"})
                return
            self._json(
                200,
                {"ok": True, "answers": json.loads(sample.read_text(encoding="utf-8"))},
            )
        elif path == "/api/jobs/latest":
            # 必须排在 /api/jobs/<id> 前面，否则 "latest" 会被当成一个任务号。
            factor = parse_qs(query).get("factor", [""])[0]
            found = _latest_job(factor)
            self._json(200, {"ok": True, "job": _job_json(found) if found else None})
        elif path.startswith("/api/jobs/"):
            job = _JOBS.get(path[len("/api/jobs/") :])
            if job is None:
                self._json(404, {"ok": False, "reason": "没有这个任务"})
                return
            self._json(200, {"ok": True, "job": _job_json(job)})
        elif path.startswith("/report/"):
            name = path[len("/report/") :]
            # 只发 output 目录里现成的 .html，别的一律不认：这个服务只在 127.0.0.1 上跑，
            # 但路径穿越这种洞不该因为「只在本机」就留着。
            if Path(name).name != name or not name.endswith(".html"):
                self._json(404, {"ok": False, "reason": "没有这个文件"})
                return
            target = OUTPUT / name
            if not target.exists():
                self._json(404, {"ok": False, "reason": "没有这个文件"})
                return
            self._send(200, target.read_bytes(), "text/html; charset=utf-8")
        elif path == "/health":
            self._json(200, {"ok": True})
        else:
            self._json(404, {"ok": False, "reason": "没有这个地址"})

    def do_POST(self) -> None:
        route = self.path.split("?")[0]
        if route not in ("/api/parse", "/api/plan", "/api/generate", "/api/industry"):
            self._json(404, {"ok": False, "reason": "没有这个地址"})
            return
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            self._json(400, {"ok": False, "reason": "请求体不是合法 JSON"})
            return
        if not isinstance(payload, dict):
            self._json(400, {"ok": False, "reason": "请求体应为一个对象"})
            return

        # 生成是分钟级的活，不能占着这次请求：起一个线程，立刻回任务号，
        # 页面按任务号轮询日志。进度条上滚的是真日志，不是定时器编出来的。
        if route == "/api/generate":
            factor = str(payload.get("factor") or "")
            job, joined = _claim_job(factor)
            if not joined:
                threading.Thread(target=_generate, args=(job, payload), daemon=True).start()
            # joined 时把正在跑的那个任务号交回去，页面接上它的日志 —— 不是再起一份。
            self._json(200, {"ok": True, "id": job.id, "joined": joined})
            return

        worker = _parse if route == "/api/parse" else _plan
        if route == "/api/industry":
            worker = _industry
        try:
            result = worker(payload)
        except Exception as err:  # noqa: BLE001
            # 模型超时、JSON 坏了、接口限流都走这里。页面要把原因原样显示出来：
            # 吞掉异常只会让人对着一个转圈的界面猜。
            result = {
                "ok": False,
                "reason": {
                    "/api/parse": "解析失败",
                    "/api/industry": "行业名判断失败",
                }.get(route, "问题生成失败"),
                "hint": f"{type(err).__name__}: {err}",
            }
        self._json(200, result)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--host", default="127.0.0.1")
    args = parser.parse_args()

    load_dotenv(ROOT / ".env")

    httpd: ThreadingHTTPServer | None = None
    for offset in range(10):
        try:
            httpd = ThreadingHTTPServer((args.host, args.port + offset), Handler)
            break
        except OSError:
            continue
    if httpd is None:
        print(f"端口 {args.port}~{args.port + 9} 都被占了，换一个：--port 8xxx")
        return 2

    port = httpd.server_address[1]
    print(f"\n  屏 1 → http://{args.host}:{port}/\n")
    print("  Ctrl+C 停。改页面不用重启：每次请求都重读文件。")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n  停了\n")
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
