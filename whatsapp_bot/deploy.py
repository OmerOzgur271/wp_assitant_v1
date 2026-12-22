"""Deploy this independent bot to Coolify; copy only explicit runtime variables."""
import base64
import json
from pathlib import Path
import secrets

from dotenv import dotenv_values, set_key
import requests

ROOT = Path(__file__).resolve().parent


def main():
    env_file = ROOT.parent / ".env"
    env = dotenv_values(env_file)
    required = ("COOLIFY_API_TOKEN", "COOLIFY_URL", "COOLIFY_PROJECT_UUID",
                "COOLIFY_SERVER_UUID", "BOT_DOMAIN", "OPENAI_API_KEY",
                "WHATSAPP_PHONE_NUMBER_ID", "WHATSAPP_ALLOWED_SENDERS")
    missing = [key for key in required if not env.get(key)]
    if missing:
        raise RuntimeError("Missing deployment settings: " + ", ".join(missing))
    if not env.get("WHATSAPP_VERIFY_TOKEN"):
        set_key(str(env_file), "WHATSAPP_VERIFY_TOKEN", secrets.token_urlsafe(32))
        env = dotenv_values(env_file)
    api_url = env["COOLIFY_URL"].rstrip("/") + "/api/v1"
    domain = env["BOT_DOMAIN"]
    session = requests.Session()
    session.headers["Authorization"] = "Bearer " + env["COOLIFY_API_TOKEN"]

    def api(method, path, payload=None):
        response = session.request(method, api_url + path, json=payload, timeout=45)
        if not response.ok:
            # Provider errors may echo private form inputs. Log status only.
            raise RuntimeError(f"Coolify {method} {path}: HTTP {response.status_code}")
        return response.json()

    state_path = ROOT / "deployment.local.json"
    previous = json.loads(state_path.read_text()) if state_path.exists() else {}
    applications = api("GET", "/applications")
    saved_uuid = env.get("COOLIFY_APPLICATION_UUID") or previous.get("uuid")
    matches = [app for app in applications if (
        app.get("uuid") == saved_uuid if saved_uuid else domain in (app.get("fqdn") or "").split(","))]
    if saved_uuid and not matches:
        raise RuntimeError("Previously deployed application is not visible; refusing to create a duplicate")
    if len(matches) > 1:
        raise RuntimeError("Multiple matching applications; inspect before updating")
    source = base64.b64encode((ROOT / "bot.py").read_bytes()).decode()
    dockerfile = (ROOT / "Dockerfile").read_text().replace(
        "COPY bot.py /app/bot.py", f"RUN echo '{source}' | base64 -d > /app/bot.py")
    config = {"name": "redline-whatsapp", "description": "Redline Motor WhatsApp assistant - OpenAI Luna",
              "dockerfile": base64.b64encode(dockerfile.encode()).decode(),
              "ports_exposes": "8080", "domains": domain, "health_check_enabled": False}
    if matches:
        uuid = matches[0]["uuid"]
        config["name"] = matches[0]["name"]
        api("PATCH", f"/applications/{uuid}", config)
    else:
        result = api("POST", "/applications/dockerfile", {
            **config, "project_uuid": env["COOLIFY_PROJECT_UUID"],
            "server_uuid": env["COOLIFY_SERVER_UUID"],
            "environment_name": env.get("COOLIFY_ENVIRONMENT_NAME", "production"),
            "instant_deploy": False})
        uuid = result["uuid"]
    runtime_keys = ("OPENAI_API_KEY", "WHATSAPP_ACCESS_TOKEN", "WHATSAPP_APP_SECRET",
                    "WHATSAPP_VERIFY_TOKEN", "WHATSAPP_PHONE_NUMBER_ID", "WHATSAPP_ALLOWED_SENDERS")
    values = {key: env.get(key) for key in runtime_keys}
    values["OPENAI_MODEL"] = env.get("OPENAI_MODEL") or "gpt-6-luna"
    existing = api("GET", f"/applications/{uuid}/envs")
    keys = {item["key"] for item in existing if not item.get("is_preview", False)}
    for key, value in values.items():
        if not value:
            continue
        api("PATCH" if key in keys else "POST", f"/applications/{uuid}/envs", {
            "key": key, "value": value, "is_preview": False, "is_literal": True,
            "is_shown_once": key in {"OPENAI_API_KEY", "WHATSAPP_ACCESS_TOKEN", "WHATSAPP_APP_SECRET"}})
    storages = api("GET", f"/applications/{uuid}/storages")
    if isinstance(storages, dict):
        storages = storages.get("persistent_storages", [])
    if not any(item.get("mount_path") == "/data" for item in storages):
        api("POST", f"/applications/{uuid}/storages", {
            "type": "persistent", "name": "redline-data", "mount_path": "/data"})
    result = api("POST", f"/applications/{uuid}/start")
    state = {"uuid": uuid, "domain": domain, "project_uuid": env["COOLIFY_PROJECT_UUID"],
             "missing_local_secrets": [key for key in ("WHATSAPP_ACCESS_TOKEN", "WHATSAPP_APP_SECRET") if not env.get(key)],
             "deployment": result}
    if previous.get("token_expires_at"):
        state["token_expires_at"] = previous["token_expires_at"]
    state_path.write_text(json.dumps(state, indent=2))
    print(json.dumps(state, indent=2))


if __name__ == "__main__":
    main()
