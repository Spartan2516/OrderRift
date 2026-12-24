from __future__ import annotations

import http.client
import json
import threading
from collections.abc import Iterator
from typing import Any

import pytest

from orderrift import builtin_registry
from orderrift.examples import example_source
from orderrift.server import MAX_BODY_BYTES, create_server

INVOICE = json.loads(example_source("invoice-update-send"))


@pytest.fixture(scope="module")
def port() -> Iterator[int]:
    server = create_server(builtin_registry())
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server.server_port
    server.shutdown()
    server.server_close()


def request(
    port: int, method: str, path: str, body: Any = None, headers: dict[str, str] | None = None
) -> tuple[int, Any]:
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    data = body if isinstance(body, bytes | None) else json.dumps(body).encode()
    merged = {"Content-Type": "application/json", **(headers or {})}
    try:
        connection.request(method, path, data, merged)
        response = connection.getresponse()
        return response.status, json.loads(response.read())
    finally:
        connection.close()


def test_info_lists_examples_and_tools(port: int) -> None:
    status, info = request(port, "GET", "/api/info")
    assert status == 200
    assert "invoice-update-send" in {e["id"] for e in info["examples"]}
    assert "invoice.send" in {t["name"] for t in info["tools"]}


def test_analyze_and_compare(port: int) -> None:
    status, report = request(port, "POST", "/api/analyze", {"workflow": INVOICE})
    assert status == 200
    assert report["verdict"] == "order_dependent"
    schedules = {k: report["counterexample"][k]["schedule"] for k in "ab"}
    status, comparison = request(port, "POST", "/api/compare", {"workflow": INVOICE, **schedules})
    assert status == 200
    assert comparison["differences"] == report["counterexample"]["differences"]
    assert comparison["first_divergence"] == report["counterexample"]["first_divergence"]


@pytest.mark.parametrize(
    ("path", "body", "message"),
    [
        ("/api/analyze", {"workflow": {"name": "x"}}, "actions: Field required"),
        ("/api/analyze", {"workflow": INVOICE, "max_schedules": 10**9}, "max_schedules"),
        ("/api/analyze", b"{oops", "Expecting"),
        ("/api/compare", {"workflow": INVOICE, "a": ["x"], "b": []}, "unknown actions"),
    ],
)
def test_bad_requests_return_problems(port: int, path: str, body: Any, message: str) -> None:
    status, answer = request(port, "POST", path, body)
    assert status == 400
    assert message in "\n".join(answer["problems"])


@pytest.mark.parametrize(
    ("method", "path", "headers", "expected"),
    [
        ("GET", "/api/info", {"Host": "evil.example"}, 403),
        ("POST", "/api/analyze", {"Origin": "http://evil.example"}, 403),
        ("POST", "/api/analyze", {"Content-Type": "text/plain"}, 415),
        ("POST", "/api/analyze", {"Content-Length": "abc"}, 411),
        ("POST", "/api/analyze", {"Content-Length": str(MAX_BODY_BYTES + 1)}, 413),
        ("POST", "/api/nope", {}, 404),
        ("GET", "/../../pyproject.toml", {}, 404),
        ("GET", "/%2e%2e/cli.py", {}, 404),
    ],
)
def test_untrusted_requests_are_refused(
    port: int, method: str, path: str, headers: dict[str, str], expected: int
) -> None:
    status, answer = request(port, method, path, None, headers)
    assert status == expected
    assert answer["problems"]


def test_server_listens_on_loopback_only() -> None:
    server = create_server(builtin_registry())
    assert server.server_address[0] == "127.0.0.1"
    server.server_close()
