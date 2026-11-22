#  Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
#  SPDX-License-Identifier: Apache-2.0

"""What Security Agent's penetration test of 2026-11-20 sent that ended in a 500, or reached a route with an ID
token: each is now the caller's error, answered as one. The real routing, validators and route functions."""

import json
import socket
import uuid

import pytest

from shared.http_response import Rejected, route_request


def _event(route: str, body=None, **claims) -> dict:
    claims = {"sub": "sub-alice", "token_use": "access", **claims}
    return {"routeKey": route, "headers": {}, "body": body,
            "requestContext": {"http": {"method": route.split()[0], "path": route.split()[1]},
                               "authorizer": {"jwt": {"claims": claims}}}}


class TestABodyThatIsNotAJsonObjectIsTheCallersError:

    @pytest.mark.parametrize("body", ["not json", "[1, 2]", '"a string"', "7", "null"])
    def test_it_is_answered_400_and_reaches_no_route(self, body):
        reached = []
        response = route_request(_event("POST /api/thing", body), {"POST /api/thing": lambda *a: reached.append(a)})
        assert (response["statusCode"], json.loads(response["body"])) == (400, {"error": "Expected a JSON object."})
        assert reached == []

    def test_a_json_object_still_reaches_its_route(self):
        reached = []
        route_request(_event("POST /api/thing", '{"a": 1}'),
                      {"POST /api/thing": lambda e, p, q, body: reached.append(body) or {"statusCode": 200,
                                                                                         "headers": {}, "body": ""}})
        assert reached == [{"a": 1}]


class TestAHostThatCannotBeResolvedIsTheCallersError:

    def test_a_name_no_dns_label_can_hold(self):
        from shared.network_target import validate_target
        with pytest.raises(Rejected, match="Cannot resolve host"):
            validate_target("a" * 64 + ".example.com")

    def test_a_resolver_that_fails_outright(self, monkeypatch):
        """In Lambda, getaddrinfo answered some of the pen test's names with OSError EBUSY, not gaierror."""
        from shared import network_target

        def busy(*args, **kwargs):
            raise OSError(16, "Device or resource busy")
        monkeypatch.setattr(network_target.socket, "getaddrinfo", busy)
        with pytest.raises(Rejected, match="Cannot resolve host"):
            network_target.validate_target("db.example.com")

    def test_a_name_that_resolves_to_a_database_address_is_still_accepted(self, monkeypatch):
        from shared import network_target
        monkeypatch.setattr(network_target.socket, "getaddrinfo",
                            lambda *a, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.1.5", 0))])
        network_target.validate_target("db.internal")


class TestAConversationIdWithATrailingNewlineIsNotOne:
    """re.match lets "$" end before a trailing newline: "<uuid>\\n" passed, and its runtime session header failed."""

    def test_the_chat_route_refuses_it(self):
        import conversations
        conversation = str(uuid.uuid4())
        assert conversations.valid_conversation_id(conversation)
        assert not conversations.valid_conversation_id(conversation + "\n")

    def test_the_runtime_refuses_it(self, monkeypatch):
        from adam.agent_provider.agent_runtime import agent
        monkeypatch.setattr(agent, "_verified_subject", lambda authorization: "sub-alice")
        monkeypatch.setattr(agent.BedrockAgentCoreContext, "get_request_headers",
                            staticmethod(lambda: {"Authorization": "Bearer t"}))
        conversation = str(uuid.uuid4()) + "\n"
        with pytest.raises(agent.InvalidInvocation, match="names no conversation"):
            agent.invoke({"prompt": "hi", "session_id": conversation, "conversation_id": conversation,
                          "turn_id": "20261120T120000000000Z", "model_id": "m"})

    def test_the_runtime_refuses_a_turn_id_with_one(self, monkeypatch):
        from adam.agent_provider.agent_runtime import agent
        monkeypatch.setattr(agent, "_verified_subject", lambda authorization: "sub-alice")
        monkeypatch.setattr(agent.BedrockAgentCoreContext, "get_request_headers",
                            staticmethod(lambda: {"Authorization": "Bearer t"}))
        conversation = str(uuid.uuid4())
        with pytest.raises(agent.InvalidInvocation, match="turn id"):
            agent.invoke({"prompt": "hi", "session_id": conversation, "conversation_id": conversation,
                          "turn_id": "20261120T120000000000Z\n", "model_id": "m"})


def test_the_engine_guidance_route_takes_only_an_access_token():
    """Every other route already refused an ID token (3fc4f34); this one never read the caller."""
    from schema_provider import admin_handler
    route = "GET /api/admin/best-practices/{engine}"
    event = {**_event("GET /api/admin/{proxy+}", token_use="id")}
    event["requestContext"]["http"]["path"] = "/api/admin/best-practices/postgres"   # as the HTTP API sends it
    response = route_request(event, {route: admin_handler.ROUTES[route]})
    assert response["statusCode"] == 401


class TestAnErrorKeepsTheIdItNames:
    """Account ids are redacted from errors; a UUID whose last group is twelve digits was redacted with them, so the
    error named an id that doesn't exist (seen as a flaky integration test, 2026-11-20)."""

    def test_a_uuid_ending_in_twelve_digits_is_kept(self):
        from shared.http_response import sanitize_error
        message = "cf53d024-c8c8-478a-bd34-123456789012 is not a registered scan target."
        assert sanitize_error(message) == message

    @pytest.mark.parametrize("message, kept", [
        ("arn:aws:iam::123456789012:role/x is not authorized", "[REDACTED] is not authorized"),
        ("account 123456789012 refused it", "account [REDACTED] refused it"),
        ("adamdev-123456789012.auth.us-west-2.amazoncognito.com",
         "adamdev-[REDACTED].auth.us-west-2.amazoncognito.com"),
    ])
    def test_an_account_id_is_still_redacted(self, message, kept):
        from shared.http_response import sanitize_error
        assert sanitize_error(message) == kept


class TestWhatTheSecondPenetrationTestSentIsTheCallersError:
    """Security Agent's second penetration test (2026-11-21): each of these ended in a 500, or, for a NUL, reached a
    database driver that ends a field at one."""

    @pytest.mark.parametrize("body", ['{"limit": ' + "9" * 5000 + "}",      # past int's 4300-digit conversion
                                      '{"a": ' + "[" * 100_000 + "]" * 100_000 + "}"])
    def test_a_body_json_cannot_turn_into_values_is_refused(self, body):
        reached = []
        response = route_request(_event("POST /api/thing", body), {"POST /api/thing": lambda *a: reached.append(a)})
        assert (response["statusCode"], json.loads(response["body"])) == (400, {"error": "Expected a JSON object."})
        assert reached == []

    @pytest.mark.parametrize("body", [
        {"targetId": "\ud800"},                                          # an unpaired surrogate
        {"database": "anycompany\x00user\x00servicing_analyst"},           # the startup parameters it smuggled
        {"scannerUsername": "zzctl\x00replication\x00true"},
        {"nested": [{"deep": ["ok", "x\x00"]}]},
        {"key\x00": "value"},
    ])
    def test_text_holding_a_nul_or_an_unpaired_surrogate_reaches_no_route(self, body):
        reached = []
        response = route_request(_event("POST /api/thing", json.dumps(body)),
                                 {"POST /api/thing": lambda *a: reached.append(a)})
        assert response["statusCode"] == 400
        assert json.loads(response["body"]) == {
            "error": "Text in a request may not hold a NUL character or an unpaired surrogate."}
        assert reached == []

    def test_text_outside_the_basic_plane_still_reaches_its_route(self):
        """JSON carries such a character as a surrogate pair, which is one character once parsed."""
        reached = []
        route_request(_event("POST /api/thing", json.dumps({"name": "Wealth \U0001F4B0", "n": 7})),
                      {"POST /api/thing": lambda e, p, q, body: reached.append(body) or {"statusCode": 200,
                                                                                         "headers": {}, "body": ""}})
        assert reached == [{"name": "Wealth \U0001F4B0", "n": 7}]

    @pytest.mark.parametrize("body", [{"prompt": ["hi"], "model": "m"}, {"prompt": {"a": 1}, "model": "m"},
                                      {"prompt": "hi", "model": ["m"]}, {"prompt": "hi", "model": {"id": "m"}}])
    def test_the_chat_route_takes_only_text_for_its_prompt_and_model(self, monkeypatch, body):
        import chat

        def no_storage(*args, **kwargs):
            raise AssertionError("a refused chat must not be kept")
        monkeypatch.setenv("CHAT_MODELS", json.dumps([{"id": "m", "label": "M"}]))
        monkeypatch.setattr(chat.conversations, "record_prompt", no_storage)
        response = chat._chat(_event("POST /api/chat"), {}, {}, body)
        assert (response["statusCode"], json.loads(response["body"])) == (
            400, {"error": "The prompt and the model are each text"})

    @pytest.mark.parametrize("limit", [0, -1, "8", True, 2.5])
    def test_the_schema_search_refuses_a_limit_out_of_range(self, monkeypatch, limit):
        import mcp_handler
        monkeypatch.setattr(mcp_handler, "_connections", lambda user_id: pytest.fail("searched"))
        answer = mcp_handler._dispatch("search_schema", {"query": "accounts", "limit": limit}, "sub-alice")
        assert json.loads(answer["content"]) == {"error": "limit must be a whole number, at least 1."}

    @pytest.mark.parametrize("limit", [1, 8, 100, 1000])
    def test_the_schema_search_goes_on_with_a_limit_in_range(self, monkeypatch, limit):
        import mcp_handler

        from shared.provider_client import ProviderRefused

        def connections(user_id):
            raise ProviderRefused("reached the caller's connections")
        monkeypatch.setattr(mcp_handler, "_connections", connections)
        answer = mcp_handler._dispatch("search_schema", {"query": "accounts", "limit": limit}, "sub-alice")
        assert json.loads(answer["content"]) == {"error": "reached the caller's connections"}


class TestOracleStatementCheckTakesLinearTime:
    """Continuum (2026-11-22): after "WITH", a long run of spaces made the check for a WITH FUNCTION try every way of
    splitting it among its repeated \\s+, which on 2,000 spaces did not finish in five minutes, holding the provider
    function until it timed out. Run in a subprocess, so the old check fails the test instead of hanging it."""

    @pytest.mark.parametrize("statement, answer", [
        ("WITH" + " " * 5000 + "x", "None"),                     # a WITH that declares nothing: the database decides
        ("WITH" + " /**/" * 2000 + " x", "None"),
        ("WITH" + "\n-- c" * 2000 + "\nx", "None"),
        ("WITH" + " " * 5000 + "FUNCTION f RETURN NUMBER", "Refused"),
        (" " * 5000 + "x", "Refused"),                           # no SELECT or WITH at all
    ])
    def test_a_long_statement_is_decided_within_seconds(self, statement, answer):
        import subprocess
        import sys
        from pathlib import Path
        script = ("import sys; from adam.data_source_provider.oracle_provider import _not_a_query; "
                  "print(_not_a_query(sys.stdin.read()))")
        done = subprocess.run([sys.executable, "-c", script], input=statement, capture_output=True, text=True,
                              timeout=10, cwd=Path(__file__).resolve().parents[2])
        assert done.returncode == 0, done.stderr
        assert done.stdout.startswith(answer), done.stdout


class TestAConversationIsReadConsistently:
    """Code review (2026-11-22): deleting a conversation deletes what one query finds, after the header. The query was
    eventually consistent, so an event the turn wrote just before could be missed and outlive the delete."""

    def test_the_delete_finds_every_event_already_written(self, monkeypatch):
        import boto3
        from botocore.stub import ANY, Stubber

        import conversations
        client = boto3.client("dynamodb", region_name="us-east-1", aws_access_key_id="x", aws_secret_access_key="x")
        monkeypatch.setattr(conversations, "_ddb_client", client)
        monkeypatch.setenv("SESSIONS_TABLE", "sessions")
        conversation = str(uuid.uuid4())
        with Stubber(client) as stub:
            stub.add_response("delete_item", {}, {"TableName": ANY, "Key": ANY, "ReturnValues": "ALL_OLD"})
            stub.add_response("query", {"Items": []}, {
                "TableName": ANY, "KeyConditionExpression": ANY, "ExpressionAttributeValues": ANY,
                "ConsistentRead": True})
            response = conversations._delete(_event("DELETE /api/conversations/{conversation_id}"),
                                             {"conversation_id": conversation}, {}, None)
            stub.assert_no_pending_responses()
        assert response["statusCode"] == 404   # nothing there, found consistently
