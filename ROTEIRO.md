# Roteiro da apresentação

Todos os comandos são para o **PowerShell**, no Windows.

## Parte 1: instalação (só na primeira vez, num computador novo)

1. **Docker Desktop**: baixe em https://www.docker.com/products/docker-desktop/ e instale com:
   - **Per-user installation**
   - backend **WSL 2**

   Se o instalador reclamar de "Virtual Machine Platform", abra um PowerShell **como administrador**, rode o comando abaixo, reinicie o computador e instale o Docker Desktop de novo:

   ```powershell
   wsl --install
   ```

2. **Minikube, Git e Python**:

   ```powershell
   winget install Kubernetes.minikube
   ```

   ```powershell
   winget install Git.Git
   ```

   ```powershell
   winget install Python.Python.3.12
   ```

   O `kubectl` já vem com o Docker Desktop. Depois de instalar, **feche e abra o PowerShell** para ele enxergar os programas novos.

3. **Bibliotecas dos testes**:

   ```powershell
   py -m pip install pytest requests
   ```

4. **Baixar o projeto**:

   ```powershell
   git clone https://github.com/AraujoStreicher/distributed-real-time-chat.git
   ```

   ```powershell
   cd distributed-real-time-chat
   ```

5. **Criar o cluster pela primeira vez**: abra o Docker Desktop e espere ele iniciar. Depois:

   ```powershell
   minikube start --driver=docker --kubernetes-version=v1.31.0
   ```

   ```powershell
   minikube addons enable metrics-server
   ```

Pronto. A partir daqui é sempre a Parte 2.

## Parte 2: roteiro da apresentação

Antes de tudo: abra o Docker Desktop e um PowerShell na pasta do projeto.

### 1. Subir o cluster

```powershell
minikube start
```

"O Minikube é um cluster Kubernetes local, rodando sobre o Docker." Leva cerca de 1 minuto; se puder, rode antes de começar.

### 2. Construir a imagem

```powershell
docker build -t chat:1.0 .
```

"O Dockerfile empacota Python 3.12, Flask e o código numa imagem."

### 3. Carregar a imagem no cluster

```powershell
minikube image load chat:1.0
```

"Por isso o `imagePullPolicy: Never`: a imagem vem da máquina local, não de um registry."

### 4. Aplicar os manifestos

```powershell
kubectl apply -f k8s.yaml
```

Se os recursos já existirem, aparece `unchanged`. É normal.

### 5. Mostrar o que está rodando

```powershell
kubectl get pods,svc,hpa
```

- 2 Pods `chat-...` e 1 Pod `redis-...`: o Redis tem Pod próprio, não é sidecar.
- Service `chat` (NodePort) é a entrada dos clientes; Service `redis` é o nome pelo qual o Flask acha o Redis.
- HPA `cpu: X%/50%`, de 2 a 5 réplicas. Logo após o `start` pode mostrar `<unknown>` por 1 ou 2 minutos.

Opcional, para mostrar o ConfigMap:

```powershell
kubectl get configmap chat-config -o yaml
```

### 6. Ligar uma porta para cada Pod

```powershell
kubectl get pods -l app=chat
```

Em **dois terminais separados** (eles ficam rodando), trocando pelos nomes dos Pods:

```powershell
kubectl port-forward pod/<pod-1> 5001:5000
```

```powershell
kubectl port-forward pod/<pod-2> 5002:5000
```

"A 5001 vai para um Pod e a 5002 para o outro: cada lado numa réplica diferente."

### 7. Demonstração no navegador

- Aba 1: http://127.0.0.1:5001, nome "carla". Criar uma sala e entrar.
- Aba 2: http://127.0.0.1:5002, nome "bruno". Entrar na mesma sala.

Mostrar:
1. Carla envia, e aparece na hora para o Bruno (Pub/Sub + SSE entre réplicas).
2. "Online" mostra os dois.
3. Bruno apaga com o "x", e fica "(apagada)" nas duas abas.
4. Fechar a aba da Carla: em 30 a 35s ela sai da lista do Bruno (explicar o `ZREM` enquanto espera).

### 8. Testes automáticos

```powershell
py -m pytest test_chat.py -v
```

8 testes passando. Destacar:
- `test_load_no_gaps_no_duplicates`: 200 envios paralelos, seqs de 101 a 200, sem buraco nem repetição.
- `test_idempotency_concurrent`: 10 envios simultâneos com a mesma chave, só um cria.

### 9. Script de demonstração

```powershell
& "C:\Program Files\Git\bin\bash.exe" demo.sh
```

Avisar antes que a última etapa espera uns 35s. No fim: quatro `OK` e os eventos recebidos pela conexão B (`id:`, `event:`, `data:`).

Não use só `bash demo.sh` no PowerShell: esse `bash` é o do WSL, que pode não alcançar os port-forwards.

### 10. Opcional: autocura do Kubernetes

```powershell
kubectl delete pod <pod-2>
```

```powershell
kubectl get pods
```

Aparece um Pod novo no lugar. O port-forward da 5002 cai junto, por isso fica por último.

### 11. Encerrar

```powershell
minikube stop
```
