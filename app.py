import json
import os
import secrets
import threading
import time

import redis
from flask import Flask, Response, jsonify, request

HISTORY_SIZE = int(os.environ.get("HISTORY_SIZE", 100))
PRESENCE_TIMEOUT = 30
IDEMPOTENCY_TTL = 24 * 3600

r = redis.Redis(host=os.environ.get("REDIS_HOST", "localhost"), port=6379, decode_responses=True)
app = Flask(__name__, static_folder="static", static_url_path="")

# Envio atômico: idempotência + sequência + histórico + publicação numa única execução no Redis.
# KEYS: seq, msgs, idem ('' se não houver), canal | ARGV: name, text, ts, history_size, ttl
SEND = r.register_script("""
if KEYS[3] ~= '' then
  local old = redis.call('GET', KEYS[3])
  if old then return {0, old} end
end
local seq = redis.call('INCR', KEYS[1])
local msg = cjson.encode({seq=seq, name=ARGV[1], text=ARGV[2], ts=tonumber(ARGV[3]), deleted=false})
redis.call('ZADD', KEYS[2], seq, msg)
redis.call('ZREMRANGEBYRANK', KEYS[2], 0, -tonumber(ARGV[4]) - 1)
redis.call('PUBLISH', KEYS[4], '{"type":"message","data":' .. msg .. '}')
if KEYS[3] ~= '' then redis.call('SET', KEYS[3], msg, 'EX', ARGV[5]) end
return {1, msg}
""")

# Exclusão lógica (tombstone) atômica. KEYS: msgs, canal | ARGV: seq
DELETE = r.register_script("""
local old = redis.call('ZRANGEBYSCORE', KEYS[1], ARGV[1], ARGV[1])[1]
if not old then return false end
local m = cjson.decode(old)
m.deleted = true
m.text = ''
local msg = cjson.encode(m)
redis.call('ZREMRANGEBYSCORE', KEYS[1], ARGV[1], ARGV[1])
redis.call('ZADD', KEYS[1], ARGV[1], msg)
redis.call('PUBLISH', KEYS[2], '{"type":"delete","data":' .. msg .. '}')
return msg
""")


def publish(rid, type_, data):
    r.publish(f"room:{rid}", json.dumps({"type": type_, "data": data}))


def history(rid, after_seq=0):
    return [json.loads(m) for m in r.zrangebyscore(f"room:{rid}:msgs", f"({after_seq}", "+inf")]


def sse(event, data, id_=None):
    head = f"id: {id_}\n" if id_ is not None else ""
    return f"{head}event: {event}\ndata: {json.dumps(data)}\n\n"


@app.get("/")
def index():
    return app.send_static_file("index.html")


@app.get("/health")
def health():
    r.ping()
    return "ok"


@app.post("/rooms")
def create_room():
    name = (request.get_json(silent=True) or {}).get("name")
    if not name:
        return jsonify(error="name obrigatório"), 400
    rid = secrets.token_hex(3)
    r.hset("rooms", rid, name)
    return jsonify(id=rid, name=name), 201


@app.get("/rooms")
def list_rooms():
    return jsonify([{"id": k, "name": v} for k, v in r.hgetall("rooms").items()])


@app.post("/rooms/<rid>/messages")
def send_message(rid):
    if not r.hexists("rooms", rid):
        return jsonify(error="sala não encontrada"), 404
    body = request.get_json(silent=True) or {}
    if not body.get("name") or not body.get("text"):
        return jsonify(error="name e text obrigatórios"), 400
    key = request.headers.get("Idempotency-Key")
    idem = f"idem:{rid}:{key}" if key else ""
    created, msg = SEND(
        keys=[f"room:{rid}:seq", f"room:{rid}:msgs", idem, f"room:{rid}"],
        args=[body["name"], body["text"], time.time(), HISTORY_SIZE, IDEMPOTENCY_TTL],
    )
    return jsonify(json.loads(msg)), 201 if created else 200


@app.get("/rooms/<rid>/messages")
def get_messages(rid):
    return jsonify(history(rid, request.args.get("after_seq", 0, type=int)))


@app.delete("/rooms/<rid>/messages/<int:seq>")
def delete_message(rid, seq):
    msg = DELETE(keys=[f"room:{rid}:msgs", f"room:{rid}"], args=[seq])
    if not msg:
        return jsonify(error="mensagem não encontrada"), 404
    return jsonify(json.loads(msg))


@app.post("/rooms/<rid>/heartbeat")
def heartbeat(rid):
    name = (request.get_json(silent=True) or {}).get("name")
    if not name:
        return jsonify(error="name obrigatório"), 400
    if r.zadd(f"room:{rid}:presence", {name: time.time()}):
        publish(rid, "presence", {"user": name, "status": "online"})
    return jsonify(ok=True)


@app.get("/rooms/<rid>/presence")
def presence(rid):
    return jsonify(r.zrangebyscore(f"room:{rid}:presence", time.time() - PRESENCE_TIMEOUT, "+inf"))


@app.get("/rooms/<rid>/events")
def events(rid):
    last = int(request.headers.get("Last-Event-ID") or request.args.get("after_seq") or 0)

    def stream():
        ps = r.pubsub()
        ps.subscribe(f"room:{rid}")  # assina antes do replay para não perder eventos
        try:
            seen = last
            for m in history(rid):
                if m["seq"] > last:
                    yield sse("message", m, m["seq"])
                    seen = m["seq"]
                elif m["deleted"]:
                    yield sse("delete", m)
            while True:
                item = ps.get_message(ignore_subscribe_messages=True, timeout=15)
                if item is None:
                    yield ": ping\n\n"
                    continue
                ev = json.loads(item["data"])
                if ev["type"] == "message":
                    if ev["data"]["seq"] <= seen:
                        continue
                    seen = ev["data"]["seq"]
                    yield sse("message", ev["data"], seen)
                else:
                    yield sse(ev["type"], ev["data"])
        finally:
            ps.close()

    return Response(stream(), mimetype="text/event-stream", headers={"Cache-Control": "no-cache"})


def presence_sweeper():
    # Várias réplicas rodam isto; só quem consegue o ZREM publica o "offline".
    while True:
        time.sleep(5)
        try:
            for rid in r.hkeys("rooms"):
                key = f"room:{rid}:presence"
                for user in r.zrangebyscore(key, 0, time.time() - PRESENCE_TIMEOUT):
                    if r.zrem(key, user):
                        publish(rid, "presence", {"user": user, "status": "offline"})
        except redis.RedisError:
            pass


if __name__ == "__main__":
    threading.Thread(target=presence_sweeper, daemon=True).start()
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)), threaded=True)
