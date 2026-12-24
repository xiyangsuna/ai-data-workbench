from __future__ import annotations

import csv
import io
import json

from pydantic import ValidationError

from .schemas import ImportRow
from .services import ApiError, validate_import_references


def parse_import(content: bytes, filename: str, settings, db):
    if len(content) > settings.upload_max_bytes:
        raise ApiError(413, "upload_too_large", "上传文件超过大小限制")
    try:
        text = content.decode("utf-8-sig")
        if filename.lower().endswith(".csv"):
            raw = []
            for row in csv.DictReader(io.StringIO(text)):
                if not row.get("citation_urls"):
                    row["citation_urls"] = []
                else:
                    row["citation_urls"] = json.loads(row["citation_urls"])
                if not row.get("source_url"):
                    row["source_url"] = None
                raw.append(row)
                if len(raw) > min(settings.import_max_rows, settings.max_batch_tasks):
                    raise ApiError(422, "too_many_rows", "导入行数超过每批任务限制")
        elif filename.lower().endswith(".json"):
            raw = json.loads(text)
        else:
            raise ApiError(422, "unsupported_file", "仅支持 UTF-8 CSV/JSON 文件")
    except (UnicodeError, ValueError, csv.Error):
        raise ApiError(422, "invalid_import_file", "文件编码或 JSON/CSV 格式不正确")
    if not isinstance(raw, list) or not raw:
        raise ApiError(422, "invalid_import_file", "文件必须包含非空记录数组")
    if len(raw) > min(settings.import_max_rows, settings.max_batch_tasks):
        raise ApiError(422, "too_many_rows", "导入行数超过每批任务限制")
    rows, errors = [], []
    for number, item in enumerate(raw, 1):
        try:
            row = ImportRow.model_validate(item)
            validate_import_references(db, row)
            rows.append(row.model_dump(mode="json"))
        except ValidationError as exc:
            errors.append(
                {
                    "row": number,
                    "message": "; ".join(
                        ".".join(map(str, e["loc"])) + ": " + e["msg"]
                        for e in exc.errors()
                    ),
                }
            )
        except ApiError as exc:
            errors.append({"row": number, "message": exc.message})
    return {"rows": rows, "total": len(raw), "valid": len(rows), "errors": errors}
