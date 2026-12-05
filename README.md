# Chat em Tempo Real Distribuído

Chat com salas, mensagens em tempo real (SSE), exclusão e presença. Roda em várias réplicas Flask que compartilham um único Redis. Uma mensagem enviada a uma réplica chega aos clientes conectados em qualquer outra, via Redis Pub/Sub.

## Versões

| Componente | Versão |
|---|---|
| Python | 3.12 (imagem `python:3.12-slim`) |
| Flask | 3.1.0 |
| redis-py | 5.2.1 |
| Redis | 7.4 (imagem `redis:7.4`) |
| Docker | 29.10.1 (Docker Desktop, backend WSL 2) |
| Kubernetes | v1.31.0 (Minikube v1.39.0, driver docker) |

## Arquivos

| Arquivo | Conteúdo |
|---|---|
| `app.py` | Toda a aplicação: rotas, scripts Lua, SSE e varredura de presença |
| `static/index.html` | Interface web |
| `k8s.yaml` | ConfigMap, Deployments, Services e HPA |
| `test_chat.py` | Testes de API, idempotência e carga |
| `demo.sh` | Fluxo completo pela linha de comando |

## Rodando localmente (duas réplicas)

```bash
docker run -d --name redis -p 6379:6379 redis:7.4
pip install -r requirements.txt
PORT=5001 python app.py &
PORT=5002 python app.py &
```

Abra http://127.0.0.1:5001 e http://127.0.0.1:5002 em duas abas e entre na mesma sala.

Variáveis de ambiente: `REDIS_HOST` (padrão `localhost`), `HISTORY_SIZE` (padrão 100) e `PORT` (padrão 5000).

## Testes e demo

Com as réplicas rodando:

```bash
pip install pytest requests
pytest test_chat.py                       # BASE_URL padrão: http://127.0.0.1:5001
pytest test_chat.py -k load               # só o teste de carga
bash demo.sh http://127.0.0.1:5001 http://127.0.0.1:5002
```

O `demo.sh` faz o seguinte:
1. Cria uma sala.
2. Abre uma conexão SSE em cada réplica.
3. Envia mensagens pela réplica 1 e confere que chegaram pela réplica 2.
4. Exclui uma mensagem.
5. Envia heartbeats e espera o evento de offline, cerca de 30 a 35s.

## Kubernetes (Minikube)

```bash
minikube start --kubernetes-version=v1.31.0
minikube addons enable metrics-server
docker build -t chat:1.0 .
minikube image load chat:1.0
kubectl apply -f k8s.yaml
kubectl get pods,svc,hpa
minikube service chat --url          # URL da interface web
```

Para rodar o demo contra dois Pods diferentes:

```bash
kubectl get pods -l app=chat
kubectl port-forward pod/<pod-1> 5001:5000 &
kubectl port-forward pod/<pod-2> 5002:5000 &
bash demo.sh
```

**Por que Minikube:** roda localmente com um único comando e comporta várias réplicas. Também tem o `metrics-server` como addon, que o HPA precisa, e carrega a imagem local sem registry (`minikube image load`).

## Decisões de projeto

- **Chaves no Redis**
  - `rooms` (hash id→nome)
  - `room:{id}:seq` (contador)
  - `room:{id}:msgs` (ZSET com score = seq e membro = JSON da mensagem)
  - `room:{id}:presence` (ZSET com score = último heartbeat)
  - `idem:{id}:{key}` (idempotência, TTL de 24h)
  - Canal Pub/Sub `room:{id}`
- **Atomicidade no envio:** um script Lua faz numa única execução atômica o `INCR` da sequência, o `ZADD` no histórico, o corte para `HISTORY_SIZE`, o `PUBLISH` e a gravação da chave de idempotência. Lua foi escolhido em vez de MULTI/EXEC porque o script consegue usar o seq gerado dentro da própria operação.
- **Idempotência:** se a `Idempotency-Key` já existe, o script devolve a mensagem original com status 200, sem criar outra. Como o script é atômico, requisições concorrentes com a mesma chave também geram uma única mensagem.
- **Exclusão:** é lógica (tombstone). Outro script Lua regrava a mensagem com `deleted: true` na mesma posição e publica o evento `delete`.
- **SSE:**
  - Cada conexão assina o canal da sala **antes** de ler o histórico, então nenhum evento se perde entre o replay e o ao vivo.
  - O ponto de partida vem de `Last-Event-ID` ou `after_seq`. O servidor reenvia as mensagens posteriores e os tombstones anteriores, para que a exclusão também entre no replay.
  - Só eventos `message` levam `id:`. Assim o `Last-Event-ID` do navegador sempre indica a última mensagem recebida. `delete` e `presence` vão sem id, porque aplicá-los de novo não muda nada.
- **Presença:** o cliente envia um heartbeat a cada 10s. Cada réplica roda uma varredura a cada 5s que remove com `ZREM` quem está sem heartbeat há mais de 30s. Só a réplica cujo `ZREM` retornou 1 publica o "offline", então não há notificação duplicada nem lock distribuído.
- **Redis como ponto único de falha:** não há réplica nem Sentinel. Se o Redis cair:
  - as requisições retornam 500 e a readiness probe (`/health`) tira os Pods do Service;
  - as conexões SSE caem e o navegador reconecta sozinho;
  - como não há volume persistente, salas e mensagens se perdem quando o Pod do Redis é recriado.

### Fora do escopo

Estes itens das "Sugestões" do enunciado não foram implementados, para manter o código mínimo:
- checagem de autoria na exclusão;
- erro 422 quando uma chave de idempotência chega com corpo diferente;
- Redis com Sentinel.
