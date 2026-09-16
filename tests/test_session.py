from __future__ import annotations

import pytest

from collab_agentknit import DEFAULT_RELAY, Session


def test_session_from_https_url():
    session = Session.from_url("https://collab.gakoy.com/?token=3f9c1e7a2b4d6f80")
    assert session.token == "3f9c1e7a2b4d6f80"
    assert session.relay == DEFAULT_RELAY


def test_session_from_local_http_url():
    session = Session.from_url("http://127.0.0.1:4599/?token=abc")
    assert (session.token, session.relay) == ("abc", "ws://127.0.0.1:4599")


def test_session_without_token_is_rejected():
    with pytest.raises(ValueError):
        Session.from_url("https://collab.gakoy.com/")
