import csv
from datetime import date
from pathlib import Path

import psycopg
import pytest
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.absence_rules import review_balance_problem
from app.callouts import code_events, message_digest
from app.config import Settings
from app.pipeline import ApiSnapshot, apply_reviews, process
from app.sources import read_roster
from app.store import Store
from tests.fakes import FakePayroll
from tests.golden.extractions import FixtureReader
from tests.test_hunt_findings import emp, event


@pytest.mark.parametrize(("kind","approved_code","later_kind","later_code"), [
    ("PERSONAL","SKP","SICK","SKU"), ("PERSONAL","CLN","CLINIC","PER"),
    ("SICK","PER","SICK","SKP"), ("CLINIC","PER","CLINIC","CLN")])
def test_automated_codes_use_only_uncommitted_balances(kind, approved_code, later_kind, later_code):
    e = emp(sick=1)
    a = event(e, date(2026,10,5), kind, ref="early", held=True)
    b = event(e, date(2026,10,6), later_kind, ref="late")
    decisions = {(a.message.source, a.message.ref, str(a.date), e.id, message_digest(a.message.text)):
                 {"action":"approve","code":approved_code,"note":"reviewed"}}
    accepted = {"SKP","SKU","PER","CLN"}
    apply_reviews([b,a], decisions, accepted)
    code_events([b,a], (a.date,b.date), accepted)
    assert not a.held and not b.held and (a.coded.code,b.coded.code) == (approved_code,later_code)
    assert b.notice_scenarios["on_time"]["code"] == later_code


def test_unknown_balances_block_only_dependent_codes(tmp_path):
    folder=tmp_path/"hr"
    folder.mkdir()
    (folder/"hr_roster.csv").write_text(
        "employee_id,last_name,first_name,job_class,union_member,home_location,department,shift,employment_type,"
        "hire_date,status,sick_days_remaining_2026_10_01\n"
        "E1,Test,Worker,Cleaner,Y,X,1,NIGHT,PERMANENT,2020-01-01,ACTIVE,UNKNOWN\n")
    issues=[]
    row, = read_roster(tmp_path, issues)
    assert row.sick_days_remaining is None and row.clinic_day_used is None
    assert any("hr_roster.csv:2:" in issue for issue in issues) and any("clinic_day_used" in issue for issue in issues)
    e=emp()
    e.hr=row
    for kind, held, expected in (("SICK",True,None),("CLINIC",True,None),("PERSONAL",False,"PER")):
        ev=event(e,date(2026,10,5),kind)
        code_events([ev], (ev.date,ev.date))
        assert (ev.held,ev.coded.code) == (held,expected)


def test_payroll_mode_variants_cannot_enable_live_writes(monkeypatch):
    for value in ("DRY-RUN"," dry-run "):
        monkeypatch.setenv("PAYROLL_MODE", value)
        assert Settings().payroll_mode == "dry-run"
    for invalid in ("dry_run","dry","", "simulate"):
        monkeypatch.setenv("PAYROLL_MODE", invalid)
        with pytest.raises(ValueError,match="PAYROLL_MODE"):
            Settings()


def test_review_balance_includes_later_and_pending_entries(scratch_db_url):
    Store(scratch_db_url)
    absence={"id":77,"employee_id":"QA-REVIEW"}
    with psycopg.connect(scratch_db_url, row_factory=dict_row) as conn:
        run=lambda sql,args: conn.execute(sql,args).fetchall()
        conn.execute("INSERT INTO source_record VALUES ('employee','QA-REVIEW',%s)",
                     [Jsonb({"sick_days_remaining":1,"clinic_day_used":False})])
        for code in ["SKP","CLN"]:
            assert review_balance_problem(run,absence,code) is None
            key=conn.execute("INSERT INTO absence(employee_id,date,code,decision,final_status) "
                "VALUES ('QA-REVIEW','2026-10-27',%s,'written','RECEIVED') RETURNING id", [code]).fetchone()["id"]
            assert review_balance_problem(run,absence,code)
            conn.execute("UPDATE absence SET final_status='VOIDED' WHERE id=%s",[key])
            assert review_balance_problem(run,absence,code) is None


def test_failed_approvals_do_not_replace_prior_effective_review(scratch_db_url):
    store=Store(scratch_db_url)
    key=("test","unsuccessful-review","2026-10-12","E-FAIL",message_digest("the call"))
    def record(action,code,note,result):
        with psycopg.connect(scratch_db_url) as conn:
            conn.execute("INSERT INTO review_action(source,source_ref,date,employee_id,message_sha,action,code,note,result) "
                         "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",[*key,action,code,note,result])
    record("approve","SKP","upstream conflict","held_for_review (payroll refused)")
    assert key not in store.review_decisions()
    record("reject",None,"operator rejected","not written")
    record("approve","SKP","upstream rejected the receipt","written (payroll rejected: refused)")
    record("approve","CLN","failed again","held_for_review")
    assert store.review_decisions()[key]["action"]=="reject"
    record("approve","PER","corrected","written (approved in review: corrected)")
    assert store.review_decisions()[key]["code"]=="PER"


def test_rejection_survives_a_clean_reread_and_scored_csv(tmp_path,scratch_db_url):
    root=Path(__file__).resolve().parents[2]
    raw=Path(__file__).resolve().parents[1]/".cache"/"raw"
    if not (root/"data").is_dir() or not (raw/"api_snapshot.json").is_file():
        pytest.skip("offline assessment fixture unavailable")
    s=Settings(data_dir=root/"data", output_dir=tmp_path, period="2026-10", payroll_mode="DRY-RUN")
    store=Store(scratch_db_url)
    payroll=FakePayroll([])
    def publish():
        return process(s,ApiSnapshot.load(raw),FixtureReader(),payroll,store)
    original=publish()
    target=next(x.event for x in original.submissions if x.decision=="written" and x.event.coded.code=="SKP")
    with psycopg.connect(scratch_db_url) as conn:
        conn.execute("INSERT INTO review_action (source,source_ref,date,employee_id,message_sha,action,note,result) "
                     "VALUES (%s,%s,%s,%s,%s,'reject','not an absence','not written')",
                     [target.message.source,target.message.ref,target.date,target.employee.id,
                      message_digest(target.message.text)])
    result=publish()
    assert not payroll.subs
    with psycopg.connect(scratch_db_url) as conn:
        decision,=conn.execute("SELECT decision FROM absence WHERE source=%s AND source_ref=%s AND date=%s AND employee_id=%s",
            [target.message.source,target.message.ref,target.date,target.employee.id]).fetchone()
        summary,=conn.execute("SELECT summary FROM run ORDER BY id DESC LIMIT 1").fetchone()
    assert decision=="rejected" and summary["rejected"]==1
    assert summary["held"]==sum(sub.decision=="held_for_review" for sub in result.submissions)
    with (s.output_dir/"payroll_submissions.csv").open(encoding="utf-8") as f:
        records=list(csv.DictReader(f))
    assert {r["decision"] for r in records} <= {"written","held_for_review"}
    saved=next(r for r in records if r["source"]==target.message.source and r["source_ref"]==target.message.ref
               and r["date"]==str(target.date))
    assert saved["decision"]=="held_for_review" and saved["submission_id"]=="" and "not an absence" in saved["reason"]
