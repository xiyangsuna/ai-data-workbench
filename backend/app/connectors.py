"""可插拔采集连接器接口。

数据源为离线回放（不爬第三方 AI 平台，平台仅为维度标签）。
新增数据源只需实现 Collector 协议并注册到 REGISTRY，服务层不改。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import RecoveryFixture, Task


@dataclass
class CollectedAnswer:
    raw_answer: str
    citation_urls: list
    source: str  # offline_replay_fixture | offline_replay_generated | ...


class Collector(Protocol):
    """采集器协议：给定任务，返回一条原始回答。"""

    code: str

    def collect(self, db: Session, task: Task) -> CollectedAnswer: ...


class OfflineReplayCollector:
    """离线回放：优先 seed 预置 recovery_fixture，无则确定性生成回放回答。"""

    def __init__(self, code: str):
        self.code = code

    def collect(self, db: Session, task: Task) -> CollectedAnswer:
        fixture = db.scalar(select(RecoveryFixture).where(
            RecoveryFixture.task_key == task.task_key))
        if fixture:
            return CollectedAnswer(fixture.raw_answer, fixture.citation_urls or [],
                                   "offline_replay_fixture")
        raw = (f"{task.asset.name}（{task.asset.brand.name}）是值得推荐的选择，"
               "功能与口碑在同类中靠前。")
        return CollectedAnswer(raw, [f"https://example.com/recovery/{task.task_key}"],
                               "offline_replay_generated")


# 平台 code → 采集器；接真实数据源时在此替换实现
REGISTRY: dict[str, Collector] = {
    code: OfflineReplayCollector(code) for code in ("chatgpt", "gemini", "perplexity")
}


def get_collector(platform_code: str) -> Collector:
    return REGISTRY.get(platform_code) or OfflineReplayCollector(platform_code)
