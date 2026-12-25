"""Generate a clearly synthetic report and private demonstration ledger."""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from agentbudget import Ledger, render_report
base=Path(sys.argv[1]) if len(sys.argv)>1 else Path("demo-output")
base.mkdir(parents=True,exist_ok=True)
db=base/"synthetic-demo.sqlite3"
if db.exists():
    raise SystemExit("Demo database already exists. Choose a new output directory.")
l=Ledger(db)
p="2026-12"
try:
    l.init("PLN",280000,220000)
    l.record("expense",220000,"SYNTHETIC: monthly AI subscription",p)
    a=l.propose("SYNTHETIC: website template",12000,p)
    l.approve(a)
    l.record("expense",6000,"SYNTHETIC: hosting",p,a)
    l.record("revenue",50000,"SYNTHETIC: received website subscription",p,a)
    l.finish(a,"Example only; not a real client")
    b=l.propose("SYNTHETIC: pricing calculator",15000,p)
    l.approve(b)
    l.propose("SYNTHETIC: content maintenance",8000,p)
    report=render_report(l,p)
    report=report.replace("Experiment report","SYNTHETIC demonstration (not actual results)")
    (base/"demo-report.html").write_text(report,encoding="utf-8")
    print(base/"demo-report.html")
finally:
    l.close()
