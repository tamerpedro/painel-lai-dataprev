"""Monta o painel V2 (um único HTML) a partir de codigo/dados_v2.json.

Inclui o assistente de IA (ia_respostas.js + prompt_ia.md + temas_legislacao.json) e a legislação de legislacao/*.md|*.txt (raiz do repositório),
dividida por artigo. Nenhuma chave de IA entra no HTML: o usuário a informa no navegador.

Uso: python codigo/gerar_painel_v2.py [--saida painel_lai_dataprev_v2.html]
"""
import argparse, json, os, re, sys

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(AQUI))
from lai.legislacao import legislacao  # noqa: E402  (legislacao/ na raiz do repositório)
# Padrões de chaves/segredos que nunca podem ir para o HTML (o painel é publicado no GitHub Pages).
SEGREDO = re.compile(r"\b(ABSK[A-Za-z0-9+/=]{20,}|bedrock-api-key-[A-Za-z0-9+/=._-]{20,}|AKIA[0-9A-Z]{16}|sk-[A-Za-z0-9_-]{20,})")


def ler(nome):
    with open(os.path.join(AQUI, nome), encoding="utf-8") as f:
        return f.read()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--saida", default=os.path.join(os.path.dirname(AQUI), "painel_lai_dataprev_v2.html"))
    a = ap.parse_args()
    dados = json.loads(ler("dados_v2.json"))
    leg = legislacao()
    js = ler("atualizador_v2.js")
    ia = ler("ia_respostas.js").replace("/*__PROMPT__*/''", json.dumps(ler("prompt_ia.md").strip(), ensure_ascii=False), 1)
    vazio = "/*__TEMAS__*/{normas: {}, temas: [], nucleo: [], outraNorma: '$^'}"
    assert ia.count(vazio) == 1, "marca /*__TEMAS__*/ não encontrada em ia_respostas.js"
    ia = ia.replace(vazio, json.dumps(json.loads(ler("temas_legislacao.json")), ensure_ascii=False, separators=(",", ":")), 1)
    for nome, codigo in (("atualizador_v2.js", js), ("ia_respostas.js", ia)):
        if "</script" in codigo.lower():
            raise SystemExit(f"{nome} não pode conter </script>")
    html = ler("painel_v2_template.html")
    jdump = lambda o: json.dumps(o, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    for marca, valor in (
        ("/*__LOGO_COR__*/", ler("logo_cor.b64").strip()),
        ("/*__LOGO_BRANCA__*/", ler("logo_branca.b64").strip()),
        ("/*__DADOS__*/", jdump(dados)),
        ("/*__LEGISLACAO__*/", jdump(leg)),
        ("/*__ATUALIZADOR__*/", js),
        ("/*__IA__*/", ia),
    ):
        assert html.count(marca) == 1, marca
        html = html.replace(marca, valor)
    if SEGREDO.search(html):
        raise SystemExit("ERRO: o HTML contém algo que parece uma chave de API. Nada foi gravado.")
    with open(a.saida, "w", encoding="utf-8", newline="\n") as f:
        f.write(html)
    print(f"{a.saida}: {os.path.getsize(a.saida) / 1e6:.1f} MB · {len(leg)} trechos de legislação")


if __name__ == "__main__":
    main()
