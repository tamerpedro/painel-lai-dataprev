"""Gera o painel LAI como um único arquivo HTML, com os dados embutidos.

Uso:  python codigo/gerar_painel.py [dados_ANO.json] [painel_lai_falabr.html]
(gere antes o JSON com: python codigo/agregar_falabr.py; sem argumento, usa o dados_ANO.json mais recente)
"""
import glob, json, os, re, sys

aqui = os.path.dirname(os.path.abspath(__file__))
ultimo = max(glob.glob(os.path.join(aqui, "dados_[0-9][0-9][0-9][0-9].json")), default=None)
dados = sys.argv[1] if len(sys.argv) > 1 else ultimo
saida = sys.argv[2] if len(sys.argv) > 2 else os.path.join(os.path.dirname(aqui), "painel_lai_falabr.html")
if not dados:
    sys.exit("Nenhum dados_ANO.json encontrado. Rode antes: python codigo/agregar_falabr.py")

d = json.load(open(dados, encoding="utf-8"))
# O código Python não precisa ir para o arquivo final: mantém só as linhas de origem.
d["meta"] = [m for m in d.get("meta", []) if m.get("type") != "code"]
js_dados = json.dumps(d, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
js_atual = open(os.path.join(aqui, "atualizador.js"), encoding="utf-8").read()
assert "</script" not in js_atual.lower()

html = open(os.path.join(aqui, "painel_template.html"), encoding="utf-8").read()
logo_cor = open(os.path.join(aqui, "logo_cor.b64")).read().strip()
logo_branca = open(os.path.join(aqui, "logo_branca.b64")).read().strip()
html = (html.replace("/*__LOGO_COR__*/", logo_cor, 1).replace("/*__LOGO_BRANCA__*/", logo_branca, 1)
        .replace("/*__DADOS__*/", js_dados, 1).replace("/*__ATUALIZADOR__*/", js_atual, 1))
open(saida, "w", encoding="utf-8").write(html)
print(f"{saida}: {len(html.encode('utf-8')) / 1e6:.1f} MB", file=sys.stderr)
