# Contributing

Bug reports, example workflows and focused pull requests are welcome. For a larger change, please
open an issue first so we can agree on the approach.

## Set up

You need Python 3.11 or newer, and Node.js 22.12 or newer for the visualizer.

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
python -m pip install -e ".[dev]"
```

## Check your change

```bash
ruff check . && ruff format --check .
mypy
pytest
python benchmarks/run_benchmarks.py --check
```

For the visualizer:

```bash
npm --prefix visualizer ci
npm --prefix visualizer test
npm --prefix visualizer run build
npm --prefix visualizer run build:hosted   # the public site, in visualizer/dist
python -m pip install -e ".[e2e]"
python -m playwright install chromium
pytest tests/e2e
```

To work on the interface with live reload, run `orderrift ui --no-browser` in one terminal and
`npm --prefix visualizer run dev` in another.

## Guidelines

- **Never overstate a result.** Anything that depends on bounded exploration must say so in the
  report, the CLI and the interface.
- **Keep the engine deterministic.** No clocks, unseeded randomness or iteration over sets where the
  order can reach a report.
- **Test behavior.** Prefer a property-based test when a rule should hold for every workflow.
- **Keep examples synthetic.** Use `.example` domains and invented names. Tools must not perform
  real I/O.
- **Do not edit benchmark numbers by hand.** Run `python benchmarks/run_benchmarks.py`.

If you add an unsafe example workflow, add its corrected version as `<name>.fixed.json` too.

By contributing you agree that your work is licensed under the MIT license.
