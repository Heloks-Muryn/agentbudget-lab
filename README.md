# AgentBudget Lab

A small, local-first, open-source work ledger for measuring the real economics of supervised AI-assisted projects.

## Why this exists

Most AI demonstrations show output quality or speed, not whether an agent creates measurable economic value. AgentBudget Lab makes actual income, actual expenditure, proposed work and budget reservations visible in one ledger. It is intended for independent developers, small teams and people experimenting with AI-assisted services. It is **not** a bot that promises revenue, a bank integration, tax software or an unrestricted agent runner.

## Features (v0.1)

- Dependency-free Python CLI with SQLite persistence, one currency per ledger and exact integer minor-unit accounting (two decimal places).
- Monthly budgets and cash-profit targets, with revenue and actual expense records.
- Human-reviewed task proposals, approval and cancellation; approval reserves expected costs and refuses over-budget tasks, including competing approvals.
- Actual expenses remain recordable even if a budget was exceeded. No actual spend is hidden.
- Task-linked expenses reduce reservations; completion or cancellation releases remaining reservations.
- Monthly HTML report, CSV export and audit-event history.
- Local only: no API keys, no network requests, no automated purchases or external actions.

## Quick start (Python 3.10+)
Run from this directory. On Windows use `py -3` if `python` is unavailable.

```sh
python agentbudget.py --db experiment.sqlite3 init --currency PLN --budget 2800 --profit-goal 2200
python agentbudget.py --db experiment.sqlite3 propose "Create first client website template" --cost 100 --month 2026-12
# Copy the printed task ID, then replace TASK_ID below.
python agentbudget.py --db experiment.sqlite3 approve TASK_ID
python agentbudget.py --db experiment.sqlite3 record expense 100 "Hosting" --task TASK_ID --month 2026-12
python agentbudget.py --db experiment.sqlite3 record revenue 500 "Paid website subscription" --task TASK_ID --month 2026-12
python agentbudget.py --db experiment.sqlite3 complete TASK_ID --notes "Template delivered and verified"
python agentbudget.py --db experiment.sqlite3 status --month 2026-12
python agentbudget.py --db experiment.sqlite3 report --month 2026-12 --out report.html
python agentbudget.py --db experiment.sqlite3 export --month 2026-12 --out export.csv
```

Open `report.html` in a browser. All values in this example are illustrative; replace them with actual records. JSON/status amounts are integer minor units, e.g. 220000 = PLN 2,200. Use separate ledgers for separate currencies, and only currencies with two minor-unit decimals in this release. Record model subscriptions and API charges as expenses when incurred. The budget is an accounting and planning cap; it is not an enforcement mechanism on third-party billing.

## Verify the code

```sh
python -m unittest discover -s tests -v
```

## Experiment design

See [docs/EXPERIMENT.md](docs/EXPERIMENT.md) for a reproducible 12-week evaluation proposal. The initial prototype holds no evidence that the project makes money. Actual measured results and failed trials should be reported separately from hypothetical scenarios.

## Security and privacy

Keep the SQLite file private; it can contain commercial descriptions. Do not put credentials, account identifiers, banking details or customer personal data in tasks. The human operator determines what work may be executed. This version does not execute external actions or validate source invoices, and approval is a local bookkeeping state, not an authentication boundary. Do not treat it as permission for deployment, trading, payment or messaging. Use access controls and hard service-level spend caps for any live agent integration. HTML values are escaped; CSV text values are protected against common formula injection prefixes.

## License and contributing

MIT. This is an early prototype; suggestions, reproducible bug reports, documentation and tests are welcome. For reports, remove customer details and include exact commands plus minimal synthetic test data.

## Roadmap

- Add machine-readable evidence links and time-on-task metrics.
- Add a local review dashboard and explicit role separation.
- Add provider-neutral task-run adapters with spend limits and dry-run mode.
- Publish a reproducible benchmark using clearly labeled synthetic scenarios, then opt-in verified real-world case studies.
- Add immutable event exports and documented backup/restore.
