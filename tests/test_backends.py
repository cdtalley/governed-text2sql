import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import ClassVar

import pytest

from governed_text2sql.backends import (
    BackendError,
    GenerationRequest,
    OllamaBackend,
    OpenAICompatBackend,
    RuleBackend,
    extract_sql,
)
from governed_text2sql.backends.base import Feedback
from governed_text2sql.backends.llm import SYSTEM_PROMPT, build_prompt


def request_for(catalog, question, history=()):
    return GenerationRequest(question, catalog.retrieve(question), tuple(history))


# -- reply parsing ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("reply", "expected"),
    [
        ("SELECT 1", "SELECT 1"),
        ("```sql\nSELECT COUNT(*) FROM orders;\n```", "SELECT COUNT(*) FROM orders;"),
        ("Here you go:\n```\nSELECT 2\n```\nHope that helps", "SELECT 2"),
        ("SQL: SELECT 3", "SELECT 3"),
        ("Sure! SELECT 4 FROM t", "SELECT 4 FROM t"),
        ("WITH a AS (SELECT 1) SELECT * FROM a", "WITH a AS (SELECT 1) SELECT * FROM a"),
    ],
)
def test_extract_sql(reply, expected):
    assert extract_sql(reply) == expected


def test_extract_sql_empty():
    assert extract_sql("") is None


def test_dml_is_passed_through_for_the_guard_to_reject(guard):
    sql = extract_sql("DROP TABLE orders")
    assert sql == "DROP TABLE orders"
    assert not guard.check(sql).ok


# -- prompt -----------------------------------------------------------------------------------


def test_prompt_contains_schema_samples_and_question(catalog):
    prompt = build_prompt(request_for(catalog, "How many orders were cancelled?"))
    assert "TABLE orders" in prompt and "'Cancelled'" in prompt
    assert "Question: How many orders were cancelled?" in prompt
    assert prompt.rstrip().endswith("SQL:")


def test_prompt_never_mentions_hidden_schema(catalog):
    prompt = SYSTEM_PROMPT + build_prompt(request_for(catalog, "show me everything"))
    for hidden in ("ssn_last4", "salary", "employees"):
        assert hidden not in prompt


def test_prompt_includes_feedback_on_retry(catalog):
    history = [Feedback("SELECT nope FROM orders", "no such column: nope")]
    prompt = build_prompt(request_for(catalog, "count orders", history))
    assert "SELECT nope FROM orders" in prompt and "no such column: nope" in prompt


# -- HTTP backends against a throwaway local server -------------------------------------------


class _Handler(BaseHTTPRequestHandler):
    seen: ClassVar[list[tuple[str, dict, dict]]] = []

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        _Handler.seen.append((self.path, body, dict(self.headers)))
        if self.path == "/api/chat":
            reply = {"message": {"content": "```sql\nSELECT COUNT(*) FROM orders\n```"}}
        elif self.path == "/v1/chat/completions":
            reply = {"choices": [{"message": {"content": "SELECT COUNT(*) FROM customers"}}]}
        else:
            self.send_response(404)
            self.end_headers()
            return
        data = json.dumps(reply).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


@pytest.fixture
def server():
    _Handler.seen = []
    httpd = HTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_port}"
    httpd.shutdown()


def test_ollama_backend_round_trip(server, catalog):
    backend = OllamaBackend(model="llama3.2:3b", base_url=server)
    sql = backend.generate(request_for(catalog, "How many orders are there?"))
    assert sql == "SELECT COUNT(*) FROM orders"
    path, body, _ = _Handler.seen[0]
    assert path == "/api/chat"
    assert body["model"] == "llama3.2:3b" and body["options"]["temperature"] == 0
    assert body["messages"][0]["role"] == "system"
    assert backend.name == "ollama:llama3.2:3b"


def test_openai_compatible_backend_round_trip(server, catalog):
    backend = OpenAICompatBackend(model="gpt-x", base_url=f"{server}/v1", api_key="k")
    sql = backend.generate(request_for(catalog, "How many customers are there?"))
    assert sql == "SELECT COUNT(*) FROM customers"
    path, body, headers = _Handler.seen[0]
    assert path == "/v1/chat/completions" and body["temperature"] == 0
    assert headers["Authorization"] == "Bearer k"


def test_unreachable_server_raises_backend_error(catalog):
    backend = OllamaBackend(base_url="http://127.0.0.1:9", timeout=2)
    with pytest.raises(BackendError):
        backend.generate(request_for(catalog, "How many orders are there?"))


# -- rule baseline ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("question", "fragments"),
    [
        ("How many customers are in Germany?", ["COUNT(*)", "customers.country = 'Germany'"]),
        ("How many orders were placed in March 2025?", ["strftime('%Y-%m'", "'2025-03'"]),
        (
            "What is the average product price by category?",
            ["AVG(products.unit_price)", "GROUP BY"],
        ),
        (
            "What is the total revenue?",
            ["order_items.quantity * order_items.unit_price", "<> 'Cancelled'"],
        ),
        (
            "How many tickets were opened by customers in Japan?",
            ["JOIN customers ON", "customers.country = 'Japan'"],
        ),
        ("What are the 5 most expensive products? Show the name and price.", ["DESC LIMIT 5"]),
    ],
)
def test_rule_backend_templates(catalog, question, fragments):
    sql = RuleBackend().generate(request_for(catalog, question))
    assert sql is not None
    for fragment in fragments:
        assert fragment in sql


@pytest.mark.parametrize(
    "question",
    [
        "Which customers have never placed an order?",
        "What percentage of orders were cancelled?",
        "How many customers have at least one urgent ticket?",
        "Tell me a joke",
    ],
)
def test_rule_backend_declines_what_it_cannot_do(catalog, question):
    assert RuleBackend().generate(request_for(catalog, question)) is None


def test_rule_backend_does_not_retry(catalog):
    req = request_for(catalog, "How many customers are there?", [Feedback("x", "y")])
    assert RuleBackend().generate(req) is None


def test_rule_backend_is_deterministic(catalog):
    q = "What is the total revenue by sales channel?"
    outputs = {RuleBackend().generate(request_for(catalog, q)) for _ in range(3)}
    assert len(outputs) == 1
