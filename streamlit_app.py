"""Painel LAI · Dataprev — app Streamlit.

Páginas (nesta ordem): Pedidos e respostas (IA) · FalaBR · A Dataprev na LAI · Atualizar dados.
Segredos (Streamlit secrets ou variáveis de ambiente), nunca no repositório:
    BEDROCK_API_KEY  chave da API do Bedrock (endpoint compatível com OpenAI)
    APP_PASSWORD     senha que libera a IA (sem ela a IA fica desligada)
Rodar localmente: streamlit run streamlit_app.py
"""
import html, json, os, re, time
from datetime import date

import streamlit as st

from lai import ia, rotina
from lai.preparar import RAIZ, assinatura, preparar

REPO = os.environ.get("GITHUB_REPO", "tamerpedro/painel-lai-dataprev")  # dono/nome do repositório no GitHub (público)
AUTOR = "pedro.tamer@dataprev.gov.br"
LIMITE_HORA = 30  # gerações por sessão por hora
MIN_PEDIDO = 20  # caracteres mínimos do pedido para gerar a sugestão
TEMAS = {"Automático": "auto", "Claro": "claro", "Escuro": "escuro"}

st.set_page_config(page_title="Painel L(AI) · Dataprev", page_icon="📄", layout="wide")


def segredo(nome):
    try:
        v = st.secrets.get(nome)
    except Exception:  # sem secrets.toml
        v = None
    return (v or os.environ.get(nome) or "").strip()


# Todos os caches usam a "versão" dos dados (data do arquivo de entrada mais recente): quando a rotina de
# atualização grava dados novos e o Streamlit Cloud baixa o commit, os painéis e a base da IA são refeitos.
def versao():
    return assinatura()


@st.cache_resource(max_entries=1, show_spinner="Preparando os painéis com os dados mais recentes…")
def arquivos(v):
    return preparar()


@st.cache_resource(max_entries=1, show_spinner="Carregando a base de respostas e a legislação…")
def base(v):
    arquivos(v)
    return ia.Base()


@st.cache_data(max_entries=12, show_spinner=False)
def painel_html(qual, tema, modo, v):
    """HTML do painel, ajustado para dentro do Streamlit: sem cabeçalho, botões e rodapé próprios, no tema escolhido."""
    with open(arquivos(v)[qual], encoding="utf-8") as f:
        h = f.read()
    ajuste = (
        "<style>.wrap > .topo, #atualizar, .rodape, .autoria, #ia, h2.secao:has(+ #ia) { display: none !important; }"
        " .wrap { padding-top: 4px !important; }</style>"
        "<script>(function(){var r=document.documentElement;r.dataset.embutido='1';"
        + (f"r.dataset.modo={json.dumps(modo)};" if modo else "")
        + ("delete r.dataset.theme;" if tema == "auto" else f"r.dataset.theme={json.dumps(tema)};")
        + "})();</script>"
    )
    return h.replace("</head>", ajuste + "</head>", 1)  # depois do script do próprio painel, que lê o tema salvo


@st.cache_data(show_spinner=False)
def logos():
    out = {}
    for nome in ("cor", "branca"):
        with open(os.path.join(RAIZ, "codigo", f"logo_{nome}.b64")) as f:
            out[nome] = f.read().strip()
    return out


@st.cache_data(max_entries=2, show_spinner=False)
def info_dados(v):
    arquivos(v)
    with open(os.path.join(RAIZ, "codigo", "dados_v2.json"), encoding="utf-8") as f:
        d2 = json.load(f)
    anos = d2["anos"]
    falabr = sorted(f for f in os.listdir(os.path.join(RAIZ, "codigo")) if re.fullmatch(r"dados_\d{4}\.json", f))[-1]
    with open(os.path.join(RAIZ, "codigo", falabr), encoding="utf-8") as f:
        d1 = json.load(f)
    return {"anos": (anos[0], anos[-1]), "ref_dp": d2["porAno"][str(anos[-1])].get("ref"), "ano_f": d1["ano"], "ref_f": d1.get("dataReferencia")}


def esc(t):
    return html.escape(t or "")


def com_citacoes(texto, refs):
    """Texto em HTML (escapado), com as etiquetas [H#]/[L#] válidas destacadas."""
    tags = {r["tag"] for r in refs}
    h = esc(texto)
    h = re.sub(r"\[((?:H|L)\d+)\]", lambda m: f'<b class="cit">[{m.group(1)}]</b>' if m.group(1) in tags else m.group(0), h)
    return h.replace("\n", "<br>")


# ---------------- visual (mesmas cores e fonte do painel HTML) ----------------
CLARO = ("color-scheme: light; --bg:#f3f6f9; --panel:#ffffff; --fg:#333333; --muted:#5d6874; --line:#dde4eb;"
         " --accent:#0066b3; --accent-2:#009eda; --ok:#76b043; --warn:#fed402; --bad:#faa61a; --bad-text:#b5650a;"
         " --hover:rgba(0,102,179,.06); --shadow:0 1px 2px rgba(0,40,80,.06); --on-accent:#ffffff;")
ESCURO = ("color-scheme: dark; --bg:#0c1826; --panel:#13243a; --fg:#e9eff5; --muted:#9db0c4; --line:#22374f;"
          " --accent:#5cbeec; --accent-2:#4dc5d5; --ok:#8ebe3f; --warn:#ffde40; --bad:#faa61a; --bad-text:#faa61a;"
          " --hover:rgba(92,190,236,.09); --shadow:none; --on-accent:#0c1826;")
LOGO_ESCURA = ".marca .logo-clara{display:none!important} .marca .logo-escura{display:block!important}"

CSS = """
@import url('https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700&display=swap');
.stApp, .stApp p, .stApp li, .stApp label, .stApp a, .stApp button, .stApp textarea, .stApp input,
.stApp h1, .stApp h2, .stApp h3, .stApp h4, .stApp h5, .stApp h6, .stApp [data-testid="stMarkdownContainer"] {
  font-family: "Plus Jakarta Sans", "Segoe UI", Roboto, system-ui, sans-serif !important; }
.stApp, [data-testid="stAppViewContainer"], [data-testid="stMain"], [data-testid="stBottomBlockContainer"] { background: var(--bg) !important; color: var(--fg); }
[data-testid="stHeader"] { background: transparent !important; }
[data-testid="stHeader"] button, [data-testid="stHeader"] a, [data-testid="stToolbar"] * { color: var(--fg) !important; }
[data-testid="stDecoration"] { display: none !important; }
.block-container, [data-testid="stMainBlockContainer"] { max-width: 1232px; padding-top: 3.6rem !important; padding-bottom: 1rem !important; }
.stApp p, .stApp li, .stApp label, .stApp h1, .stApp h2, .stApp h3, .stApp h4, .stApp h5, .stApp [data-testid="stMarkdownContainer"] { color: var(--fg); }
.stApp a { color: var(--accent); }
[data-testid="stCaptionContainer"], [data-testid="stCaptionContainer"] p, .muted { color: var(--muted) !important; }
.stApp hr { border-color: var(--line) !important; background: var(--line) !important; }

/* cabeçalho */
.marca { display: flex; align-items: center; gap: 14px; }
.marca img { height: 48px; width: auto; display: block; }
.marca .sep { width: 1px; align-self: stretch; background: var(--line); }
.marca .nome { font-size: 13px; line-height: 1.3; color: var(--muted); }
.marca .nome b { display: block; color: var(--fg); font-size: 15px; font-weight: 600; }
.logo-escura { display: none !important; }
.st-key-cab { gap: 12px; }
.st-key-tema { display: flex; justify-content: flex-end; }
.st-key-tema [data-testid="stButtonGroup"] { border: 1px solid var(--line); border-radius: 999px; padding: 3px; background: var(--panel); gap: 0; }
.st-key-tema button { font-size: 12px !important; min-height: 0 !important; padding: 5px 12px !important; border: 0 !important; border-radius: 999px !important;
  background: transparent !important; color: var(--muted) !important; box-shadow: none !important; }
.st-key-tema button p { font-size: 12px !important; color: inherit !important; }
.st-key-tema button[aria-checked="true"] { background: var(--accent) !important; color: var(--on-accent) !important; }

/* abas */
.st-key-abas { gap: 4px !important; border-bottom: 1px solid var(--line); position: relative; flex-wrap: nowrap !important; overflow-x: auto; margin-bottom: 10px; }
.st-key-abas::after { content: ""; position: absolute; left: 0; right: 0; bottom: 0; height: 3px; border-radius: 2px; opacity: .9;
  background: linear-gradient(90deg, #0066b3, #009eda 35%, #76b043 65%, #fed402); }
.st-key-abas [data-testid="stPageLink"] { margin: 0; }
.st-key-abas a[data-testid="stPageLink-NavLink"] { display: flex; flex-direction: column; align-items: flex-start; gap: 0; padding: 10px 16px 12px;
  border: 1px solid transparent; border-bottom: 0; border-radius: 10px 10px 0 0; background: transparent; white-space: nowrap; line-height: 1.25; }
.st-key-abas a[data-testid="stPageLink-NavLink"]:hover { background: var(--hover); }
.st-key-abas a[data-testid="stPageLink-NavLink"] p, .st-key-abas a[data-testid="stPageLink-NavLink"] span { font-size: 14px; font-weight: 600; color: var(--muted) !important; }
.st-key-abas a[data-testid="stPageLink-NavLink"]::after { font-size: 12px; font-weight: 400; color: var(--muted); }
.st-key-abas a[data-testid="stPageLink-NavLink"]:hover p { color: var(--fg) !important; }

/* títulos e cartões */
.secao { font-size: 19px; font-weight: 700; margin: 6px 0 2px; color: var(--fg); }
.st-key-ia_card, .st-key-upd { background: var(--panel) !important; border: 1px solid var(--line) !important; border-radius: 12px !important;
  padding: 16px !important; box-shadow: var(--shadow); }
.st-key-ia_card { border-top: 3px solid var(--accent) !important; }
.st-key-ciente { padding: 10px 12px; border-radius: 8px; border: 1px solid var(--bad); background: color-mix(in srgb, var(--bad) 12%, transparent); }
.st-key-ciente p { font-size: 14px; }

/* campos e botões */
.stApp [data-baseweb="textarea"], .stApp [data-baseweb="input"], .stApp [data-baseweb="base-input"],
.stApp [data-testid="stTextInputRootElement"], .stApp [data-testid="stTextAreaRootElement"], .stApp [data-testid="stTextInputRootElement"] button { background: var(--panel) !important; border-color: var(--line) !important; }
.stApp textarea, .stApp input { background: var(--panel) !important; color: var(--fg) !important; -webkit-text-fill-color: var(--fg); }
.stApp textarea::placeholder, .stApp input::placeholder { color: var(--muted) !important; -webkit-text-fill-color: var(--muted); }
.stApp [data-testid="InputInstructions"] { color: var(--muted) !important; }
.stApp [data-testid="stCheckbox"] label > span:first-child { border-color: var(--muted); }
.stApp button[data-testid^="stBaseButton-secondary"], .stApp button[data-testid="stBaseButton-secondaryFormSubmit"],
.stApp [data-testid="stPopover"] button, .stApp [data-testid="stDownloadButton"] button {
  background: var(--panel) !important; color: var(--fg) !important; border: 1px solid var(--line) !important; border-radius: 8px !important; }
.stApp button[data-testid^="stBaseButton-primary"] { background: var(--accent) !important; border: 1px solid var(--accent) !important; color: var(--on-accent) !important; border-radius: 8px !important; }
.stApp button[data-testid^="stBaseButton-primary"] p { color: var(--on-accent) !important; font-weight: 600; }
.stApp button:disabled { opacity: .45; }
.stApp button p, .stApp button [data-testid="stMarkdownContainer"] { color: inherit !important; }
[data-testid="stPopoverBody"] { background: var(--panel) !important; color: var(--fg) !important; border: 1px solid var(--line) !important; }
.stApp [data-testid="stCode"] pre, [data-testid="stPopoverBody"] [data-testid="stCode"] pre { background: var(--bg) !important; color: var(--fg) !important; }
.stApp [data-testid="stCode"] code { color: var(--fg) !important; }
.stApp [data-testid="stAlertContainer"] p { color: var(--fg) !important; }
.stApp [data-testid="stAlertContainer"] { background: color-mix(in srgb, var(--accent) 12%, var(--panel)) !important; border: 1px solid color-mix(in srgb, var(--accent) 35%, transparent); }
.stApp [data-testid="stAlertContainer"]:has([data-testid="stAlertContentWarning"]) { background: color-mix(in srgb, var(--bad) 14%, var(--panel)) !important; border-color: color-mix(in srgb, var(--bad) 45%, transparent); }
.stApp [data-testid="stAlertContainer"]:has([data-testid="stAlertContentError"]) { background: color-mix(in srgb, #e5484d 14%, var(--panel)) !important; border-color: color-mix(in srgb, #e5484d 45%, transparent); }
.stApp [data-testid="stAlertContainer"]:has([data-testid="stAlertContentSuccess"]) { background: color-mix(in srgb, var(--ok) 14%, var(--panel)) !important; border-color: color-mix(in srgb, var(--ok) 45%, transparent); }
.stApp [data-testid="stMetricValue"], .stApp [data-testid="stMetricLabel"] p { color: var(--fg) !important; }
.stApp [data-testid="stMetricDelta"] { background: var(--hover) !important; color: var(--muted) !important; }
.stApp [data-testid="stSpinner"] * { color: var(--muted) !important; }
.st-key-upd ol { margin: 0 0 6px; padding-left: 20px; } .st-key-upd li { margin: 4px 0; }

/* resultado da IA */
.ia-tit { font-size: 12px; text-transform: uppercase; letter-spacing: .04em; color: var(--muted); font-weight: 600; margin: 8px 0 4px; }
.ia-tit span { text-transform: none; letter-spacing: 0; font-weight: 400; }
.rascunho { border: 1px solid var(--line); border-radius: 10px; padding: 14px 16px; background: var(--panel); line-height: 1.6; font-size: 14.5px; color: var(--fg); overflow-wrap: anywhere; }
.notas { border-left: 3px solid var(--warn); padding: 4px 0 4px 12px; font-size: 13.5px; color: var(--fg); }
.notas.fund { border-left-color: var(--accent); }
.cit { color: var(--accent); background: var(--hover); border-radius: 4px; padding: 0 4px; font-size: 12px; }
.refs { display: flex; flex-direction: column; gap: 6px; font-size: 13px; color: var(--fg); }
.refs div { border-left: 3px solid var(--line); padding: 2px 0 2px 10px; }
.refs div.citada { border-left-color: var(--accent); }
.refs .est { color: var(--muted); }

.rodape-lai { text-align: center; color: var(--fg); font-size: 14px; padding: 18px 0 4px; border-top: 1px solid var(--line); margin-top: 18px; }
"""


def estilo(tema, atual, sub):
    """CSS do app no tema escolhido; destaca a aba atual e escreve a legenda de cada aba."""
    if tema == "claro":
        cores = f":root {{ {CLARO} }}"
    elif tema == "escuro":
        cores = f":root {{ {ESCURO} }} {LOGO_ESCURA}"
    else:
        cores = f":root {{ {CLARO} }} @media (prefers-color-scheme: dark) {{ :root {{ {ESCURO} }} {LOGO_ESCURA} }}"
    abas = "".join(f'.st-key-aba{i} a[data-testid="stPageLink-NavLink"]::after {{ content: {json.dumps(s, ensure_ascii=False)}; }}\n' for i, s in enumerate(sub))
    abas += (f'.st-key-aba{atual} a[data-testid="stPageLink-NavLink"] {{ background: var(--panel); border-color: var(--line); position: relative; z-index: 1; margin-bottom: 3px; }}\n'
             f'.st-key-aba{atual} a[data-testid="stPageLink-NavLink"] p, .st-key-aba{atual} a[data-testid="stPageLink-NavLink"] span {{ color: var(--accent) !important; }}\n')
    st.html(f"<style>{cores}\n{CSS}\n{abas}</style>")


def tema_atual():
    return TEMAS.get(st.session_state.get("tema") or "Automático", "auto")


# ---------------- páginas ----------------
def entrar(senha, rotulo):
    """Mostra o campo de senha (APP_PASSWORD) até a pessoa acertar; vale para a IA e para o botão de atualizar."""
    if st.session_state.get("liberado"):
        return True
    with st.form(f"senha_{rotulo}", border=False):
        s = st.text_input(rotulo, type="password")
        if st.form_submit_button("Entrar", type="primary"):
            if s == senha:
                st.session_state.liberado = True
                st.rerun()
            st.error("Senha incorreta.")
    return False


def milhar(n):
    return f"{n:,}".replace(",", ".")


def pagina_ia():
    st.html('<h2 class="secao">Sugestão de resposta com IA</h2>')
    b = base(versao())
    with st.container(key="ia_card"):
        st.html('<p style="margin:0;font-size:14px">Cole o texto do pedido recebido (até ' + milhar(ia.LIM["pedido"]) + ' caracteres), marque a caixa de '
                'ciência e clique em <b>Gerar sugestão</b>. Você recebe uma minuta de resposta ao cidadão, a fundamentação e as notas para a sua '
                'revisão (essas duas não vão para o cidadão) e a lista das respostas anteriores e das normas consultadas, com links. Antes de enviar, '
                'revise o texto e complete os pontos marcados com [COMPLETAR].</p>')

        chave, senha = segredo("BEDROCK_API_KEY"), segredo("APP_PASSWORD")
        if not chave or not senha:
            falta = " e ".join(n for n, v in (("BEDROCK_API_KEY", chave), ("APP_PASSWORD", senha)) if not v)
            st.info(f"A IA ainda não está configurada neste app: falta {falta} nos secrets. Os painéis das outras páginas funcionam normalmente.")
            gerador(b, chave, False)
        elif entrar(senha, "Senha de acesso à IA"):
            gerador(b, chave, True)

    st.iframe(painel_html("dataprev", tema_atual(), "respostas", versao()), height="content")


@st.fragment
def gerador(b, chave, ativa):
    # Sem max_chars: o campo cortaria o texto colado sem avisar. O tamanho é conferido abaixo.
    pedido = st.text_area("Novo pedido", height=180, placeholder="Cole aqui o texto do pedido recebido…", label_visibility="collapsed")
    tam, lim = len(pedido.strip()), ia.LIM["pedido"]
    acima = tam > lim
    if acima:
        st.error(f"O pedido tem {milhar(tam)} caracteres; o limite é {milhar(lim)} (passou {milhar(tam - lim)}). "
                 "Resuma ou divida o pedido: nada é cortado automaticamente.")
    elif tam:
        n = ia.perguntas(pedido)
        st.caption(f"{milhar(tam)} / {milhar(lim)} caracteres" + (f" · {n} perguntas numeradas: a minuta deve responder a todas" if n else ""))
    with st.container(key="ciente"):
        ciente = st.checkbox("**A IA pode cometer erros.** Estou ciente de que sou responsável por revisar a sugestão e pela versão final da resposta enviada ao cidadão.")
    agora = time.time()
    usos = [t for t in st.session_state.get("usos", []) if agora - t < 3600]
    esgotado = len(usos) >= LIMITE_HORA
    with st.container(horizontal=True, vertical_alignment="center"):
        clicou = st.button("Gerar sugestão", type="primary", disabled=not (ativa and ciente) or esgotado or acima)
        if ativa and not ciente:
            st.caption("Marque a caixa acima para liberar o botão.")
    if ativa and esgotado:
        st.warning(f"Limite de {LIMITE_HORA} sugestões por hora nesta sessão. Tente de novo mais tarde.")
    if clicou:
        if len(pedido.strip()) < MIN_PEDIDO:
            st.warning(f"Cole o texto do pedido (pelo menos {MIN_PEDIDO} caracteres) para gerar a sugestão.")
        else:
            st.session_state.usos = usos + [agora]
            blocos = len(ia.dividir(pedido.strip()))
            barra = st.progress(0, text=f"Pedido com muitas perguntas: gerando a minuta em {blocos} partes…") if blocos else None

            def progresso(feitos, total):
                barra.progress(feitos / total, text=f"Partes prontas: {feitos} de {total}…")
            with st.spinner("Buscando referências e gerando a sugestão… (pode levar até 1 minuto; pedidos longos, até 4)"):
                try:
                    g = b.sugerir(pedido.strip(), chave, progresso=progresso)
                except ia.ErroIA as e:
                    st.error(str(e))
                    return
                finally:
                    if barra:
                        barra.empty()
            refs = g["refs"]
            cit, inventadas = ia.citadas(g["texto"], refs)
            st.session_state.ult = {"pedido": pedido.strip(), "resposta": g["resposta"], "fundamentacao": g["fundamentacao"], "notas": g["notas"],
                                    "refs": refs, "cit": cit, "inventadas": inventadas, "problemas": g["problemas"], "faltando": g["faltando"],
                                    "legal": b.conferir(g["resposta"] + "\n" + g["fundamentacao"], refs), "blocos": g["blocos"],
                                    "anexos": ia.anexos(g["resposta"])}

    u = st.session_state.get("ult")
    if not u:
        return
    refs, cit = u["refs"], u["cit"]
    st.html(f'<div class="ia-tit">Sugestão de resposta ao cidadão (rascunho)</div><div class="rascunho">{com_citacoes(u["resposta"], refs)}</div>')
    if u.get("blocos"):
        st.info(f"Pedido com muitas perguntas: a minuta foi gerada em {u['blocos']} partes e juntada numa só. "
                "Confira a transição entre os itens e se a introdução e o encerramento estão adequados.")
    if u.get("problemas"):
        st.warning("Atenção: " + "; ".join(u["problemas"]) + ". Revise ou gere de novo.")
    if u.get("faltando") and not any(p.startswith("faltou responder") for p in u.get("problemas", [])):
        st.warning(f"Perguntas sem resposta numerada na minuta: {ia.faixas(u['faltando'])}.")
    if u.get("anexos"):
        st.warning(("A minuta diz que segue anexo" + ("" if u["anexos"] == [0] else f" nos itens {ia.faixas(u['anexos'])}")
                    + ": confirme que o arquivo existe e anexe-o, ou ajuste o texto."))
    if not cit:
        st.warning("A IA não indicou nenhuma referência válida. Revise com atenção redobrada.")
    if u["inventadas"]:
        st.warning(f"A IA citou {', '.join('[' + t + ']' for t in u['inventadas'])}, que não estão entre as fontes enviadas: confira e remova essas marcações.")
    if u.get("legal"):
        st.warning("Confira a fundamentação legal:\n" + "\n".join("- " + a for a in u["legal"]))
    if u.get("fundamentacao"):
        st.html(f'<div class="ia-tit">Fundamentação e fontes usadas <span>(uso interno, não vai para o cidadão)</span></div>'
                f'<div class="notas fund">{com_citacoes(u["fundamentacao"], refs)}</div>')
    if u["notas"]:
        st.html(f'<div class="ia-tit">Notas para o respondente <span>(não vão para o cidadão)</span></div><div class="notas">{com_citacoes(u["notas"], refs)}</div>')

    completo = ia.texto_completo(u["resposta"], u["notas"], refs, cit, u.get("fundamentacao", ""))
    with st.container(horizontal=True):
        with st.popover("Copiar texto"):
            st.caption("Use o ícone de copiar no canto do quadro.")
            st.code(completo, language=None, wrap_lines=True)
        st.download_button("Exportar para Word", ia.docx(u["pedido"], u["resposta"], u["notas"], refs, cit, u.get("fundamentacao", "")),
                           file_name=f"sugestao_resposta_LAI_{date.today().isoformat()}.docx",
                           mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document")

    linhas = []
    for r in [r for r in refs if r["tag"] in cit] + [r for r in refs if r["tag"] not in cit]:
        lk = f' · <a href="{esc(ia.link(r))}" target="_blank" rel="noopener">abrir na Busca LAI</a>' if ia.link(r) else ""
        est = "citada na sugestão" if r["tag"] in cit else "consultada, não citada"
        if r["tipo"] == "L" and r.get("motivos"):
            est = "; ".join(r["motivos"]) + " · " + est
        linhas.append(f'<div class="{"citada" if r["tag"] in cit else ""}"><b>[{r["tag"]}]</b> {esc(ia.rotulo(r))}{lk} <span class="est">· {est}</span></div>')
    st.html('<div class="ia-tit">Referências</div><div class="refs">' + ("".join(linhas) or "Nenhuma referência foi encontrada para este pedido.") + "</div>")
    st.caption("Rascunho gerado com IA. " + ia.AVISO)


def pagina_falabr():
    st.iframe(painel_html("falabr", tema_atual(), None, versao()), height="content")


def pagina_dataprev():
    st.iframe(painel_html("dataprev", tema_atual(), "painel", versao()), height="content")


def pagina_atualizar():
    st.html('<h2 class="secao">Atualizar dados</h2>')
    v = versao()
    i = info_dados(v)
    with st.container(key="upd"):
        c1, c2 = st.columns(2)
        c1.metric("FalaBR (todos os órgãos)", str(i["ano_f"]), f"pedidos até {ia.dbr(i['ref_f'])}", delta_color="off", delta_arrow="off")
        c2.metric("A Dataprev na LAI", f"{i['anos'][0]}–{i['anos'][1]}", f"pedidos até {ia.dbr(i['ref_dp'])}", delta_color="off", delta_arrow="off")
        st.caption("\"Pedidos até\" é a data do pedido mais recente que a CGU já publicou nos dados abertos; a CGU costuma publicar com alguns dias de atraso.")
        token = segredo("GITHUB_TOKEN")
        ultima_gravacao(token)
        st.markdown("Os dados são atualizados **automaticamente toda segunda-feira**: uma rotina baixa os arquivos abertos da CGU "
                    "(pedidos, recursos e Busca LAI do ano corrente), processa e grava no repositório, e o app passa a usá-los "
                    "sozinho. Para atualizar antes disso, use o botão abaixo.")
        senha = segredo("APP_PASSWORD")
        if not token or not senha:
            falta = " e ".join(n for n, x in (("GITHUB_TOKEN", token), ("APP_PASSWORD", senha)) if not x)
            st.info(f"O botão \"Atualizar agora\" ainda não está configurado neste app: falta {falta} nos secrets. "
                    "A atualização automática de segunda-feira continua funcionando.")
        elif entrar(senha, "Senha para atualizar os dados"):
            atualizacao(token)

        st.markdown(f"**Legislação usada pela IA:** envie os arquivos `.md` ou `.txt` para a pasta "
                    f"[`legislacao/`](https://github.com/{REPO}/tree/main/legislacao) do repositório (veja as instruções lá).")
        st.markdown("**Painel offline** (arquivo único, com IA no navegador):")
        if st.button("Preparar o arquivo para baixar"):
            with open(arquivos(v)["unificado"], "rb") as f:
                st.download_button("Baixar painel_lai_unificado.html", f.read(), file_name="painel_lai_unificado.html", mime="text/html")


@st.cache_data(ttl=120, show_spinner=False)
def gravacao_dados(token):
    return rotina.gravacao(REPO, token)


def ultima_gravacao(token):
    """Sempre visível (antes da senha): quando os dados foram gravados no GitHub pela última vez e quem acionou."""
    try:
        g = gravacao_dados(token)
    except rotina.ErroRotina as e:
        st.caption(f"Não foi possível consultar a última atualização no GitHub. {e}")
        return
    if not g:
        st.caption("A rotina de atualização ainda não gravou dados novos no repositório.")
        return
    quando = g["quando"].strftime("%d/%m/%Y às %H:%M")
    linha = (f"**Última atualização gravada:** {quando} (horário de Brasília), acionada {g['origem']}. "
             f"[Ver no GitHub]({g['url']})")
    try:
        u = ultima_rotina(token)
    except rotina.ErroRotina:
        u = None
    if u and u["situacao"] == "ok" and u["quando"] > g["quando"]:
        origem = rotina.ORIGEM.get(u["origem"], "pela rotina de atualização")
        linha += f"  \n**Última verificação:** {u['quando'].strftime('%d/%m/%Y às %H:%M')}, acionada {origem}: a CGU não tinha dados novos."
    st.markdown(linha)


@st.cache_data(ttl=10, show_spinner=False)
def ultima_rotina(token):
    return rotina.ultima(REPO, token)


def situacao_rotina(token):
    """(última execução ou None, mensagem de erro ou None, em andamento?)."""
    try:
        u = ultima_rotina(token)
    except rotina.ErroRotina as e:
        return None, str(e), False
    disparo = st.session_state.get("disparo")  # o GitHub leva alguns segundos para listar a execução recém-disparada
    esperando = disparo and time.time() - disparo < 90 and (not u or u["quando"].timestamp() < disparo - 5)
    return u, None, bool(esperando or (u and u["situacao"] == "andamento"))


def atualizacao(token):
    u, erro, rodando = situacao_rotina(token)
    if rodando:
        acompanhar(token)
        return
    if st.button("Atualizar agora", type="primary", help="Baixa os arquivos mais recentes da CGU e atualiza os painéis e a base da IA"):
        try:
            rotina.disparar(REPO, token)
        except rotina.ErroRotina as e:
            st.error(str(e))
            return
        st.session_state.disparo = time.time()
        ultima_rotina.clear()
        st.rerun()
    if erro:
        st.warning(erro)
    elif u and u["situacao"] != "ok":
        quando = u["quando"].strftime("%d/%m/%Y às %H:%M")
        st.warning(f"A última atualização ({quando}) não terminou bem. Tente de novo; se o erro continuar, os detalhes estão "
                   f"[no GitHub]({u['url']}). Os dados anteriores continuam valendo.")


@st.fragment(run_every=15)
def acompanhar(token):
    u, erro, rodando = situacao_rotina(token)
    if rodando:
        st.info("Atualização em andamento: baixando e processando os arquivos da CGU. Leva uns 5 minutos; "
                "pode continuar usando o app, esta mensagem se atualiza sozinha.", icon="⏳")
        if erro:
            st.caption(erro)
    else:
        st.session_state.pop("disparo", None)
        gravacao_dados.clear()
        st.rerun(scope="app")


# ---------------- cabeçalho, abas e rodapé ----------------
PAGINAS = [
    st.Page(pagina_ia, title="Pedidos e respostas (IA)", url_path="respostas", default=True),
    st.Page(pagina_falabr, title="FalaBR", url_path="falabr"),
    st.Page(pagina_dataprev, title="A Dataprev na LAI", url_path="dataprev"),
    st.Page(pagina_atualizar, title="Atualizar dados", url_path="atualizar"),
]
pg = st.navigation(PAGINAS, position="hidden")
dados = info_dados(versao())
legendas = ["Busca e sugestão de resposta", f"{dados['ano_f']} · todos os órgãos",
            f"{dados['anos'][0]}–{dados['anos'][1]} · FalaBR + Busca LAI", "Arquivos da CGU"]

lg = logos()
with st.container(horizontal=True, vertical_alignment="center", key="cab"):
    st.html(f'<div class="marca"><img class="logo-clara" alt="Dataprev" src="data:image/png;base64,{lg["cor"]}">'
            f'<img class="logo-escura" alt="Dataprev" src="data:image/png;base64,{lg["branca"]}"><span class="sep"></span>'
            '<span class="nome"><b>Painel L(AI)</b>Lei de Acesso à Informação · dados abertos da CGU</span></div>', width="stretch")
    st.segmented_control("Tema", list(TEMAS), default="Automático", required=True, key="tema", label_visibility="collapsed")
with st.container(horizontal=True, key="abas"):
    for i, p in enumerate(PAGINAS):
        with st.container(key=f"aba{i}", width="content"):
            st.page_link(p)

atual = next((i for i, p in enumerate(PAGINAS) if p.url_path == pg.url_path), 0)
estilo(tema_atual(), atual, legendas)
pg.run()
st.html(f'<div class="rodape-lai">Elaborado por: <a href="mailto:{AUTOR}">{AUTOR}</a>'
        ' <span class="muted">· Painel LAI · Dataprev · dados abertos da CGU</span></div>')
