# Contributing

Run the test suite before opening a change:
`python -m unittest discover -s tests -v`.

Please use synthetic values in test fixtures, not real customer data. Document the threat model for any new external integration. Never commit SQLite ledgers, API keys, private messages or authentication data. Explain the problem and expected behavior in bug reports. Proposals for high-impact actions should default to dry-run and human review.
