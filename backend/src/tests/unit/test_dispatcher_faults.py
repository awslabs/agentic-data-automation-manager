#  Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
#  SPDX-License-Identifier: Apache-2.0

"""What the dispatcher tells the agent, and what it does not.

A refusal the agent can act on (a data source it named that the caller has none of, a
limit) comes back as a tool error. A fault in our own wiring raises, so the gateway fails
the call and the log shows it: handed to the model as a tool error, it would be retried,
apologised for, or answered around. The real handler, with only the provider functions
(the Lambda boundary) stood in for.
"""

import json

import mcp_handler
import pytest

from agent_provider.gateway_event import SUBJECT_ARGUMENT
from shared import provider_client

CONTEXT = type("Context", (), {"client_context": type("ClientContext", (), {
    "custom": {"bedrockAgentCoreToolName": "target___execute_statement"}})()})()
EVENT = {"data_source": "Wealth", "statement": "SELECT 1", SUBJECT_ARGUMENT: "sub-alice"}


@pytest.fixture
def providers(monkeypatch):
    def answering(error: Exception):
        def call(*args, **kwargs):
            raise error
        monkeypatch.setattr(mcp_handler, "call_provider", call)
    return answering


def test_a_refusal_from_a_provider_is_a_tool_error_the_agent_reads(providers):
    providers(provider_client.ProviderRefused("No connection named 'Wealth'."))
    result = mcp_handler.handler(EVENT, CONTEXT)
    assert "No connection named 'Wealth'." in result["content"]


def test_a_fault_in_our_wiring_is_raised_not_handed_to_the_model(providers):
    providers(KeyError("connectionId"))
    with pytest.raises(KeyError):
        mcp_handler.handler(EVENT, CONTEXT)


# A provider Lambda's own failure: its errorMessage, which names roles, accounts and resources.
WIRING_FAULT = ("User: arn:aws:sts::123456789012:assumed-role/AdamDev-PgProvider/x is not authorized to perform: "
                "secretsmanager:GetSecretValue on resource: arn:aws:secretsmanager:us-west-2:123456789012:secret:y")


def test_a_providers_own_failure_is_raised_and_its_text_never_reaches_the_model(providers):
    """Only a refusal a provider wrote for the caller (ProviderRefused) is the agent's to read; a provider that
    failed outright is a fault in our wiring, for the gateway to fail the call and the log to keep."""
    providers(provider_client.ProviderError(WIRING_FAULT))
    with pytest.raises(provider_client.ProviderError):
        mcp_handler.handler(EVENT, CONTEXT)


def test_a_connection_a_search_could_not_ask_is_named_without_the_failures_text(monkeypatch):
    def call(ssm_key, operation, args):
        if operation == "list_connections":
            return [{"connectionId": "c-1", "name": "Wealth", "engine": "postgres", "database": "wealth",
                     "identity": "wealth.internal:5432/wealth", "statementTimeoutSeconds": 30, "rowCap": 100}]
        if operation == "visible_object_refs":
            raise provider_client.ProviderError(WIRING_FAULT)
        if operation == "search_objects":
            return []
        raise AssertionError(operation)
    monkeypatch.setattr(mcp_handler, "call_provider", call)
    search = type("Context", (), {"client_context": type("ClientContext", (), {
        "custom": {"bedrockAgentCoreToolName": "target___search_schema"}})()})()
    result = mcp_handler.handler({"query": "clients", SUBJECT_ARGUMENT: "sub-alice"}, search)
    assert "123456789012" not in result["content"] and "arn:aws" not in result["content"]
    (unavailable,) = json.loads(result["content"])["unavailable"]
    assert unavailable["data_source"] == "Wealth" and unavailable["reason"]


class TestAnInvocationIsSentOnce:
    """Continuum (2026-11-22): the provider client had boto3's defaults, a 60-second read timeout and retries, so a
    statement still running at 60 seconds, or an answer lost on the way, was run again, up to five times."""

    def test_an_answer_that_never_comes_is_not_asked_for_again(self, monkeypatch):
        import socket
        import threading

        from shared import provider_client

        received, server = [], socket.create_server(("127.0.0.1", 0))

        def serve():
            while True:
                try:
                    client, _ = server.accept()
                except OSError:
                    return
                received.append(client.recv(65536)[:40])
                client.close()   # the request arrived; its answer never comes
        threading.Thread(target=serve, daemon=True).start()
        monkeypatch.setenv("AWS_ENDPOINT_URL_LAMBDA", f"http://127.0.0.1:{server.getsockname()[1]}")
        monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
        monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
        monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")
        monkeypatch.setattr(provider_client, "_lambda_client", None)
        try:
            with pytest.raises(Exception):
                provider_client.call_function("a-provider", "execute_statement", {"statement": "SELECT 1"})
        finally:
            server.close()
        assert len(received) == 1, f"sent {len(received)} times"
        assert provider_client._lambda_client.meta.config.read_timeout >= 900   # a function may run 15 minutes
