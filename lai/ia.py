"""Assistente de respostas LAI no servidor (Streamlit).

Mesmas regras de codigo/ia_respostas.js (versão do navegador):
- histórico: pedidos com decisão e com resposta publicada, COM ou SEM recurso; os recursos (FalaBR ou Busca LAI)
  acompanham cada resposta como informação, sem excluir nem rebaixar a resposta;
- busca BM25 local no histórico; a legislação (legislacao/ na raiz) é escolhida pelo mapa temático
  (codigo/temas_legislacao.json), pelos dispositivos citados nas respostas anteriores mais parecidas e, só para
  completar, por BM25 no núcleo LAI + Decreto 7.724 + Enunciados da CGU;
- prompt único em codigo/prompt_ia.md; saída em três partes: resposta ao cidadão, fundamentação (uso interno) e notas;
- a saída é conferida (minuta vazia, genérica ou que só remete a pedidos anteriores → uma nova tentativa) e as
  citações legais são comparadas com as fontes enviadas;
- referências mostradas = trechos enviados ([H#]/[L#]), nunca texto livre do modelo.
A chave do Bedrock vem de st.secrets/variável de ambiente e nunca é gravada em arquivo.
"""
import io, json, math, os, re, unicodedata
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date

import requests

from lai.legislacao import legislacao

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
URL = "https://bedrock-mantle.sa-east-1.api.aws/v1/chat/completions"
MODELO = "zai.glm-5"
# zai.glm-5 no Bedrock: contexto de 200 mil tokens e saída de até 128 mil. Uma consulta usa ~5 a 12 mil tokens de
# entrada; 8 mil de saída cobrem pedidos com muitas perguntas (só o que é gerado é cobrado).
MAX_TOKENS, TIMEOUT = 8000, 240
MIN_PERGUNTAS = 3  # a partir de quantas perguntas numeradas a cobertura da minuta é conferida
# Pedidos com muitas perguntas numeradas (>= blocoMin) vão em blocos de ~blocoTam perguntas (no máximo blocoMax
# blocos), cada um com a sua busca e a sua chamada à IA, até `paralelo` ao mesmo tempo; depois são consolidados.
LIM = {"blocoMin": 16, "blocoTam": 12, "blocoMax": 8, "paralelo": 3, "pedido": 8000, "hist": 8, "histTop": 3, "leg": 8, "legTema": 5, "legPrec": 3, "legBusca": 3,
       "histPedido": 900, "histResp": 1800, "histRespTop": 3500, "legTexto": 2000, "total": 60000}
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


def palavras(s):
    """Texto sem acentos, só letras/números, entre espaços: para achar gatilhos no início de palavra."""
    return " " + re.sub(r"[^a-z0-9]+", " ", _norm(s)).strip() + " "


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


# ---------- legislação: mapa temático e citações ----------
def temas_json():
    with open(os.path.join(RAIZ, "codigo", "temas_legislacao.json"), encoding="utf-8") as f:
        return json.load(f)


TEMAS = temas_json()
NORMAS = TEMAS["normas"]
RE_NORMA = [(k, re.compile(v["padrao"])) for k, v in NORMAS.items() if k != "ENUN"]  # enunciado não tem "art."
RE_OUTRA = re.compile(TEMAS["outraNorma"])
RE_ART = re.compile(r"\bart(?:igo)?s?\.?\s*(\d+(?:\s*[o\u00ba\u00b0])?(?:-[a-z]\b)?(?:\s*(?:,|e)\s*\d+(?:\s*[o\u00ba\u00b0])?(?:-[a-z]\b)?)*)")
RE_NUM = re.compile(r"(\d+)(?:\s*[o\u00ba\u00b0])?(-[a-z]\b)?")
RE_PAR = re.compile(r"^\s*,?\s*(?:caput|\u00a7\s*(\d+)|paragrafo unico)")
# Continuação de lista: "arts. 173 da Constituição, 155 da Lei 6.404 e 86, § 4º da Lei 13.303".
RE_CONT = re.compile(r"(?:,|\be\b)\s*(\d+)(?:\s*[o\u00ba\u00b0])?(-[a-z]\b)?\s*(?:,\s*(?:\u00a7\s*(\d+)\s*[o\u00ba\u00b0]?|inciso\s+[ivxlc]+|[ivxlc]+\b)\s*)?,?\s*(?:da|do)\s")
RE_ENUN = re.compile(r"\benunciados?\s*(?:da\s*)?(?:cgu\s*)?(?:n[o\u00ba\u00b0.]*\s*)?(\d+)\s*/\s*(\d{4})")


def chave_norma(nome):
    """Chave (LAI, DEC, …) a partir do nome da norma na 1ª linha do arquivo."""
    for k, v in NORMAS.items():
        if v["nome"] in (nome or ""):
            return k
    return None


def art_rotulo(num, suf=""):
    n = int(num)
    return f"Art. {n}{'º' if n < 10 else ''}{(suf or '').upper()}"


def art_base(artigo):
    """'Art. 7º (parte 2)' -> 'Art. 7º'; 'Enunciado nº 12/2023 — Informação pessoal' -> 'Enunciado nº 12/2023'."""
    a = re.sub(r" \(parte \d+\)$", "", artigo or "")
    return a.split(" — ")[0].strip()


def _norma_em(txt, para_tras=False):
    """Norma citada num pedaço de texto normalizado: a primeira (ou a última, olhando para trás)."""
    achadas = []
    for k, rx in RE_NORMA:
        for m in rx.finditer(txt):
            achadas.append((m.start(), 0, k))
    for m in RE_OUTRA.finditer(txt):
        achadas.append((m.start(), 1, "OUTRA"))
    if not achadas:
        return None
    achadas.sort(key=lambda x: (x[0], x[1]))
    if para_tras:
        achadas.reverse()
    pos, _, k = achadas[0]
    if k == "OUTRA":
        # "Lei nº 12.527" começa com "Lei nº": se uma norma conhecida vem logo depois, é ela.
        conhecida = [a for a in achadas if a[2] != "OUTRA" and 0 <= a[0] - pos <= 30]
        if conhecida:
            return conhecida[0][2]
    return k


def _colada(tras):
    """Norma escrita logo antes do artigo ("Lei nº 12.527/2011, art. 22")."""
    melhor, fim = None, -1
    for k, rx in RE_NORMA:
        for m in rx.finditer(tras):
            if m.end() > fim and re.fullmatch(r"[^a-z]{0,14}", tras[m.end():]):
                melhor, fim = k, m.end()
    return melhor


def citacoes(texto):
    """Dispositivos citados num texto livre: [{norma, artigo, par}] (norma None = não identificada; OUTRA = fora da biblioteca)."""
    t = _norm(texto)
    out, vistos = [], set()
    arts = list(RE_ART.finditer(t))
    for i, m in enumerate(arts):
        fim = arts[i + 1].start() if i + 1 < len(arts) else len(t)
        frente = t[m.end(): min(m.end() + 160, fim)]
        ini = arts[i - 1].end() if i else 0
        tras = t[max(ini, m.start() - 60): m.start()]
        k = _colada(tras) or _norma_em(frente) or _norma_em(tras, True)
        nums = RE_NUM.findall(m.group(1))
        pm = RE_PAR.match(frente) if len(nums) == 1 else None
        achados = [(k, num, suf, pm.group(1) if pm and pm.group(1) else None) for num, suf in nums]
        if len(nums) == 1 and re.match(r"art(?:igo)?s", m.group(0)):
            for cm in RE_CONT.finditer(frente):
                k2 = _norma_em(frente[cm.end(): cm.end() + 80])
                if k2:
                    achados.append((k2, cm.group(1), cm.group(2) or "", cm.group(3)))
        for kk, num, suf, par in achados:
            c = (kk, art_rotulo(num, suf))
            if c not in vistos:
                vistos.add(c)
                out.append({"norma": kk, "artigo": c[1], "par": par})
    for m in RE_ENUN.finditer(t):
        c = ("ENUN", f"Enunciado nº {int(m.group(1))}/{m.group(2)}")
        if c not in vistos:
            vistos.add(c)
            out.append({"norma": "ENUN", "artigo": c[1], "par": None})
    return out


def nome_citacao(c):
    if c["norma"] == "ENUN":
        return c["artigo"] + " da CGU"
    r = NORMAS.get(c["norma"], {}).get("rotulo") if c["norma"] else None
    return c["artigo"].replace("Art.", "art.") + ((" do " if r.startswith(("Decreto", "ADCT")) else " da ") + r if r else "")


# ---------- perguntas numeradas ----------
RE_PERG = re.compile(r"(?:^|[\s:;?!.])\(?(\d{1,3})\s*[).\-–]\s+(?=\S)")
RE_RESP_NUM = re.compile(r"^[ \t]*(?:[-•*][ \t]*)?(?:(?:pergunta|item|quest[aã]o)[ \t]*(?:n[º°o.]*[ \t]*)?)?(\d{1,3})[ \t]*[).\-–:º°]", re.I | re.M)


def perguntas(pedido):
    """Quantas perguntas numeradas em sequência (1, 2, 3…) o pedido tem; 0 se forem menos de MIN_PERGUNTAS."""
    esperado = 1
    for m in RE_PERG.finditer(pedido or ""):
        if int(m.group(1)) == esperado:
            esperado += 1
    return esperado - 1 if esperado - 1 >= MIN_PERGUNTAS else 0


def faixas(nums):
    """[1, 2, 3, 7, 9, 10] -> '1–3, 7, 9–10'."""
    out, nums = [], sorted(nums)
    i = 0
    while i < len(nums):
        j = i
        while j + 1 < len(nums) and nums[j + 1] == nums[j] + 1:
            j += 1
        out.append(str(nums[i]) if i == j else f"{nums[i]}–{nums[j]}")
        i = j + 1
    return ", ".join(out)


def sem_resposta(resposta, n):
    """Números (de 1 a n, ou da lista n) que não aparecem como item na minuta."""
    vistos = {int(x) for x in RE_RESP_NUM.findall(resposta or "")}
    return [k for k in (range(1, n + 1) if isinstance(n, int) else n) if k not in vistos]


def _inicios(pedido):
    """Posição de início de cada pergunta da sequência numerada 1, 2, 3…"""
    out, esperado = [], 1
    for mt in RE_PERG.finditer(pedido or ""):
        if int(mt.group(1)) == esperado:
            ini = mt.start(1)
            out.append(ini - 1 if ini > 0 and pedido[ini - 1] == "(" else ini)
            esperado += 1
    return out


def fecho(pedido):
    """True se, depois da última pergunta numerada, o pedido continua com outros pedidos: uma nova numeração
    (ex.: pedido subsidiário "1. … 2. …") ou um trecho final bem mais longo que as perguntas."""
    n = perguntas(pedido)
    if not n:
        return False
    ini = _inicios(pedido)
    cauda = pedido[ini[-1]:]
    if any(mt.group(1) == "1" for mt in RE_PERG.finditer(cauda)):
        return True
    tams = sorted(ini[k + 1] - ini[k] for k in range(n - 1))
    return len(cauda) > max(400, 4 * tams[len(tams) // 2])


def aviso_fecho(n):
    return (f"ATENÇÃO: depois da pergunta {n}, o pedido continua com outros pedidos ou condições (por exemplo, um pedido "
            f"subsidiário com numeração própria). Atenda também a eles, depois do item {n}, num trecho à parte com a numeração "
            f"desse trecho, sem renumerar as perguntas principais.")


RE_ANEXO = re.compile(r"(?i)\b(?:em|como) anexos?\b|\banexad[oa]s?\b|\bsegue(?:m)? anex")


def anexos(resposta):
    """Itens da minuta que dizem que algo segue em anexo sem o marcador [COMPLETAR] do arquivo; 0 = minuta sem itens
    numerados. O respondente precisa conferir se o arquivo existe."""
    itens = list(re.finditer(r"(?ms)^[ \t]*(\d{1,3})[ \t]*[).\-–:º°](.*?)(?=^[ \t]*\d{1,3}[ \t]*[).\-–:º°]|\Z)", resposta or ""))
    partes = [(int(mt.group(1)), mt.group(2)) for mt in itens] or [(0, resposta or "")]
    return list(dict.fromkeys(k for k, t in partes if RE_ANEXO.search(t) and not RE_COMPLETAR.search(t)))


RE_SECAO = re.compile(r"\s(?:_{5,}\s*(?:[IVXLC]{1,6}\s*[–-]\s+)?|[IVXLC]{1,6}\s*[–-]\s+(?=[A-ZÀ-Ú]))")


def _secao(texto):
    """Título da última seção ("VII – Auditorias") que aparece no texto, sem os traços de separação."""
    t = None
    for mt in re.finditer(r"(?:^|\s)([IVXLC]{1,6}\s*[–-]\s+[A-ZÀ-Ú][^\n]*?)(?=\s+\(?\d{1,3}\s*[).\-–]\s|\s*$)", texto or ""):
        t = re.sub(r"\s*_{3,}.*$", "", mt.group(1)).strip()
    return t or ""


def dividir(pedido):
    """Pedido com LIM['blocoMin'] ou mais perguntas numeradas -> blocos [{i, m, n, de, ate, texto}], cada um com a
    abertura do pedido (contexto) e as suas perguntas com a numeração original; [] se não precisar dividir."""
    n = perguntas(pedido)
    if n < LIM["blocoMin"]:
        return []
    inicios = _inicios(pedido)
    abertura = pedido[: inicios[0]].strip()
    itens = [pedido[inicios[k]: inicios[k + 1] if k + 1 < n else len(pedido)].strip() for k in range(n)]
    # Título de seção colado no fim de uma pergunta ("… 4. Histórico. ____ II – Arquitetura") vai para a pergunta
    # seguinte, e cada bloco leva o título da seção em que começa.
    secoes, secao, com_titulo = [], _secao(abertura), set()
    for k in range(n):
        mt = RE_SECAO.search(itens[k], 3) if k + 1 < n else None
        secoes.append(secao)
        if mt:
            titulo = itens[k][mt.start():].strip()
            itens[k] = itens[k][: mt.start()].strip()
            itens[k + 1] = titulo + "\n" + itens[k + 1]
            secao = _secao(titulo)
            com_titulo.add(k + 1)
    tam = math.ceil(n / min(LIM["blocoMax"], math.ceil(n / LIM["blocoTam"])))
    out = []
    for de in range(1, n + 1, tam):
        ate = min(n, de + tam - 1)
        sec = secoes[de - 1] if de > 1 and de - 1 not in com_titulo else ""
        out.append({"i": len(out) + 1, "n": n, "de": de, "ate": ate,
                    "texto": (abertura + "\n\n" if abertura else "") + (f"(seção do pedido: {sec})\n" if sec else "") + "\n".join(itens[de - 1: ate])})
    for b in out:
        b["m"] = len(out)
    return out


# ---------- recursos ----------
def recursos_de(p, rp):
    """Recursos do pedido: FalaBR (todas as instâncias) ou, sem eles, os publicados na Busca LAI."""
    rows = sorted(rp.get(p["id"], []), key=lambda r: r[4] or "")
    if rows:
        return [{"inst": r[1], "tipo": r[2], "decisao": r[3], "data": r[4]} for r in rows]
    return [{"inst": r.get("inst"), "tipo": r.get("tipo"), "decisao": r.get("decisao"), "data": r.get("data")} for r in p.get("recursos") or []]


def recursos_txt(rec):
    if not rec:
        return "nenhum registrado"
    return f"{len(rec)} — " + "; ".join(
        f"{r['inst']}{' (' + r['tipo'] + ')' if r.get('tipo') and r['tipo'] != '-' else ''}: {r['decisao']}{', em ' + dbr(r['data']) if r.get('data') else ''}"
        for r in rec)


def recursos_curto(rec):
    return "; ".join(f"{r['inst']}: {r['decisao']}" for r in rec)


# ---------- base ----------
class Base:
    """Índices do histórico (com e sem recursos) e da legislação, montados a partir de codigo/dados_v2.json."""

    def __init__(self, dados_path=os.path.join(RAIZ, "codigo", "dados_v2.json"), pasta_leg=None):
        with open(dados_path, encoding="utf-8") as f:
            D = json.load(f)
        self.rp = {}
        for lst in D.get("recursos", {}).values():
            for r in lst:
                self.rp.setdefault(r[0], []).append(r)
        docs, self.com_recurso = [], 0
        for a in map(str, D["anos"]):
            for p in D.get("pedidos", {}).get(a, []):
                if not p.get("decisao") or p["decisao"] == "(sem decisão)" or len((p.get("resposta") or "").strip()) < 40:
                    continue
                if p["id"] in self.rp or p.get("recursos"):
                    self.com_recurso += 1
                docs.append(p)
        self.n = len(docs)
        self.anos = D["anos"]
        self.ref = D["porAno"][str(D["anos"][-1])].get("ref")
        self.ih = Indice(docs, lambda p: f"{p.get('resumo', '')} {p.get('resumo', '')} {p.get('pedido', '')} {p.get('assunto', '')}")
        self.leg = legislacao(pasta_leg) if pasta_leg else legislacao()
        self.por_art = {}
        for i, l in enumerate(self.leg):
            l["_i"] = i
            self.por_art.setdefault((chave_norma(l["norma"]), art_base(l["artigo"])), []).append(l)
        nucleo = [l for l in self.leg if chave_norma(l["norma"]) in TEMAS["nucleo"] and art_base(l["artigo"]) not in ("", "Quadro-resumo", "Observação")]
        self.il = Indice(nucleo, lambda l: f"{l['norma']} {l['artigo']} {l['texto']}")

    # --- legislação pertinente ---
    def trechos(self, norma, artigo, contem=None, par=None):
        partes = self.por_art.get((norma, artigo), [])
        if contem:
            partes = [l for l in partes if contem in l["texto"]] or partes[:1]
        elif par:
            partes = [l for l in partes if re.search(r"§\s*" + par + r"\b", l["texto"])][:1] or partes[:1]
        else:
            partes = partes[:1]
        return partes

    def temas(self, pedido):
        t = palavras(pedido)
        return [tm for tm in TEMAS["temas"] if any(" " + palavras(g).strip() in t for g in tm["gatilhos"])]

    def escolher_leg(self, pedido, hist):
        """[(trecho, [motivos])] na ordem: tema, citação em resposta parecida, busca textual no núcleo."""
        motivos, grupos = {}, {"T": [], "P": [], "B": []}

        def add(l, motivo, g):
            if l["_i"] not in motivos:
                motivos[l["_i"]] = [l, []]
                grupos[g].append(l["_i"])
            if motivo not in motivos[l["_i"]][1]:
                motivos[l["_i"]][1].append(motivo)

        for tm in self.temas(pedido):
            for d in tm["dispositivos"]:
                for l in self.trechos(d["norma"], d["artigo"], d.get("contem")):
                    add(l, f"tema do pedido: {tm['nome']}", "T")
        for r in hist[: LIM["histTop"]]:
            for c in citacoes(corta(r["p"].get("resposta"), LIM["histRespTop"])):
                if c["norma"] in NORMAS:
                    for l in self.trechos(c["norma"], c["artigo"], par=c["par"]):
                        add(l, f"citado na resposta anterior [{r['tag']}]", "P")
        T, P = grupos["T"], grupos["P"]
        ordem = (T[: LIM["legTema"]] + P[: LIM["legPrec"]] + T[LIM["legTema"]:])[: LIM["leg"]]
        if not ordem:
            # Sem tema reconhecido nem citação nos precedentes: completa com a busca textual, só no núcleo
            # (LAI, Decreto 7.724, Enunciados) e só com trechos próximos do melhor resultado.
            achados = self.il.buscar(pedido, LIM["legBusca"])
            for l, s in achados:
                if s >= 0.5 * achados[0][1] and l["_i"] not in motivos:
                    add(l, "semelhança de palavras com o pedido (sem tema reconhecido)", "B")
            ordem += [i for i in grupos["B"] if i not in ordem][: LIM["legBusca"]]
        return [(motivos[i][0], motivos[i][1]) for i in ordem]

    def montar(self, pedido, bloco=None):
        """Devolve (refs, mensagem). refs = [{tag, tipo:'H'|'L', p|l, rec|motivos}] na ordem enviada.
        Com `bloco` (de dividir), a busca e a mensagem usam só o texto do bloco (abertura + as suas perguntas).
        Nada é cortado em silêncio: pedido acima do limite é recusado e, se a mensagem passar do total,
        saem respostas anteriores inteiras (das menos parecidas), que então também saem das referências."""
        if len(pedido) > LIM["pedido"]:
            raise ErroIA(f"O pedido tem {len(pedido):,} caracteres; o limite é {LIM['pedido']:,}.".replace(",", "."))
        ano_atual = date.today().year
        texto = bloco["texto"] if bloco else pedido

        def recencia(p):
            try:
                a = int(str(p.get("data", ""))[:4])
            except ValueError:
                a = 2012
            return max(0.0, 1 - (ano_atual - a) / 12)

        cand = [(p, s * (1 + 0.2 * recencia(p))) for p, s in self.ih.buscar(texto, LIM["hist"] * 2)]
        cand.sort(key=lambda x: -x[1])
        hist = [{"tag": f"H{i + 1}", "tipo": "H", "p": p, "rec": recursos_de(p, self.rp)} for i, (p, _) in enumerate(cand[: LIM["hist"]])]
        leg = [{"tag": f"L{i + 1}", "tipo": "L", "l": l, "motivos": m} for i, (l, m) in enumerate(self.escolher_leg(texto, hist))]
        n = perguntas(pedido)
        if bloco:
            b = bloco
            partes = [f"NOVO PEDIDO RECEBIDO (bloco {b['i']} de {b['m']}: perguntas {b['de']} a {b['ate']} de um pedido com {b['n']} perguntas "
                      f"numeradas; a abertura do pedido vem junto como contexto):\n{texto}\n",
                      f"ATENÇÃO: responda SOMENTE às perguntas {b['de']} a {b['ate']}, uma por item e com a numeração original; as demais são "
                      "respondidas em outros blocos e juntadas depois. "
                      + ("Comece com a saudação e uma frase de introdução; não escreva encerramento nem assinatura." if b["i"] == 1 else
                         "Não escreva saudação nem introdução; termine com o encerramento e a assinatura." if b["i"] == b["m"] else
                         "Não escreva saudação, introdução, encerramento nem assinatura: só os itens.")]
            if b["i"] == b["m"] and fecho(pedido):
                partes.append(aviso_fecho(b["n"]))
        else:
            partes = [f"NOVO PEDIDO RECEBIDO:\n{pedido}\n"]
        if bloco:
            pass  # a instrução do bloco já diz quais perguntas responder
        elif n:
            partes.append(f"ATENÇÃO: o pedido tem {n} perguntas numeradas (1 a {n}). Responda a todas, na mesma ordem e com a mesma numeração.")
            if fecho(pedido):
                partes.append(aviso_fecho(n))
        elif (pedido or "").count("?") >= MIN_PERGUNTAS:
            partes.append("ATENÇÃO: o pedido tem várias perguntas. Responda a cada uma, em itens numerados na ordem em que aparecem.")
        partes.append("TRECHOS DE LEGISLAÇÃO (use só os que se aplicam ao pedido):" + ("" if leg else "\n(nenhum trecho de legislação pertinente encontrado)"))
        for r in leg:
            l = r["l"]
            partes.append(f"[{r['tag']}] {l['norma']}{' — ' + l['artigo'] if l['artigo'] else ''}\n"
                          f"Motivo da seleção: {'; '.join(r['motivos'])}\n{corta(l['texto'], LIM['legTexto'])}")
        partes.append("\nRESPOSTAS ANTERIORES DA DATAPREV A PEDIDOS PARECIDOS (em ordem de semelhança; ter havido recurso não indica, por si só, "
                      "que a resposta estava errada):" + ("" if hist else "\n(nenhuma resposta anterior parecida)"))
        blocos = []
        for i, r in enumerate(hist):
            p = r["p"]
            anx = [x[0] for x in p.get("anexos") or [] if re.search("resposta", x[2] if len(x) > 2 else "", re.I)]
            resumo = p.get("resumo") or ""
            blocos.append(
                f"[{r['tag']}] Protocolo {p['prot']}, pedido em {dbr(p.get('data'))}, respondido em {dbr(p.get('dataResp'))}, "
                f"assunto: {p.get('assunto')}, decisão: {p.get('decisao')}\n"
                f"Pedido: {corta((resumo + ' — ' if resumo and resumo != '-' else '') + (p.get('pedido') or ''), LIM['histPedido'])}\n"
                f"Resposta ({len(p.get('resposta') or '')} caracteres): {corta(p.get('resposta'), LIM['histRespTop'] if i < LIM['histTop'] else LIM['histResp'])}\n"
                f"Arquivos anexados à resposta: {', '.join(anx) if anx else 'nenhum'}\n"
                f"Recursos: {recursos_txt(r['rec'])}")
        while blocos and len("\n\n".join(partes + blocos)) > LIM["total"]:
            blocos.pop()
            hist.pop()
        msg = "\n\n".join(partes + blocos)
        return hist + leg, msg

    # --- geração (um passo ou em blocos) ---
    def sugerir(self, pedido, chave, sessao=requests, progresso=None):
        """Gera a sugestão. Pedidos com muitas perguntas numeradas vão em blocos (até LIM['paralelo'] ao mesmo tempo),
        consolidados numa minuta só; progresso(feitos, total) é chamado a cada bloco pronto. Devolve o mesmo que
        gerar(), mais refs e blocos (0 = um passo só)."""
        blocos = dividir(pedido)
        if not blocos:
            refs, msg = self.montar(pedido)
            return dict(gerar(msg, refs, chave, sessao, pedido=pedido), refs=refs, blocos=0)

        def um(b):
            refs, msg = self.montar(pedido, b)
            try:
                return dict(gerar(msg, refs, chave, sessao, nums=list(range(b["de"], b["ate"] + 1))), refs=refs, bloco=b)
            except ErroIA as e:
                return {"refs": refs, "bloco": b, "erro": str(e), "resposta": "", "fundamentacao": "", "notas": "", "problemas": [], "tentativas": 0}

        res = [None] * len(blocos)
        with ThreadPoolExecutor(LIM["paralelo"]) as ex:
            futs = {ex.submit(um, b): k for k, b in enumerate(blocos)}
            for feitos, f in enumerate(as_completed(futs), 1):
                res[futs[f]] = f.result()
                if progresso:
                    progresso(feitos, len(blocos))
        if all(r.get("erro") for r in res):
            raise ErroIA(res[0]["erro"])
        return consolidar(res, blocos[0]["n"])

    # --- conferência das citações legais ---
    def conferir(self, texto, refs):
        """Avisos sobre dispositivos citados na minuta/fundamentação que não vieram das fontes enviadas."""
        enviados = set()
        for r in refs:
            if r["tipo"] == "L":
                enviados.add((chave_norma(r["l"]["norma"]), art_base(r["l"]["artigo"])))
            else:
                enviados.update((c["norma"], c["artigo"]) for c in citacoes(r["p"].get("resposta") or ""))
        avisos = []
        for c in citacoes(texto):
            nome = nome_citacao(c)
            if c["norma"] in NORMAS and (c["norma"], c["artigo"]) in enviados:
                continue
            if c["norma"] is None:
                avisos.append(f"{c['artigo'].replace('Art.', 'art.')}: a norma não foi identificada — indique a norma ou retire a citação.")
            elif c["norma"] == "OUTRA":
                avisos.append(f"{c['artigo'].replace('Art.', 'art.')} de norma que não está na biblioteca de legislação do app — confira o texto oficial ou retire.")
            elif (c["norma"], c["artigo"]) in self.por_art:
                avisos.append(f"{nome}: não estava entre as fontes enviadas à IA — confira o texto e a pertinência.")
            else:
                avisos.append(f"{nome}: não foi encontrado no texto da norma — provavelmente incorreto.")
        if re.search(r"(?i)legisla[cç][aã]o (vigente|aplic[aá]vel|pertinente|em vigor)|normas? (vigentes|aplic[aá]veis)", texto):
            avisos.append("há fundamento genérico (\"legislação vigente/aplicável\"): indique o dispositivo ou retire.")
        return avisos


# ---------- IA ----------
def prompt():
    with open(os.path.join(RAIZ, "codigo", "prompt_ia.md"), encoding="utf-8") as f:
        return f.read()


class ErroIA(Exception):
    pass


def _post(mensagens, chave, sessao=requests):
    """Chama a IA; devolve (texto, motivo_do_fim)."""
    try:
        r = sessao.post(URL, timeout=TIMEOUT, headers={"Content-Type": "application/json", "Authorization": "Bearer " + chave},
                        json={"model": MODELO, "max_tokens": MAX_TOKENS, "temperature": 0.2,
                              "messages": [{"role": "system", "content": prompt()}] + mensagens})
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
        esc = r.json()["choices"][0]
        txt = esc["message"].get("content") or ""
    except (ValueError, KeyError, IndexError, TypeError, AttributeError):
        raise ErroIA("A IA respondeu num formato inesperado.")
    if isinstance(txt, list):
        txt = "".join(x.get("text", "") for x in txt if isinstance(x, dict))
    txt = re.sub(r"(?is)<think>.*?</think>", "", str(txt)).strip()
    return txt, esc.get("finish_reason")


def chamar(msg, chave, sessao=requests):
    txt, _ = _post([{"role": "user", "content": msg}], chave, sessao)
    if not txt:
        raise ErroIA("A IA não devolveu texto. Tente de novo.")
    return txt


def gerar(msg, refs, chave, sessao=requests, pedido="", nums=None):
    """Chama a IA, separa as partes e confere a minuta; se ela vier vazia, genérica ou só com referências,
    pede uma nova versão uma única vez. Devolve {texto, resposta, fundamentacao, notas, problemas, tentativas, faltando}."""
    msgs, n = [{"role": "user", "content": msg}], (nums if nums is not None else perguntas(pedido))
    for tentativa in (1, 2):
        txt, fim = _post(msgs, chave, sessao)
        partes = separar(txt)
        probs = problemas(partes, refs, fim, n)
        if not probs or tentativa == 2:
            if not txt:
                raise ErroIA("A IA não devolveu texto. Tente de novo.")
            partes.pop("bruta", None)
            return {"texto": txt, **partes, "problemas": probs, "tentativas": tentativa,
                    "faltando": sem_resposta(partes["resposta"], n) if n else []}
        msgs += [{"role": "assistant", "content": txt or "(vazio)"}, {"role": "user", "content": pedido_correcao(probs)}]


def itens_uniformes(resposta, de, ate):
    """Mesmo formato de item em todos os blocos ("12) …") e uma linha em branco entre os itens do bloco."""
    def um(mt):
        k = int(mt.group(2))
        return f"\n\n{k}) " if de <= k <= ate else mt.group(0)
    return re.sub(r"(?:^|\n+)[ \t]*()(\d{1,3})[ \t]*[.)][ \t]+", um, resposta).lstrip("\n")


def consolidar(res, n):
    """Junta os blocos numa minuta só: itens na ordem e no mesmo formato, referências renumeradas sem repetição
    ([H#]/[L#] de cada bloco viram as etiquetas da lista única), fundamentação com uma linha por fonte, notas sem
    repetição (com as perguntas a que se referem), uma linha de "Base:" e uma de "Perguntas sem base:", e as
    perguntas sem resposta. res = [{bloco, refs, resposta, fundamentacao, notas, problemas, tentativas, erro?}]."""
    novas, chaves, conta, probs = [], {}, {"H": 0, "L": 0}, []
    resp, fund, notas, vistas = [], [], {}, set()
    pos_tag, tambem, base, sem_base = {}, {}, {}, set()
    for r in res:
        b, mapa = r["bloco"], {}
        for ref in r["refs"]:
            k = (ref["tipo"], ref["p"]["id"] if ref["tipo"] == "H" else ref["l"]["_i"])
            if k not in chaves:
                conta[ref["tipo"]] += 1
                chaves[k] = dict(ref, tag=f"{ref['tipo']}{conta[ref['tipo']]}")
                novas.append(chaves[k])
            mapa[ref["tag"]] = chaves[k]["tag"]
        estranhas = []

        def retag(s):
            def um(m):
                if m.group(1) in mapa:
                    return f"[{mapa[m.group(1)]}]"
                estranhas.append(m.group(1))
                return f"[{m.group(1)}?]"
            return re.sub(r"\[((?:H|L)\d+)\]", um, s or "")
        faixa = f"perguntas {b['de']}–{b['ate']}"
        if r.get("erro"):
            resp.append(f"[COMPLETAR: respostas às perguntas {b['de']} a {b['ate']}]")
            notas.setdefault(f"a IA não respondeu este bloco: {r['erro']}", set()).update(range(b["de"], b["ate"] + 1))
            continue
        if r["resposta"].strip():
            resp.append(itens_uniformes(r["resposta"].strip(), b["de"], b["ate"]))
        # fundamentação: uma linha por fonte (a primeira descrição), com as outras faixas de perguntas em que foi usada
        for linha in retag(r["fundamentacao"]).splitlines():
            t = linha.strip()
            mt = re.match(r"^(?:[-•*]\s*)?\[((?:H|L)\d+\??)\]", t)
            if not t or (t in vistas and not mt):
                continue
            vistas.add(t)
            if mt and mt.group(1) in pos_tag:
                k = pos_tag[mt.group(1)]
                if fund[k][1] != b["de"]:
                    tambem.setdefault(k, set()).update(range(b["de"], b["ate"] + 1))
                continue
            if mt:
                pos_tag[mt.group(1)] = len(fund)
            fund.append((t, b["de"]))
        # notas: "Base:" e "Perguntas sem base:" de todos os blocos viram uma linha só cada
        for linha in retag(r["notas"]).splitlines():
            t = re.sub(r"^[-•*]\s*", "", linha.strip())
            if not t:
                continue
            mb = re.match(r"(?i)^base\s*:\s*(suficiente|parcial|insuficiente)\b[\s.;:,—–-]*(.*)$", t)
            ms = re.match(r"(?i)^perguntas? sem base\s*:\s*(.*)$", t)
            if mb:
                base.setdefault(mb.group(1).lower(), set()).update(range(b["de"], b["ate"] + 1))
                t = mb.group(2).strip()
            elif ms:
                lista = re.split(r"\s[—–-]\s|\.\s|;\s", ms.group(1))[0]
                for x, y in re.findall(r"(\d{1,3})(?:\s*(?:a|até|–|-)\s*(\d{1,3}))?", lista):
                    sem_base.update(k for k in range(int(x), int(y or x) + 1) if b["de"] <= k <= b["ate"])
                t = ""
            if t:  # a mesma nota em vários blocos aparece uma vez, com todas as perguntas a que se refere
                notas.setdefault(t, set()).update(range(b["de"], b["ate"] + 1))
        # as perguntas que faltaram aparecem uma vez só, em "faltando", para o pedido todo
        probs += [f"bloco {b['i']} ({faixa}): {p}" for p in r["problemas"] if not p.startswith("faltou responder")]
        if estranhas:
            probs.append(f"bloco {b['i']} ({faixa}): citou {', '.join('[' + t + ']' for t in dict.fromkeys(estranhas))}, que não estavam entre as fontes enviadas")
    fund = [t + (f" Também usada nas perguntas {faixas(tambem[k])}." if k in tambem else "") for k, (t, _) in enumerate(fund)]
    topo = []
    if base:
        topo.append("- Base: " + "; ".join(f"{nivel} nas perguntas {faixas(base[nivel])}"
                                            for nivel in ("suficiente", "parcial", "insuficiente") if nivel in base) + ".")
    if sem_base:
        topo.append(f"- Perguntas sem base: {faixas(sem_base)}.")
    notas = topo + [f"- (perguntas {faixas(nums)}) {t}" for t, nums in notas.items()]
    resposta, fundamentacao, notas_txt = "\n\n".join(resp), "\n".join(fund), "\n".join(notas)
    resposta = re.sub(r"\n+(?=(?:atenciosamente|cordialmente|respeitosamente)\b)", "\n\n", resposta, flags=re.I)
    if len(re.findall(r"(?im)^\s*(?:atenciosamente|cordialmente|respeitosamente)\b", resposta)) > 1:
        probs.append("a minuta juntada tem mais de um encerramento ou assinatura; deixe só o do fim")
    return {"texto": f"RESPOSTA AO CIDADÃO:\n{resposta}\n\nFUNDAMENTAÇÃO (uso interno):\n{fundamentacao}\n\nNOTAS PARA O RESPONDENTE:\n{notas_txt}",
            "resposta": resposta, "fundamentacao": fundamentacao, "notas": notas_txt, "problemas": probs,
            "tentativas": sum(r.get("tentativas", 0) for r in res), "faltando": sem_resposta(resposta, n), "refs": novas, "blocos": len(res)}


# ---------- saída ----------
TITULOS = [
    ("resposta", r"RESPOSTA AO CIDAD[ÃA]O|MINUTA(?: DE RESPOSTA)?|SUGEST[ÃA]O DE RESPOSTA"),
    ("fundamentacao", r"FUNDAMENTA[ÇC][ÃA]O(?: E FONTES)?(?: \(?USO INTERNO\)?)?|FONTES (?:UTILIZADAS|CONSULTADAS|USADAS)"),
    ("notas", r"NOTAS PARA O RESPONDENTE|OBSERVA[ÇC][ÕO]ES INTERNAS"),
    ("refs", r"REFER[ÊE]NCIAS(?: USADAS| UTILIZADAS)?"),
]
RE_TIT = re.compile(r"(?im)^[ \t>#*_-]*(" + "|".join(f"(?P<{k}>{v})" for k, v in TITULOS) + r")[ \t*_]*(?::[ \t*_]*|$)")
RE_TAG = re.compile(r"\[((?:H|L)\d+(?:\s*[,;]\s*(?:H|L)?\d+)*)\]")


def etiquetas(texto):
    """'[H1, L2]' e '[H1; H2]' viram '[H1][L2]', para destacar e contar cada etiqueta."""
    def um(m):
        tags, letra = [], "H"
        for t in re.split(r"\s*[,;]\s*", m.group(1)):
            letra = t[0] if t[0] in "HL" else letra
            tags.append(f"[{letra}{t.lstrip('HL')}]")
        return "".join(tags)
    return RE_TAG.sub(um, texto or "")


def sem_markdown(s):
    s = re.sub(r"\*\*|__", "", s or "")
    s = re.sub(r"(?m)^[ \t]*#{1,6}[ \t]+", "", s)
    return s.strip()


def sem_etiquetas(s):
    s = re.sub(r"[ \t]*\[(?:H|L)\d+\]", "", s)
    return re.sub(r"[ \t]+([.,;:])", r"\1", s).strip()


def sem_refs_usadas(s):
    return re.sub(r"(?i)\n*\s*Refer[êe]ncias usadas:[^\n]*\s*$", "", s)


def separar(texto):
    """Separa resposta ao cidadão (sem etiquetas), fundamentação e notas; descarta 'Referências usadas:'.
    'bruta' = resposta ainda com etiquetas, só para a conferência."""
    t = etiquetas(texto).replace("\r\n", "\n")
    marcas = [(m.start(), m.end(), next(k for k, _ in TITULOS if m.group(k))) for m in RE_TIT.finditer(t)]
    sec = {"resposta": "", "fundamentacao": "", "notas": "", "refs": ""}
    if not marcas:
        sec["resposta"] = t
    else:
        if marcas[0][0] > 0 and t[: marcas[0][0]].strip() and marcas[0][2] != "resposta":
            sec["resposta"] = t[: marcas[0][0]]
        for i, (ini, fim, k) in enumerate(marcas):
            corpo = t[fim: marcas[i + 1][0] if i + 1 < len(marcas) else len(t)]
            sec[k] = (sec[k] + "\n" + corpo) if sec[k] else corpo
    bruta = sem_markdown(sem_refs_usadas(sec["resposta"]))
    return {"resposta": sem_etiquetas(bruta), "fundamentacao": sem_markdown(sec["fundamentacao"]),
            "notas": sem_markdown(sem_refs_usadas(sec["notas"])), "bruta": bruta}


def letras(s):
    return len(re.sub(r"[^A-Za-zÀ-ÿ]", "", s or ""))


RE_COMPLETAR = re.compile(r"\[COMPLETAR[^\]]*\]", re.I)
RE_MODELO = re.compile(r"(?i)\[(?:sauda[cç][aã]o|corpo|texto da resposta|inserir|nome do|assinatura\]|resposta\])|^\s*(?:sauda[cç][aã]o|corpo da resposta|encerramento|assinatura)\s*:", re.M)
RE_REMETE = re.compile(r"(?i)(?:conforme|vide|ver|consulte|mesma) (?:a )?(?:resposta|respondido|informado) (?:ao|no|do|dada ao) (?:pedido|protocolo|nup)")


def problemas(partes, refs, fim=None, n=0):
    """Motivos para não aceitar a minuta (lista vazia = ok)."""
    r, bruta, out = partes["resposta"], partes.get("bruta", partes["resposta"]), []
    if fim == "length" and not partes["notas"]:
        out.append("a saída foi interrompida por limite de tamanho; seja mais conciso")
    insuf = re.search(r"(?i)base\s*:\s*insuficiente", partes["notas"] or "")
    corpo = RE_COMPLETAR.sub("", r)
    if letras(r) < 80 or letras(corpo) < 40:
        out.append("a resposta ao cidadão veio vazia ou curta demais")
    elif not insuf and letras(corpo) < 0.4 * letras(r):
        out.append("a resposta ao cidadão é quase só marcadores [COMPLETAR], sem o conteúdo que as fontes permitem dar")
    if RE_MODELO.search(r):
        out.append("veio um modelo ou roteiro genérico em vez de uma minuta redigida")
    prots = [x["p"]["prot"] for x in refs if x["tipo"] == "H" and x["p"].get("prot")]
    if any(p and p in re.sub(r"\D", "", r) for p in prots) or RE_REMETE.search(r):
        out.append("a resposta ao cidadão remete a protocolos ou respostas de outros pedidos em vez de dar a informação")
    if len(re.findall(r"(?m)^\s*(?:[-•*]\s*)?(?:\[(?:H|L)\d+\]|Resposta anterior|Protocolo\s+\d)", bruta)) >= 2:
        out.append("a resposta ao cidadão lista referências em vez de responder")
    falta = sem_resposta(r, n) if n and r else []
    if falta:
        out.append("faltou responder, com a numeração do pedido, " + (f"à pergunta {falta[0]}" if len(falta) == 1 else f"às perguntas {faixas(falta)}"))
    return out


def pedido_correcao(probs):
    return ("A saída anterior não pode ser usada como minuta porque " + "; ".join(probs) + ". Reescreva a saída completa no formato pedido "
            "(RESPOSTA AO CIDADÃO: / FUNDAMENTAÇÃO (uso interno): / NOTAS PARA O RESPONDENTE:), com uma minuta que responda ao pedido usando "
            "o conteúdo das fontes. Continue sem inventar: onde faltar dado, use [COMPLETAR: …]; se as fontes forem insuficientes, diga "
            "\"Base: insuficiente\" nas notas.")


def citadas(texto, refs):
    tags = {r["tag"] for r in refs}
    vistas = [t[1:-1] for t in re.findall(r"\[(?:H|L)\d+\]", etiquetas(texto))]
    return {t for t in vistas if t in tags}, sorted({t for t in vistas if t not in tags})


def resumo_util(p):
    r = p.get("resumo") or ""
    return r if len(re.sub(r"\W", "", r)) >= 4 else (p.get("pedido") or "")


def rotulo(r):
    if r["tipo"] == "H":
        p = r["p"]
        rec = r.get("rec") or []
        return (f"Resposta anterior — protocolo {p['prot']}, {dbr(p.get('data'))}, {p.get('assunto')}, {p.get('decisao')}: {corta(resumo_util(p), 120)}"
                + (f" · teve recurso ({recursos_curto(rec)})" if rec else ""))
    l = r["l"]
    return f"{l['norma']}{' — ' + l['artigo'] if l['artigo'] else ''}"


def link(r):
    return URL_BUSCA.format(r["p"]["id"]) if r["tipo"] == "H" else None


def refs_texto(refs, cit):
    lista = [r for r in refs if not cit or r["tag"] in cit]
    return [f"[{r['tag']}] {rotulo(r)}" + (f" — {link(r)}" if link(r) else "") for r in lista]


def texto_completo(resposta, notas, refs, cit, fundamentacao=""):
    t = f"SUGESTÃO DE RESPOSTA AO CIDADÃO (rascunho gerado com IA)\n\n{resposta}\n\n"
    if fundamentacao:
        t += f"FUNDAMENTAÇÃO E FONTES USADAS (uso interno, não enviar ao cidadão):\n{fundamentacao}\n\n"
    if notas:
        t += f"NOTAS PARA O RESPONDENTE (não enviar ao cidadão):\n{notas}\n\n"
    return t + "Referências:\n" + "\n".join(refs_texto(refs, cit)) + f"\n\nAviso: {AVISO}"


def docx(pedido, resposta, notas, refs, cit, fundamentacao=""):
    """Gera o .docx (bytes) com aviso, pedido, sugestão, fundamentação, notas e referências."""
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
    par("Sugestão de resposta ao cidadão", b=True, sz=12)
    for l in resposta.splitlines():
        par(l)
    if fundamentacao:
        par("Fundamentação e fontes usadas (uso interno, não enviar ao cidadão)", b=True, sz=12)
        for l in fundamentacao.splitlines():
            par(l, sz=10, cor="444444")
    if notas:
        par("Notas para o respondente (não enviar ao cidadão)", b=True, sz=12)
        for l in notas.splitlines():
            par(l, sz=10, cor="444444")
    par("Referências", b=True, sz=12)
    for t in refs_texto(refs, cit):
        par(t, sz=10)
    buf = io.BytesIO(); doc.save(buf)
    return buf.getvalue()
