"""仅用于历史测试夹具生成，不用于业务运行。"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from seed import generate_seed

if __name__ == "__main__":
    out = Path(__file__).resolve().parent / "seed_all.json"
    out.write_text(
        json.dumps(generate_seed(), ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(f"wrote {out}")
