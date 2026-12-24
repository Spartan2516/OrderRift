from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import set_action
from orderrift import Report, __version__, load_workflow
from orderrift.cli import main
from orderrift.examples import example_names

INVOICE = "example:invoice-update-send"


def test_exit_codes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    bad = tmp_path / "bad.json"
    bad.write_text("{}")
    assert main(["check", f"{INVOICE}.fixed"]) == 0
    assert main(["check", INVOICE]) == 1
    assert main(["check", str(bad)]) == 2
    bounded = ["check", "example:release-pipeline.fixed", "--max-schedules", "50"]
    assert main(bounded) == 3
    assert "BOUNDED" in capsys.readouterr().out
    assert main([*bounded, "--allow-bounded"]) == 0
    assert main(["check", f"{INVOICE}.fixed", INVOICE]) == 1
    assert main(["check", INVOICE, str(bad)]) == 2


@pytest.mark.parametrize(
    "argv", [[], ["check"], ["check", INVOICE, "--max-schedules", "0"], ["nonsense"]]
)
def test_usage_errors_exit_with_2(argv: list[str]) -> None:
    with pytest.raises(SystemExit) as caught:
        main(argv)
    assert caught.value.code == 2


def test_human_output_contains_runnable_replay_commands(
    capsys: pytest.CaptureFixture[str],
) -> None:
    main(["check", INVOICE])
    lines = capsys.readouterr().out.splitlines()
    commands = [line.split("orderrift ", 1)[1].split() for line in lines if "    replay " in line]
    assert len(commands) == 2
    outputs = []
    for command in commands:
        assert main(command) == 0
        outputs.append(capsys.readouterr().out)
    assert '"amount_cents":135000' in outputs[0].split("effect email")[1].split("\n")[0]
    assert '"amount_cents":120000' in outputs[1].split("effect email")[1].split("\n")[0]


def test_json_reports(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    main(["check", INVOICE, "--json", "-"])
    single = json.loads(capsys.readouterr().out)
    assert Report.model_validate(single).verdict == "order_dependent"
    target = tmp_path / "report.json"
    main(["check", INVOICE, f"{INVOICE}.fixed", "--json", str(target)])
    many = json.loads(target.read_text(encoding="utf-8"))
    assert [r["verdict"] for r in many] == ["order_dependent", "consistent"]
    assert many[0] == single


def test_fix_writes_a_workflow_that_passes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "fixed.json"
    assert main(["fix", INVOICE, "-o", str(out)]) == 0
    assert "send_invoice depends on update_invoice" in capsys.readouterr().err
    assert main(["check", str(out)]) == 0
    assert load_workflow(out).name == "invoice-update-send"


def test_fix_refuses_when_there_is_nothing_verified(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "out.json"
    assert main(["fix", f"{INVOICE}.fixed", "-o", str(out)]) == 0
    limited = ["fix", "example:release-pipeline", "--max-schedules", "50", "-o", str(out)]
    assert main(limited) == 1
    assert "No verified fix" in capsys.readouterr().err
    assert not out.exists()


def test_validate(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    file = tmp_path / "w.json"
    file.write_text(json.dumps({"name": "w", "actions": [{"id": "a", "tool": "nope"}]}))
    assert main(["validate", INVOICE]) == 0
    assert main(["validate", str(file)]) == 2
    assert "unknown tool 'nope'" in capsys.readouterr().err


def test_replay_reports_invalid_schedules(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["replay", INVOICE, "--schedule", "send_invoice"]) == 2
    assert "missing actions" in capsys.readouterr().err
    schedule = "send_invoice, update_invoice, count_invoice"
    assert main(["replay", INVOICE, "--schedule", schedule, "--json", "-"]) == 0
    assert len(json.loads(capsys.readouterr().out)["steps"]) == 3


def test_examples_and_schema(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["examples"]) == 0
    listed = capsys.readouterr().out
    assert all(name in listed for name in example_names())
    target = tmp_path / "examples"
    assert main(["examples", "--export", str(target)]) == 0
    assert len(list(target.glob("*.json"))) == len(example_names())
    assert main(["examples", "--export", str(target)]) == 2  # never overwrites
    capsys.readouterr()
    assert main(["examples", "--show", "invoice-update-send"]) == 0
    assert json.loads(capsys.readouterr().out)["name"] == "invoice-update-send"
    assert main(["examples", "--show", "nope"]) == 2
    capsys.readouterr()
    assert main(["schema"]) == 0
    assert "depends_on" in capsys.readouterr().out
    assert main(["schema", "--report"]) == 0
    assert "counterexample" in capsys.readouterr().out


def test_custom_tools_example() -> None:
    root = Path(__file__).parent.parent / "examples" / "custom_tools"
    args = ["check", str(root / "seat_booking.json"), "--tools", str(root / "tools.py")]
    assert main(args) == 1


def test_unwritable_output_is_an_error_not_a_traceback(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    file = tmp_path / "w.json"
    file.write_text(json.dumps({"name": "w", "actions": [set_action("a", "/x", 1)]}))
    assert main(["check", str(file), "--json", str(tmp_path / "no" / "dir.json")]) == 2
    assert "cannot write" in capsys.readouterr().err


def test_module_entry_point() -> None:
    done = subprocess.run(
        [sys.executable, "-m", "orderrift", "--version"], capture_output=True, text=True, check=True
    )
    assert done.stdout.strip() == f"orderrift {__version__}"
