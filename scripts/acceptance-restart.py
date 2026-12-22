"""Actual stop/restart persistence test, owns only its isolated backend subprocess."""

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

import httpx


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--data-dir", required=True)
    p.add_argument("--output", required=True)
    a = p.parse_args()
    base = "http://127.0.0.1:8021"
    cmd = [
        sys.executable,
        str(Path(__file__).with_name("acceptance-server.py")),
        "--data-dir",
        a.data_dir,
        "--port",
        "8021",
    ]
    child = None

    def launch():
        child = subprocess.Popen(
            cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )
        for _ in range(100):
            try:
                if (
                    httpx.get(base + "/health", trust_env=False, timeout=1).status_code
                    == 200
                ):
                    return child
            except httpx.HTTPError:
                pass
            time.sleep(0.1)
        child.kill()
        child.wait()
        raise RuntimeError("server not ready")

    def stop(child):
        child.terminate()
        child.wait(timeout=10)

    results = []
    try:
        child = launch()
        with httpx.Client(trust_env=False, timeout=120) as c:
            r = c.post(
                base + "/api/chats/stream",
                json={"message": "重启验收：只回复重启成功。", "temperature": 0},
            )
            r.raise_for_status()
            events = [
                json.loads(line[6:]) for line in r.text.splitlines() if line.startswith("data: ")
            ]
            assert events[-1]["type"] == "done"
            key = events[0]["conversation_id"]
            before = c.get(base + "/api/chats/" + key).json()["messages"]
        stop(child)
        child = launch()
        with httpx.Client(trust_env=False, timeout=20) as c:
            after = c.get(base + "/api/chats/" + key).json()["messages"]
            assert before == after
            c.delete(base + "/api/chats/" + key).raise_for_status()
        results.append(
            {
                "case": "real local inference -> persist -> graceful stop -> restart -> identical restored messages -> delete",
                "passed": True,
            }
        )
    finally:
        if child and child.poll() is None:
            stop(child)
    Path(a.output).write_text(
        json.dumps(
            {"kind": "real isolated service restart", "cases": results},
            ensure_ascii=False,
            indent=2,
        )
    )
    print(results)


if __name__ == "__main__":
    main()
