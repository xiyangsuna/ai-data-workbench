"""AI 结构化解析：Mock 与 Live 同接口、同校验链（证据追溯核心）。

校验链：schema → evidence_text 必须是 raw_answer 子串（归一化空白）
→ citation_urls 必须是采集来源子集。任一失败不编造降级结果。
"""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field

import httpx

from .config import Settings

PROMPT_VERSION = "analyze-v1"
RECOMMEND_WORDS = ("值得推荐", "强烈推荐", "推荐", "首选", "建议选择", "值得入手")
NEGATIONS = ("不推荐", "不值得", "不建议")


@dataclass
class AnalysisOutput:
    summary: str
    brand_mentioned: bool
    recommended: bool
    evidence_text: str
    citation_urls: list
    risk_flags: list
    model_name: str
    mode: str
    raw_output: dict = field(default_factory=dict)


class AnalyzerError(Exception):
    """模型/网络/解析错误 → analysis_failed。"""


def _norm(text: str) -> str:
    return re.sub(r"\s+", "", text or "")


def validate_output(output: dict, raw_answer: str, source_citations: list) -> list[str]:
    """返回校验错误列表，空列表 = 通过。"""
    errors: list[str] = []
    if not isinstance(output.get("summary"), str) or not output["summary"].strip():
        errors.append("summary_missing")
    for key in ("brand_mentioned", "recommended"):
        if not isinstance(output.get(key), bool):
            errors.append(f"{key}_not_bool")
    evidence = output.get("evidence_text")
    if not isinstance(evidence, str) or not evidence.strip():
        errors.append("evidence_missing")
    elif _norm(evidence) not in _norm(raw_answer):
        errors.append("evidence_not_substring")
    citations = output.get("citation_urls")
    if not isinstance(citations, list) or not all(isinstance(c, str) for c in citations):
        errors.append("citation_urls_not_list")
    elif not set(citations).issubset(set(source_citations or [])):
        errors.append("citation_not_in_source")
    if not isinstance(output.get("risk_flags", []), list):
        errors.append("risk_flags_not_list")
    # 逻辑一致性：未提及却推荐 = 结论自相矛盾，不进有效完成
    if output.get("recommended") is True and output.get("brand_mentioned") is not True:
        errors.append("recommended_without_mention")
    if isinstance(evidence, str) and len(evidence) > 2000:
        errors.append("evidence_too_long")
    return errors


def mock_analyze(raw_answer: str, asset_name: str, brand_name: str,
                 question: str, source_citations: list) -> AnalysisOutput:
    """确定性规则抽取：同输入同输出，无密钥可复现。"""
    mentioned = asset_name in raw_answer or brand_name in raw_answer
    sentences = [s for s in re.split(r"(?<=[。！？])", raw_answer) if s.strip()]
    evidence = ""
    for s in sentences:
        if asset_name in s or brand_name in s:
            evidence = s.strip()
            break
    if not evidence and sentences:
        evidence = sentences[0].strip()
    recommended = bool(
        mentioned
        and any(w in raw_answer for w in RECOMMEND_WORDS)
        and not any(n in raw_answer for n in NEGATIONS)
    )
    risk = ["needs_verification"] if any(w in raw_answer for w in ("风险", "不确定", "注意")) else []
    summary = (
        f"回答提及{asset_name}" + ("并给出推荐" if recommended else "，但未明确推荐")
        if mentioned else f"回答未提及{asset_name}"
    )
    out = {
        "summary": summary, "brand_mentioned": mentioned, "recommended": recommended,
        "evidence_text": evidence, "citation_urls": list(source_citations or []),
        "risk_flags": risk,
    }
    return AnalysisOutput(**out, model_name="mock-rules-v1", mode="mock", raw_output=out)


def live_analyze(settings: Settings, raw_answer: str, asset_name: str, brand_name: str,
                 question: str, source_citations: list) -> AnalysisOutput:
    """OpenAI 兼容 Chat Completions；密钥只走环境变量。"""
    if not settings.live_configured:
        raise AnalyzerError("live_not_configured: set LLM_API_KEY (or OPENAI_API_KEY)")
    prompt = (
        "你是结构化分析器。只输出 JSON，字段：summary(string), brand_mentioned(bool), "
        "recommended(bool), evidence_text(string，必须逐字摘自原始回答), "
        "citation_urls(array，只能从给定来源中选), risk_flags(array)。\n"
        f"监测资产：{asset_name}（品牌：{brand_name}）\n用户提问：{question}\n"
        f"可用引用来源：{json.dumps(source_citations, ensure_ascii=False)}\n"
        f"原始回答：{raw_answer}"
    )
    last_exc: Exception | None = None
    parsed = None
    for attempt in range(settings.llm_max_retries + 1):
        try:
            # trust_env=False：不让环境代理劫持模型请求
            with httpx.Client(trust_env=False,
                              timeout=settings.llm_timeout_seconds) as client:
                resp = client.post(
                    f"{settings.llm_base_url.rstrip('/')}/chat/completions",
                    headers={"Authorization": f"Bearer {settings.llm_api_key}"},
                    json={
                        "model": settings.llm_model,
                        "messages": [{"role": "user", "content": prompt}],
                        "response_format": {"type": "json_object"},
                        "temperature": 0,
                    },
                )
            if resp.status_code == 429 or resp.status_code >= 500:
                raise AnalyzerError(f"live_http_{resp.status_code}")
            resp.raise_for_status()
            content = resp.json()["choices"][0]["message"]["content"]
            # 容忍模型把 JSON 包在 ```json 代码块里
            content = re.sub(r"^```(?:json)?\s*|\s*```$", "", content.strip())
            parsed = json.loads(content)
            break
        except AnalyzerError as exc:  # 429/5xx 可重试
            last_exc = exc
        except httpx.TransportError as exc:  # 网络瞬时失败可重试
            last_exc = exc
        except Exception as exc:  # 4xx/JSON 结构错误重试无意义
            raise AnalyzerError(f"live_call_failed: {exc}") from exc
        if attempt < settings.llm_max_retries:
            time.sleep(min(0.5 * (2 ** attempt), 4.0))
    if parsed is None:
        raise AnalyzerError(f"live_call_failed: {last_exc}")
    out = {
        "summary": parsed.get("summary", ""),
        "brand_mentioned": parsed.get("brand_mentioned"),
        "recommended": parsed.get("recommended"),
        "evidence_text": parsed.get("evidence_text", ""),
        "citation_urls": parsed.get("citation_urls", []),
        "risk_flags": parsed.get("risk_flags", []),
    }
    return AnalysisOutput(
        summary=out["summary"] if isinstance(out["summary"], str) else "",
        brand_mentioned=bool(out["brand_mentioned"]) if isinstance(out["brand_mentioned"], bool) else False,
        recommended=bool(out["recommended"]) if isinstance(out["recommended"], bool) else False,
        evidence_text=out["evidence_text"] if isinstance(out["evidence_text"], str) else "",
        citation_urls=out["citation_urls"] if isinstance(out["citation_urls"], list) else [],
        risk_flags=out["risk_flags"] if isinstance(out["risk_flags"], list) else [],
        model_name=settings.llm_model, mode="live", raw_output=out,
    )
