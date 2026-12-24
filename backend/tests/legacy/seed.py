"""确定性 seed 生成：3 品牌 / 9 产品 / 12 资产 / 12 意图 / 3 平台 / 4 日期 = 144 任务。

埋入异常（按任务枚举下标，资产×平台×日期）：
  missing 0,1｜collect_failed 2,3｜stuck 4,5｜duplicate 6,7｜
  no-analysis 8,9｜evidence-invalid 10,11｜analysis-failed 12｜
  snapshot-mismatch：metric_snapshots 中 valid_done / mention_rate 与实时值不一致。
其余任务为有效完成（duplicate 仍有效完成，只带健康标记）。
"""

from __future__ import annotations

import hashlib
import json
from datetime import date, timedelta

BRANDS = [
    (1, "星澜科技", ["星澜云盘", "星澜会议", "星澜智写"]),
    (2, "青禾健康", ["青禾手环", "青禾睡眠", "青禾营养"]),
    (3, "远山出行", ["远山导航", "远山租车", "远山民宿"]),
]
PLATFORMS = [
    (1, "chatgpt", "ChatGPT"),
    (2, "gemini", "Gemini"),
    (3, "perplexity", "Perplexity"),
]
DATES = [date(2026, 12, 18) + timedelta(days=i) for i in range(4)]
INTENTS = [
    ("哪款云存储工具适合小团队协作？", "recommendation"),
    ("线上会议软件怎么选，稳定性最重要？", "comparison"),
    ("AI 写作助手有哪些值得用的？", "recommendation"),
    ("智能手环监测心率准不准？", "evaluation"),
    ("改善睡眠的智能产品推荐？", "recommendation"),
    ("日常营养管理用什么 App？", "recommendation"),
    ("自驾导航软件哪个路线规划更好？", "comparison"),
    ("异地租车平台哪家更靠谱？", "trust"),
    ("周末民宿预订平台怎么选？", "recommendation"),
    ("科技品牌里哪些产品口碑最好？", "brand_awareness"),
    ("健康科技品牌有哪些代表作？", "brand_awareness"),
    ("出行服务品牌哪家体验最好？", "brand_awareness"),
]

MISSING = {0, 1}
COLLECT_FAILED = {2, 3}
STUCK = {4, 5}
DUPLICATE = {6, 7}
NO_ANALYSIS = {8, 9}
EVIDENCE_INVALID = {10, 11}
ANALYSIS_FAILED = {12}


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _answer(
    asset_name: str, brand_name: str, mentioned: bool, recommended: bool, platform: str
) -> tuple[str, str]:
    """返回 (raw_answer, evidence_text)，evidence 保证是原文子串。"""
    if mentioned and recommended:
        evidence = f"{asset_name}（{brand_name}）在同类产品中表现突出，值得推荐。"
        raw = f"综合功能、口碑与价格来看，{evidence}不少用户反馈其稳定性与售后都令人满意。"
    elif mentioned:
        evidence = f"{asset_name}（{brand_name}）可以作为备选之一，功能覆盖较完整。"
        raw = f"市面上选择不少，{evidence}具体还要结合预算与使用场景判断。"
    else:
        evidence = "这类产品主要看核心功能、价格与售后服务，建议多对比几家再决定。"
        raw = f"这个问题没有唯一答案。{evidence}也可以参考近期用户评价。"
    return raw, evidence


def generate_seed() -> dict:
    brands, products, assets = [], [], []
    pid = 0
    for bid, bname, plist in BRANDS:
        brands.append({"id": bid, "name": bname})
        for pname in plist:
            pid += 1
            products.append({"id": pid, "brand_id": bid, "name": pname})
            assets.append(
                {
                    "id": len(assets) + 1,
                    "brand_id": bid,
                    "product_id": pid,
                    "name": pname,
                    "asset_type": "product",
                }
            )
    for bid, bname, _ in BRANDS:
        assets.append(
            {
                "id": len(assets) + 1,
                "brand_id": bid,
                "product_id": None,
                "name": bname,
                "asset_type": "brand",
            }
        )
    platforms = [{"id": i, "code": c, "name": n} for i, c, n in PLATFORMS]
    connectors = [
        {
            "id": i,
            "platform_id": i,
            "config_json": {"mode": "offline_replay"},
            "enabled": True,
        }
        for i, _, _ in PLATFORMS
    ]
    intents = [
        {"id": i + 1, "question_text": q, "intent_type": t}
        for i, (q, t) in enumerate(INTENTS)
    ]
    brand_name = {b["id"]: b["name"] for b in brands}

    tasks, attempts, collections, analyses, recovery = [], [], [], [], []
    idx = -1
    valid_done = mentioned_valid = 0
    for a_idx, asset in enumerate(assets):
        for p_idx, platform in enumerate(platforms):
            for d_idx, bdate in enumerate(DATES):
                idx += 1
                task_id = idx + 1
                task_key = f"{asset['id']}|{platform['code']}|{bdate.isoformat()}"
                mentioned = (a_idx + p_idx + d_idx) % 4 != 0
                recommended = mentioned and (a_idx + 2 * p_idx + d_idx) % 3 != 0
                raw, evidence = _answer(
                    asset["name"],
                    brand_name[asset["brand_id"]],
                    mentioned,
                    recommended,
                    platform["code"],
                )
                citations = [
                    f"https://example.com/{platform['code']}/{asset['id']}/{bdate.isoformat()}"
                ]
                base = {
                    "id": task_id,
                    "task_key": task_key,
                    "asset_id": asset["id"],
                    "platform_id": platform["id"],
                    "intent_id": a_idx + 1,
                    "business_date": bdate.isoformat(),
                }
                started = f"{bdate.isoformat()}T09:00:00"
                finished = f"{bdate.isoformat()}T09:02:00"

                def add_attempt(no, status, failure=None, with_collection=False):
                    attempts.append(
                        {
                            "task_id": task_id,
                            "attempt_no": no,
                            "status": status,
                            "started_at": started,
                            "finished_at": finished if status != "running" else None,
                            "failure_reason": failure,
                            "content_hash": _hash(raw) if with_collection else None,
                        }
                    )
                    if with_collection:
                        collections.append(
                            {
                                "task_id": task_id,
                                "attempt_no": no,
                                "raw_answer": raw,
                                "citation_urls": citations,
                                "collected_at": finished,
                                "source_snapshot_hash": _hash(raw + task_key),
                            }
                        )

                def add_analysis(valid=True, model_error=False):
                    analyses.append(
                        {
                            "task_id": task_id,
                            "attempt_no": 1,
                            "summary": ""
                            if model_error
                            else (
                                f"{asset['name']}被提及"
                                + ("并被推荐" if recommended else "")
                                if mentioned
                                else f"回答未提及{asset['name']}"
                            ),
                            "brand_mentioned": mentioned,
                            "recommended": recommended,
                            "evidence_text": evidence
                            if valid
                            else "这句证据并不在原始回答中出现。",
                            "citation_urls": citations,
                            "risk_flags": [],
                            "model_name": "seed-fixture",
                            "prompt_version": "seed-v1",
                            "mode": "seed",
                            "validation_status": "passed" if valid else "failed",
                            "validation_errors": []
                            if valid
                            else ["evidence_not_substring"],
                        }
                    )

                if idx in MISSING:
                    tasks.append(
                        {
                            **base,
                            "execution_status": "pending",
                            "analysis_status": "not_started",
                            "current_attempt_no": None,
                        }
                    )
                    recovery.append(
                        {
                            "task_key": task_key,
                            "raw_answer": raw,
                            "citation_urls": citations,
                        }
                    )
                elif idx in COLLECT_FAILED:
                    add_attempt(1, "failed", failure="connector timeout: upstream 504")
                    tasks.append(
                        {
                            **base,
                            "execution_status": "collect_failed",
                            "analysis_status": "not_started",
                            "current_attempt_no": 1,
                        }
                    )
                    recovery.append(
                        {
                            "task_key": task_key,
                            "raw_answer": raw,
                            "citation_urls": citations,
                        }
                    )
                elif idx in STUCK:
                    add_attempt(1, "running")
                    tasks.append(
                        {
                            **base,
                            "execution_status": "stuck",
                            "analysis_status": "not_started",
                            "current_attempt_no": 1,
                        }
                    )
                    recovery.append(
                        {
                            "task_key": task_key,
                            "raw_answer": raw,
                            "citation_urls": citations,
                        }
                    )
                elif idx in DUPLICATE:
                    add_attempt(1, "succeeded", with_collection=True)
                    add_attempt(2, "succeeded", with_collection=True)  # 同内容重复投递
                    add_analysis()
                    tasks.append(
                        {
                            **base,
                            "execution_status": "collected",
                            "analysis_status": "analyzed",
                            "current_attempt_no": 1,
                        }
                    )
                    valid_done += 1
                    mentioned_valid += int(mentioned)
                elif idx in NO_ANALYSIS:
                    add_attempt(1, "succeeded", with_collection=True)
                    tasks.append(
                        {
                            **base,
                            "execution_status": "collected",
                            "analysis_status": "not_started",
                            "current_attempt_no": 1,
                        }
                    )
                elif idx in EVIDENCE_INVALID:
                    add_attempt(1, "succeeded", with_collection=True)
                    add_analysis(valid=False)
                    tasks.append(
                        {
                            **base,
                            "execution_status": "collected",
                            "analysis_status": "evidence_invalid",
                            "current_attempt_no": 1,
                        }
                    )
                elif idx in ANALYSIS_FAILED:
                    add_attempt(1, "succeeded", with_collection=True)
                    add_analysis(valid=False, model_error=True)
                    analyses[-1]["validation_errors"] = ["model_error: invalid JSON"]
                    analyses[-1]["evidence_text"] = ""
                    tasks.append(
                        {
                            **base,
                            "execution_status": "collected",
                            "analysis_status": "analysis_failed",
                            "current_attempt_no": 1,
                        }
                    )
                else:
                    add_attempt(1, "succeeded", with_collection=True)
                    add_analysis()
                    tasks.append(
                        {
                            **base,
                            "execution_status": "collected",
                            "analysis_status": "analyzed",
                            "current_attempt_no": 1,
                        }
                    )
                    valid_done += 1
                    mentioned_valid += int(mentioned)

    mention_rate = round(mentioned_valid / valid_done, 4) if valid_done else 0
    snapshots = [
        {
            "scope_key": "global",
            "metric_name": "expected",
            "metric_value": 144,
            "source": "seed",
        },
        # 埋入快照差错：valid_done 多报 5，mention_rate 多报 0.1
        {
            "scope_key": "global",
            "metric_name": "valid_done",
            "metric_value": valid_done + 5,
            "source": "seed",
        },
        {
            "scope_key": "global",
            "metric_name": "mention_rate",
            "metric_value": round(mention_rate + 0.1, 4),
            "source": "seed",
        },
    ]
    return {
        "version": "seed-v1",
        "brands": brands,
        "products": products,
        "assets": assets,
        "platforms": platforms,
        "connectors": connectors,
        "intents": intents,
        "expected_tasks": tasks,
        "task_attempts": attempts,
        "collection_records": collections,
        "analysis_results": analyses,
        "metric_snapshots": snapshots,
        "recovery_fixtures": recovery,
    }


def seed_hash(seed: dict) -> str:
    canonical = json.dumps(
        seed, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
