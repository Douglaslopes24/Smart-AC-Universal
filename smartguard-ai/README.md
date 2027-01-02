# SmartGuard AI

Sistema local de videomonitoramento com inteligência artificial. Transforma câmeras IP, DVRs e NVRs comuns em um sistema que grava 24 horas, detecta pessoas e veículos, analisa comportamento, identifica riscos ambientais e avisa por Telegram, WhatsApp e Home Assistant.

Tudo roda em um computador seu. Nenhuma imagem sai da rede local, a não ser as que você escolher enviar nos alertas.

> **Este projeto está em construção, por fases.** O que já funciona, o que foi testado e o que falta está em [docs/ROADMAP.md](docs/ROADMAP.md). Nada aparece como pronto antes de ter sido testado.

## Começar

Precisa de um computador com Ubuntu Server 22.04 ou 24.04 e Docker. O passo a passo está em [docs/INSTALL.md](docs/INSTALL.md).

```bash
cd smartguard-ai
cp .env.example .env     # preencha as chaves indicadas no arquivo
docker compose up -d --build
docker compose exec api python -m backend.cli setup-code
```

Abra `https://IP-DO-SERVIDOR` e digite o código exibido. O navegador vai avisar que o certificado é desconhecido: ele foi criado por este servidor e o tráfego é criptografado.

## Documentos

| Documento | Conteúdo |
|---|---|
| [ARCHITECTURE.md](docs/ARCHITECTURE.md) | Módulos, serviços, banco, segurança e o motivo de cada escolha |
| [ROADMAP.md](docs/ROADMAP.md) | Fases, estado de cada item e prova dos testes |
| [INSTALL.md](docs/INSTALL.md) | Requisitos, instalação, recuperação de acesso e problemas comuns |

## Desenvolvimento

```bash
# Backend: precisa de Python 3.12 e Docker (os testes sobem PostgreSQL e Redis de verdade)
uv sync --extra vision && uv run pytest && uv run ruff check .

# Painel
cd frontend && npm ci && npm test && npm run build

# Ponta a ponta, contra uma instalação de testes em funcionamento
SMARTGUARD_URL=https://localhost SETUP_CODE=XXXX-XXXX-XXXX node --test "tests/e2e/*.test.cjs"
SMARTGUARD_URL=https://localhost tests/recovery.sh
```

## Limites que este sistema respeita

- Uma pessoa rastreada recebe um número temporário. Ele não é uma identidade e não existe reconhecimento facial.
- Para notar quem passa várias vezes, o sistema compara as cores da roupa por até duas horas. Isso não vai para o banco nem para a tela, e o aviso diz que pode não ser a mesma pessoa.
- O sistema separa **detecção** (algo foi visto), **suspeita** (um comportamento foi medido) e **confirmação** (o fato se manteve por tempo suficiente). Presença ou aparência, sozinhas, nunca viram acusação.
- Cada nota de risco vem com a conta, linha por linha. Quem conclui se algo aconteceu de verdade é sempre uma pessoa.
- A detecção visual de fogo e fumaça **não substitui** detectores certificados.
