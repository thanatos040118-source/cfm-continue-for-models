# Contributing to CFM

[Report a working integration, a blocker or a new client request](https://github.com/thanatos040118-source/cfm-continue-for-models/issues/1). A short comment is enough. Include the OS, client and CFM versions, setup path and the last step you could confirm. Distinguish a local replay, settings returned to a host and an observed continuation. No paid run is required. Remove private paths, transcripts, panel URLs and identifiers.

Useful contributions include reproducible host compatibility results, focused adapters and improvements to how the switch handles interruption. Please use synthetic data and keep live account experiments separate from the offline suite.

1. Describe the user-visible behavior and the exact host version, operating system and integration path involved.
2. Add a failing test using a small event fixture or verifier. Include a negative control for the wrong session, duplicate delivery, exhausted budget or stop request as appropriate.
3. Keep the portable checker and SDK independent of provider dependencies. Keep both copies of `vac_policy.py` identical. If you add a distributed file, update the explicit manifest in `tools/host_skill.py` or `tools/package_release.py`.
4. Run the commands below from the repository root. Python 3.9+ with SQLite is required. Node.js enables the OpenClaw callback probe. Packaging uses the Python standard library. Choose an empty output directory.
5. Report what you ran and what remains unverified. Avoid claims about real subscriptions based on replayed events.

```sh
python -B -X utf8 -m unittest discover -s tests
python -B -X utf8 -m examples.persistent
python -B -X utf8 -m tools.package_release --out dist/review
```

The source archive includes the tests, examples, documentation, screenshots and distribution tools. The Skill and host archives include runtime assets and their license. The SDK alone can be packaged with a PEP 517 build tool from `pyproject.toml`.

See [the host checklist](docs/validation.md), [adapter contract](docs/adapters.md) and [security notes](SECURITY.md). By contributing, you agree to license your contribution under the [MIT license](LICENSE).
