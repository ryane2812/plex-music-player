import pytest

from app import db, llmcfg


@pytest.fixture
def conn(monkeypatch, tmp_path):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setenv("LLM_BASE_URL", "http://env-host:11434/v1")
    monkeypatch.setenv("LLM_API_KEY", "envkey")
    monkeypatch.setenv("LLM_MODEL", "qwen3:8b")
    return db.connect()


def test_env_defaults_used_when_nothing_saved(conn):
    assert llmcfg.effective(conn) == ("http://env-host:11434/v1", "envkey", "qwen3:8b")
    d = llmcfg.describe(conn)
    assert d["base_url_source"] == d["model_source"] == d["key_source"] == "env"


def test_saved_values_override_env(conn):
    llmcfg.save(conn, base_url="http://pc:1234", api_key="newkey", model="my-model")
    assert llmcfg.effective(conn) == ("http://pc:1234/v1", "newkey", "my-model")
    assert llmcfg.describe(conn)["base_url_source"] == "app"


def test_describe_never_contains_the_key(conn):
    llmcfg.save(conn, api_key="supersecret")
    d = llmcfg.describe(conn)
    assert d["key_set"] is True and "supersecret" not in repr(d)


def test_blank_key_means_no_key_even_if_env_has_one(conn):
    llmcfg.save(conn, api_key="")
    assert llmcfg.effective(conn)[1] == ""
    assert llmcfg.describe(conn)["key_set"] is False


def test_none_leaves_values_alone(conn):
    llmcfg.save(conn, base_url="http://pc:1234/v1", api_key="k", model="m")
    llmcfg.save(conn)
    assert llmcfg.effective(conn) == ("http://pc:1234/v1", "k", "m")


def test_reset_goes_back_to_env(conn):
    llmcfg.save(conn, base_url="http://pc:1234", api_key="k", model="m")
    llmcfg.save(conn, reset=["base_url", "api_key"])
    base, key, model = llmcfg.effective(conn)
    assert base == "http://env-host:11434/v1" and key == "envkey" and model == "m"


def test_address_gets_v1_and_loses_trailing_slash():
    assert llmcfg.clean_base(" http://pc:1234/ ") == "http://pc:1234/v1"
    assert llmcfg.clean_base("http://pc:11434/v1/") == "http://pc:11434/v1"
    assert llmcfg.clean_base("https://example.com/custom/v1") == "https://example.com/custom/v1"


@pytest.mark.parametrize("bad", ["", "pc:1234", "ftp://pc/v1", "http://", "file:///etc/passwd"])
def test_bad_addresses_rejected(bad):
    with pytest.raises(ValueError):
        llmcfg.clean_base(bad)


def test_bad_address_is_not_saved(conn):
    with pytest.raises(ValueError):
        llmcfg.save(conn, base_url="nonsense")
    assert llmcfg.effective(conn)[0] == "http://env-host:11434/v1"


def test_check_reports_missing_model_without_chatting(monkeypatch):
    monkeypatch.setattr(llmcfg.mix, "llm_models", lambda b, k, t=8: ["a", "b"])
    def no_chat(*a, **k): raise AssertionError("should not chat when the model is not listed")
    monkeypatch.setattr(llmcfg.mix, "call_model", no_chat)
    r = llmcfg.check("http://pc/v1", "", "zzz")
    assert r["reachable"] and r["model_found"] is False and "zzz" in r["error"] and not r["json_ok"]


def test_check_passes_with_valid_json(monkeypatch):
    monkeypatch.setattr(llmcfg.mix, "llm_models", lambda b, k, t=8: ["m"])
    monkeypatch.setattr(llmcfg.mix, "call_model", lambda *a, **k: 'Sure! {"ok": true}')
    r = llmcfg.check("http://pc/v1", "", "m")
    assert r["json_ok"] and r["error"] is None and r["model_found"] is True


def test_check_flags_non_json_reply(monkeypatch):
    monkeypatch.setattr(llmcfg.mix, "llm_models", lambda b, k, t=8: ["m"])
    monkeypatch.setattr(llmcfg.mix, "call_model", lambda *a, **k: "I would love to help")
    r = llmcfg.check("http://pc/v1", "", "m")
    assert not r["json_ok"] and "valid JSON" in r["error"]


def test_check_survives_unreachable_server(monkeypatch):
    def boom(*a, **k): raise OSError("connection refused")
    monkeypatch.setattr(llmcfg.mix, "llm_models", boom)
    r = llmcfg.check("http://pc/v1", "", "m")
    assert r["reachable"] is False and r["error"]


def test_check_works_when_server_has_no_model_list(monkeypatch):
    import urllib.error
    def nolist(*a, **k): raise urllib.error.HTTPError("u", 404, "nf", {}, None)
    monkeypatch.setattr(llmcfg.mix, "llm_models", nolist)
    monkeypatch.setattr(llmcfg.mix, "call_model", lambda *a, **k: '{"ok": true}')
    r = llmcfg.check("http://pc/v1", "", "m")
    assert r["reachable"] and r["json_ok"] and r["model_found"] is None


def test_get_models_needs_no_valid_model(monkeypatch):
    monkeypatch.setattr(llmcfg.mix, "llm_models", lambda base, key, timeout=8: ["gemma", "qwen3.5-9b"])
    assert llmcfg.get_models("http://pc:1234/v1", "") == {"models": ["gemma", "qwen3.5-9b"], "error": None}


def test_get_models_reports_empty_and_unreachable(monkeypatch):
    assert llmcfg.get_models("", "")["error"] == "No address set."
    monkeypatch.setattr(llmcfg.mix, "llm_models", lambda base, key, timeout=8: [])
    assert "no models" in llmcfg.get_models("http://pc:1234/v1", "")["error"]

    def boom(base, key, timeout=8):
        raise TimeoutError("timed out")
    monkeypatch.setattr(llmcfg.mix, "llm_models", boom)
    r = llmcfg.get_models("http://pc:1234/v1", "")
    assert r["models"] == [] and "in time" in r["error"]
