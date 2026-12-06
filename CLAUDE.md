# haier-kzw-w002-local (fork)

Fork of [`ddnlv/haier-kzw-w002-local`](https://github.com/ddnlv/haier-kzw-w002-local)
(MIT, forked at commit `be77785`): a Home Assistant custom integration for local control of
older Haier air conditioners with factory Wi-Fi modules (KZW-W001/W002, SmartAir2 protocol,
TCP port 56800, no cloud).

Why it differs from upstream: upstream opens one socket and never reopens it, spins a thread
at full speed when the unit drops the connection, swallows send errors, leaves threads running
after unload, and treats each `recv()` as one frame. This fork fixes those (reconnect with
back-off, stream framing, errors surfaced to Home Assistant, clean unload) and keeps the
protocol bytes and entity behaviour otherwise unchanged. See "Changes in this fork" in
`README.md`.

## Stack

- Python; Home Assistant custom integration (tested against the 2026.12 APIs).
- No third-party dependencies: `manifest.json` `requirements` stays empty.
- Tests: standard library `unittest` only, from the repo root:
  `python -m unittest discover -s tests`
- No pip installs; no linter or type checker configured.

## Layout

- `custom_components/haier_kzw_w002/` - the integration (the folder that gets installed)
  - `haier_ac.py` - connection and protocol logic; must never import Home Assistant, so the
    tests can load it on its own
  - `__init__.py`, `climate.py`, `config_flow.py` - Home Assistant glue
  - `strings.json`, `translations/en.json` - setup-form labels (keep the two identical)
- `tests/`
  - `fake_unit.py` - a fake air conditioner on 127.0.0.1 (ephemeral port)
  - `ha_stubs.py` - minimal stand-ins for the `homeassistant` modules
  - `support.py` - helpers and the upstream reference code used for byte comparisons
  - `test_haier_ac.py`, `test_ha_glue.py`

## Rules

- Tests never contact a real unit, a real network address or a running Home Assistant:
  only fakes on 127.0.0.1. In tests and docs use documentation values
  (IP 192.0.2.x, MAC `001122AABBCC`).
- This repository is public: no real IP or MAC addresses, names or details of any home in
  tracked files. Local notes go in `CLAUDE.local.md` (git-ignored).
- Keep protocol bytes and entity behaviour as upstream unless a fix needs otherwise.
- Never silently re-send a state-changing command after a reconnect.
