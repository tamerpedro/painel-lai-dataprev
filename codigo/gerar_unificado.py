"""Gera o painel unificado (painel_lai_unificado.html): cabeçalho com abas e os dois painéis embutidos.

Abas: "Pedidos e respostas (IA)" e "A Dataprev na LAI" (painel V2, em dois modos) e "FalaBR" (painel V1).
O script gera antes os painéis avulsos (gerar_painel.py e gerar_painel_v2.py) e os embute na casca.

Uso: python codigo/gerar_unificado.py [--saida painel_lai_unificado.html]
"""
import argparse, glob, json, os, re, subprocess, sys

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(AQUI)
SEGREDO = re.compile(r"\b(ABSK[A-Za-z0-9+/=]{20,}|bedrock-api-key-[A-Za-z0-9+/=._-]{20,}|AKIA[0-9A-Z]{16}|sk-[A-Za-z0-9_-]{20,})")


def ler(caminho):
    with open(caminho, encoding="utf-8") as f:
        return f.read()


def codificar(html):
    """Texto seguro dentro de <script type="text/plain">; a casca desfaz com decodificar()."""
    assert "@@LT-" not in html
    html = html.replace("<!--", "@@LT-C@@").replace("</", "@@LT-E@@")
    return re.sub(r"<(script)", r"@@LT-S@@\1", html, flags=re.I)


def embutir(html):
    """Insere o trecho de integração (tema, altura, cabeçalho oculto) logo após <meta charset>."""
    marca = '<meta charset="utf-8">'
    assert html.count(marca) == 1
    return html.replace(marca, marca + ler(os.path.join(AQUI, "embutido.html")), 1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--saida", default=os.path.join(RAIZ, "painel_lai_unificado.html"))
    a = ap.parse_args()

    v1 = os.path.join(RAIZ, "painel_lai_falabr.html")
    v2 = os.path.join(RAIZ, "painel_lai_dataprev_v2.html")
    for cmd in ([sys.executable, os.path.join(AQUI, "gerar_painel.py")], [sys.executable, os.path.join(AQUI, "gerar_painel_v2.py"), "--saida", v2]):
        subprocess.run(cmd, check=True)

    d1 = json.loads(ler(max(glob.glob(os.path.join(AQUI, "dados_[0-9][0-9][0-9][0-9].json")))))
    d2 = json.loads(ler(os.path.join(AQUI, "dados_v2.json")))
    anos = d2["anos"]
    info = {
        "falabr": {"painel": "falabr", "ano": d1["ano"], "ref": d1.get("dataReferencia")},
        "dataprev": {"painel": "dataprev", "anos": [anos[0], anos[-1]], "ref": d2["porAno"][str(anos[-1])].get("ref")},
    }
    fontes = "\n".join(
        f'<script type="text/plain" id="src-{pid}">{codificar(embutir(ler(arq)))}</script>'
        for pid, arq in (("p-dataprev", v2), ("p-falabr", v1))
    )
    html = ler(os.path.join(AQUI, "casca_template.html"))
    for marca, valor in (
        ("/*__LOGO_COR__*/", ler(os.path.join(AQUI, "logo_cor.b64")).strip()),
        ("/*__LOGO_BRANCA__*/", ler(os.path.join(AQUI, "logo_branca.b64")).strip()),
        ("/*__INFO__*/", json.dumps(info, ensure_ascii=False).replace("<", "\\u003c")),
        ("/*__FONTES__*/", fontes),
    ):
        assert html.count(marca) == 1, marca
        html = html.replace(marca, valor)
    if SEGREDO.search(html):
        raise SystemExit("ERRO: o HTML contém algo que parece uma chave de API. Nada foi gravado.")
    with open(a.saida, "w", encoding="utf-8", newline="\n") as f:
        f.write(html)
    print(f"{a.saida}: {os.path.getsize(a.saida) / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
