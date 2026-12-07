from __future__ import annotations

import base64
import json

import pytest

from duochess.settings import ConfigError, credentials_from_env, load_dotenv, load_mapping, user_id_from_jwt


def jwt_with(payload) -> str:
    def b64(obj):
        return base64.urlsafe_b64encode(json.dumps(obj).encode()).rstrip(b"=").decode()
    return f"{b64({'alg': 'HS256'})}.{b64(payload)}.signature"


def test_user_id_from_jwt():
    assert user_id_from_jwt(jwt_with({"sub": 987654321})) == "987654321"
    assert user_id_from_jwt(jwt_with({"sub": "42"})) == "42"
    assert user_id_from_jwt(jwt_with({"sub": "alice"})) is None
    assert user_id_from_jwt(jwt_with({"sub": True})) is None
    assert user_id_from_jwt(jwt_with({})) is None
    assert user_id_from_jwt("not-a-jwt") is None
    assert user_id_from_jwt("a.!!!.c") is None


def test_credentials_precedence():
    token = jwt_with({"sub": 111})
    assert credentials_from_env({"DUOLINGO_JWT": token}).user_id == "111"
    assert credentials_from_env({"DUOLINGO_JWT": token, "DUOLINGO_USER_ID": "222"}).user_id == "222"
    assert credentials_from_env({"DUOLINGO_JWT": token, "DUOLINGO_USER_ID": "222"}, "333").user_id == "333"


def test_credentials_errors():
    with pytest.raises(ConfigError, match="No credentials"):
        credentials_from_env({})
    with pytest.raises(ConfigError, match="No user id"):
        credentials_from_env({"DUOLINGO_COOKIE": "a=b"})
    with pytest.raises(ConfigError, match="not numeric"):
        credentials_from_env({"DUOLINGO_COOKIE": "a=b", "DUOLINGO_USER_ID": "12; DROP"})


def test_headers_from_cookie_and_jwt():
    creds = credentials_from_env({"DUOLINGO_COOKIE": "a=1; jwt_token=t;", "DUOLINGO_USER_ID": "5"})
    assert creds.headers() == {"Cookie": "a=1; jwt_token=t"}
    creds = credentials_from_env({"DUOLINGO_COOKIE": "a=1", "DUOLINGO_JWT": "t.t.t", "DUOLINGO_USER_ID": "5"})
    assert creds.headers() == {"Authorization": "Bearer t.t.t", "Cookie": "a=1; jwt_token=t.t.t"}


def test_secrets_not_in_repr():
    creds = credentials_from_env({"DUOLINGO_JWT": "secret.jwt.value", "DUOLINGO_COOKIE": "sid=secretcookie", "DUOLINGO_USER_ID": "5"})
    assert "secret" not in repr(creds)


def test_load_dotenv(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text(
        "# comment\nDUOLINGO_JWT='abc'\nexport DUOLINGO_USER_ID=\"77\"\nDUOLINGO_COOKIE=\nKEEP=file\nnot a line\n",
        encoding="utf-8",
    )
    environ = {"KEEP": "shell"}
    loaded = load_dotenv(env_file, environ)
    assert environ == {"KEEP": "shell", "DUOLINGO_JWT": "abc", "DUOLINGO_USER_ID": "77"}
    assert sorted(loaded) == ["DUOLINGO_JWT", "DUOLINGO_USER_ID"]
    assert load_dotenv(tmp_path / "missing.env", environ) == []


def test_load_mapping_rejects_invalid_results(tmp_path):
    bad = tmp_path / "m.json"
    bad.write_text(json.dumps({"outcome_to_result": {"verified": False, "map": {"white": "white wins"}},
                               "player_colors": ["white", "black"]}), encoding="utf-8")
    with pytest.raises(ConfigError, match="invalid PGN results"):
        load_mapping(bad)
    with pytest.raises(ConfigError):
        load_mapping(tmp_path / "missing.json")
