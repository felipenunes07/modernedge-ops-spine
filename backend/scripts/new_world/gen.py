"""Build an unseen dataset from the sample: another year with the same calendar (2026 -> 2037), other people,
buildings, companies, IDs, file names and file formats. Business facts are unchanged, so the right answer is the
sample's golden answer with the same renaming applied. Writes OUT/data, OUT/snap/api_snapshot.json, OUT/maps.json.

Run from backend/: python gen.py OUT [--identity]   (--identity rewrites every file with no renaming: a control
that proves the rewriting itself, PDFs included, changes nothing)."""
import csv
import io
import json
import random
import re
import shutil
import sys
from datetime import date, datetime
from pathlib import Path

import openpyxl
import pypdf

sys.path.insert(0, ".")
from tests.test_golden import DATA, SNAP  # noqa: E402

OUT = Path(sys.argv[1])
IDENTITY = "--identity" in sys.argv
YEARS = 0 if IDENTITY else 11  # 2026 and 2037 (and 2027/2038) have identical calendars: same weekdays, DST, holidays

# ---------------------------------------------------------------- token maps (same length, same initial)
rng = random.Random(7)
V, C = "aeiou", "bcdfghjklmnprstvwz"


def fake(word: str, taken: set) -> str:
    while True:
        s = word[0].upper() + "".join(rng.choice(C if i % 2 else V) for i in range(1, len(word)))
        if s.lower() not in taken:
            taken.add(s.lower())
            return s


roster = list(csv.DictReader(open(DATA / "hr" / "hr_roster.csv", encoding="utf-8-sig")))
people = sorted({r["first_name"] for r in roster} | {r["last_name"].title() for r in roster}
                | {"Paul", "Brennan", "Marcus", "Ellison", "Ortiz", "Driton", "Hoxha"})
places = {"Halcyon": "Hartwel", "Meridian": "Marigold", "Bramwell": "Bristowe", "Corlett": "Carrick",
          "Northgate": "Southmere", "Fairlane": "Foxglove", "Harbor": "Hestia"}
taken = {w.lower() for w in people} | {w.lower() for w in places} | {w.lower() for w in places.values()}
WORDS = {} if IDENTITY else {**{w: fake(w, taken) for w in people}, **places}
CODES = {} if IDENTITY else {"NBS": "SBS", "NFS": "SFS"}
assert all(len(k) == len(v) for k, v in {**WORDS, **CODES}.items())


sys.path.insert(0, str(Path(__file__).parent))
from tmap import make_T  # noqa: E402

T = make_T({"words": WORDS, "codes": CODES, "years": YEARS})


def shift(d):
    if isinstance(d, datetime):
        return d.replace(year=d.year + YEARS)
    if isinstance(d, date):
        return d.replace(year=d.year + YEARS)
    return d


# ---------------------------------------------------------------- a minimal PDF writer (text lines only)
def write_pdf(pages: list[str], path: Path) -> None:
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", None, "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"]
    kids = []
    for text in pages:
        lines = text.split("\n")
        ops = ["BT", "/F1 9 Tf", "11 TL", "36 806 Td"]
        for ln in lines:
            esc = ln.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            ops.append(f"({esc}) Tj T*")
        ops.append("ET")
        stream = "\n".join(ops).encode("cp1252", "replace")
        objs.append(f"<< /Length {len(stream)} >>\nstream\n".encode("latin-1") + stream + b"\nendstream")
        content = len(objs)
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 842] /Resources << /Font << /F1 3 0 R >> >> /Contents {content} 0 R >>")
        kids.append(len(objs))
    objs[1] = f"<< /Type /Pages /Kids [{' '.join(f'{k} 0 R' for k in kids)}] /Count {len(kids)} >>"
    out, offsets = io.BytesIO(), []
    out.write(b"%PDF-1.4\n")
    for i, o in enumerate(objs, 1):
        offsets.append(out.tell())
        body = o if isinstance(o, bytes) else o.encode("latin-1")
        out.write(f"{i} 0 obj\n".encode() + body + b"\nendobj\n")
    xref = out.tell()
    out.write(f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode())
    for off in offsets:
        out.write(f"{off:010d} 00000 n \n".encode())
    out.write(f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    path.write_bytes(out.getvalue())


# ---------------------------------------------------------------- data files
if OUT.exists():
    shutil.rmtree(OUT)
D = OUT / "data"


def dest(src: Path) -> Path:
    p = D / T(str(src.relative_to(DATA)).replace("\\", "/"))
    if not IDENTITY:
        p = Path(str(p).replace("callout_log_october", "callout_log_oct").replace("night_ops_group_chat_export",
                                                                                    "area_managers_chat"))
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


for src in sorted(DATA.rglob("*")):
    if src.is_dir():
        continue
    out = dest(src)
    if src.suffix == ".xlsx":
        wb = openpyxl.load_workbook(src)
        for ws in wb.worksheets:
            for row in ws.iter_rows():
                for c in row:
                    c.value = T(c.value) if isinstance(c.value, str) else shift(c.value)
        wb.save(out)
    elif src.suffix == ".pdf":
        r = pypdf.PdfReader(src)
        texts = [p.extract_text() or "" for p in r.pages]
        if sum(len(t.strip()) for t in texts) < 40:  # a scanned image: no text layer to rename; the oracle reads it
            shutil.copy(src, out)
        else:
            write_pdf([T(t) for t in texts], out)
    elif src.name == "hr_roster.csv" and not IDENTITY:
        rows = list(csv.reader(io.StringIO(T(src.read_text(encoding="utf-8-sig")))))
        hdr = rows[0]
        dcols = [i for i, h in enumerate(hdr) if h.endswith("_date")]
        buf = io.StringIO()
        w = csv.writer(buf, delimiter=";", lineterminator="\r\n")
        w.writerow(hdr)
        for r in rows[1:]:  # day-first dates, as a European export would write them
            for i in dcols:
                if r[i]:
                    yy, mm, dd = r[i].split("-")
                    r[i] = f"{dd}/{mm}/{yy}"
            w.writerow(r)
        out.write_text(buf.getvalue(), encoding="utf-8")
    elif src.name.startswith("ta_punches") and not IDENTITY:
        rows = list(csv.reader(io.StringIO(T(src.read_text(encoding="utf-8-sig")))))
        bcol = rows[0].index("badge_no" if "badge_no" in rows[0] else "EmpBadge")
        for r in rows[1:]:  # badges are the HR number, padded or not: 0010041 / 10041 -> 0070041 / 70041
            r[bcol] = re.sub(r"^(0*)10(\d{3})$", r"\g<1>70\g<2>", r[bcol])
        order = [4, 2, 0, 1, 5, 3]  # columns reordered
        buf = io.StringIO()
        csv.writer(buf, lineterminator="\n").writerows([[r[i] for i in order] for r in rows])
        out.write_text(buf.getvalue(), encoding="utf-8")
    elif src.suffix in (".csv", ".txt"):
        out.write_text(T(src.read_text(encoding="utf-8-sig")), encoding="utf-8")
    else:
        shutil.copy(src, out)

# ---------------------------------------------------------------- API snapshot
snap = json.loads((SNAP / "api_snapshot.json").read_text(encoding="utf-8"))
for e in snap["payroll_employees"]:
    e["employee_id"] += 0 if IDENTITY else 60000


def walk(o):
    if isinstance(o, dict):
        return {T(k): walk(v) for k, v in o.items()}
    if isinstance(o, list):
        return [walk(v) for v in o]
    return T(o)


text = json.dumps(walk(snap), ensure_ascii=False, indent=1)
(OUT / "snap").mkdir(parents=True)
(OUT / "snap" / "api_snapshot.json").write_text(text, encoding="utf-8")
(OUT / "maps.json").write_text(json.dumps({"words": WORDS, "codes": CODES, "years": YEARS}, indent=1), encoding="utf-8")
print("wrote", OUT, "files:", sum(1 for _ in D.rglob("*") if _.is_file()))
