# Painel LAI · Dataprev

Painel dos pedidos de acesso à informação (Lei nº 12.527/2011) com dados abertos da CGU (FalaBR e Busca LAI),
e assistente de IA que redige minutas de resposta a partir do histórico de respostas da Dataprev (inclusive as que tiveram recurso, com o recurso indicado) e da legislação pertinente.

Elaborado por: pedro.tamer@dataprev.gov.br

## Páginas do app (Streamlit)

1. **Pedidos e respostas (IA)**: cole um pedido novo (até 8.000 caracteres; perguntas numeradas são conferidas uma a uma; com 16 ou mais, o pedido é respondido em blocos e juntado numa minuta só) e receba uma minuta de resposta ao cidadão, separada da fundamentação (uso interno) e das notas para o respondente, com as referências usadas ([H#] respostas anteriores, com link para a Busca LAI e os recursos que tiveram; [L#] legislação, com o motivo da seleção), avisos sobre citações legais que não conferem com as fontes, cópia do texto e exportação para Word. O aviso "A IA pode cometer erros" é obrigatório.
2. **FalaBR**: pedidos de todos os órgãos no ano corrente.
3. **A Dataprev na LAI**: série histórica da Dataprev (2012 em diante), recursos e lista de pedidos e respostas.
4. **Atualizar dados**: datas dos dados, botão "Atualizar agora" (dispara a rotina do GitHub; pede a senha) e o painel offline em arquivo único.

## Onde fica cada coisa

| Pasta / arquivo | O que é |
|---|---|
| `streamlit_app.py` | app Streamlit |
| `lai/ia.py` | busca BM25, montagem da consulta, chamada ao Bedrock, Word |
| `codigo/prompt_ia.md` | instruções da IA (as mesmas no app e no painel offline) |
| `codigo/temas_legislacao.json` | mapa tema do pedido → dispositivos legais pertinentes (LAI, Decreto 7.724, Enunciados da CGU…) |
| `tests/test_ia.py` | testes do assistente (sem chamar a IA): `python -m unittest discover -s tests` |
| **`legislacao/`** | **textos das normas consultadas pela IA (ver o README da pasta)** |
| `codigo/v2_anos/*.json`, `codigo/dados_ANO.json` | dados processados (atualizados pela rotina semanal) |
| `codigo/*.py`, `codigo/*_template.html` | pipeline de dados e geradores dos painéis HTML |
| `.github/workflows/atualizar-dados.yml` | atualização automática (segundas, 06:00) e manual |
| `docs/architecture.md` | arquitetura e decisões |

## Segredos (nunca no repositório)

No Streamlit Cloud: **App settings → Secrets** (modelo em `.streamlit/secrets.toml.example`):

```toml
BEDROCK_API_KEY = "..."   # chave da API do AWS Bedrock (endpoint compatível com OpenAI, sa-east-1, modelo zai.glm-5)
APP_PASSWORD = "..."      # senha que os respondentes digitam para usar a IA e o botão "Atualizar agora"
GITHUB_TOKEN = "..."      # opcional: libera o botão "Atualizar agora" (dispara a rotina de atualização)
```

Sem `BEDROCK_API_KEY` e `APP_PASSWORD`, as páginas de painel funcionam e a IA fica desligada.

**Como criar o `GITHUB_TOKEN`** (uma vez): no GitHub, *Settings → Developer settings → Personal access tokens →
Fine-grained tokens → Generate new token*. Em *Repository access* escolha **Only select repositories** e marque só
este repositório; em *Permissions → Repository permissions* dê **Actions: Read and write** (o resto fica em "No access").
O token só consegue disparar e consultar a rotina `atualizar-dados.yml`; ele não lê nem altera o código. Quando o
token vencer, gere outro e troque nos Secrets. Em outro ambiente, use variáveis de ambiente com os mesmos nomes.

## Rodar localmente

```bash
pip install -r requirements.txt
streamlit run streamlit_app.py
```

Na primeira abertura o app gera `codigo/dados_v2.json` e os HTMLs `painel_lai_*.html` (não versionados). Para gerá-los à mão: `python -m lai.preparar`.

## Ambiente corporativo

O app não depende do Streamlit Cloud: basta Python 3.12, `pip install -r requirements.txt`, as duas variáveis de ambiente e
`streamlit run streamlit_app.py --server.port 8501` atrás do proxy da Dataprev. A atualização semanal pode virar um agendamento local
que rode os mesmos comandos do workflow.
