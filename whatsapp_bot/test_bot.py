import hashlib
import base64
import hmac
import io
import json
import time
from unittest.mock import Mock

import pytest

from whatsapp_bot.bot import Bot, INTRODUCTION, OUT_OF_SCOPE
from whatsapp_bot import deploy


@pytest.fixture
def bot(tmp_path):
    return Bot({"BOT_DB_PATH": str(tmp_path / "bot.sqlite3"), "OPENAI_API_KEY": "fake",
                "WHATSAPP_ACCESS_TOKEN": "fake", "WHATSAPP_APP_SECRET": "test-secret",
                "WHATSAPP_VERIFY_TOKEN": "verify", "WHATSAPP_PHONE_NUMBER_ID": "123",
                "WHATSAPP_ALLOWED_SENDERS": "905000000000"})


def event(message_id="message-1", sender="905000000000", phone="123"):
    return {"object": "whatsapp_business_account", "entry": [{"changes": [{"value": {
        "metadata": {"phone_number_id": phone}, "messages": [{"id": message_id,
        "from": sender, "type": "text", "timestamp": str(int(time.time())),
        "text": {"body": "Merhaba"}}]}}]}]}


def call(bot, payload=None, signature=True, query=""):
    body = json.dumps(payload).encode() if payload else b""
    env = {"PATH_INFO": "/webhook", "REQUEST_METHOD": "POST" if payload else "GET",
           "QUERY_STRING": query, "CONTENT_LENGTH": str(len(body)), "wsgi.input": io.BytesIO(body)}
    if signature:
        env["HTTP_X_HUB_SIGNATURE_256"] = "sha256=" + hmac.new(b"test-secret", body, hashlib.sha256).hexdigest()
    status = []
    result = b"".join(bot(env, lambda code, headers: status.append(code)))
    return status[0], result


def test_verification_and_signature(bot):
    assert call(bot, query="hub.mode=subscribe&hub.verify_token=verify&hub.challenge=42") == ("200 OK", b"42")
    assert call(bot, query="hub.mode=subscribe&hub.verify_token=wrong")[0].startswith("403")
    assert call(bot, event(), signature=False)[0].startswith("403")
    with bot.db() as db:
        assert db.execute("SELECT count(*) FROM inbox").fetchone()[0] == 0


def test_durable_dedup_filters_and_status_events(bot):
    assert call(bot, event())[0] == "200 OK"
    call(bot, event())
    call(bot, event("other-user", sender="not-allowed"))
    call(bot, event("other-phone", phone="456"))
    call(bot, {"object": "whatsapp_business_account", "entry": [{"changes": [{"value": {"statuses": []}}]}]})
    restarted = Bot(bot.env)
    with restarted.db() as db:
        assert db.execute("SELECT count(*) FROM inbox").fetchone()[0] == 1


def test_reply_uses_luna_and_history_and_sends_once(bot):
    bot.post = Mock(side_effect=[{"output": [{"content": [{"type": "output_text", "text": "Nasıl yardımcı olabilirim?"}]}]},
                                {"messages": [{"id": "sent-1"}]}])
    bot.enqueue(event())
    assert bot.process_once()
    first, send = bot.post.call_args_list
    assert first.args[2]["model"] == "gpt-6-luna"
    assert first.args[2]["store"] is False
    assert INTRODUCTION in send.args[2]["text"]["body"]
    assert OUT_OF_SCOPE in first.args[2]["instructions"]
    bot.enqueue(event())
    assert not bot.process_once()
    assert bot.post.call_count == 2
    bot.enqueue(event("message-2"))
    bot.post = Mock(side_effect=[{"output": [{"content": [{"type": "output_text", "text": "Devam edelim."}]}]},
                                {"messages": [{"id": "sent-2"}]}])
    bot.process_once()
    assert len(bot.post.call_args_list[0].args[2]["input"]) == 3


def test_ambiguous_send_not_repeated_after_restart(bot):
    bot.answer = Mock(return_value=INTRODUCTION)
    bot.post = Mock(side_effect=TimeoutError)
    bot.enqueue(event())
    bot.process_once()
    restarted = Bot(bot.env)
    assert not restarted.process_once()
    with restarted.db() as db:
        assert db.execute("SELECT state FROM inbox").fetchone()[0] == "uncertain"


def test_missing_credentials_fail_closed_and_model_retry(bot):
    del bot.env["WHATSAPP_APP_SECRET"]
    assert call(bot, event())[0].startswith("503")
    bot.env["WHATSAPP_APP_SECRET"] = "test-secret"
    bot.enqueue(event())
    bot.answer = Mock(side_effect=TimeoutError)
    bot.post = Mock()
    for _ in range(3):
        with bot.db() as db:
            db.execute("UPDATE inbox SET available=0")
        assert bot.process_once()
    assert not bot.process_once()
    bot.post.assert_not_called()
    with bot.db() as db:
        assert db.execute("SELECT state FROM inbox").fetchone()[0] == "failed"


def test_rebranding_preserves_records_but_excludes_previous_persona(bot):
    with bot.db() as db:
        db.execute("INSERT INTO inbox(id,recipient,body,reply,state,created) VALUES(?,?,?,?,?,?)",
                   ("legacy", "905000000000", "Kimsin?", "Motored asistanıyım.", "done", time.time()))
    bot.post = Mock(return_value={"output": [{"content": [{"type": "output_text", "text": "Nasıl yardımcı olayım?"}]}]})
    answer = bot.answer({"recipient": "905000000000", "body": "Kimsin?"})
    assert answer.startswith(INTRODUCTION)
    assert bot.post.call_args.args[2]["input"] == [{"role": "user", "content": "Kimsin?"}]
    with bot.db() as db:
        assert db.execute("SELECT count(*) FROM inbox WHERE id='legacy'").fetchone()[0] == 1


def test_existing_database_migrates_without_losing_messages(tmp_path):
    import sqlite3
    path = tmp_path / "old.sqlite3"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE inbox(id TEXT PRIMARY KEY,recipient TEXT,body TEXT,created REAL,state TEXT,reply TEXT,attempts INTEGER,available REAL)")
        db.execute("INSERT INTO inbox VALUES('old','recipient','Merhaba',?,'done','Motored asistanıyım.',0,0)", (time.time(),))
    migrated = Bot({"BOT_DB_PATH": str(path)})
    with migrated.db() as db:
        row = db.execute("SELECT id,persona FROM inbox").fetchone()
        assert row["id"] == "old" and row["persona"] == ""


@pytest.mark.parametrize("existing", [False, True, "renamed"])
def test_coolify_deploy_encoding_storage_shape_and_runtime_secret_scope(tmp_path, monkeypatch, existing):
    monkeypatch.setattr(deploy, "ROOT", tmp_path)
    if existing == "renamed":
        (tmp_path / "deployment.local.json").write_text(json.dumps({"uuid": "app", "token_expires_at": "2027-02-20"}))
    (tmp_path / "bot.py").write_text("# bot source\n")
    (tmp_path / "Dockerfile").write_text("FROM python:3.12-slim\nCOPY bot.py /app/bot.py\n")
    values = {"COOLIFY_API_TOKEN": "coolify-secret", "OPENAI_API_KEY": "openai-secret",
              "WHATSAPP_VERIFY_TOKEN": "verify", "AWS_SECRET_ACCESS_KEY": "never-transfer",
              "COOLIFY_URL": "https://coolify.example.com", "COOLIFY_PROJECT_UUID": "project",
              "COOLIFY_SERVER_UUID": "server", "BOT_DOMAIN": "https://bot.example.com",
              "WHATSAPP_PHONE_NUMBER_ID": "123", "WHATSAPP_ALLOWED_SENDERS": "905000000000"}
    monkeypatch.setattr(deploy, "dotenv_values", lambda path: values)
    calls = []

    def request(method, url, json=None, timeout=None):
        path = url.removeprefix("https://coolify.example.com/api/v1")
        calls.append((method, path, json))
        if path == "/applications" and method == "GET":
            data = [{"name": "Experiment1" if existing == "renamed" else "motored-whatsapp",
                     "environment_id": 2, "uuid": "app", "fqdn": "https://bot.example.com"}] if existing else []
        elif path == "/applications/app/storages" and method == "GET":
            data = {"persistent_storages": [], "file_storages": []}
        elif path == "/applications/app/envs" and method == "GET":
            data = [{"key": "OPENAI_API_KEY", "is_preview": True},
                    {"key": "OPENAI_MODEL", "is_preview": False}]
        else:
            data = {"uuid": "app"}
        return Mock(ok=True, json=lambda: data)

    session = Mock(headers={}, request=request)
    monkeypatch.setattr(deploy.requests, "Session", lambda: session)
    deploy.main()
    config = next(payload for method, path, payload in calls if "dockerfile" in (payload or {}))
    decoded = base64.b64decode(config["dockerfile"]).decode()
    assert "RUN echo" in decoded and "base64 -d" in decoded
    assert config["description"].isascii()
    if existing == "renamed":
        assert config["name"] == "Experiment1"
        state = json.loads((tmp_path / "deployment.local.json").read_text())
        assert state["token_expires_at"] == "2027-02-20"
        assert not any(path == "/applications/dockerfile" for _, path, _ in calls)
    assert any(method == "POST" and path == "/applications/app/start" for method, path, _ in calls)
    assert any(method == "POST" and payload and payload.get("key") == "OPENAI_API_KEY"
               for method, _, payload in calls)
    assert any(method == "PATCH" and payload and payload.get("key") == "OPENAI_MODEL"
               for method, _, payload in calls)
    runtime_keys = {payload["key"] for _, _, payload in calls if payload and "key" in payload}
    assert runtime_keys == {"OPENAI_API_KEY", "OPENAI_MODEL", "WHATSAPP_VERIFY_TOKEN",
                            "WHATSAPP_PHONE_NUMBER_ID", "WHATSAPP_ALLOWED_SENDERS"}
