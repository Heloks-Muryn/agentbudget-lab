#!/usr/bin/env python3
"""Local, dependency-free work and cash ledger for supervised AI experiments."""
from __future__ import annotations

import argparse
import csv
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
import html
import json
from pathlib import Path
import re
import sqlite3
import sys
import uuid

SCHEMA = """
CREATE TABLE IF NOT EXISTS config(
  key TEXT PRIMARY KEY, value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS tasks(
  id TEXT PRIMARY KEY, title TEXT NOT NULL, created_at TEXT NOT NULL,
  period TEXT NOT NULL, estimated_cost INTEGER NOT NULL CHECK(estimated_cost>=0),
  state TEXT NOT NULL CHECK(state IN ('proposed','approved','completed','cancelled')),
  completed_at TEXT, notes TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS entries(
  id TEXT PRIMARY KEY, period TEXT NOT NULL, recorded_at TEXT NOT NULL,
  kind TEXT NOT NULL CHECK(kind IN ('revenue','expense')),
  amount INTEGER NOT NULL CHECK(amount>0), description TEXT NOT NULL,
  task_id TEXT REFERENCES tasks(id)
);
CREATE TABLE IF NOT EXISTS events(
  sequence INTEGER PRIMARY KEY AUTOINCREMENT, recorded_at TEXT NOT NULL,
  action TEXT NOT NULL, task_id TEXT REFERENCES tasks(id), detail TEXT NOT NULL
);
"""
PERIOD = re.compile(r"^[0-9]{4}-(0[1-9]|1[0-2])$")
MAX_CENTS = 10**12

class LedgerError(ValueError):
    pass

def cents(raw: str, *, positive: bool = False) -> int:
    try:
        value = Decimal(str(raw))
        if not value.is_finite() or value < 0 or value > Decimal(MAX_CENTS)/100:
            raise LedgerError("amount must be non-negative, finite, and within range")
        result = value * 100
        if result != result.to_integral_value():
            raise LedgerError("use at most two decimal places")
        number = int(result)
    except (InvalidOperation, ValueError, OverflowError) as err:
        raise LedgerError("invalid amount") from err
    if positive and number == 0:
        raise LedgerError("amount must be greater than zero")
    return number

def money(value: int) -> str:
    return format(Decimal(value)/100, ".2f")

def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")

def month(raw: str | None = None) -> str:
    value = raw or date.today().strftime("%Y-%m")
    if not PERIOD.fullmatch(value):
        raise LedgerError("period must have the form YYYY-MM")
    return value

def clean(raw: str, name: str, limit: int = 2000) -> str:
    result = raw.strip()
    if not result or len(result) > limit:
        raise LedgerError(f"{name} must contain 1–{limit} characters")
    return result

class Ledger:
    def __init__(self, path: str | Path):
        self.db = sqlite3.connect(path, timeout=10)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys=ON")

    def close(self):
        self.db.close()

    def init(self, currency: str, budget: int, profit_goal: int):
        currency = currency.upper()
        if not re.fullmatch(r"[A-Z]{3}", currency):
            raise LedgerError("currency must be a three-letter code")
        if min(budget, profit_goal) < 0:
            raise LedgerError("budget and goal cannot be negative")
        self.db.executescript(SCHEMA)
        with self.db:
            # Currency cannot change after initialization: no silent mixing.
            existing = self.db.execute("SELECT value FROM config WHERE key='currency'").fetchone()
            if existing and existing["value"] != currency:
                raise LedgerError("currency cannot be changed in an existing ledger")
            if existing:
                raise LedgerError("ledger is already initialized")
            self.db.executemany("INSERT INTO config(key,value) VALUES (?,?)", [
                ("currency", currency), ("budget", str(budget)), ("profit_goal", str(profit_goal))
            ])
            self.event("initialized", None, {"currency":currency, "budget":budget, "profit_goal":profit_goal})

    def config(self):
        row = dict(self.db.execute("SELECT key,value FROM config").fetchall())
        if not row:
            raise LedgerError("initialize the ledger first")
        return {"currency":row["currency"], "budget":int(row["budget"]), "profit_goal":int(row["profit_goal"])}

    def event(self, action, task, detail):
        self.db.execute("INSERT INTO events(recorded_at,action,task_id,detail) VALUES (?,?,?,?)",
                        (now(),action,task,json.dumps(detail,ensure_ascii=False,sort_keys=True)))

    def propose(self, title: str, cost: int, period: str):
        self.config()
        title, period = clean(title,"title",200), month(period)
        if cost < 0:
            raise LedgerError("cost cannot be negative")
        with self.db:
            key = uuid.uuid4().hex[:12]
            self.db.execute("INSERT INTO tasks(id,title,created_at,period,estimated_cost,state) "
                            "VALUES (?,?,?,?,?,'proposed')", (key,title,now(),period,cost))
            self.event("proposed",key,{"estimated_cost":cost,"period":period})
            return key

    def get_task(self, key: str):
        row = self.db.execute("SELECT * FROM tasks WHERE id=?", (key,)).fetchone()
        if not row:
            raise LedgerError("unknown task")
        return row

    def approve(self, key: str):
        # Serialize competing approvals. Reservations prevent overbooking.
        self.db.execute("BEGIN IMMEDIATE")
        try:
            item = self.get_task(key)
            if item["state"] != "proposed":
                raise LedgerError("only a proposed task can be approved")
            summary = self.summary(item["period"])
            if item["estimated_cost"] > summary["available_budget"]:
                raise LedgerError("approval rejected: proposed cost exceeds remaining monthly budget")
            self.db.execute("UPDATE tasks SET state='approved' WHERE id=?", (key,))
            self.event("approved",key,{"reserved":item["estimated_cost"]})
            self.db.commit()
        except BaseException:
            self.db.rollback()
            raise

    def record(self, kind: str, amount: int, description: str, period: str, task_id: str | None = None):
        self.config()
        description, period = clean(description,"description"), month(period)
        if kind not in ("expense","revenue") or amount <= 0:
            raise LedgerError("positive revenue or expense required")
        self.db.execute("BEGIN IMMEDIATE")
        try:
            if task_id is not None:
                task = self.get_task(task_id)
                if task["period"] != period:
                    raise LedgerError("entry period must match task period")
            entry_id = uuid.uuid4().hex
            self.db.execute("INSERT INTO entries VALUES (?,?,?,?,?,?,?)",
                            (entry_id,period,now(),kind,amount,description,task_id))
            self.event("entry_recorded",task_id,{"id":entry_id,"kind":kind,"amount":amount,"period":period})
            self.db.commit()
            return entry_id
        except BaseException:
            self.db.rollback()
            raise

    def finish(self, key: str, notes: str, cancel: bool = False):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            item = self.get_task(key)
            allowed = {"proposed","approved"} if cancel else {"approved"}
            if item["state"] not in allowed:
                raise LedgerError("task cannot transition from its current state")
            target = "cancelled" if cancel else "completed"
            self.db.execute("UPDATE tasks SET state=?,completed_at=?,notes=? WHERE id=?",
                            (target,now(),notes.strip()[:2000],key))
            self.event(target,key,{"notes":notes.strip()[:2000]})
            self.db.commit()
        except BaseException:
            self.db.rollback()
            raise

    def summary(self, period: str):
        period = month(period)
        config = self.config()
        revenue = self.db.execute("SELECT COALESCE(SUM(amount),0) FROM entries WHERE period=? AND kind='revenue'",(period,)).fetchone()[0]
        expense = self.db.execute("SELECT COALESCE(SUM(amount),0) FROM entries WHERE period=? AND kind='expense'",(period,)).fetchone()[0]
        # An approved estimate is a reservation; actual expenses on the same
        # task reduce its reservation rather than counting both in full.
        reserved = self.db.execute("""
            SELECT COALESCE(SUM(MAX(0,t.estimated_cost-COALESCE(
                (SELECT SUM(e.amount) FROM entries e WHERE e.task_id=t.id AND e.kind='expense'),0))),0)
            FROM tasks t WHERE t.period=? AND t.state='approved'
        """,(period,)).fetchone()[0]
        states = dict(self.db.execute("SELECT state,COUNT(*) FROM tasks WHERE period=? GROUP BY state",(period,)).fetchall())
        profit = revenue-expense
        return dict(period=period,**config,revenue=revenue,expense=expense,profit=profit,
                    reserved=reserved,available_budget=config["budget"]-expense-reserved,
                    profit_gap=max(0,config["profit_goal"]-profit),
                    counts={state:states.get(state,0) for state in ("proposed","approved","completed","cancelled")})

    def tasks(self, period: str):
        return [dict(row) for row in self.db.execute("SELECT * FROM tasks WHERE period=? ORDER BY created_at,id",(month(period),))]

    def entries(self, period: str):
        return [dict(row) for row in self.db.execute("SELECT * FROM entries WHERE period=? ORDER BY recorded_at,id",(month(period),))]

    def audit(self):
        return [dict(row) for row in self.db.execute("SELECT * FROM events ORDER BY sequence")]

def render_report(ledger: Ledger, period: str) -> str:
    data = ledger.summary(period)
    esc = lambda x: html.escape(str(x),quote=True)
    currency=esc(data["currency"])
    def metric(name,key):
        value=data[key]
        cls="negative" if value<0 else ""
        return f'<div class="metric"><label>{esc(name)}</label><strong class="{cls}">{money(value)} <small>{currency}</small></strong></div>'
    task_rows = "".join(f'<tr><td>{esc(t["title"])}</td><td>{esc(t["state"])}</td><td>{money(t["estimated_cost"])}</td><td>{esc(t["notes"])}</td></tr>' for t in ledger.tasks(period))
    entry_rows = "".join(f'<tr><td>{esc(e["recorded_at"])}</td><td>{esc(e["kind"])}</td><td>{money(e["amount"])}</td><td>{esc(e["description"])}</td></tr>' for e in ledger.entries(period))
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>AgentBudget Lab · {esc(period)}</title>
<style>
*{{box-sizing:border-box}} body{{margin:0;background:#f3f5f8;color:#182235;font:15px/1.5 system-ui,sans-serif}}main{{max-width:1080px;margin:auto;padding:36px 20px}}h1{{font-size:clamp(28px,5vw,42px);letter-spacing:-.04em;margin:4px 0}}h2{{margin:30px 0 12px}}p{{color:#56667c;margin:0 0 18px}}.overline{{font-size:12px;letter-spacing:.13em;text-transform:uppercase;color:#29625b}}.metrics{{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:12px}}.metric{{border:1px solid #dfe5ec;background:#fff;border-radius:12px;padding:20px;display:grid;gap:6px}}label{{color:#59697d}}strong{{font-size:26px;font-variant-numeric:tabular-nums;color:#183d46}}strong.negative{{color:#ad3349}}small{{font-size:13px}}.table{{overflow:auto;background:white;border:1px solid #dfe5ec;border-radius:12px}}table{{border-collapse:collapse;width:100%;text-align:left}}td,th{{padding:13px 15px;border-bottom:1px solid #e8ecf1}}th{{color:#516176;font-size:12px;text-transform:uppercase;letter-spacing:.05em}}footer{{margin-top:24px;color:#59697d;font-size:13px}}
</style></head><body><main><div class="overline">AgentBudget Lab / Local ledger</div><h1>{esc(period)} · Experiment report</h1><p>Recorded cash activity and approved work reservations. No external actions are executed by this tool.</p>
<div class="metrics">{metric("Revenue","revenue")}{metric("Actual expenses","expense")}{metric("Cash result","profit")}{metric("Remaining budget","available_budget")}{metric("Reserved for approved work","reserved")}{metric("Gap to profit target","profit_gap")}</div>
<h2>Tasks</h2><div class="table"><table><thead><tr><th>Title</th><th>Status</th><th>Estimate ({currency})</th><th>Notes</th></tr></thead><tbody>{task_rows or '<tr><td colspan="4">No tasks recorded.</td></tr>'}</tbody></table></div>
<h2>Cash entries</h2><div class="table"><table><thead><tr><th>Recorded (UTC)</th><th>Type</th><th>Amount ({currency})</th><th>Description</th></tr></thead><tbody>{entry_rows or '<tr><td colspan="4">No transactions recorded.</td></tr>'}</tbody></table></div>
<footer>Local bookkeeping aid, not audited accounts or financial forecasts. Figures reflect user-entered evidence only.</footer></main></body></html>"""

def parser():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db",default="agentbudget.sqlite3",help="local SQLite file")
    sub=p.add_subparsers(dest="command",required=True)
    init=sub.add_parser("init")
    init.add_argument("--currency",default="PLN")
    init.add_argument("--budget",required=True)
    init.add_argument("--profit-goal",required=True)
    propose=sub.add_parser("propose")
    propose.add_argument("title")
    propose.add_argument("--cost",required=True)
    propose.add_argument("--month",default=None)
    approve=sub.add_parser("approve")
    approve.add_argument("task")
    entry=sub.add_parser("record")
    entry.add_argument("kind",choices=["revenue","expense"])
    entry.add_argument("amount")
    entry.add_argument("description")
    entry.add_argument("--month",default=None)
    entry.add_argument("--task")
    for command in ["complete","cancel"]:
        step=sub.add_parser(command)
        step.add_argument("task")
        step.add_argument("--notes",default="")
    for command in ["status","tasks","report","export"]:
        step=sub.add_parser(command)
        step.add_argument("--month",default=None)
        if command in ("report","export"):
            step.add_argument("--out",required=True)
    sub.add_parser("audit")
    return p

def main(argv=None):
    args=parser().parse_args(argv)
    ledger=Ledger(args.db)
    command=args.command
    try:
        if command=="init":
            ledger.init(args.currency,cents(args.budget),cents(args.profit_goal))
            print("Ledger initialized.")
        elif command=="propose":
            print(ledger.propose(args.title,cents(args.cost),month(args.month)))
        elif command=="approve":
            ledger.approve(args.task)
            print("Task approved; budget reserved. No external action was executed.")
        elif command=="record":
            print(ledger.record(args.kind,cents(args.amount,positive=True),args.description,month(args.month),args.task))
        elif command in ("complete","cancel"):
            ledger.finish(args.task,args.notes,cancel=command=="cancel")
            print("Task state updated.")
        elif command=="status":
            print(json.dumps(ledger.summary(month(args.month)),indent=2))
        elif command=="tasks":
            print(json.dumps(ledger.tasks(month(args.month)),indent=2,ensure_ascii=False))
        elif command=="audit":
            print(json.dumps(ledger.audit(),indent=2,ensure_ascii=False))
        elif command=="report":
            path=Path(args.out)
            path.write_text(render_report(ledger,month(args.month)),encoding="utf-8")
            print(path)
        elif command=="export":
            path=Path(args.out)
            with path.open("w",encoding="utf-8",newline="") as stream:
                writer=csv.DictWriter(stream,fieldnames=["id","period","recorded_at","kind","amount","description","task_id"])
                writer.writeheader()
                for row in ledger.entries(month(args.month)):
                    row["amount"]=money(row["amount"])
                    # Guard against formulas in spreadsheet text cells.
                    for field in ("description","task_id"):
                        if row[field] and row[field].lstrip().startswith(("=","+","-","@")):
                            row[field]="'"+row[field]
                    writer.writerow(row)
            print(path)
        return 0
    except (LedgerError,sqlite3.Error,OSError) as exc:
        print(f"Error: {exc}",file=sys.stderr)
        return 2
    finally:
        ledger.close()

if __name__=="__main__":
    raise SystemExit(main())
