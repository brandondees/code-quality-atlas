"""Every OpenRouter request names the app, the deployment and, during a
review, the pull request (D1253)."""

import json

from atlas_reviewer.attribution import (
    APP_TITLE,
    APP_URL,
    LOCAL,
    Attribution,
    deploy_env,
)
from atlas_reviewer.service_run import child_env

from .test_openrouter import SMALL, OpenRouterFake, completion, provider, reply


def test_the_deployment_is_the_explicit_setting_then_the_fly_app_then_local():
    assert deploy_env({"ATLAS_DEPLOY_ENV": "bench", "FLY_APP_NAME": "x"}) == "bench"
    assert deploy_env({"FLY_APP_NAME": "atlas-reviewer-service"}) == (
        "atlas-reviewer-service"
    )
    assert deploy_env({"ATLAS_DEPLOY_ENV": "  "}) == LOCAL
    assert deploy_env({}) == LOCAL


def test_an_odd_deployment_value_is_cut_to_label_characters():
    assert deploy_env({"ATLAS_DEPLOY_ENV": "a b\nc" + "x" * 100}) == (
        "a-b-c" + "x" * 59
    )


def test_the_headers_name_the_app_and_keep_it_out_of_public_rankings():
    assert Attribution().headers() == {
        "HTTP-Referer": APP_URL,
        "X-OpenRouter-Title": APP_TITLE,
        "X-OpenRouter-App-Visibility": "hidden",
    }


def test_a_call_with_no_pull_request_names_only_the_deployment():
    fields = Attribution.from_env({}, "self-test").body_fields()
    assert fields == {
        "user": "local",
        "metadata": {"app": APP_TITLE, "deploy": "local", "command": "self-test"},
    }


def test_a_review_call_names_the_repo_and_groups_the_review_as_one_session():
    attribution = Attribution.from_env(
        {"FLY_APP_NAME": "atlas-reviewer-workers"}, "agentic-review"
    ).for_pull_request("octo/widgets", 42, "0123456789abcdef0123")
    fields = attribution.body_fields()
    assert fields["user"] == "atlas-reviewer-workers:octo/widgets"
    assert fields["session_id"] == (
        "atlas-reviewer-workers:octo/widgets#42@0123456789ab"
    )
    assert fields["metadata"] == {
        "app": APP_TITLE,
        "deploy": "atlas-reviewer-workers",
        "command": "agentic-review",
        "repo": "octo/widgets",
        "pr": "42",
        "head_sha": "0123456789abcdef0123",
    }


def test_the_one_shot_request_carries_the_headers_and_the_fields():
    fake = OpenRouterFake(reply(completion()))
    adapter = provider(fake)
    adapter.attribution = Attribution.from_env({}, "review").for_pull_request(
        "octo/widgets", 7
    )
    adapter.complete(SMALL)
    ((_method, _url, headers, body),) = fake.chat_requests()
    assert headers["HTTP-Referer"] == APP_URL
    assert headers["X-OpenRouter-Title"] == APP_TITLE
    sent = json.loads(body)
    assert sent["user"] == "local:octo/widgets"
    assert sent["session_id"] == "local:octo/widgets#7"
    assert sent["metadata"]["repo"] == "octo/widgets"


def test_every_request_names_the_app_even_before_the_cli_sets_the_rest():
    fake = OpenRouterFake(reply(completion()))
    provider(fake).complete(SMALL)
    assert all(
        headers["HTTP-Referer"] == APP_URL for _m, _u, headers, _b in fake.requests
    )
    assert json.loads(fake.chat_requests()[0][3])["user"] == LOCAL


def test_the_review_child_keeps_the_deployment_settings():
    env = child_env(
        {
            "ATLAS_DEPLOY_ENV": "eval",
            "FLY_APP_NAME": "atlas-reviewer-service",
            "PATH": "/usr/bin",
        }
    )
    assert env["ATLAS_DEPLOY_ENV"] == "eval"
    assert env["FLY_APP_NAME"] == "atlas-reviewer-service"
