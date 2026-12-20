"""Private, socket-activated vocabulary provider. No chat data is accepted."""
import base64
from collections import deque
import http.client
import json
import os
from pathlib import Path
import random
import re
import socket
import unicodedata

TARGETS = ("dio", "madonna", "gesu", "cristo", "papa", "santo", "pio", "teresa", "insulto", "varie")
LIMIT = 2 * 1024 * 1024
PHRASE = re.compile(r"[^\W\d_]+(?:['’\-][^\W\d_]+)*", re.UNICODE)


def phrases(rows):
    if not isinstance(rows, list):
        return []
    valid = {}
    for row in rows:
        text = row.get("txt") if isinstance(row, dict) else None
        if not isinstance(text, str) or len(text) > 160:
            continue
        words = unicodedata.normalize("NFC", text).lower().split()
        if 2 <= len(words) <= 3 and all(len(w) <= 24 and PHRASE.fullmatch(w) for w in words):
            value = " ".join(words)
            if len(value) <= 48:
                valid[value.casefold()] = value
    return list(valid.values())


def fetch(target, auth):
    if target not in TARGETS:
        raise ValueError("unknown category")
    conn = http.client.HTTPSConnection("diostronzo.org", timeout=1.5)
    try:
        conn.request("GET", "/" + target + ".json", headers={"Authorization": "Basic " + auth})
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError("unexpected status")
        body = response.read(LIMIT + 1)
        if len(body) > LIMIT:
            raise ValueError("oversized response")
        return phrases(json.loads(body))
    finally:
        conn.close()


class Sampler:
    def __init__(self, load):
        self.load = load
        self.cache = {}
        self.recent = deque(maxlen=150)
        self.rotation = ["dio"]

    def sample(self):
        if not self.rotation:
            self.rotation = list(TARGETS)
            random.shuffle(self.rotation)
        target = self.rotation.pop()
        try:
            self.cache[target] = self.load(target)
            status = "ok"
        except (OSError, ValueError, http.client.HTTPException):
            status = "fallback"
        pool = set().union(*self.cache.values())
        fresh = pool.difference(self.recent)
        count = min(random.randint(5, 10), len(pool))
        # Prefer this turn's GET, mix in other categories and avoid recent draws.
        primary = fresh.intersection(self.cache.get(target, []))
        chosen = random.sample(sorted(primary), min(len(primary), (count + 1) // 2))
        remaining = sorted(fresh.difference(chosen))
        chosen += random.sample(remaining, min(len(remaining), count - len(chosen)))
        if len(chosen) < count:
            chosen += random.sample(sorted(pool.difference(chosen)), count - len(chosen))
        random.shuffle(chosen)
        self.recent.extend(chosen)
        print("VOCAB", target, status, len(self.cache.get(target, [])), len(chosen), flush=True)
        return chosen


def main():
    key = Path(os.environ["CREDENTIALS_DIRECTORY"]) / "cristobot.auth"
    auth = base64.b64encode(key.read_bytes().strip()).decode("ascii")
    sampler = Sampler(lambda target: fetch(target, auth))
    with socket.socket(fileno=3) as listener:
        while True:
            client, _ = listener.accept()
            with client:
                try:
                    client.settimeout(1)
                    client.sendall(json.dumps(sampler.sample(), ensure_ascii=False).encode() + b"\n")
                except OSError:
                    pass


if __name__ == "__main__":
    main()
