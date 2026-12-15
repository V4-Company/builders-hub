---
name: outra-gpu-kaggle
description: Usa a GPU gratuita do Kaggle (2x NVIDIA T4) como acelerador para tarefas de IA em lote que o PC sem placa de vídeo faz devagar ou não faz — transcrever horas de áudio/vídeo, rodar modelo de IA aberto em lote, processar dataset grande. Sobe a entrada como dataset privado, roda a receita na GPU pela CLI oficial e traz o resultado de volta, sem abrir o navegador. Use sempre que o usuário falar em "rodar no Kaggle", "usar a GPU do Google", "máquina grátis", ou pedir algo pesado de IA em volume (transcrever muitas aulas/vídeos, analisar centenas de avaliações com IA aberta, gerar em lote) que no PC levaria horas. Não use para editar/renderizar vídeo, scraping, hospedar n8n/bot/servidor ou dado pessoal de cliente — a política do Kaggle proíbe ou o risco não compensa.
area: outra
author: esdras-onlaine
version: 1.0.0
---

# GPU do Kaggle como acelerador

Notebook de trabalho comum não tem placa de vídeo dedicada. O Kaggle dá de graça uma
máquina com GPU (2x T4) por sessão de até ~9h, com cota de ~30h de GPU por semana. Esta skill
manda uma tarefa pra lá e traz o resultado, por linha de comando.

> **Status (15/12/2026): validada de ponta a ponta.** Transcrição real rodou na GPU (Tesla T4),
> texto 99,2% igual ao da skill local (diferenças só de "para/pra", "estava/tava").

## Três regras antes de qualquer envio

1. **Só IA e ciência de dados.** A política de uso do Kaggle (kaggle.com/aup) proíbe
   "activity unrelated to ML data science", "server farming", mineração e crawling excessivo.
   Por isso ficam de fora: render/edição de vídeo (Remotion, ffmpeg, reels), scraping
   (Maps, sites), hospedar n8n/bot/IA de atendimento, "usar como PC remoto". Quebrar isso
   arrisca banir a conta.
2. **Dado de terceiro não sobe sem decisão explícita do usuário.** Gravação de call,
   conversa de WhatsApp de cliente, planilha com nome/telefone de lead: são dados pessoais
   (LGPD, e a AUP proíbe violar privacidade de outros). Material público ou do próprio
   usuário (aula do YouTube, reel de referência, criativo já veiculado) pode. Na dúvida,
   pergunte e rode local. O script recusa rodar sem `--dados-liberados`, justamente pra
   forçar essa checagem; só passe a flag depois dela.
3. **Acelerador, nunca dependência.** É grátis, tem cota e pode ser cortado. Toda receita
   tem equivalente local (ex.: transcrição → skill `outra-transcrever-audio`). Nenhuma
   entrega de cliente pode depender do Kaggle estar no ar.

## Quando compensa (medido em 15/12/2026, mesmo áudio de 20 min)

| | Notebook i5 sem GPU (CPU, int8) | Kaggle (T4, float16) |
|---|---|---|
| Ponta a ponta | **10,6 min** | **3,4 min** |
| Só a transcrição | ~10,5 min (1,9x tempo real) | **37 s (32x tempo real)** |
| Custo fixo | carregar modelo | ~2,8 min: subir arquivo (~1 MB/s), ligar máquina, instalar (7 s), carregar modelo (15 s) |

- O custo fixo do Kaggle (~3 min) é o que um notebook sem GPU leva pra transcrever ~5 min de áudio.
  **Até ~5 min → local. Acima disso, ou em lote → Kaggle.**
- Estimativa (não medida): 2h de aula ≈ 1h no notebook contra ~7 min no Kaggle.
- O upload é o gargalo: **mande áudio, não vídeo** (extraia com
  `ffmpeg -i video.mp4 -vn -c:a aac -b:a 64k audio.m4a`; um vídeo de 1 GB levaria ~17 min só pra subir).
- Cada execução gasta ~3–4 min da cota semanal de GPU (~30h): sobra muito.

## Setup (uma vez)

1. Conta em kaggle.com com **celular verificado** (sem isso não há GPU nem internet no notebook).
2. Autenticar, um dos dois:
   - `python -m kaggle auth login` (login no navegador, recomendado: sem token em arquivo), ou
   - token em kaggle.com/settings/api → "Generate New Token" → `KAGGLE_API_TOKEN=...` no `~/.env`.
3. `KAGGLE_USERNAME=<usuario>` no `~/.env` (o script monta os ids com ele).
4. CLI: `python -m pip install --user kaggle` (testado com 2.2.5).
5. Conferir: `python <skill>/scripts/kaggle_gpu.py checar`.

Credencial é pessoal: vai no `~/.env`, nunca no `.env` de cliente nem no repositório.

## Uso

```bash
S=.claude/skills/outra-gpu-kaggle/scripts/kaggle_gpu.py
PYTHONUTF8=1 python -u "$S" rodar --receita transcricao \
  --entrada "/c/caminho/aulas" --saida "/c/caminho/aulas-transcritas" \
  --dados-liberados --idioma pt
```

Etapas que ele imprime: [1/5] sobe a entrada como **dataset privado novo** → [2/5] espera
ficar pronto → [3/5] envia a receita com GPU e internet ligadas → [4/5] acompanha o status
a cada 30 s → [5/5] baixa saída e log, e **apaga o dataset de entrada** (use
`--manter-entrada` pra reaproveitar). No fim mostra `tempos.json` (instalação, carga do
modelo, tempo por arquivo e quantas vezes o tempo real).

Rode em segundo plano quando o lote for grande; avise o usuário que a máquina leva alguns
minutos só pra ligar.

## Receitas

Ficam em `scripts/receitas/<nome>.py` e rodam **dentro** do Kaggle: leem de `/kaggle/input`
e gravam em `/kaggle/working` (tudo que estiver lá volta pro PC).

| Receita | O que faz | Equivalente local |
|---|---|---|
| `transcricao` | Whisper large-v3-turbo em GPU (float16), mesmos parâmetros da skill local; um `.txt` com timestamp por arquivo | `outra-transcrever-audio` |

Receita nova: copie o padrão da `transcricao` (instala dependência com pip, acha a entrada
por glob recursivo em `/kaggle/input` porque o caminho de montagem do dataset muda,
grava `tempos.json`). Próxima candidata: LLM aberto em lote (classificar leads, ler avaliações).

## Armadilhas da CLI (2.2.5, Windows), já tratadas no script

- Upload com **caminho absoluto** do Windows falha montando um cache inválido e mesmo assim
  devolve código 0. O script roda cada comando de dentro da pasta, com `-p .`.
- Vários erros saem com código 0; o script lê o texto da resposta também.
- `datasets status` devolve texto de ajuda com a palavra "already" quando dá erro: comparar
  a resposta exata `ready`, nunca "contém ready".
- Logo após o push, `kernels status` responde 404 por alguns segundos; é "ainda não existe".
- Se algo falhar no meio, o dataset de entrada é apagado mesmo assim (bloco `finally`).
- Na receita: a imagem do Kaggle (dez/2026) não traz `libcublas.so.12`, que o ctranslate2 do
  faster-whisper exige. A receita instala `nvidia-cublas-cu12` + `nvidia-cudnn-cu12==9.*` e
  pré-carrega com `ctypes` (RTLD_GLOBAL). Sem isso o erro só aparece na primeira inferência.

## Se der errado

- **Autenticação falhou** → `python -m kaggle auth login` de novo, ou confira o token no `~/.env`.
- **Kernel com erro** → o log vem na pasta de saída (`*.log`); leia antes de reenviar.
- **`Failed to resolve 'pypi.org'` no log** → o notebook está sem internet = celular não
  verificado (kaggle.com/settings → Phone Verification). Sem isso também não há GPU.
- **"Your account is too new to run notebooks"** → conta recém-criada; espere e tente de novo.
- **Cota acabou** → roda local. É exatamente pra isso que existe a regra 3.
- **Dataset não apagou** → o script avisa; apague em kaggle.com/datasets (privado, mas ocupa cota).
