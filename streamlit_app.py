"""Painel LAI · Dataprev — app Streamlit.

Páginas (nesta ordem): Pedidos e respostas (IA) · FalaBR · A Dataprev na LAI · Atualizar dados.
Segredos (Streamlit secrets ou variáveis de ambiente), nunca no repositório:
    BEDROCK_API_KEY  chave da API do Bedrock (endpoint compatível com OpenAI)
    APP_PASSWORD     senha que libera a IA (sem ela a IA fica desligada)
Rodar localmente: streamlit run streamlit_app.py
"""
import base64, html, json, os, re, time
from datetime import date

import streamlit as st

from lai import ia
from lai.preparar import HTML, RAIZ, preparar

REPO = os.environ.get("GITHUB_REPO", "tamerpedro/painel-lai-dataprev")  # dono/nome do repositório no GitHub (público)
AUTOR = "pedro.tamer@dataprev.gov.br"
LIMITE_HORA = 30  # gerações por sessão por hora

st.set_page_config(page_title="Painel LAI · Dataprev", page_icon="📄", layout="wide")


def segredo(nome):
    try:
        v = st.secrets.get(nome)
    except Exception:  # sem secrets.toml
        v = None
    return (v or os.environ.get(nome) or "").strip()


@st.cache_resource(show_spinner="Preparando os painéis (só na primeira abertura)…")
def arquivos():
    return preparar()


@st.cache_resource(show_spinner="Carregando a base de respostas e a legislação…")
def base():
    arquivos()
    return ia.Base()


@st.cache_data(show_spinner=False)
def painel_html(qual):
    """HTML do painel, ajustado para dentro do Streamlit: sem cabeçalho, botões e rodapé próprios."""
    with open(arquivos()[qual], encoding="utf-8") as f:
        h = f.read()
    css = ("<style>.wrap > .topo, #atualizar, .rodape, .autoria, #ia, h2.secao:has(+ #ia) { display: none !important; }"
           " .wrap { padding-top: 8px !important; }</style>")
    h = h.replace("<html lang=\"pt-BR\">", "<html lang=\"pt-BR\" data-theme=\"claro\">", 1)
    return h.replace("</head>", css + "</head>", 1)


def info_dados():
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


CSS = """<style>
.cit { color: #0066B3; background: #e8f2fa; border-radius: 4px; padding: 0 3px; font-size: .85em; }
.rascunho { border: 1px solid #d6dde4; border-radius: 10px; padding: 14px 16px; background: #fff; line-height: 1.6; }
.notas { border-left: 3px solid #f1c40f; padding: 6px 12px; background: #fffbea; border-radius: 0 8px 8px 0; font-size: .93em; }
.rodape-lai { text-align: center; color: #3c4650; font-size: 14px; padding: 8px 0 4px; }
</style>"""


# ---------------- páginas ----------------
def pagina_ia():
    st.subheader("Sugestão de resposta com IA")
    b = base()
    st.caption(f"A IA consulta a legislação e as respostas anteriores da Dataprev que **não geraram recurso** e sugere uma resposta citando as "
               f"referências usadas. Base: {b.n:,} respostas sem recurso ({b.excluidos:,} descartadas por terem gerado recurso) e "
               + (f"{len(b.leg):,} trechos de legislação." if b.leg else "nenhuma legislação carregada ainda (a IA usará só o histórico).").replace(",", "."))

    chave, senha = segredo("BEDROCK_API_KEY"), segredo("APP_PASSWORD")
    if not chave or not senha:
        falta = " e ".join(n for n, v in (("BEDROCK_API_KEY", chave), ("APP_PASSWORD", senha)) if not v)
        st.info(f"A IA ainda não está configurada neste app: falta {falta} nos secrets. Os painéis das outras páginas funcionam normalmente.")
    elif not st.session_state.get("liberado"):
        with st.form("senha"):
            s = st.text_input("Senha de acesso à IA", type="password")
            if st.form_submit_button("Entrar"):
                if s == senha:
                    st.session_state.liberado = True
                    st.rerun()
                st.error("Senha incorreta.")
        return
    ativa = bool(chave and senha and st.session_state.get("liberado"))
    gerador(b, chave, ativa)


@st.fragment
def gerador(b, chave, ativa):
    pedido = st.text_area("Novo pedido", height=180, max_chars=ia.LIM["pedido"], placeholder="Cole aqui o texto do pedido recebido…")
    ciente = st.checkbox("**A IA pode cometer erros.** Estou ciente de que sou responsável por revisar a sugestão e pela versão final da resposta enviada ao cidadão.")
    agora = time.time()
    usos = [t for t in st.session_state.get("usos", []) if agora - t < 3600]
    pode = ativa and ciente and len(pedido.strip()) >= 20 and len(usos) < LIMITE_HORA
    if ativa and len(usos) >= LIMITE_HORA:
        st.warning(f"Limite de {LIMITE_HORA} sugestões por hora nesta sessão. Tente de novo mais tarde.")
    if st.button("Gerar sugestão", type="primary", disabled=not pode):
        st.session_state.usos = usos + [agora]
        with st.spinner("Buscando referências e gerando a sugestão… (pode levar até 1 minuto)"):
            refs, msg = b.montar(pedido.strip())
            try:
                texto = ia.chamar(msg, chave)
            except ia.ErroIA as e:
                st.error(str(e))
                return
        resposta, notas = ia.separar(texto)
        cit, inventadas = ia.citadas(texto, refs)
        st.session_state.ult = {"pedido": pedido.strip(), "resposta": resposta, "notas": notas, "refs": refs, "cit": cit, "inventadas": inventadas}

    u = st.session_state.get("ult")
    if not u:
        return
    refs, cit = u["refs"], u["cit"]
    st.markdown("##### Sugestão de resposta (rascunho)")
    st.markdown(f'<div class="rascunho">{com_citacoes(u["resposta"], refs)}</div>', unsafe_allow_html=True)
    if not cit:
        st.warning("A IA não indicou nenhuma referência válida no texto. Revise com atenção redobrada.")
    if u["inventadas"]:
        st.warning(f"A IA citou {', '.join('[' + t + ']' for t in u['inventadas'])}, que não estão entre as fontes enviadas: confira e remova essas marcações.")
    if u["notas"]:
        st.markdown("##### Notas para o respondente <small>(não vão para o cidadão)</small>", unsafe_allow_html=True)
        st.markdown(f'<div class="notas">{com_citacoes(u["notas"], refs)}</div>', unsafe_allow_html=True)

    completo = ia.texto_completo(u["resposta"], u["notas"], refs, cit)
    c1, c2 = st.columns([1, 1])
    with c1:
        with st.popover("Copiar texto", width="stretch"):
            st.caption("Use o ícone de copiar no canto do quadro.")
            st.code(completo, language=None, wrap_lines=True)
    with c2:
        st.download_button("Exportar para Word", ia.docx(u["pedido"], u["resposta"], u["notas"], refs, cit),
                           file_name=f"sugestao_resposta_LAI_{date.today().isoformat()}.docx", width="stretch",
                           mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document")

    st.markdown("##### Referências")
    linhas = []
    for r in [r for r in refs if r["tag"] in cit] + [r for r in refs if r["tag"] not in cit]:
        lk = f' · <a href="{esc(ia.link(r))}" target="_blank">abrir na Busca LAI</a>' if ia.link(r) else ""
        est = "citada na sugestão" if r["tag"] in cit else "consultada, não citada"
        borda = "#0066B3" if r["tag"] in cit else "#d6dde4"
        linhas.append(f'<div style="border-left:3px solid {borda};padding:2px 0 2px 10px;margin:4px 0;font-size:13.5px">'
                      f'<b>[{r["tag"]}]</b> {esc(ia.rotulo(r))}{lk} <span style="color:#5d6874">· {est}</span></div>')
    st.markdown("".join(linhas) or "Nenhuma referência foi encontrada para este pedido.", unsafe_allow_html=True)
    st.caption("Rascunho gerado com IA. " + ia.AVISO)


def pagina_falabr():
    st.iframe(painel_html("falabr"), height="content")


def pagina_dataprev():
    st.iframe(painel_html("dataprev"), height="content")


def pagina_atualizar():
    st.subheader("Atualizar dados")
    i = info_dados()
    c1, c2 = st.columns(2)
    c1.metric("FalaBR (todos os órgãos)", str(i["ano_f"]), f"dados até {ia.dbr(i['ref_f'])}", delta_color="off", delta_arrow="off")
    c2.metric("A Dataprev na LAI", f"{i['anos'][0]}–{i['anos'][1]}", f"dados até {ia.dbr(i['ref_dp'])}", delta_color="off", delta_arrow="off")
    wf = f"https://github.com/{REPO}/actions/workflows/atualizar-dados.yml"
    st.markdown(f"""
Os dados são atualizados **automaticamente toda segunda-feira** por uma rotina no GitHub, que baixa os arquivos abertos da CGU
(pedidos, recursos e Busca LAI do ano corrente), processa e grava no repositório. O app é reimplantado sozinho logo depois.

**Para atualizar agora:** abra a [rotina de atualização no GitHub]({wf}), clique em **Run workflow** e aguarde uns minutos
(é preciso ter permissão de escrita no repositório).

**Legislação usada pela IA:** envie os arquivos `.md` ou `.txt` para a pasta
[`legislacao/`](https://github.com/{REPO}/tree/main/legislacao) do repositório (veja as instruções lá).
""")
    st.markdown("**Painel offline (arquivo único, com IA no navegador):**")
    if st.button("Preparar o arquivo para baixar"):
        with open(arquivos()["unificado"], "rb") as f:
            st.download_button("Baixar painel_lai_unificado.html", f.read(), file_name="painel_lai_unificado.html", mime="text/html")


# ---------------- navegação ----------------
st.markdown(CSS, unsafe_allow_html=True)
with open(os.path.join(RAIZ, "codigo", "logo_cor.b64")) as f:
    st.logo(base64.b64decode(f.read().strip()), size="large")
pg = st.navigation([
    st.Page(pagina_ia, title="Pedidos e respostas (IA)", url_path="respostas", default=True),
    st.Page(pagina_falabr, title="FalaBR", url_path="falabr"),
    st.Page(pagina_dataprev, title="A Dataprev na LAI", url_path="dataprev"),
    st.Page(pagina_atualizar, title="Atualizar dados", url_path="atualizar"),
], position="top")
pg.run()
st.divider()
st.markdown(f'<div class="rodape-lai">Elaborado por: <a href="mailto:{AUTOR}">{AUTOR}</a> · Painel LAI · Dataprev · dados abertos da CGU</div>',
            unsafe_allow_html=True)
