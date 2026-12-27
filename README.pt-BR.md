# Laboratório de Incidentes com Redis

[English](README.md) · **Português (Brasil)**

[![Incident drills](https://github.com/GFaria0101/redis-incident-lab/actions/workflows/ci.yml/badge.svg)](https://github.com/GFaria0101/redis-incident-lab/actions/workflows/ci.yml)

**O container está rodando. A API responde HTTP 202. Por que nenhum pedido é processado?**

Um laboratório reproduzível de incidentes para um serviço fictício de pedidos. O Zabbix acompanha uma fila no Redis e o worker que a consome, detecta três falhas provocadas e envia cada alerta a um webhook. Tudo roda localmente com Docker. Sem código de empresa, dados de clientes ou serviços pagos.

| Incidente | O que quebra | O que o cliente vê | O que o Zabbix informa |
|---|---|---|---|
| `worker-hung` | O worker trava, mas o container continua de pé | HTTP 202 e depois silêncio | Worker parou de reportar · Fila de pedidos crescendo |
| `memory-leak` | Um serviço grava sessões sem TTL até encher o Redis | HTTP 507 em novos pedidos | Memória do Redis quase cheia · Pedidos recusados |
| `redis-down` | O Redis para | HTTP 503 em novos pedidos; a consulta de produtos continua | Redis fora do ar, e só isso |

No Zabbix, os nomes dos alertas estão em inglês.

```mermaid
flowchart LR
  T[Tráfego sintético] --> A[API de pedidos]
  A -- fila e cache --> R[(Redis)]
  R --> W[Worker]
  W -- heartbeat --> R
  Z[Zabbix server] -- /stats --> A
  G[Zabbix agent 2] -- plugin Redis --> R
  G -- verificações ativas --> Z
  Z --> D[(PostgreSQL)]
  U[Zabbix web] --> D
  Z -- webhook --> N[Receptor de alertas]
```

## Como executar

**Requisitos:** Docker com Compose e Python 3. Testado no Windows e no Linux. A primeira execução baixa as imagens.

```bash
python lab.py up
python lab.py verify
python lab.py down --volumes
```

O `up` gera senhas aleatórias no `.env` e configura o Zabbix pela API: template, host, triggers, webhook e dashboard. O `verify` provoca cada incidente e falha se faltar um alerta, se aparecer um alerta inesperado, se a recuperação não for detectada ou se um pedido aceito se perder.

### Passo a passo manual

1. Abra o Zabbix em <http://127.0.0.1:8081>. Entre como `Admin` com a senha do `.env` e abra **Dashboards → Redis Incident Lab**.
2. Rode `python lab.py break worker-hung` e veja a fila crescer. Os alertas chegam em <http://127.0.0.1:8083>.
3. Faça o diagnóstico com o [runbook](docs/runbook.md) antes de olhar a resposta.
4. Rode `python lab.py fix worker-hung` e veja a fila esvaziar.
5. Repita com `memory-leak` e `redis-down`.

![Painel do Zabbix após os três incidentes](docs/dashboard.jpg)

[Runbook](docs/runbook.md) · [Evidências da verificação](docs/verification.md) (em inglês)

## Decisões de projeto

- **Recusar em vez de perder.** O Redis usa `noeviction`. Uma política de remoção calaria o alerta de memória, mas o Redis poderia descartar a própria fila de pedidos.
- **Pedidos mudam de estado de forma atômica.** `aceitos = processados + na fila + em processamento` vale sempre, e o `verify` confere isso após cada incidente. A entrega é pelo menos uma vez: um pedido interrompido é processado de novo.
- **Heartbeat, não estado do container.** O worker reporta de dentro do próprio loop, então um processo travado é detectado mesmo quando o Docker o mostra em execução.
- **Alertar sobre a causa.** Dependências entre triggers mantêm "pedidos recusados" em silêncio enquanto "Redis fora do ar" está aberto. O `verify` espera o sintoma existir de fato antes de conferir que ele ficou em silêncio.
- **Limites diferentes para abrir e fechar.** Por exemplo, o alerta de memória abre em 85% e fecha em 70%, o que evita alertas repetidos perto do limite.
- **Monitorar também o monitoramento.** Uma versão inicial não detectou a queda do Redis: a busca pelo nome de um container parado levava de 4 a 8 segundos, as coletas estouravam o tempo limite e o Zabbix ficava sem dados em vez de receber zero. Agora essas buscas falham rápido, o agente usa verificações ativas com tempo limite maior e existe um alerta para falta de dados.

**Limites do laboratório:** um worker, um Redis sem replicação e sem senha, já que ele só é acessível dentro da rede Docker. As coletas ocorrem a cada 5 segundos para o exercício ser curto; em produção, os intervalos normalmente seriam maiores.

**Referências:** [Plugin Redis do Zabbix agent 2](https://www.zabbix.com/integrations/redis) · [Dependências entre triggers](https://www.zabbix.com/documentation/7.0/en/manual/config/triggers/dependencies) · [Remoção de chaves no Redis](https://redis.io/docs/latest/develop/reference/eviction/)
