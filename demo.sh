#!/usr/bin/env bash
# Uso: ./demo.sh [URL_REPLICA_1] [URL_REPLICA_2]
A=${1:-http://127.0.0.1:5001}
B=${2:-http://127.0.0.1:5002}
TMP=$(mktemp -d)
JSON='Content-Type: application/json'

check() { if eval "$2"; then echo "OK    $1"; else echo "FALHA $1"; fi; }

echo "== Criando sala em $A"
ROOM=$(curl -s -X POST "$A/rooms" -H "$JSON" -d '{"name":"demo"}' | sed -E 's/.*"id": ?"([^"]+)".*/\1/')
echo "sala: $ROOM"

echo "== Abrindo duas conexões SSE ($A e $B)"
curl -sN "$A/rooms/$ROOM/events" > "$TMP/a.log" & PID_A=$!
curl -sN "$B/rooms/$ROOM/events" > "$TMP/b.log" & PID_B=$!
sleep 1

echo "== Enviando 3 mensagens por $A"
for i in 1 2 3; do
  curl -s -X POST "$A/rooms/$ROOM/messages" -H "$JSON" -H "Idempotency-Key: demo-$i" \
       -d "{\"name\":\"alice\",\"text\":\"mensagem $i\"}"; echo
done
sleep 1
check "conexão B recebeu as 3 mensagens" '[ "$(grep -c "^event: message" "$TMP/b.log")" -eq 3 ]'

echo "== Excluindo a mensagem 1"
curl -s -X DELETE "$A/rooms/$ROOM/messages/1"; echo
sleep 1
check "conexão B recebeu a exclusão" 'grep -q "^event: delete" "$TMP/b.log"'

echo "== Heartbeats de bob por $A"
for i in 1 2; do curl -s -X POST "$A/rooms/$ROOM/heartbeat" -H "$JSON" -d '{"name":"bob"}' > /dev/null; sleep 1; done
check "presença vista por $B" 'curl -s "$B/rooms/$ROOM/presence" | grep -q bob'

echo "== Parando heartbeats; aguardando evento offline (até 45s)"
for i in $(seq 45); do grep -q '"offline"' "$TMP/b.log" && break; sleep 1; done
check "conexão B recebeu bob offline" 'grep -q "\"offline\"" "$TMP/b.log"'

kill $PID_A $PID_B 2>/dev/null
echo "== Eventos recebidos pela conexão B:"
grep -v '^$' "$TMP/b.log"
rm -rf "$TMP"
