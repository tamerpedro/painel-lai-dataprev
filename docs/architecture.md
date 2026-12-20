# Painel LAI · Dataprev — Arquitetura

> Gerado em 2026-12-14, atualizado em 2026-12-20 | Momento: **validate**: ferramenta interna em uso por uma equipe pequena de respondentes, com evolução incremental

## Resumo

O painel continua sendo **um único arquivo HTML estático**, agora hospedado provisoriamente no **GitHub Pages**. São todos dados abertos da CGU, processados em Python e atualizáveis no navegador. A V3 traz quatro mudanças:

1. **Cabeçalho global**: "Atualizar dados" e "Salvar painel atualizado" passam para o cabeçalho e valem para todas as abas.
2. **Abas novas**: na ordem **Pedidos e respostas (IA)**, **FalaBR** e **A Dataprev na LAI**, sem ano fixo no nome.
3. **Assistente de IA**: redige minutas de resposta a novos pedidos LAI, com base na legislação pertinente e nas respostas antigas (com ou sem recurso; ver ADR-015 a ADR-017), citando as fontes.
4. **Saída da sugestão**: botões "Copiar texto" e "Exportar para Word", e um aviso obrigatório de revisão humana antes de gerar.

**A IA roda direto do navegador.** Testei em 2026-12-14: o endpoint do Bedrock (`bedrock-mantle.sa-east-1.api.aws/v1`) aceita chamadas do navegador. Por isso não é preciso servidor nem Lambda. A chave **não fica no HTML nem no GitHub**. Cada respondente cola a sua na primeira vez que usa, e ela fica só no navegador dessa pessoa. Nada é armazenado em servidor.

## Pontuação de alinhamento (situação atual)

```
📊 Alinhamento da arquitetura — momento validate

  ✅ HTML único, estático                — adequado: zero custo, compartilhável, pronto para o Pages
  ✅ Processamento Python + cache local  — adequado: roda sob demanda, sem pipeline
  ✅ Atualização no navegador (ZIP/CSV)  — adequado: confere 100% com o Python
  ✅ Bedrock aceita chamadas do browser  — permite IA sem servidor
  ⚠️  Casca unificada (abas + iframes)    — funciona, mas só existe como arquivo final:
                                            não há gerador nem modelo no código
  ⚠️  Atualizar/Salvar em cada painel     — duplicado; salvar um painel não salva o arquivo unificado
  ⚠️  Ano fixo em textos ("2026")         — vai ficar errado em janeiro de 2027
  ❌ Chave de IA no HTML ou no repositório — inaceitável: o Pages é público

  Alinhamento: 75% — base sólida; falta trazer a casca para o código, tirar o ano fixo e isolar a chave
```

## Diagrama (ASCII)

```
 GitHub Pages (estático, público, só dados abertos)
          │  baixa o painel_lai_unificado.html
          ▼
 Navegador do respondente
 ┌──────────────────────────────────────────────────────────────────────────┐
 │ Cabeçalho (casca): logo · tema · [Atualizar dados ▾ ZIPs] · [Salvar]    │
 │ Abas: 1 Pedidos e respostas (IA) | 2 FalaBR {ano} | 3 A Dataprev na LAI │
 │        │ postMessage (arquivos, salvar, modo)            │              │
 │ ┌──────▼──────────────────────────────┐   ┌──────────────▼───────────┐  │
 │ │ iframe V2 (Dataprev)                │   │ iframe V1 (FalaBR)       │  │
 │ │  modo "respostas" (aba 1)           │   │  ano = o dos dados       │  │
 │ │   ☐ "A IA pode cometer erros…"      │   └──────────────────────────┘  │
 │ │   RAG local (BM25):                 │                                 │
 │ │    • histórico (+ info de recurso)  │   localStorage: chave da IA     │
 │ │    • legislação (TXT/MD em artigos) │   (só neste navegador; nunca    │
 │ │   [Copiar] [Word .docx]             │    entra no HTML salvo)         │
 │ │  modo "painel" (aba 3)              │                                 │
 │ └──────┬──────────────────────────────┘                                 │
 └────────┼─────────────────────────────────────────────────────────────────┘
          │ HTTPS direto (CORS liberado): pedido + trechos + chave do usuário
          ▼
 AWS Bedrock sa-east-1 · API compatível com OpenAI · modelo zai.glm-5
```

## Diagrama (Mermaid)

```mermaid
flowchart TB
  Pages["GitHub Pages<br/>(estático, dados abertos)"] --> Casca
  subgraph Browser["Navegador do respondente"]
    Casca["Casca: cabeçalho + abas<br/>Atualizar dados / Salvar"]
    V2["iframe V2 Dataprev<br/>modo respostas (aba 1) + modo painel (aba 3)"]
    V1["iframe V1 FalaBR (ano dos dados)"]
    RAG["RAG local (BM25)<br/>histórico + legislação por tema"]
    Key[("localStorage<br/>chave da IA")]
    Out["Copiar texto / Word .docx"]
    Casca -- postMessage --> V2
    Casca -- postMessage --> V1
    V2 --> RAG
    V2 --> Out
    Key -.-> V2
  end
  RAG -- "HTTPS direto: pedido + trechos" --> B["AWS Bedrock sa-east-1<br/>API OpenAI · zai.glm-5"]
  CGU["Dados abertos CGU"] -. ZIPs .-> Casca
  Py["Python: processar_v2.py · gerar_unificado.py"] -. gera .-> Pages
```

## Use Agora

### Streamlit (Community Cloud agora; ambiente corporativo depois) — ADR-012
- **Papel:** aplicação `streamlit_app.py` com 4 páginas: "Pedidos e respostas (IA)" (IA no servidor), "FalaBR" e "A Dataprev na LAI" (os painéis HTML gerados, embutidos), "Atualizar dados".
- **Por que agora:** pedido do usuário. A chave da IA passa a ficar só no servidor (`st.secrets`), e os respondentes não precisam mais ter uma chave própria.
- **Quando trocar:** mais de 50 usuários simultâneos, ou exigência de login corporativo (SSO). Nesse caso, publicar o mesmo app no ambiente corporativo atrás do proxy de autenticação.

### Senha de acesso à IA (`APP_PASSWORD` em `st.secrets`) e limite por sessão
- **Papel:** sem a senha, as páginas de painel funcionam, mas a IA não. Há um limite de 30 gerações por hora em cada sessão.
- **Por que agora:** o app no Community Cloud é público e a chave no servidor seria gasta por qualquer visitante.
- **Quando trocar:** quando houver SSO corporativo.

### Atualização dos dados por GitHub Actions (semanal + manual) — ADR-013
- **Papel:** `.github/workflows/atualizar-dados.yml` baixa os arquivos da CGU do ano corrente (e do anterior em janeiro e fevereiro), roda o pipeline Python, regenera os HTMLs e faz o commit. O Streamlit Cloud reimplanta sozinho a cada push.
- **Por que agora:** o disco do Streamlit Cloud é efêmero, então um upload na página se perderia no próximo reinício.
- **Quando trocar:** no ambiente corporativo, trocar por um agendamento local (cron) que rode o mesmo script.
- **Atualizar agora pelo app (ADR-014):** o botão da aba "Atualizar dados" dispara a mesma rotina pela API do GitHub, com o segredo `GITHUB_TOKEN` (token fine-grained só deste repositório, permissão Actions: Read and write) e atrás da senha `APP_PASSWORD`. Quem atualiza não precisa de conta no GitHub. O app compara a data dos arquivos de entrada e refaz os painéis e a base da IA quando o commit novo chega.


### HTML único gerado por Python (manter)
- **Papel:** painel, dados e atualização no navegador, num só arquivo.
- **Por que agora:** equipe de 1 pessoa, menos de 1 mil usuários, dados públicos, nenhum custo.
- **Quando trocar:** quando o arquivo passar de 25 MB, ou quando abrir passar de 5 s num notebook padrão da Dataprev.

### GitHub Pages (provisório)
- **Papel:** um endereço fixo para o painel. O repositório guarda o código e os HTMLs gerados.
- **Por que agora:** é grátis, os dados são abertos e não há nenhum segredo no repositório.
- **Quando trocar:** quando a Dataprev definir a hospedagem oficial (intranet ou bucket S3 com CloudFront). Basta copiar o mesmo HTML.

### Casca unificada gerada por código (`codigo/casca_template.html` + `codigo/gerar_unificado.py`)
- **Papel:** cabeçalho, abas e os botões globais "Atualizar dados" e "Salvar painel atualizado".
- **Por que agora:** hoje a casca só existe como arquivo pronto. Sem gerador, cada ajuste é edição manual de 8 MB.
- **Quando trocar:** se passar de 4 abas, ou se as abas precisarem compartilhar estado além de arquivos, tema e modo.

### Protocolo `postMessage` entre a casca e os painéis
- **Papel:** a casca envia `{tipo:'atualizar', arquivos:[File]}`, `{tipo:'exportar'}` e `{tipo:'modo', modo}`. O painel responde com `{tipo:'progresso'}`, `{tipo:'atualizado', ano, ref}` e `{tipo:'html', html}`.
- **Por que agora:** já é o mecanismo usado para tema e altura, e funciona em `file://` e no Pages.
- **Quando trocar:** junto com os iframes.

### Abas: "Pedidos e respostas (IA)", "FalaBR", "A Dataprev na LAI"
- **Papel:** a aba 1 é a V2 em modo respostas (busca de pedidos + IA). A aba 2 é a V1. A aba 3 é a V2 em modo painel.
- **Por que agora:** é a ordem pedida, e reaproveitar a V2 evita duplicar os 5 MB de textos.
- **Quando trocar:** se a aba 1 precisar de dados que não existem na V2.

### Ano sempre vindo dos dados, nunca fixo no texto
- **Papel:** títulos, abas, nomes de arquivo e links de download usam o ano dos dados carregados (V1) ou o intervalo `D.anos` (V2). Os scripts Python usam o ano corrente como padrão.
- **Por que agora:** já estamos em dezembro de 2026, e em janeiro os textos fixos ficariam errados.
- **Quando trocar:** não se aplica, é regra permanente.

### IA chamada direto do navegador, com a chave de cada respondente
- **Papel:** um diálogo "Configurar IA" recebe a chave. O endpoint (`https://bedrock-mantle.sa-east-1.api.aws/v1`) e o modelo (`zai.glm-5`) ficam fixos no código. Uma opção "Lembrar neste computador" guarda a chave em `localStorage`; sem ela, a chave fica só em `sessionStorage`. Há um botão para apagar a chave.
- **Por que agora:** o endpoint aceita chamadas do navegador (CORS confirmado). Não é preciso servidor e nada é armazenado fora do computador do usuário.
- **Quando trocar:** passar para um proxy (Lambda, ver "Adicionar Depois") quando a chave precisar ser usada por quem não pode recebê-la, ou quando houver mais de 30 usuários.

### RAG local com BM25, no navegador
- **Papel:** gera até 8 candidatos do histórico (pedidos com decisão e com resposta publicada, com ou sem recurso) e até 8 trechos de legislação escolhidos pelo mapa temático e pelos precedentes (ADR-016).
- **Por que agora:** são cerca de 2.700 pedidos mais algumas normas, então a busca roda em milissegundos sem banco vetorial. Texto jurídico favorece a busca por palavras.
- **Quando trocar:** adicionar embeddings quando, num conjunto de 30 pedidos de teste, menos de 60% das referências forem marcadas como pertinentes.

### Legislação como TXT/Markdown dividida em artigos
- **Papel:** os arquivos ficam em `codigo/legislacao/`. O gerador divide o texto por "Art. N" (ou por seção do Markdown) e embute tudo no HTML.
- **Por que agora:** o formato já é texto puro, e a citação por artigo é o que o respondente precisa.
- **Quando trocar:** quando a legislação passar de 2 MB de texto. Nesse caso, carregar sob demanda.

### Aviso obrigatório, copiar e exportar para Word
- **Papel:**
  - O botão "Gerar sugestão" só é liberado depois de marcar a caixa: "Estou ciente de que a IA pode cometer erros e de que sou responsável pela revisão e pela versão final da resposta."
  - A sugestão pode ser copiada (texto + referências) ou exportada como `.docx`, com o pedido, a sugestão, as referências e o aviso de rascunho gerado com IA.
  - O `.docx` é montado no navegador por um gerador ZIP mínimo, sem biblioteca externa.
- **Por que agora:** é o pedido do usuário. O painel precisa funcionar offline e num arquivo só, por isso não pode depender de CDN.
- **Quando trocar:** quando for preciso formatação rica, como tabelas ou estilos do modelo da Dataprev. Aí vale embutir um `.dotx` de modelo.

## Adicionar Depois

- **Proxy Lambda em sa-east-1 com a chave no Secrets Manager**: adicionar quando a chave tiver de ser usada por quem não pode recebê-la, quando houver mais de 30 usuários, ou se a AWS fechar o CORS. Não agora porque a chamada direta funciona e não exige servidor.
- **Respostas em streaming (SSE)**: adicionar quando a mediana do tempo de resposta passar de 10 s. Não agora porque uma chamada simples é mais fácil de depurar.
- ~~Atualização automática com GitHub Actions~~: adotada no ADR-013.
- **Embeddings (Titan ou Cohere no Bedrock)**: adicionar pelo critério de 60% de pertinência. Não agora porque o BM25 ainda não foi medido.
- **Cognito (login individual)**: adicionar junto com o proxy, se houver exigência de auditoria por pessoa.

## Não Usar Agora

- **Chave da IA no HTML, no JavaScript, no repositório ou no HTML salvo.** O Pages é público: qualquer visitante extrairia a chave e gastaria a conta. Reconsiderar: **nunca**.
- ~~Streamlit ou servidor para o painel.~~ Revisto em 2026-12-14 (ADR-012): o usuário pediu Streamlit para tirar a chave do navegador. Os painéis HTML continuam sendo gerados e são embutidos no app.
- **Banco vetorial, LangChain ou LlamaIndex.** São cerca de 3 mil documentos e o BM25 resolve. Reconsiderar com mais de 100 mil documentos.
- **Bibliotecas externas via CDN (docx.js e similares).** Quebrariam o uso offline e o "arquivo único". Reconsiderar se o painel deixar de ser arquivo único.
- **Vários provedores de IA.** Um endpoint e um modelo bastam. Reconsiderar se o `zai.glm-5` falhar no conjunto de teste.

## Registros de Decisão (ADR)

### ADR-001: A chave da IA fica num proxy Lambda, nunca no cliente
- **Escolha:** Lambda com Function URL em sa-east-1. A chave fica no Secrets Manager, e o navegador envia só um código de acesso da equipe.
- **Por quê:** o arquivo e o Pages são públicos por natureza. Um proxy na mesma conta e região do Bedrock mantém o dado no Brasil e não exige servidor.
- **Custo da escolha:** depende de uma conta AWS e de alguém com permissão para publicar o Lambda. O código de acesso compartilhado não identifica quem usou.
- **Revisar quando:** houver mais de 30 usuários ou exigência de auditoria por pessoa (passar para Cognito).

### ADR-002: O prompt é montado no servidor, não no navegador
- **Escolha:** o navegador envia `{pedido, historico:[{id,prot,data,resumo,resposta}], legislacao:[{norma,artigo,texto}]}`. O Lambda aplica instruções fixas e limites: pedido até 4 mil caracteres, entrada total até 60 mil, saída até 2 mil tokens.
- **Por quê:** impede que o proxy vire uma "IA livre" paga pela Dataprev para quem tiver o código.
- **Custo da escolha:** mudar o prompt exige publicar o Lambda de novo.
- **Revisar quando:** for preciso testar variações de prompt com frequência (versionar o prompt num arquivo do Lambda).

### ADR-003: O histórico usado pela IA exclui todo pedido que gerou recurso (substituída pela ADR-015)
- **Escolha:** um pedido entra na base só se não tiver nenhum recurso no FalaBR (contagem de recursos igual a zero, de qualquer ano e instância), se tiver decisão, e se tiver o texto da resposta publicado.
- **Por quê:** é a regra pedida. Uma resposta que gerou recurso é um sinal de resposta insatisfatória.
- **Custo da escolha:** perde respostas boas que geraram recurso indeferido por falta de mérito. Pedidos muito recentes podem ainda vir a ter recurso.
- **Revisar quando:** os respondentes pedirem para manter as respostas cujo recurso foi indeferido. Pedidos com menos de 30 dias também podem ser excluídos, se aparecerem casos.

### ADR-004: As referências são validadas no cliente
- **Escolha:** cada trecho recebe uma etiqueta (`[H1]` a `[H8]` para o histórico, `[L1]` a `[L6]` para a legislação). A IA é instruída a citar só essas etiquetas. O painel mostra a lista de referências **a partir dos trechos enviados**, com protocolo, data e link para a Busca LAI, e marca quais delas a IA citou.
- **Por quê:** evita referência inventada, porque só aparece o que de fato foi enviado.
- **Custo da escolha:** se a IA não usar as etiquetas, a resposta aparece sem marcação de citação. O painel avisa quando isso acontece.
- **Revisar quando:** o modelo tiver suporte confiável a saída estruturada (JSON). Aí as citações podem vir em JSON.

### ADR-005: A casca vira código-fonte e a aba 1 reaproveita o iframe V2
- **Escolha:** extrair a casca do arquivo atual para `codigo/casca_template.html`, gerada por `gerar_unificado.py` a partir dos HTMLs da V1 e da V2. A aba 1 é a V2 em `modo=respostas`.
- **Por quê:** acaba com a edição manual de um arquivo de 8 MB e evita duplicar 5 MB de textos.
- **Custo da escolha:** as abas 1 e 2 compartilham um mesmo iframe. Trocar de aba troca o modo, não a página.
- **Revisar quando:** as abas precisarem ficar abertas lado a lado ou guardar estados independentes.

### ADR-006: Atualizar e salvar centralizados na casca
- **Escolha:** um único seletor de ZIPs no cabeçalho. A casca envia cada arquivo aos painéis que o aceitam: Pedidos do ano para a V2 e, se for 2026, também para a V1; Recursos e Busca LAI só para a V2. "Salvar painel atualizado" pede o HTML de cada painel carregado e grava o **arquivo unificado inteiro**. Os painéis que não foram abertos mantêm a fonte original.
- **Por quê:** é o pedido 1 do usuário, e hoje salvar uma aba gera só aquele painel, sem a casca.
- **Custo da escolha:** o fluxo de mensagens entre a casca e os painéis fica mais complexo. Os painéis continuam com o código de atualização, mas sem os botões próprios.
- **Revisar quando:** os iframes forem removidos.

### ADR-007: A IA é chamada direto do navegador, com a chave de cada respondente (substitui a ADR-001)
- **Escolha:** `fetch` direto para `https://bedrock-mantle.sa-east-1.api.aws/v1/chat/completions` com `Authorization: Bearer <chave>`. A chave é digitada pelo respondente e guardada em `localStorage` (se marcar "Lembrar neste computador") ou em `sessionStorage`.
- **Por quê:** o endpoint responde ao preflight com `access-control-allow-origin: *` (testado em 2026-12-14). O usuário quer a resposta gerada no navegador e nada armazenado em servidor.
- **Custo da escolha:** cada respondente precisa ter uma chave, e não há limite central de uso. A orientação é usar chaves de curta duração do Bedrock ou chaves individuais com permissão só para o modelo.
- **Revisar quando:** houver mais de 30 usuários, exigência de auditoria por pessoa, ou bloqueio de CORS (nesses casos, voltar ao proxy da ADR-001).

### ADR-008: O prompt fica no código do painel, com limites no cliente (substitui a ADR-002)
- **Escolha:** o prompt de sistema fica em `codigo/prompt_ia.md`, embutido no HTML. O pedido aceita até 4 mil caracteres, a entrada total até 60 mil e a saída até 2 mil tokens (`max_tokens`).
- **Por quê:** sem proxy, o controle de uso fica na própria chave do usuário. Os limites servem para conter custo e erro, não como barreira de segurança.
- **Custo da escolha:** quem tem a chave pode usá-la fora do painel. Isso é aceitável, porque a chave é pessoal.
- **Revisar quando:** for adotado o proxy.

### ADR-009: O histórico exclui qualquer pedido que gerou recurso, sem exceção (confirma a ADR-003; substituída pela ADR-015)
- **Escolha:** um pedido com um ou mais recursos no FalaBR (de qualquer ano, instância ou resultado, inclusive indeferido) nunca entra na base da IA.
- **Por quê:** decisão do usuário em 2026-12-14.
- **Custo da escolha:** perde algumas respostas boas. A base cai de cerca de 2.685 para cerca de 2.400 pedidos com texto (estimativa).
- **Revisar quando:** a base útil de um assunto ficar com menos de 5 respostas.

### ADR-010: Abas renomeadas e ano dinâmico (complementa a ADR-005)
- **Escolha:** abas na ordem "Pedidos e respostas (IA)", "FalaBR" e "A Dataprev na LAI". Nenhum texto com ano fixo: o ano vem dos dados carregados e, nos scripts, do ano corrente.
- **Por quê:** pedido do usuário. O ano fixo quebraria na virada para 2027.
- **Custo da escolha:** é preciso revisar os textos da V1 e da V2 (título, nome do arquivo salvo, links de download).
- **Revisar quando:** não se aplica.

### ADR-011: Aviso obrigatório, copiar e Word gerados no navegador
- **Escolha:** uma caixa de ciência obrigatória antes de gerar, botão "Copiar texto" (`navigator.clipboard`) e `.docx` montado no navegador (OOXML mínimo + ZIP sem compressão), sem biblioteca externa.
- **Por quê:** mantém o painel offline e num arquivo só, e deixa clara a responsabilidade humana pela resposta final.
- **Custo da escolha:** o Word sai com formatação simples (títulos, parágrafos e lista de referências).
- **Revisar quando:** a Dataprev quiser o modelo oficial de ofício no `.docx`.

## Estimativa de Custo

- **Mensal agora:** de US$ 0 a 15 (pedidos longos, de até 8.000 caracteres, custam de 2 a 3 vezes uma consulta comum; com 16 ou mais perguntas numeradas, vão em blocos e custam de 4 a 8 consultas, ver ADR-019).
  - O HTML e o GitHub Pages são grátis, e não há servidor.
  - A IA é o único custo. Uma consulta usa cerca de 8 mil tokens de entrada e 1 mil de saída. Com 500 consultas por mês, são cerca de 4 milhões de tokens de entrada e 0,5 milhão de saída. **Confirme o preço do zai.glm-5 no Bedrock em sa-east-1**: com US$ 1 a 3 por milhão de tokens, fica entre US$ 5 e 15 por mês.
- **Mensal no próximo estágio** (mais de 30 usuários, cerca de 3 mil consultas por mês e proxy): de US$ 30 a 90 de IA, mais de US$ 1 a 2 de Lambda e Secrets Manager.

### Armadilhas de custo
- **Chave de longa duração esquecida em computador compartilhado.** Ofereça "Esquecer chave" e deixe o "Lembrar" desmarcado por padrão.
- **Mandar o histórico inteiro para a IA.** Mande sempre só os top-k (no máximo 8 + 8 trechos).
- **Chamar a IA a cada tecla digitada.** A IA só é chamada pelo botão "Gerar sugestão".
- **Commit acidental de chave no repositório público.** Inclua um `.gitignore` e uma verificação no `gerar_unificado.py` que falha se aparecer um padrão de chave no HTML.

## Regras para o Agente

- NEVER put an AI key, token or secret in the HTML, in any JS/MD file under `codigo/`, or in the git repository; the key is typed by the user at runtime and stored only in sessionStorage (default) or localStorage (if "Lembrar neste computador" is checked).
- The key MUST NEVER appear in the saved/exported HTML; build the export from the pristine source captured at load and never write the key into the DOM as an attribute.
- AI calls go directly from the browser to `https://bedrock-mantle.sa-east-1.api.aws/v1/chat/completions` with model `zai.glm-5`; DO NOT add a proxy, Streamlit or a server unless docs/architecture.md is updated first.
- The AI history corpus MUST exclude every pedido without a decision and every pedido without published response text; pedidos with recursos stay in the corpus with their recurso info (ADR-015).
- Retrieval MUST run in the browser with BM25; DO NOT add a vector database, LangChain, LlamaIndex or an embeddings service.
- References shown to the user MUST be built from the excerpts actually sent ([H#]/[L#] labels), never parsed free-form from the model output.
- The "Gerar sugestão" button MUST stay disabled until the mandatory disclaimer checkbox is checked; the disclaimer text MUST also appear in the copied text and in the Word export.
- DO NOT load any library from a CDN; Word export is generated in-browser (minimal OOXML + stored ZIP).
- NEVER hardcode a year in user-facing text, tab names, titles, file names or download links; derive it from the loaded data (or the current year in Python defaults).
- Tabs MUST be, in order: "Pedidos e respostas (IA)", "FalaBR", "A Dataprev na LAI".
- DO NOT hand-edit `painel_lai_unificado.html`; change `codigo/*_template.html` and regenerate with `python codigo/gerar_unificado.py`.
- The shell (casca) is the ONLY place with "Atualizar dados" and "Salvar painel atualizado"; panels expose these functions only through the postMessage protocol.
- Saving MUST produce the full unified file (shell + all panels); panels never loaded keep their original encoded source.
- Keep the browser updater and the Python pipeline producing identical data; verify by comparing both outputs for the same ZIPs after any change to either.

### ADR-012: Migrar para Streamlit, com a IA no servidor
- **Escolha:** app Streamlit no Community Cloud, ligado ao repositório GitHub. A chave do Bedrock fica em `st.secrets` (`BEDROCK_API_KEY`), nunca no repositório. A IA (BM25 + prompt + chamada ao Bedrock + Word) foi portada para Python (`lai/ia.py`) com as mesmas regras do navegador. Os painéis HTML continuam gerados pelo pipeline e são embutidos com `components.html`. O HTML unificado com IA no navegador continua sendo gerado para uso offline.
- **Por que:** pedido do usuário. Com a chave no servidor, o respondente só precisa de acesso ao app. O mesmo código roda depois no ambiente corporativo.
- **Tradeoff:** passa a existir um servidor; a chave no servidor exige senha de acesso e limite de uso; "Atualizar dados" deixa de ser feito no navegador do usuário.
- **Revisar quando:** o app for para o ambiente corporativo (trocar a senha por SSO).

### ADR-013: Dados atualizados por GitHub Actions
- **Escolha:** workflow semanal (segunda, 06:00 de Brasília) e manual ("Run workflow"), que roda `processar_v2.py`, `agregar_falabr.py` e os geradores e faz o commit.
- **Por que:** o Streamlit Cloud não guarda arquivos entre reinícios; o repositório passa a ser a fonte dos dados.
- **Tradeoff:** depende de o GitHub conseguir baixar os arquivos da CGU.
- **Revisar quando:** a CGU bloquear o download automático, ou no ambiente corporativo.

### ADR-014: Botão "Atualizar agora" dispara a rotina do GitHub
- **Escolha:** o app chama `POST /actions/workflows/atualizar-dados.yml/dispatches` com um token fine-grained guardado nos secrets e acompanha a execução; os caches do app usam a data dos arquivos de entrada como chave.
- **Por que:** quem atualiza não precisa de acesso ao GitHub, e o resultado fica gravado no repositório (o disco do Streamlit Cloud é efêmero, então processar dentro do app se perderia no próximo reinício).
- **Tradeoff:** o token vence e precisa ser trocado; leva uns 5 minutos até os dados novos aparecerem.
- **Revisar quando:** no ambiente corporativo com disco permanente, onde processar no próprio servidor fica mais simples.

### ADR-015: Respostas que tiveram recurso voltam para a base da IA (substitui as ADR-003 e ADR-009)
- **Escolha:** a base da IA inclui todo pedido com decisão e resposta publicada, tenha ou não recurso. O recurso não exclui nem rebaixa a resposta. Cada trecho [H#] leva a linha "Recursos:" (instância, tipo, resultado e data, do FalaBR ou, na falta, da Busca LAI), e a referência mostrada ao usuário indica "teve recurso (…)", com o link da Busca LAI.
- **Por quê:** pedido da Ouvidoria após os testes. Um recurso não significa que a resposta estava errada (muitos são indeferidos), e excluir essas respostas tirava da base justamente os temas mais disputados (cerca de 220 respostas).
- **Custo da escolha:** a IA pode reaproveitar uma resposta que foi reformada em recurso. O prompt e as notas deixam o respondente avisado; a análise dos fundamentos do recurso fica para depois.
- **Revisar quando:** for pedida a análise automática dos recursos (por exemplo, usar a resposta ao recurso deferido no lugar da resposta original).

### ADR-016: Legislação escolhida por tema e por precedente, com conferência das citações
- **Escolha:** os trechos [L#] vêm, nesta ordem, do mapa temático `codigo/temas_legislacao.json` (gatilhos no pedido → dispositivos da LAI, Decreto 7.724, Enunciados da CGU e normas correlatas, baseado no "Mapa temático" de `legislacao/README.md`), dos dispositivos citados nas 3 respostas anteriores mais parecidas e, só se nada disso existir, da busca BM25 restrita a LAI + Decreto + Enunciados. Cada trecho leva o motivo da seleção. Depois da resposta, as citações legais da minuta e da fundamentação são comparadas com as fontes enviadas e com o texto das normas; divergências e fórmulas genéricas ("legislação vigente") viram aviso.
- **Por quê:** a busca BM25 em todas as normas trazia artigos sem relação com o pedido (por exemplo, CF arts. 239/240 para um pedido de salários), e a IA tendia a citá-los.
- **Custo da escolha:** o mapa temático precisa de manutenção; um tema que não está no mapa fica só com os precedentes.
- **Revisar quando:** os respondentes apontarem temas recorrentes sem fundamentação pertinente.

### ADR-017: Saída em três partes e conferência da minuta
- **Escolha:** a IA devolve "RESPOSTA AO CIDADÃO:" (sem etiquetas), "FUNDAMENTAÇÃO (uso interno):" e "NOTAS PARA O RESPONDENTE:" (com "Base: suficiente/parcial/insuficiente"). O app confere a minuta: vazia ou curta demais, só marcadores [COMPLETAR], modelo/roteiro, lista de referências ou remissão a protocolos de outros pedidos geram **uma** nova chamada com o motivo; se continuar ruim, a minuta aparece com aviso. `max_tokens` passou de 2.000 para 4.000 para não cortar a saída. O prompt deixou de mandar "não escrever mais do que a resposta imitada", que levava a minutas vazias quando a resposta parecida só remetia a um anexo ou a outro pedido.
- **Por quê:** nos testes da Ouvidoria a IA às vezes devolvia só a estrutura ou referências a pedidos anteriores.
- **Custo da escolha:** quando há nova tentativa, a sugestão demora o dobro e custa o dobro (conta como um uso no limite por hora).
- **Revisar quando:** o modelo tiver saída estruturada (JSON) confiável.

### ADR-018: Pedido de até 8.000 caracteres, sem corte silencioso, e cobertura das perguntas numeradas
- **Escolha:** o limite do pedido passou de 4.000 para 8.000 caracteres e `max_tokens` de 4.000 para 8.000 (timeout de 240 s). O campo não corta mais o texto colado: mostra a contagem e bloqueia o envio acima do limite com mensagem clara. Se a mensagem passar de 60 mil caracteres, saem respostas anteriores inteiras (as menos parecidas), que também saem das referências; nada é cortado no meio. Com 3 ou mais perguntas numeradas, a IA é instruída a responder a todas com a mesma numeração, e a minuta é conferida: as que faltarem geram a nova tentativa e, se continuarem faltando, um aviso com os números.
- **Por quê:** pedidos reais longos (um com 92 perguntas). O `zai.glm-5` no Bedrock tem 200 mil tokens de contexto e até 128 mil de saída; uma consulta com pedido de 8.000 caracteres usa cerca de 43 mil caracteres (~12 a 14 mil tokens), menos de 10% do contexto.
- **Custo da escolha:** pedidos longos levam mais tempo (até ~4 min) e custam mais por gerar mais texto. Em um único passo, a busca de respostas anteriores e de legislação é feita para o pedido inteiro, o que dilui a relevância quando há muitos temas.
- **Revisar quando:** pedidos com dezenas de perguntas de temas diferentes continuarem saindo superficiais (resolvido em parte pelo ADR-019).

### ADR-019: Pedidos com muitas perguntas numeradas processados em blocos
- **Escolha:** com 16 ou mais perguntas numeradas, o pedido é dividido em blocos de até 12 perguntas (no máximo 8 blocos), com a numeração original e a abertura do pedido em cada bloco como contexto (`dividir`). Cada bloco tem a sua busca de respostas anteriores e de legislação e a sua chamada à IA, com uma nova tentativa própria; até 3 blocos rodam ao mesmo tempo (threads no Python, fila de 3 promessas no navegador), com barra/indicador de progresso. A junção é feita pelo código, sem outra chamada à IA (`consolidar`): itens na ordem, uma saudação (só no 1º bloco) e uma assinatura (só no último), referências numa lista única sem repetição com as etiquetas [H#]/[L#] renumeradas, fundamentação sem linhas repetidas, notas marcadas com as perguntas do bloco e a lista das perguntas sem resposta. Um bloco que falhar vira um item [COMPLETAR] com nota; só dá erro se todos falharem. Conta como um uso no limite por hora.
- **Por quê:** num passo só, a busca é feita para o pedido inteiro e dilui a relevância quando há muitos temas, e a saída longa tende a pular ou resumir perguntas. Cada bloco tem ~10 a 12 mil tokens de entrada.
- **Custo da escolha:** mais tokens: 40 perguntas = 4 chamadas; 92 perguntas = 8 chamadas (~80 mil tokens de entrada, 6 a 7 vezes uma consulta comum, ordem de US$ 0,10 a 0,30). A transição entre blocos pode sair repetitiva; o app avisa que a minuta foi juntada e se houver mais de um encerramento. A lista de referências fica maior.
- **Ajustes após o 1º teste real (92 perguntas):** o título da seção do pedido ("VII – Auditorias") vai com cada bloco; pedidos finais depois da última pergunta (pedido subsidiário com numeração própria ou trecho longo) geram uma instrução explícita no último bloco (e no modo de um passo só); a junção uniformiza o formato dos itens ("N) "), deixa uma linha por fonte na fundamentação ("Também usada nas perguntas …"), junta notas repetidas e resume "Base:" e "Perguntas sem base:" em uma linha cada; itens que dizem "segue em anexo" sem o marcador [COMPLETAR] geram um aviso. A coerência do critério de acesso entre blocos (ex.: negar por sigilo num bloco e deixar [COMPLETAR] em outro) continua sendo decisão do respondente.
- **Revisar quando:** a junção sair incoerente nos testes reais (opção: uma chamada final curta só para revisar introdução e encerramento) ou o custo pesar.

## Changelog

| Data | Motivo | Mudanças |
|------|--------|----------|
| 2026-12-14 | Geração inicial (brownfield): V3 com cabeçalho global, aba de respostas e IA | ADR-001 a ADR-006 |
| 2026-12-14 | Ajustes do usuário: Pages provisório, IA no navegador, abas e ano dinâmico, Word/copiar, aviso obrigatório; CORS do Bedrock testado | ADR-007 a ADR-011; o proxy Lambda passou para "Adicionar Depois"; regras do agente revistas |
| 2026-12-14 | V3 implementada e testada | casca_template.html + gerar_unificado.py; módulo de IA carregado antes do script principal (senão ficava fora do arquivo salvo); base da IA refeita após cada atualização; .gitignore |
| 2026-12-14 | Pedido do usuário | "Atualizar dados" virou a 4ª aba (seção da casca); rodapé "Elaborado por: pedro.tamer@dataprev.gov.br" |
| 2026-12-14 | Migração para Streamlit + GitHub | ADR-012 e ADR-013; Streamlit e Actions saíram de "Não Usar"/"Adicionar Depois"; legislação em `legislacao/` na raiz |
| 2026-12-14 | Visual do painel HTML no Streamlit e botão "Atualizar agora" | Tema claro/escuro no app; ADR-014 (dispara a rotina pelo app com GITHUB_TOKEN); painéis refeitos quando os dados mudam |
| 2026-12-20 | Teste real com 92 perguntas | ADR-019 ajustado: seção por bloco, pedido subsidiário, junção mais enxuta, aviso de anexo |
| 2026-12-20 | Pedidos com muitas perguntas | ADR-019 (blocos com busca e chamada próprias, até 3 em paralelo, junção pelo código) |
| 2026-12-20 | Pedidos longos e nome "Painel L(AI)" | ADR-018 (8.000 caracteres, sem corte silencioso, cobertura das perguntas numeradas); instruções da página da IA reescritas para o respondente |
| 2026-12-20 | Melhorias pedidas pela Ouvidoria após testes | ADR-015 (respostas com recurso na base), ADR-016 (legislação por tema/precedente + conferência), ADR-017 (minuta em três partes + nova tentativa); `tests/test_ia.py` |

---
Para atualizar, rode `/planfirst` de novo.
