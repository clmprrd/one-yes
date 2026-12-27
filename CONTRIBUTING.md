# Contributing

Thank you. The most useful contributions are small: a missed command, a false alarm, a way around the gate.

```sh
git clone https://github.com/clmprrd/one-yes && cd one-yes
python3 -m unittest discover -s tests
```

- Python 3.9 or newer, standard library only, no network access.
- **In doubt, refuse.** A change that makes the gate more permissive must say why it is safe.
- A rule change goes in `one_yes/rules/default.json` with a test in `tests/test_classify.py`.
- A bypass fix adds the attempt to `tests/test_bypass.py`.
- Never test `install` against your real `~/.codex`: set `HOME`, or `CODEX_HOME` and `ONE_YES_HOME`, to temporary folders.
- One topic per pull request. We aim to answer within a few days.
