"""Image upload, vision payload and persistence regressions."""

import base64
import json

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/p9sAAAAASUVORK5CYII="
)


class VisionModel:
    def __init__(self, capabilities=("completion", "vision")):
        self.caps = list(capabilities)
        self.calls = []

    async def list_models(self):
        return [{"name": "test:vision", "size": 1, "capabilities": self.caps}]

    async def validate_model(self, name):
        return self.caps

    async def achat(self, messages, **kwargs):
        self.calls.append((messages, kwargs))
        yield "图里是一个像素点"


def make_client(tmp_path, model):
    settings = Settings(
        _env_file=None, db_path=tmp_path / "c.db", data_dir=tmp_path,
        lancedb_dir=tmp_path / "l", llm_model="test:vision",
    )
    return TestClient(create_app(settings, model), base_url="http://127.0.0.1")


def frames(response):
    return [json.loads(f[6:]) for f in response.text.strip().split("\n\n")]


def test_image_upload_serves_and_rejects_invalid(tmp_path):
    model = VisionModel()
    with make_client(tmp_path, model) as client:
        uploaded = client.post(
            "/api/images", files={"file": ("dot.png", PNG, "image/png")}
        )
        assert uploaded.status_code == 200, uploaded.text
        meta = uploaded.json()
        assert meta["mime"] == "image/png" and meta["byte_size"] == len(PNG)
        assert meta["url"] == f"/api/images/{meta['image_id']}"
        served = client.get(meta["url"])
        assert served.status_code == 200
        assert served.headers["content-type"].startswith("image/png")
        assert served.content == PNG

        bad = client.post(
            "/api/images", files={"file": ("note.txt", b"not an image", "text/plain")}
        )
        assert bad.status_code == 400
        assert client.get("/api/images/" + "0" * 32).status_code == 404
        assert client.get("/api/images/not-an-id").status_code == 404


def test_image_is_sent_to_vision_model_and_saved(tmp_path):
    model = VisionModel()
    with make_client(tmp_path, model) as client:
        meta = client.post(
            "/api/images", files={"file": ("dot.png", PNG, "image/png")}
        ).json()
        response = client.post(
            "/api/chats/stream",
            json={
                "message": "这张图里是什么", "model": "test:vision",
                "mode": "auto", "image_ids": [meta["image_id"]],
            },
        )
        assert response.status_code == 200, response.text
        events = frames(response)
        assert events[0]["mode"] == "chat"
        sent = model.calls[-1][0]
        user = [m for m in sent if m.role == "user"][-1]
        assert user.images == [base64.b64encode(PNG).decode("ascii")]
        dumped = user.model_dump(exclude_none=True)
        assert "image_ids" not in dumped
        key = events[0]["conversation_id"]
        saved = client.get(f"/api/chats/{key}").json()["messages"]
        assert saved[0]["image_ids"] == [meta["image_id"]]

        # Follow-up without re-uploading still carries the previous image.
        follow = client.post(
            "/api/chats/stream",
            json={"message": "图里有哪些颜色", "model": "test:vision", "mode": "auto",
                  "conversation_id": key},
        )
        assert follow.status_code == 200
        history_messages = model.calls[-1][0]
        image_messages = [m for m in history_messages if m.role == "user" and m.images]
        assert image_messages and image_messages[0].images == user.images


def test_non_vision_model_rejects_images(tmp_path):
    model = VisionModel(capabilities=("completion", "tools"))
    with make_client(tmp_path, model) as client:
        meta = client.post(
            "/api/images", files={"file": ("dot.png", PNG, "image/png")}
        ).json()
        response = client.post(
            "/api/chats/stream",
            json={"message": "看图", "model": "test:vision", "image_ids": [meta["image_id"]]},
        )
        assert response.status_code == 422
        assert "不支持图片" in response.text
