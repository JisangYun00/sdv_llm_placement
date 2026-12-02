# Working on this project

- Read README.md for the contract, CONTRIBUTING.md for team rules, docs/protocol.md for the research design, and docs/design.md for decided vs open items.
- Python 3.8 (the Jetson runs 3.8.10). Only external package: jsonschema. Run from this directory.
- `core/` does no I/O at run time. Commands change state only through `core/command.py`; prompts come only from `core/prompt.py`; architecture names and their local/cloud use live only in `core/plan.py`.
- `vehicle/` and `service/` never import each other; `analysis/` only reads logs. `experiment/` wires them together.
- `dataset/` is frozen v1.0, pinned by `dataset_manifest.json`. Do not edit it.
- Run `python3 -m unittest discover -s tests -v` before and after changes. It checks import boundaries, Python 3.8 grammar, the rules, and a full mock run.
- Mock results use the dataset answers and are never research results. Do not fill measured numbers without a real run; record its date and method.
- When a contract changes, update code, tests, README, and docs together. Do not edit an expected value just to silence a failure.
- Code and comments in English; README and docs in Korean.
- Report the checks you actually ran. Passing tests do not authorize commits or pushes.
