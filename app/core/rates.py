import json
from pathlib import Path

RATES = json.loads((Path(__file__).with_name("rates.json")).read_text(encoding="utf-8"))
