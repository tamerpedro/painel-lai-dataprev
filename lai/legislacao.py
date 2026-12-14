"""Leitura da legislação (legislacao/*.md|*.txt na raiz do repositório), dividida por artigo.

Usado pelo app Streamlit (lai/ia.py) e pelo gerador do painel HTML (codigo/gerar_painel_v2.py).
"""
import glob, os, re

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PASTA = os.path.join(RAIZ, "legislacao")
MAX_TRECHO = 2000
# Arquivos de instrução da pasta (não são normas).
IGNORAR = re.compile(r"^(readme|leiame|_)", re.I)


def dividir_longo(texto):
    """Quebra um trecho longo em pedaços de até MAX_TRECHO caracteres, por parágrafo."""
    if len(texto) <= MAX_TRECHO:
        return [texto]
    partes, atual = [], ""
    for p in re.split(r"\n\s*\n|\n", texto):
        if len(atual) + len(p) + 1 > MAX_TRECHO and atual:
            partes.append(atual.strip()); atual = ""
        while len(p) > MAX_TRECHO:
            partes.append(p[:MAX_TRECHO]); p = p[MAX_TRECHO:]
        atual += p + "\n"
    if atual.strip():
        partes.append(atual.strip())
    return partes


def arquivos(pasta=PASTA):
    nomes = sorted(glob.glob(os.path.join(pasta, "*.md")) + glob.glob(os.path.join(pasta, "*.txt")))
    return [n for n in nomes if not IGNORAR.match(os.path.basename(n))]


def legislacao(pasta=PASTA):
    """Devolve trechos [{norma, artigo, texto}], um por artigo (ou por seção Markdown, se não houver artigos)."""
    trechos = []
    for caminho in arquivos(pasta):
        with open(caminho, encoding="utf-8-sig", errors="replace") as f:
            txt = f.read().replace("\r\n", "\n")
        primeira = next((l.strip().lstrip("#").strip() for l in txt.split("\n") if l.strip()), "")
        norma = primeira[:160] or os.path.splitext(os.path.basename(caminho))[0].replace("_", " ")
        # Divide por "Art. 1º", "Art. 2o", "Artigo 3" no início da linha (com ou sem marcação Markdown).
        marcas = list(re.finditer(r"(?im)^[\s#*>_-]*(art(?:igo)?\.?\s*\d+[ºo°]?(?:-[A-Z])?)", txt))
        if marcas:
            for i, m in enumerate(marcas):
                fim = marcas[i + 1].start() if i + 1 < len(marcas) else len(txt)
                bloco = txt[m.start():fim].strip()
                artigo = re.sub(r"\s+", " ", m.group(1)).replace("art", "Art", 1).replace("ART", "Art", 1)
                for j, parte in enumerate(dividir_longo(bloco)):
                    trechos.append({"norma": norma, "artigo": artigo + (f" (parte {j + 1})" if j else ""), "texto": parte})
        else:
            titulo = ""
            for s in re.split(r"(?m)^(#{1,6}\s.+)$", txt):
                if re.match(r"^#{1,6}\s", s):
                    titulo = s.lstrip("#").strip(); continue
                for parte in dividir_longo(s.strip()):
                    if parte:
                        trechos.append({"norma": norma, "artigo": titulo, "texto": parte})
    return trechos
