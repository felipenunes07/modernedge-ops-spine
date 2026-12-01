"""Copy the sample data and replace every message text with its rewritten version (same row / same chat line)."""
import json
import re
import shutil
import sys
from pathlib import Path

import openpyxl

sys.path.insert(0, ".")
from tests.test_golden import DATA  # noqa: E402

P = Path(sys.argv[1])
new = json.loads((P / "rewritten.json").read_text(encoding="utf-8"))
out = P / "data"
if out.exists():
    shutil.rmtree(out)
shutil.copytree(DATA, out)

xlsx = next((out / "callouts").glob("*.xlsx"))
wb = openpyxl.load_workbook(xlsx)
ws = wb.worksheets[0]
header = [str(c.value).strip() if c.value is not None else "" for c in ws[1]]
col = header.index("Message") + 1
n_log = 0
for k, v in new.items():
    if k.startswith("log:"):
        ws.cell(row=int(k.split(":")[1]), column=col, value=v)
        n_log += 1
wb.save(xlsx)

chat = next((out / "callouts").glob("*.txt"))
lines = chat.read_text(encoding="utf-8-sig").splitlines()
n_chat = 0
for k, v in new.items():
    if k.startswith("chat:"):
        i = int(k.split(":")[1]) - 1
        m = re.match(r"^(.*?\]\s*[^:]+?: |.*? - [^:]+?: )", lines[i])
        assert m, lines[i]
        lines[i] = m.group(1) + v.replace("\n", " ")
        n_chat += 1
chat.write_text("\n".join(lines) + "\n", encoding="utf-8")
print(f"replaced {n_log} log messages and {n_chat} chat messages in {out}")
