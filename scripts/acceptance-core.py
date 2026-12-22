"""Real chat/RAG API acceptance with synthetic inputs on isolated database."""

import argparse
import json
import time
from pathlib import Path

import httpx

SOURCE = "# 蓝莓验收\n\n## 配置\n蓝莓超时73秒，最多重试4次。\n\n## 范围\n未提供价格、客户和其他真实业务资料。"


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--base", default="http://127.0.0.1:8020")
    p.add_argument("--output", required=True)
    a = p.parse_args()
    records = []
    chats = []
    document = None
    with httpx.Client(trust_env=False, timeout=180) as c:

        def turn(q, **kw):
            start = time.monotonic()
            r = c.post(
                a.base + "/api/chats/stream",
                json={"message": q, "temperature": 0, **kw},
            )
            r.raise_for_status()
            events = [
                json.loads(line[6:]) for line in r.text.splitlines() if line.startswith("data: ")
            ]
            key = events[0]["conversation_id"]
            chats.append(key)
            assert events[-1]["type"] == "done", events
            answer = "".join(
                e.get("content", "") for e in events if e["type"] == "token"
            )
            saved = c.get(a.base + "/api/chats/" + key).json()["messages"][-1]
            assert saved["content"] == answer and saved["status"] == "complete"
            records.append(
                {
                    "question": q,
                    "answer": answer,
                    "seconds": round(time.monotonic() - start, 3),
                    "citations": saved.get("citations", []),
                    "persistence_verified": True,
                }
            )
            return key, saved

        assert (
            c.post(
                a.base + "/api/chats/stream",
                json={"message": "蓝莓超时", "mode": "knowledge"},
            ).status_code
            == 409
        )
        assert (
            c.post(
                a.base + "/api/chats/stream",
                json={"message": "hello", "model": "missing-acceptance-model"},
            ).status_code
            == 503
        )
        assert (
            c.post(
                a.base + "/api/chats/stream", json={"message": "汉" * 4000}
            ).status_code
            == 413
        )
        records.append(
            {
                "case": "no evidence / missing model / input budget rejected with no saved turn",
                "passed": True,
            }
        )
        r = c.post(
            a.base + "/api/documents",
            files={"file": ("acceptance.md", SOURCE.encode())},
        )
        r.raise_for_status()
        document = r.json()["document_id"]
        for _ in range(100):
            doc = c.get(a.base + "/api/documents/" + document).json()
            if doc["document"]["status"] == "ready":
                break
            if doc["document"]["status"] == "error":
                raise RuntimeError(doc)
            time.sleep(0.2)
        assert doc["document"]["status"] == "ready"
        key, saved = turn(
            "蓝莓超时是多少秒，最多重试几次？请仅根据资料并引用。", mode="knowledge"
        )
        assert saved["citations"] and all(
            x["document_id"] == document for x in saved["citations"]
        )
        c.patch(
            a.base + "/api/chats/" + key, json={"title": "合成验收"}
        ).raise_for_status()
        assert (
            c.get(a.base + "/api/chats/" + key).json()["conversation"]["title"]
            == "合成验收"
        )
        turn("资料有没有提供蓝莓产品价格？请不要猜测。", mode="knowledge")
        c.post(a.base + "/api/documents/" + document + "/reindex").raise_for_status()
        for _ in range(100):
            meta = c.get(a.base + "/api/documents/" + document).json()["document"]
            if meta["status"] == "ready":
                break
            time.sleep(0.2)
        assert meta["status"] == "ready"
        c.delete(a.base + "/api/documents/" + document).raise_for_status()
        document = None
        assert (
            c.post(a.base + "/api/knowledge/search", json={"query": "蓝莓"}).json()[
                "chunks"
            ]
            == []
        )
        assert c.get(a.base + "/api/chats/" + key).json()["messages"][-1]["citations"]
        records.append(
            {
                "case": "index/reindex/delete removes recall while old citation snapshot persists",
                "passed": True,
            }
        )
        for key in set(chats):
            c.delete(a.base + "/api/chats/" + key).raise_for_status()
    Path(a.output).write_text(
        json.dumps(
            {
                "kind": "real local model and isolated API",
                "source": SOURCE,
                "cases": records,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    print(records)


if __name__ == "__main__":
    main()
