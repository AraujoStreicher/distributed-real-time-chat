"""Testes contra uma instância rodando: BASE_URL (padrão http://127.0.0.1:5001)."""
import os
import uuid
from concurrent.futures import ThreadPoolExecutor

import requests

BASE = os.environ.get("BASE_URL", "http://127.0.0.1:5001")
HISTORY_SIZE = int(os.environ.get("HISTORY_SIZE", 100))


def new_room():
    return requests.post(f"{BASE}/rooms", json={"name": "teste"}).json()["id"]


def send(rid, text, key=None):
    headers = {"Idempotency-Key": key} if key else {}
    return requests.post(f"{BASE}/rooms/{rid}/messages", json={"name": "carla", "text": text}, headers=headers)


# --- API REST ---

def test_create_and_list_rooms():
    rid = new_room()
    assert rid in [r["id"] for r in requests.get(f"{BASE}/rooms").json()]


def test_send_and_history_after_seq():
    rid = new_room()
    for i in range(3):
        assert send(rid, f"m{i}").status_code == 201
    msgs = requests.get(f"{BASE}/rooms/{rid}/messages", params={"after_seq": 1}).json()
    assert [m["seq"] for m in msgs] == [2, 3]


def test_delete_is_tombstone():
    rid = new_room()
    send(rid, "a")
    send(rid, "b")
    assert requests.delete(f"{BASE}/rooms/{rid}/messages/1").status_code == 200
    msgs = requests.get(f"{BASE}/rooms/{rid}/messages").json()
    assert [(m["seq"], m["deleted"]) for m in msgs] == [(1, True), (2, False)]
    assert requests.delete(f"{BASE}/rooms/{rid}/messages/99").status_code == 404


def test_presence():
    rid = new_room()
    requests.post(f"{BASE}/rooms/{rid}/heartbeat", json={"name": "bia"})
    assert requests.get(f"{BASE}/rooms/{rid}/presence").json() == ["bia"]


def test_room_not_found():
    assert send("naoexiste", "x").status_code == 404


# --- Idempotência ---

def test_idempotency_same_key():
    rid = new_room()
    key = str(uuid.uuid4())
    r1, r2 = send(rid, "oi", key), send(rid, "oi", key)
    assert (r1.status_code, r2.status_code) == (201, 200)
    assert r1.json() == r2.json()
    assert len(requests.get(f"{BASE}/rooms/{rid}/messages").json()) == 1


def test_idempotency_concurrent():
    rid = new_room()
    key = str(uuid.uuid4())
    with ThreadPoolExecutor(10) as ex:
        codes = [r.status_code for r in ex.map(lambda _: send(rid, "oi", key), range(10))]
    assert codes.count(201) == 1
    assert len(requests.get(f"{BASE}/rooms/{rid}/messages").json()) == 1


# --- Carga ---

def test_load_no_gaps_no_duplicates():
    rid = new_room()
    n = 200
    with ThreadPoolExecutor(50) as ex:
        codes = [r.status_code for r in ex.map(lambda i: send(rid, f"m{i}"), range(n))]
    created = codes.count(201)
    assert created == n
    seqs = [m["seq"] for m in requests.get(f"{BASE}/rooms/{rid}/messages").json()]
    stored = min(created, HISTORY_SIZE)
    assert seqs == list(range(created - stored + 1, created + 1))
