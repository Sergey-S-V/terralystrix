# Local browser companion

Windows: install Python 3.12, uv and Google Chrome. Run `uv sync --project backend --frozen` before the first application start.

`start.ps1` starts the companion in the background. For diagnostics, run `infra/start-local-browser.cmd`; logs are in the ignored `.tools/` directory. The source journal shows its connection and pending work.

The companion uses a separate local browser profile, never your personal Chrome profile. Profiles, cookies, receipts and collected results must not be committed. Rate limits cause a delay; access challenges are not bypassed.
