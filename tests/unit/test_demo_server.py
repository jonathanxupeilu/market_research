"""服务端的两条硬约束：同一时间只跑一个任务，同一个任务只认同一份输入。

两条都出自真实故障：连点两下生成立刻起两个线程，同一家公司跑两遍 —— 两份钱、
两遍缓存写入；跑到一半刷新，页面退回「可以点」的样子，读者以为没跑成，又点一次。

决策抽成了 `_claim_job` / `_latest_job` 两个函数，所以能在这里卡住，
而不是靠人肉在浏览器里点两下试试。
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def demo() -> ModuleType:
    spec = importlib.util.spec_from_file_location("demo_server", ROOT / "scripts" / "demo.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    # 必须先登记进 sys.modules：模块里的 @dataclass 要靠 sys.modules[cls.__module__]
    # 找回命名空间，漏这一步会在 dataclasses 内部炸 AttributeError。
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(autouse=True)
def clean_jobs(demo: ModuleType) -> None:
    """任务表是模块级全局，用例之间必须清干净，否则单飞会把下一条用例挡掉。"""
    demo._JOBS.clear()  # noqa: SLF001
    yield
    demo._JOBS.clear()  # noqa: SLF001


def test_only_one_generation_runs_at_a_time(demo: ModuleType) -> None:
    first, joined_first = demo._claim_job("fp-a")
    second, joined_second = demo._claim_job("fp-b")

    assert not joined_first, "第一个任务没人跟它抢，不该是复用的"
    assert joined_second, "已有一轮在跑时，第二次点击要接回它，而不是再起一份"
    assert second.id == first.id
    assert len(demo._JOBS) == 1, "两个线程跑同一家公司 = 两份钱"


def test_a_finished_job_does_not_block_the_next_one(demo: ModuleType) -> None:
    first, _ = demo._claim_job("fp-a")
    first.state = "done"

    second, joined = demo._claim_job("fp-a")

    assert not joined
    assert second.id != first.id, "上一轮跑完了还接回去，读者永远看不到新结果"


def test_latest_job_only_matches_the_same_input(demo: ModuleType) -> None:
    a, _ = demo._claim_job("fp-a")
    a.state, a.started = "done", 1.0
    b, _ = demo._claim_job("fp-b")
    b.state, b.started = "done", 2.0

    assert demo._latest_job("fp-a").id == a.id
    assert demo._latest_job("fp-b").id == b.id
    assert demo._latest_job("fp-c") is None, "换了公司或改了问题，不该接回别人的任务"


def test_job_json_carries_factor_and_server_side_elapsed(demo: ModuleType) -> None:
    job, _ = demo._claim_job("fp-a")
    data = demo._job_json(job)

    assert data["factor"] == "fp-a"
    assert data["elapsed"] >= 0, "时长由服务端算：刷新接回来的任务不该从 0 秒重新计"
    assert data["state"] == "running"


def test_old_jobs_are_trimmed(demo: ModuleType) -> None:
    for i in range(demo.KEEP_JOBS + 5):
        job, _ = demo._claim_job(f"fp-{i}")
        job.state, job.started = "done", float(i)

    demo._claim_job("fp-last")

    assert len(demo._JOBS) <= demo.KEEP_JOBS + 1, "演示点十几次，日志不该全挂在内存里"
