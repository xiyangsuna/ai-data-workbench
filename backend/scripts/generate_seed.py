"""生成 seed_all.json：python scripts/generate_seed.py"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.seed import generate_seed  # noqa: E402

if __name__ == "__main__":
    out = Path(__file__).resolve().parent.parent / "seed_all.json"
    out.write_text(json.dumps(generate_seed(), ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"wrote {out}")
