"""Assistente de respostas LAI no servidor (Streamlit).

Mesmas regras de codigo/ia_respostas.js (versão do navegador):
- histórico: só pedidos com decisão, com resposta publicada e SEM NENHUM recurso (FalaBR ou Busca LAI);
- busca BM25 local no histórico e na legislação (legislacao/ na raiz);
- prompt único em codigo/prompt_ia.md;
- referências mostradas = trechos enviados ([H#]/[L#]), nunca texto livre do modelo.
A chave do Bedrock vem de st.secrets/variável de ambiente e nunca é gravada em arquivo.
"""
import io, json, math, os, re, unicodedata
from collections import Counter
from datetime import date

import requests

from lai.legislacao import legislacao

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
URL = "https://bedrock-mantle.sa-east-1.api.aws/v1/chat/completions"
MODELO = "zai.glm-5"
MAX_TOKENS, TIMEOUT = 2000, 150
LIM = {"pedido": 4000, "hist": 8, "leg": 6, "histPedido": 900, "histResp": 1800, "legTexto": 1800, "total": 60000}
AVISO = "A IA pode cometer erros. O respondente é responsável pela revisão e pela versão final da resposta."
URL_BUSCA = "https://buscalai.cgu.gov.br/busca/{}"

# ---------- texto ----------
STOP = set(("a o e de da do das dos em no na nos nas um uma uns umas para pra por com sem que se ao aos as os ou mais menos como qual quais "
            "sobre entre ate pelo pela pelos pelas este esta estes estas esse essa esses essas isso isto aquele aquela seu sua seus suas meu minha meus minhas "
            "ja nao sim ser sao foi era tem ter ha sera seja sejam the of and solicito solicita solicitar gostaria venho vem favor prezados prezado prezada "
            "senhor senhora att atenciosamente obrigado obrigada cordialmente lei acesso informacao informacoes pedido pedidos dataprev empresa nos voce voces "
            "tambem cada todo todos toda todas qualquer onde quando quem porque pois assim entao muito muita ainda apenas sendo forma bem desde").split())
SUF = ["amentos", "imentos", "amento", "imento", "mente", "idades", "idade", "coes", "soes", "cao", "sao", "oes", "aes", "ais", "eis", "ois", "res", "les", "es", "s"]


def _norm(s):
    return "".join(c for c in unicodedata.normalize("NFD", s or "") if not unicodedata.combining(c)).lower()


def termos(s):
    out = []
    for t in re.split(r"[^a-z0-9]+", _norm(s)):
        if len(t) < 3 or t in STOP or (t.isdigit() and len(t) < 4):
            continue
        for x in SUF:
            if len(t) - len(x) >= 4 and t.endswith(x):
                t = t[: -len(x)]
                break
        out.append(t[:10])
    return out


def dbr(iso):
    return f"{iso[8:10]}/{iso[5:7]}/{iso[:4]}" if iso else ""


def corta(s, n):
    s = re.sub(r"\s+", " ", s or "").strip()
    return s[:n] + "…" if len(s) > n else s


# ---------- BM25 ----------
class Indice:
    def __init__(self, docs, texto_de):
        self.docs, self.tf, self.df = docs, [], Counter()
        soma = 0
        for d in docs:
            ts = termos(texto_de(d))
            m = Counter(ts)
            self.df.update(m.keys())
            self.tf.append((m, len(ts)))
            soma += len(ts)
        self.N = len(docs)
        self.avg = soma / max(1, self.N)

    def buscar(self, consulta, k, k1=1.2, b=0.75):
        q = list(dict.fromkeys(termos(consulta)))
        if not q or not self.N:
            return []
        idf = {t: math.log(1 + (self.N - self.df.get(t, 0) + 0.5) / (self.df.get(t, 0) + 0.5)) for t in q}
        res = []
        for i, (m, n) in enumerate(self.tf):
            s = sum(idf[t] * m[t] * (k1 + 1) / (m[t] + k1 * (1 - b + b * n / self.avg)) for t in q if t in m)
            if s > 0:
                res.append((s, i))
        res.sort(key=lambda x: -x[0])
        return [(self.docs[i], s) for s, i in res[:k]]


# ---------- base ----------
class Base:
    """Índices do histórico (sem recursos) e da legislação, montados a partir de codigo/dados_v2.json."""

    def __init__(self, dados_path=os.path.join(RAIZ, "codigo", "dados_v2.json"), pasta_leg=None):
        with open(dados_path, encoding="utf-8") as f:
            D = json.load(f)
        com_recurso = {r[0] for lst in D.get("recursos", {}).values() for r in lst}
        docs, self.excluidos = [], 0
        for a in map(str, D["anos"]):
            for p in D.get("pedidos", {}).get(a, []):
                if not p.get("decisao") or p["decisao"] == "(sem decisão)" or len((p.get("resposta") or "").strip()) < 40:
                    continue
                if p["id"] in com_recurso or p.get("recursos"):
                    self.excluidos += 1
                    continue
                docs.append(p)
        self.n = len(docs)
        self.anos = D["anos"]
        self.ref = D["porAno"][str(D["anos"][-1])].get("ref")
        self.ih = Indice(docs, lambda p: f"{p.get('resumo', '')} {p.get('resumo', '')} {p.get('pedido', '')} {p.get('assunto', '')}")
        self.leg = legislacao(pasta_leg) if pasta_leg else legislacao()
        self.il = Indice(self.leg, lambda l: f"{l['norma']} {l['artigo']} {l['texto']}")

    def montar(self, pedido):
        """Devolve (refs, mensagem). refs = [{tag, tipo:'H'|'L', p|l}] na ordem enviada."""
        ano_atual = date.today().year

        def recencia(p):
            try:
                a = int(str(p.get("data", ""))[:4])
            except ValueError:
                a = 2012
            return max(0.0, 1 - (ano_atual - a) / 12)

        cand = [(p, s * (1 + 0.2 * recencia(p))) for p, s in self.ih.buscar(pedido, LIM["hist"] * 2)]
        cand.sort(key=lambda x: -x[1])
        hist = [{"tag": f"H{i + 1}", "tipo": "H", "p": p} for i, (p, _) in enumerate(cand[: LIM["hist"]])]
        leg = [{"tag": f"L{i + 1}", "tipo": "L", "l": l} for i, (l, _) in enumerate(self.il.buscar(pedido, LIM["leg"]))]
        partes = [f"NOVO PEDIDO RECEBIDO:\n{pedido}\n"]
        partes.append("TRECHOS DE LEGISLAÇÃO:" + ("" if leg else "\n(nenhum trecho de legislação disponível)"))
        for r in leg:
            l = r["l"]
            partes.append(f"[{r['tag']}] {l['norma']}{' — ' + l['artigo'] if l['artigo'] else ''}\n{corta(l['texto'], LIM['legTexto'])}")
        partes.append("\nRESPOSTAS ANTERIORES DA DATAPREV A PEDIDOS PARECIDOS (todas sem recurso):" + ("" if hist else "\n(nenhuma resposta anterior parecida)"))
        for r in hist:
            p = r["p"]
            anx = [x[0] for x in p.get("anexos") or [] if re.search("resposta", x[2] if len(x) > 2 else "", re.I)]
            resumo = p.get("resumo") or ""
            partes.append(
                f"[{r['tag']}] Protocolo {p['prot']}, pedido em {dbr(p.get('data'))}, respondido em {dbr(p.get('dataResp'))}, "
                f"assunto: {p.get('assunto')}, decisão: {p.get('decisao')}\n"
                f"Pedido: {corta((resumo + ' — ' if resumo and resumo != '-' else '') + (p.get('pedido') or ''), LIM['histPedido'])}\n"
                f"Resposta ({len(p.get('resposta') or '')} caracteres): {corta(p.get('resposta'), LIM['histResp'])}\n"
                f"Arquivos anexados à resposta: {', '.join(anx) if anx else 'nenhum'}")
        msg = "\n\n".join(partes)[: LIM["total"]]
        return hist + leg, msg


# ---------- IA ----------
def prompt():
    with open(os.path.join(RAIZ, "codigo", "prompt_ia.md"), encoding="utf-8") as f:
        return f.read()


class ErroIA(Exception):
    pass


def chamar(msg, chave, sessao=requests):
    try:
        r = sessao.post(URL, timeout=TIMEOUT, headers={"Content-Type": "application/json", "Authorization": "Bearer " + chave},
                        json={"model": MODELO, "max_tokens": MAX_TOKENS, "temperature": 0.2,
                              "messages": [{"role": "system", "content": prompt()}, {"role": "user", "content": msg}]})
    except requests.Timeout:
        raise ErroIA("A IA demorou demais para responder. Tente de novo.")
    except requests.RequestException:
        raise ErroIA("Não foi possível falar com o serviço de IA.")
    if r.status_code in (401, 403):
        raise ErroIA("Chave da IA recusada (sem permissão ou expirada). Confira BEDROCK_API_KEY nos secrets do app.")
    if r.status_code == 429:
        raise ErroIA("Limite de uso da IA atingido. Aguarde um pouco e tente de novo.")
    if not r.ok:
        try:
            j = r.json(); det = (j.get("error") or {}).get("message") if isinstance(j.get("error"), dict) else j.get("error") or j.get("message")
        except ValueError:
            det = ""
        raise ErroIA(f"O serviço de IA respondeu com erro {r.status_code}{': ' + str(det)[:200] if det else ''}.")
    try:
        txt = r.json()["choices"][0]["message"]["content"] or ""
    except (ValueError, KeyError, IndexError):
        raise ErroIA("A IA respondeu num formato inesperado.")
    txt = re.sub(r"(?is)<think>.*?</think>", "", txt).strip()
    if not txt:
        raise ErroIA("A IA não devolveu texto. Tente de novo.")
    return txt


# ---------- saída ----------
def separar(texto):
    """Separa a resposta ao cidadão, as notas para o respondente e descarta a linha 'Referências usadas:'."""
    resto = re.sub(r"(?is)\n*\s*Refer[êe]ncias usadas:[^\n]*\s*$", "", texto).strip()
    notas = ""
    m = re.search(r"(?i)\n\s*NOTAS PARA O RESPONDENTE:?\s*\n?", resto)
    if m:
        notas, resto = resto[m.end():].strip(), resto[: m.start()].strip()
    return resto, notas


def citadas(texto, refs):
    tags = {r["tag"] for r in refs}
    vistas = [t[1:-1] for t in re.findall(r"\[(?:H|L)\d+\]", texto)]
    return {t for t in vistas if t in tags}, sorted({t for t in vistas if t not in tags})


def resumo_util(p):
    r = p.get("resumo") or ""
    return r if len(re.sub(r"\W", "", r)) >= 4 else (p.get("pedido") or "")


def rotulo(r):
    if r["tipo"] == "H":
        p = r["p"]
        return f"Resposta anterior — protocolo {p['prot']}, {dbr(p.get('data'))}, {p.get('assunto')}, {p.get('decisao')}: {corta(resumo_util(p), 120)}"
    l = r["l"]
    return f"{l['norma']}{' — ' + l['artigo'] if l['artigo'] else ''}"


def link(r):
    return URL_BUSCA.format(r["p"]["id"]) if r["tipo"] == "H" else None


def refs_texto(refs, cit):
    lista = [r for r in refs if not cit or r["tag"] in cit]
    return [f"[{r['tag']}] {rotulo(r)}" + (f" — {link(r)}" if link(r) else "") for r in lista]


def texto_completo(resposta, notas, refs, cit):
    t = f"SUGESTÃO DE RESPOSTA (rascunho gerado com IA)\n\n{resposta}\n\n"
    if notas:
        t += f"NOTAS PARA O RESPONDENTE (não enviar ao cidadão):\n{notas}\n\n"
    return t + "Referências:\n" + "\n".join(refs_texto(refs, cit)) + f"\n\nAviso: {AVISO}"


def docx(pedido, resposta, notas, refs, cit):
    """Gera o .docx (bytes) com aviso, pedido, sugestão, notas e referências."""
    from docx import Document
    from docx.shared import Pt, RGBColor

    doc = Document()
    st = doc.styles["Normal"]; st.font.name = "Calibri"; st.font.size = Pt(11)

    def par(texto, b=False, i=False, sz=11, cor=None):
        run = doc.add_paragraph().add_run(texto)
        run.bold, run.italic, run.font.size = b, i, Pt(sz)
        if cor:
            run.font.color.rgb = RGBColor.from_string(cor)

    par("Sugestão de resposta a pedido LAI", b=True, sz=16, cor="0066B3")
    par(f"Rascunho gerado com IA em {date.today().strftime('%d/%m/%Y')} · Painel LAI · Dataprev", i=True, sz=9, cor="5D6874")
    par("Aviso: " + AVISO, b=True, sz=10, cor="B5650A")
    par("Pedido recebido", b=True, sz=12)
    for l in pedido.splitlines():
        par(l, sz=10, cor="444444")
    par("Sugestão de resposta", b=True, sz=12)
    for l in resposta.splitlines():
        par(l)
    if notas:
        par("Notas para o respondente (não enviar ao cidadão)", b=True, sz=12)
        for l in notas.splitlines():
            par(l, sz=10, cor="444444")
    par("Referências", b=True, sz=12)
    for t in refs_texto(refs, cit):
        par(t, sz=10)
    buf = io.BytesIO(); doc.save(buf)
    return buf.getvalue()
