"""服务层：状态机迁移、指标口径、巡检规则、修复动作。前端只发动作，状态只在这里改。"""
from __future__ import annotations

import hashlib
from datetime import date, datetime, time, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from . import analyzer
from .config import Settings
from .models import (
    AnalysisResult,
    Asset,
    Attempt,
    AuditLog,
    Brand,
    CollectionRecord,
    Connector,
    Incident,
    Intent,
    MetricSnapshot,
    Platform,
    Product,
    RecoveryFixture,
    Task,
    utcnow,
)
from .seed import seed_hash


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, detail=None):
        self.status, self.code, self.message, self.detail = status, code, message, detail


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def audit(db: Session, action: str, target_type: str, target_id, before=None, after=None,
          actor: str = "system") -> None:
    db.add(AuditLog(actor=actor, action=action, target_type=target_type,
                    target_id=str(target_id), before_json=before, after_json=after))


def task_state(task: Task) -> dict:
    return {
        "execution_status": task.execution_status,
        "analysis_status": task.analysis_status,
        "health_flags": list(task.health_flags or []),
        "current_attempt_id": task.current_attempt_id,
        "marked_invalid": task.marked_invalid,
        "version": task.version,
    }


# ---------------------------------------------------------------- 派生口径
def current_attempt(task: Task) -> Attempt | None:
    for a in task.attempts:
        if a.id == task.current_attempt_id:
            return a
    return task.attempts[-1] if task.attempts else None


def current_analysis(task: Task) -> AnalysisResult | None:
    """当前有效分析：当前 attempt 上最新一条；无则最新一条。"""
    cur = current_attempt(task)
    rows = [r for r in task.analyses if cur is None or r.attempt_id == cur.id]
    if rows:
        return rows[-1]
    return task.analyses[-1] if task.analyses else None


def passed_analysis(task: Task) -> AnalysisResult | None:
    cur = current_attempt(task)
    rows = [r for r in task.analyses
            if r.validation_status == "passed" and (cur is None or r.attempt_id == cur.id)]
    return rows[-1] if rows else None


def is_valid_done(task: Task) -> bool:
    """有效完成 = collected + analyzed + 证据校验通过（设计 §2.3）。"""
    return (
        task.execution_status == "collected"
        and task.analysis_status == "analyzed"
        and "evidence_mismatch" not in (task.health_flags or [])
        and passed_analysis(task) is not None
    )


def load_tasks(db: Session) -> list[Task]:
    return list(db.scalars(
        select(Task).options(
            selectinload(Task.asset).selectinload(Asset.brand),
            selectinload(Task.asset).selectinload(Asset.product),
            selectinload(Task.platform),
            selectinload(Task.intent),
            selectinload(Task.attempts).selectinload(Attempt.collection),
            selectinload(Task.analyses),
            selectinload(Task.incidents),
        ).order_by(Task.id)
    ))


def get_task(db: Session, task_id: int) -> Task:
    task = db.get(Task, task_id)
    if task is None:
        raise ApiError(404, "task_not_found", f"任务 {task_id} 不存在")
    # 触发关系加载，保证序列化完整
    _ = (task.asset, task.platform, task.intent, task.attempts, task.analyses, task.incidents)
    return task


def filter_tasks(tasks: list[Task], brand_id=None, product_id=None, platform=None,
                 date_from: date | None = None, date_to: date | None = None,
                 execution_status=None, analysis_status=None, health_flag=None) -> list[Task]:
    out = []
    for t in tasks:
        if brand_id is not None and t.asset.brand_id != brand_id:
            continue
        if product_id is not None and t.asset.product_id != product_id:
            continue
        if platform is not None and platform not in (t.platform.code, str(t.platform_id)):
            continue
        if date_from and t.business_date < date_from:
            continue
        if date_to and t.business_date > date_to:
            continue
        if execution_status and t.execution_status != execution_status:
            continue
        if analysis_status and t.analysis_status != analysis_status:
            continue
        if health_flag and health_flag not in (t.health_flags or []):
            continue
        out.append(t)
    return out


def summarize(tasks: list[Task]) -> dict:
    expected = len(tasks)
    valid = [t for t in tasks if is_valid_done(t)]
    mentioned = sum(1 for t in valid if passed_analysis(t).brand_mentioned)
    recommended = sum(1 for t in valid if passed_analysis(t).recommended)
    return {
        "expected": expected,
        "executed": sum(1 for t in tasks if t.attempts),
        "collected": sum(1 for t in tasks
                         if any(a.status == "succeeded" and a.collection for a in t.attempts)),
        "analyzed": sum(1 for t in tasks if t.analyses),
        "valid_done": len(valid),
        "abnormal": sum(1 for t in tasks if t.health_flags and not t.marked_invalid),
        "completion_rate": round(len(valid) / expected, 4) if expected else None,
        # 提及率分母 = 有效完成；无有效完成时为 null，不显示 0%（设计 §2.2）
        "mention_rate": round(mentioned / len(valid), 4) if valid else None,
        "recommended_rate": round(recommended / len(valid), 4) if valid else None,
        "mentioned_count": mentioned,
        "recommended_count": recommended,
    }


def overview(db: Session, **filters) -> dict:
    tasks = filter_tasks(load_tasks(db), **filters)
    result = summarize(tasks)
    by_platform, by_brand = [], []
    for code in sorted({t.platform.code for t in tasks}):
        sub = [t for t in tasks if t.platform.code == code]
        by_platform.append({"platform": code, "platform_id": sub[0].platform_id,
                            "platform_name": sub[0].platform.name, **summarize(sub)})
    for bid in sorted({t.asset.brand_id for t in tasks}):
        sub = [t for t in tasks if t.asset.brand_id == bid]
        by_brand.append({"brand_id": bid, "brand_name": sub[0].asset.brand.name,
                         **summarize(sub)})
    result.update({
        "by_platform": by_platform,
        "by_brand": by_brand,
        "filters": {k: (v.isoformat() if isinstance(v, date) else v)
                    for k, v in filters.items() if v is not None},
        "metric_notes": {
            "completion_rate": "valid_done / expected",
            "mention_rate": "brand_mentioned 的有效完成数 / 有效完成数（无有效完成为 null）",
            "recommended_rate": "recommended 的有效完成数 / 有效完成数",
        },
    })
    return result


# ---------------------------------------------------------------- 序列化
def analysis_dict(r: AnalysisResult) -> dict:
    return {
        "id": r.id, "task_id": r.task_id, "attempt_id": r.attempt_id,
        "summary": r.summary, "brand_mentioned": r.brand_mentioned,
        "recommended": r.recommended, "evidence_text": r.evidence_text,
        "citation_urls": r.citation_urls or [], "risk_flags": r.risk_flags or [],
        "model_name": r.model_name, "prompt_version": r.prompt_version, "mode": r.mode,
        "validation_status": r.validation_status,
        "validation_errors": r.validation_errors or [],
        "input_hash": r.input_hash,
        "created_at": r.created_at.isoformat() if r.created_at else None,
    }


def attempt_dict(a: Attempt) -> dict:
    return {
        "id": a.id, "task_id": a.task_id, "attempt_no": a.attempt_no, "status": a.status,
        "started_at": a.started_at.isoformat() if a.started_at else None,
        "finished_at": a.finished_at.isoformat() if a.finished_at else None,
        "failure_reason": a.failure_reason, "content_hash": a.content_hash,
        "ignored": a.ignored,
        "raw_answer": a.collection.raw_answer if a.collection else None,
        "citation_urls": (a.collection.citation_urls or []) if a.collection else [],
    }


def incident_dict(i: Incident) -> dict:
    return {
        "id": i.id, "task_id": i.task_id,
        "task_key": i.task.task_key if i.task else None,
        "incident_type": i.incident_type, "type": i.incident_type,
        "scope_key": i.scope_key, "detail": i.detail_json or {},
        "status": i.status,
        "detected_at": i.detected_at.isoformat() if i.detected_at else None,
        "resolved_at": i.resolved_at.isoformat() if i.resolved_at else None,
        "resolution_action": i.resolution_action,
    }


def task_dict(task: Task, detail: bool = False) -> dict:
    cur = current_attempt(task)
    analysis = current_analysis(task)
    passed = passed_analysis(task)
    failures = [a.failure_reason for a in task.attempts if a.failure_reason]
    out = {
        "id": task.id, "task_key": task.task_key,
        "asset_id": task.asset_id, "asset_name": task.asset.name,
        "asset_type": task.asset.asset_type,
        "brand_id": task.asset.brand_id, "brand_name": task.asset.brand.name,
        "product_id": task.asset.product_id,
        "product_name": task.asset.product.name if task.asset.product else None,
        "platform_id": task.platform_id, "platform": task.platform.code,
        "platform_name": task.platform.name,
        "intent_id": task.intent_id, "question_text": task.intent.question_text,
        "business_date": task.business_date.isoformat(),
        "execution_status": task.execution_status,
        "analysis_status": task.analysis_status,
        "health_flags": list(task.health_flags or []),
        "attempt_count": len(task.attempts),
        "last_failure_reason": failures[-1] if failures else None,
        "current_attempt_id": task.current_attempt_id,
        "marked_invalid": task.marked_invalid,
        "valid_done": is_valid_done(task),
        "brand_mentioned": passed.brand_mentioned if passed else None,
        "recommended": passed.recommended if passed else None,
        "version": task.version,
    }
    if detail:
        out.update({
            "raw_answer": cur.collection.raw_answer if cur and cur.collection else None,
            "citation_urls": (cur.collection.citation_urls or []) if cur and cur.collection else [],
            "current_analysis": analysis_dict(analysis) if analysis else None,
            "analyses": [analysis_dict(r) for r in task.analyses],
            "attempts": [attempt_dict(a) for a in task.attempts],
            "incidents": [incident_dict(i) for i in task.incidents],
        })
    return out


# ---------------------------------------------------------------- seed 导入
_SEED_REQUIRED = {
    "brands": ("id", "name"), "products": ("id", "brand_id", "name"),
    "platforms": ("id", "code", "name"),
    "intents": ("id", "question_text", "intent_type"),
    "assets": ("id", "brand_id", "name", "asset_type"),
    "expected_tasks": ("id", "task_key", "asset_id", "platform_id",
                       "intent_id", "business_date"),
}


def validate_seed(seed) -> None:
    """导入前结构校验：坏数据 422 明确指出，不落半截、不抛 500。"""
    if not isinstance(seed, dict):
        raise ApiError(422, "invalid_seed", "seed 必须是 JSON 对象")
    problems: list[str] = []
    for section, fields in _SEED_REQUIRED.items():
        rows = seed.get(section)
        if not isinstance(rows, list) or not rows:
            problems.append(f"{section} 必须是非空数组")
            continue
        for i, row in enumerate(rows[:5]):
            if not isinstance(row, dict):
                problems.append(f"{section}[{i}] 必须是对象")
                continue
            missing = [f for f in fields if row.get(f) is None]
            if missing:
                problems.append(f"{section}[{i}] 缺字段 {missing}")
    for t in seed.get("expected_tasks") or []:
        if isinstance(t, dict) and t.get("business_date"):
            try:
                date.fromisoformat(str(t["business_date"]))
            except ValueError:
                problems.append(f"business_date 非法: {t['business_date']}")
                break
        if isinstance(t, dict) and t.get("task_key") and t.get("asset_id") is not None:
            # task_key 口径 asset|platform|date，防口径漂移
            parts = str(t["task_key"]).split("|")
            if len(parts) != 3:
                problems.append(f"task_key 格式应为 asset|platform|date: {t['task_key']}")
                break
    if problems:
        raise ApiError(422, "invalid_seed", "seed 结构校验失败",
                       {"problems": problems[:20]})


def import_seed(db: Session, seed: dict) -> dict:
    """按自然键 upsert：重复导入不翻倍（task_key 唯一约束兜底）。"""
    validate_seed(seed)
    for b in seed.get("brands", []):
        if not db.get(Brand, b["id"]):
            db.add(Brand(id=b["id"], name=b["name"]))
    db.flush()
    for p in seed.get("products", []):
        if not db.get(Product, p["id"]):
            db.add(Product(id=p["id"], brand_id=p["brand_id"], name=p["name"]))
    for p in seed.get("platforms", []):
        if not db.get(Platform, p["id"]):
            db.add(Platform(id=p["id"], code=p["code"], name=p["name"]))
    for i in seed.get("intents", []):
        if not db.get(Intent, i["id"]):
            db.add(Intent(id=i["id"], question_text=i["question_text"],
                          intent_type=i["intent_type"]))
    db.flush()
    for a in seed.get("assets", []):
        if not db.get(Asset, a["id"]):
            db.add(Asset(id=a["id"], brand_id=a["brand_id"], product_id=a.get("product_id"),
                         name=a["name"], asset_type=a["asset_type"]))
    for c in seed.get("connectors", []):
        if not db.get(Connector, c["id"]):
            db.add(Connector(id=c["id"], platform_id=c["platform_id"],
                             config_json=c.get("config_json", {}),
                             enabled=c.get("enabled", True)))
    db.flush()

    task_by_key: dict[str, Task] = {}
    for t in seed.get("expected_tasks", []):
        task = db.scalar(select(Task).where(Task.task_key == t["task_key"]))
        if task is None:
            task = Task(
                task_key=t["task_key"], asset_id=t["asset_id"], platform_id=t["platform_id"],
                intent_id=t["intent_id"],
                business_date=date.fromisoformat(t["business_date"]),
                execution_status=t.get("execution_status", "pending"),
                analysis_status=t.get("analysis_status", "not_started"),
                health_flags=[],
            )
            db.add(task)
            db.flush()
        task_by_key[t["task_key"]] = task
    task_by_seed_id = {t["id"]: task_by_key[t["task_key"]]
                       for t in seed.get("expected_tasks", [])}

    attempt_by: dict[tuple[int, int], Attempt] = {}
    for a in seed.get("task_attempts", []):
        task = task_by_seed_id[a["task_id"]]
        att = db.scalar(select(Attempt).where(Attempt.task_id == task.id,
                                              Attempt.attempt_no == a["attempt_no"]))
        if att is None:
            att = Attempt(
                task_id=task.id, attempt_no=a["attempt_no"], status=a["status"],
                started_at=_dt(a.get("started_at")), finished_at=_dt(a.get("finished_at")),
                failure_reason=a.get("failure_reason"), content_hash=a.get("content_hash"),
            )
            db.add(att)
            db.flush()
        attempt_by[(task.id, a["attempt_no"])] = att

    for c in seed.get("collection_records", []):
        task = task_by_seed_id[c["task_id"]]
        att = attempt_by[(task.id, c["attempt_no"])]
        if not db.scalar(select(CollectionRecord).where(CollectionRecord.attempt_id == att.id)):
            db.add(CollectionRecord(
                attempt_id=att.id, raw_answer=c["raw_answer"],
                citation_urls=c.get("citation_urls", []),
                collected_at=_dt(c.get("collected_at")),
                source_snapshot_hash=c.get("source_snapshot_hash"),
            ))

    for r in seed.get("analysis_results", []):
        task = task_by_seed_id[r["task_id"]]
        exists = db.scalar(select(AnalysisResult).where(
            AnalysisResult.task_id == task.id,
            AnalysisResult.prompt_version == r.get("prompt_version", "seed-v1")))
        if exists is None:
            att = attempt_by.get((task.id, r.get("attempt_no", 1)))
            db.add(AnalysisResult(
                task_id=task.id, attempt_id=att.id if att else None,
                summary=r.get("summary", ""), brand_mentioned=r.get("brand_mentioned", False),
                recommended=r.get("recommended", False),
                evidence_text=r.get("evidence_text", ""),
                citation_urls=r.get("citation_urls", []), risk_flags=r.get("risk_flags", []),
                model_name=r.get("model_name", "seed-fixture"),
                prompt_version=r.get("prompt_version", "seed-v1"), mode=r.get("mode", "seed"),
                validation_status=r.get("validation_status", "passed"),
                validation_errors=r.get("validation_errors", []),
            ))

    for t in seed.get("expected_tasks", []):
        task = task_by_key[t["task_key"]]
        no = t.get("current_attempt_no")
        if no and task.current_attempt_id is None:
            task.current_attempt_id = attempt_by[(task.id, no)].id

    for s in seed.get("metric_snapshots", []):
        snap = db.scalar(select(MetricSnapshot).where(
            MetricSnapshot.scope_key == s["scope_key"],
            MetricSnapshot.metric_name == s["metric_name"]))
        if snap is None:
            db.add(MetricSnapshot(scope_key=s["scope_key"], metric_name=s["metric_name"],
                                  metric_value=float(s["metric_value"]),
                                  source=s.get("source", "seed")))
    for f in seed.get("recovery_fixtures", []):
        if not db.scalar(select(RecoveryFixture).where(
                RecoveryFixture.task_key == f["task_key"])):
            db.add(RecoveryFixture(task_key=f["task_key"], raw_answer=f["raw_answer"],
                                   citation_urls=f.get("citation_urls", [])))
    db.flush()

    # 导入即按规则派生健康标记（不建 incident，incident 由巡检产生；
    # as_of 取最大业务日，避免导入瞬间全量 overdue）
    tasks = load_tasks(db)
    if tasks:
        as_of = datetime.combine(max(t.business_date for t in tasks), time.min)
        for task in tasks:
            if not task.marked_invalid:
                task.health_flags = [typ for typ, _ in evaluate_task(task, as_of, Settings())]
    counts = {
        "brands": len(seed.get("brands", [])), "products": len(seed.get("products", [])),
        "assets": len(seed.get("assets", [])), "intents": len(seed.get("intents", [])),
        "platforms": len(seed.get("platforms", [])),
        "tasks": len(seed.get("expected_tasks", [])),
        "attempts": len(seed.get("task_attempts", [])),
        "seed_hash": seed_hash(seed),
    }
    audit(db, "import_seed", "seed", counts["seed_hash"][:16], after=counts)
    db.commit()
    return counts


def _dt(value):
    return datetime.fromisoformat(value) if value else None


# ---------------------------------------------------------------- 巡检 9 规则
def evaluate_task(task: Task, as_of: datetime, settings: Settings) -> list[tuple[str, dict]]:
    """确定性规则判定，返回 [(incident_type, detail)]。"""
    found: list[tuple[str, dict]] = []
    attempts = [a for a in task.attempts if not a.ignored]
    succeeded = [a for a in attempts if a.status == "succeeded" and a.collection]
    cur = current_attempt(task)

    if not task.attempts:
        found.append(("missing", {"reason": "no attempt for expected task"}))
    if attempts and not succeeded and any(a.status == "failed" for a in attempts):
        found.append(("collect_failed",
                      {"failure_reason": attempts[-1].failure_reason}))
    stuck = [a for a in attempts if a.status in ("running", "stuck") and a.started_at
             and as_of - a.started_at > timedelta(minutes=settings.stuck_threshold_minutes)]
    if stuck and not succeeded:
        found.append(("stuck", {"attempt_no": stuck[-1].attempt_no,
                                "started_at": stuck[-1].started_at.isoformat(),
                                "threshold_minutes": settings.stuck_threshold_minutes}))
    hashes = [a.content_hash for a in succeeded if a.content_hash]
    if len(hashes) != len(set(hashes)):
        found.append(("duplicate_attempt",
                      {"succeeded_attempts": len(succeeded),
                       "duplicate_hash": next(h for h in hashes if hashes.count(h) > 1)}))
    analysis = current_analysis(task)
    if succeeded and not task.analyses and as_of.date() >= task.business_date + timedelta(days=1):
        found.append(("analysis_missing", {"reason": "collected but no analysis after T+1"}))
    if task.analysis_status == "analysis_failed":
        found.append(("analysis_failed",
                      {"errors": analysis.validation_errors if analysis else []}))
    if cur and cur.collection and analysis and analysis.attempt_id == cur.id:
        errors = analyzer.validate_output(
            {"summary": analysis.summary or "x", "brand_mentioned": analysis.brand_mentioned,
             "recommended": analysis.recommended, "evidence_text": analysis.evidence_text,
             "citation_urls": analysis.citation_urls or [], "risk_flags": analysis.risk_flags or []},
            cur.collection.raw_answer, cur.collection.citation_urls or [])
        # analysis_failed（模型错误、无证据）不重复计 evidence_mismatch
        evidence_errors = [e for e in errors
                           if e in ("evidence_not_substring", "citation_not_in_source")]
        if evidence_errors and analysis.validation_status != "passed":
            found.append(("evidence_mismatch", {"errors": evidence_errors,
                                                "analysis_id": analysis.id}))
    if (as_of >= datetime.combine(task.business_date + timedelta(days=2), time.min)
            and not is_valid_done(task) and not task.marked_invalid):
        found.append(("overdue", {
            "deadline": f"{(task.business_date + timedelta(days=2)).isoformat()}T12:00:00",
            "delivery_risk": as_of >= datetime.combine(
                task.business_date + timedelta(days=2), time(12, 0)),
        }))
    return found


def computed_metric(db: Session, scope_key: str, metric_name: str):
    tasks = load_tasks(db)
    if scope_key.startswith("platform:"):
        tasks = [t for t in tasks if t.platform.code == scope_key.split(":", 1)[1]]
    summary = summarize(tasks)
    value = summary.get(metric_name)
    return value


def run_inspection(db: Session, settings: Settings, as_of: datetime | None = None) -> dict:
    tasks = load_tasks(db)
    if as_of is None:
        # 默认模拟时钟：最大业务日 +2 天，保证历史演示数据可复现（设计 §2.5）
        as_of = (datetime.combine(max(t.business_date for t in tasks), time.min)
                 + timedelta(days=2)) if tasks else utcnow()
    created = updated = auto_resolved = 0
    by_type: dict[str, int] = {}
    seen_open: set[tuple] = set()

    def upsert(task_id, typ, detail, scope_key=None):
        nonlocal created, updated
        q = select(Incident).where(Incident.incident_type == typ, Incident.status == "open")
        q = q.where(Incident.task_id == task_id) if task_id else q.where(
            Incident.task_id.is_(None), Incident.scope_key == scope_key)
        incident = db.scalar(q)
        if incident is None:
            incident = Incident(task_id=task_id, incident_type=typ, scope_key=scope_key,
                                detail_json=detail, status="open", detected_at=as_of)
            db.add(incident)
            created += 1
        else:
            incident.detail_json = detail
            incident.detected_at = as_of
            updated += 1
        by_type[typ] = by_type.get(typ, 0) + 1
        seen_open.add((task_id, typ, scope_key))
        return incident

    for task in tasks:
        if task.marked_invalid:
            continue
        findings = evaluate_task(task, as_of, settings)
        task.health_flags = [typ for typ, _ in findings]
        if any(typ == "stuck" for typ, _ in findings) and task.execution_status == "running":
            task.execution_status = "stuck"
        for typ, detail in findings:
            upsert(task.id, typ, detail)

    # 规则 8：快照差错（全局 incident，task_id 为空，scope_key 区分）
    for snap in db.scalars(select(MetricSnapshot)):
        computed = computed_metric(db, snap.scope_key, snap.metric_name)
        if computed is None or abs(float(computed) - snap.metric_value) > 1e-9:
            upsert(None, "snapshot_mismatch",
                   {"scope_key": snap.scope_key, "metric_name": snap.metric_name,
                    "snapshot_value": snap.metric_value, "computed_value": computed},
                   scope_key=f"{snap.scope_key}:{snap.metric_name}")

    # 问题已消失的 open incident 自动关闭留痕（故障恢复可追查）
    db.flush()
    for incident in db.scalars(select(Incident).where(Incident.status == "open")):
        if (incident.task_id, incident.incident_type, incident.scope_key) not in seen_open:
            incident.status = "resolved"
            incident.resolved_at = as_of
            incident.resolution_action = "auto_verified"
            auto_resolved += 1
    audit(db, "run_inspection", "inspection", as_of.isoformat(),
          after={"by_type": by_type, "created": created, "updated": updated,
                 "auto_resolved": auto_resolved})
    db.commit()
    open_total = len(list(db.scalars(select(Incident).where(Incident.status == "open"))))
    return {"as_of": as_of.isoformat(), "by_type": by_type, "created": created,
            "updated": updated, "auto_resolved": auto_resolved, "open_incidents": open_total}


# ---------------------------------------------------------------- 分析 / 重试
def run_analysis(db: Session, settings: Settings, task: Task, mode: str) -> dict:
    cur = current_attempt(task)
    if cur is None or not cur.collection:
        raise ApiError(409, "no_raw_answer", "任务尚无原始回答，不能解析；请先补采")
    before = task_state(task)
    task.analysis_status = "analyzing"
    db.flush()
    raw = cur.collection.raw_answer
    citations = cur.collection.citation_urls or []
    try:
        if mode == "live":
            output = analyzer.live_analyze(settings, raw, task.asset.name,
                                           task.asset.brand.name,
                                           task.intent.question_text, citations)
        else:
            output = analyzer.mock_analyze(raw, task.asset.name, task.asset.brand.name,
                                           task.intent.question_text, citations)
    except analyzer.AnalyzerError as exc:
        row = AnalysisResult(
            task_id=task.id, attempt_id=cur.id, summary="", brand_mentioned=False,
            recommended=False, evidence_text="", citation_urls=[], risk_flags=[],
            model_name=settings.llm_model if mode == "live" else "mock-rules-v1",
            prompt_version=analyzer.PROMPT_VERSION, mode=mode,
            validation_status="failed", validation_errors=[str(exc)],
            input_hash=_hash(raw))
        db.add(row)
        task.analysis_status = "analysis_failed"
        task.version += 1
        audit(db, "reanalyze_failed", "task", task.id, before, task_state(task))
        db.commit()
        raise ApiError(502, "analyzer_failed", str(exc), {"analysis_id": row.id})
    errors = analyzer.validate_output(output.raw_output, raw, citations)
    row = AnalysisResult(
        task_id=task.id, attempt_id=cur.id, summary=output.summary,
        brand_mentioned=output.brand_mentioned, recommended=output.recommended,
        evidence_text=output.evidence_text, citation_urls=output.citation_urls,
        risk_flags=output.risk_flags, model_name=output.model_name,
        prompt_version=analyzer.PROMPT_VERSION, mode=mode,
        validation_status="passed" if not errors else "failed",
        validation_errors=errors, input_hash=_hash(raw), raw_output=output.raw_output)
    db.add(row)
    db.flush()
    task.analysis_status = "analyzed" if not errors else "evidence_invalid"
    task.health_flags = [f for f in (task.health_flags or [])
                         if f not in ("evidence_mismatch", "analysis_missing",
                                      "analysis_failed", "overdue")]
    if errors:
        task.health_flags = list(task.health_flags) + ["evidence_mismatch"]
    task.version += 1
    audit(db, "reanalyze", "task", task.id, before, task_state(task))
    db.commit()
    return {"analysis_id": row.id, "validation_status": row.validation_status,
            "validation_errors": errors, "mode": mode, "model_name": output.model_name,
            "analysis": analysis_dict(row)}


def run_retry_collect(db: Session, settings: Settings, task: Task,
                      idempotency_key: str | None = None, analyze_mode: str = "mock") -> dict:
    """补采：新 attempt 追加（历史保留），成功后切换 current 并自动解析闭环。"""
    if task.execution_status == "collected":
        raise ApiError(409, "already_collected",
                       "任务已采集成功，不能重复补采；如需更新结论请重新解析")
    before = task_state(task)
    from .connectors import get_collector  # 可插拔采集器，默认离线回放
    collected = get_collector(task.platform.code).collect(db, task)
    raw, citations = collected.raw_answer, collected.citation_urls
    attempt_no = max([a.attempt_no for a in task.attempts], default=0) + 1
    now = utcnow()
    attempt = Attempt(task_id=task.id, attempt_no=attempt_no, status="succeeded",
                      started_at=now, finished_at=now, content_hash=_hash(raw),
                      idempotency_key=idempotency_key)
    db.add(attempt)
    db.flush()
    db.add(CollectionRecord(attempt_id=attempt.id, raw_answer=raw, citation_urls=citations,
                            collected_at=now, source_snapshot_hash=_hash(raw + task.task_key)))
    task.current_attempt_id = attempt.id
    task.execution_status = "collected"
    task.analysis_status = "not_started"
    task.health_flags = [f for f in (task.health_flags or [])
                         if f not in ("missing", "collect_failed", "stuck", "overdue")]
    task.version += 1
    audit(db, "retry_collect", "task", task.id, before, task_state(task))
    db.commit()
    db.refresh(task)
    result = run_analysis(db, settings, task, analyze_mode)
    return {"task_id": task.id, "attempt_id": attempt.id, "attempt_no": attempt_no,
            "execution_status": task.execution_status,
            "analysis_status": task.analysis_status,
            "valid_done": is_valid_done(task), "analysis": result}


# ---------------------------------------------------------------- 异常修复
RESOLVE_ACTIONS = {"retry_collect", "reparse", "mark_invalid", "resync_snapshot"}


def resolve_incident(db: Session, settings: Settings, incident_id: int,
                     action: str, mode: str = "mock") -> dict:
    if action not in RESOLVE_ACTIONS:
        raise ApiError(422, "invalid_action",
                       f"action 必须是 {sorted(RESOLVE_ACTIONS)} 之一")
    incident = db.get(Incident, incident_id)
    if incident is None:
        raise ApiError(404, "incident_not_found", f"异常 {incident_id} 不存在")
    if incident.status != "open":
        raise ApiError(409, "incident_resolved", "异常已关闭，不能重复修复")
    task = incident.task
    before = task_state(task) if task else {"detail": incident.detail_json}
    extra: dict = {}

    if action == "resync_snapshot":
        if incident.incident_type != "snapshot_mismatch":
            raise ApiError(409, "action_not_applicable", "resync_snapshot 只适用于快照差错")
        detail = incident.detail_json or {}
        snap = db.scalar(select(MetricSnapshot).where(
            MetricSnapshot.scope_key == detail["scope_key"],
            MetricSnapshot.metric_name == detail["metric_name"]))
        computed = computed_metric(db, detail["scope_key"], detail["metric_name"])
        old = snap.metric_value if snap else None
        if snap is not None and computed is not None:
            snap.metric_value = float(computed)
            snap.source = "resync"
            snap.computed_at = utcnow()
        extra = {"snapshot_before": old, "snapshot_after": computed}
        audit(db, "resync_snapshot", "metric_snapshot",
              f"{detail['scope_key']}:{detail['metric_name']}",
              {"value": old}, {"value": computed})
    elif action == "mark_invalid":
        if task is None:
            raise ApiError(409, "action_not_applicable", "快照差错不能标记无效，请用 resync_snapshot")
        if incident.incident_type == "duplicate_attempt":
            # 标记重复投递记录无效，任务本身仍有效完成
            seen: set[str] = set()
            for a in task.attempts:
                if a.status == "succeeded" and a.content_hash:
                    if a.content_hash in seen:
                        a.ignored = True
                    seen.add(a.content_hash)
            task.health_flags = [f for f in (task.health_flags or [])
                                 if f != "duplicate_attempt"]
        else:
            task.marked_invalid = True
        task.version += 1
        audit(db, "mark_invalid", "task", task.id, before, task_state(task))
    elif action == "retry_collect":
        if task is None:
            raise ApiError(409, "action_not_applicable", "快照差错不能补采")
        extra = run_retry_collect(db, settings, task, analyze_mode=mode)
        db.refresh(task)
    elif action == "reparse":
        if task is None:
            raise ApiError(409, "action_not_applicable", "快照差错不能重解析")
        extra = run_analysis(db, settings, task, mode)
        db.refresh(task)

    # 修复后复核：问题消失的同任务 open incident 一并关闭（保存前后状态）
    now = utcnow()
    if incident.incident_type == "snapshot_mismatch" and action == "resync_snapshot":
        incident.status, incident.resolved_at = "resolved", now
        incident.resolution_action = action
    elif task is not None:
        findings = {typ for typ, _ in evaluate_task(task, now, settings)}
        # overdue 以业务时钟判定，修复动作完成即视为该异常已处理
        for other in task.incidents:
            if other.status == "open" and (
                other.incident_type not in findings
                or other.id == incident.id and action in ("retry_collect", "reparse", "mark_invalid")
                and other.incident_type in ("overdue",)
                or task.marked_invalid
            ):
                other.status, other.resolved_at = "resolved", now
                other.resolution_action = action
        if task.marked_invalid:
            task.health_flags = list(task.health_flags or [])
        elif action in ("retry_collect", "reparse"):
            task.health_flags = [f for f in (task.health_flags or []) if f in findings]
    after = task_state(task) if task else {"detail": incident.detail_json, **extra}
    audit(db, "resolve_incident", "incident", incident.id, before, after)
    db.commit()
    db.refresh(incident)
    return {"incident": incident_dict(incident), **incident_dict(incident),
            "action": action, "before": before, "after": after, "result": extra,
            "task": task_dict(task, detail=True) if task else None}
