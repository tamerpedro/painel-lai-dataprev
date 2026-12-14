"""Gera, a partir dos JSON versionados, os arquivos derivados que não vão para o Git:
codigo/dados_v2.json (junção de codigo/v2_anos/*.json) e os HTMLs painel_lai_*.html.

Roda no início do app Streamlit (uma vez por processo) e pode ser chamado à mão:
    python -m lai.preparar
"""
import json, os, subprocess, sys

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
COD = os.path.join(RAIZ, "codigo")
HTML = {
    "falabr": os.path.join(RAIZ, "painel_lai_falabr.html"),
    "dataprev": os.path.join(RAIZ, "painel_lai_dataprev_v2.html"),
    "unificado": os.path.join(RAIZ, "painel_lai_unificado.html"),
}


def juntar_v2():
    sys.path.insert(0, COD)
    import processar_v2  # noqa: E402
    tudo = processar_v2.juntar(os.path.join(COD, "v2_anos"), [{"label": "Gerado por", "value": "codigo/processar_v2.py"}])
    with open(os.path.join(COD, "dados_v2.json"), "w", encoding="utf-8") as f:
        json.dump(tudo, f, ensure_ascii=False, separators=(",", ":"))


def preparar(forcar=False):
    if forcar or not os.path.exists(os.path.join(COD, "dados_v2.json")):
        juntar_v2()
    if forcar or not all(os.path.exists(p) for p in HTML.values()):
        # gerar_unificado.py gera os dois painéis e o arquivo unificado (uso offline).
        subprocess.run([sys.executable, os.path.join(COD, "gerar_unificado.py")], check=True, cwd=RAIZ,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return HTML


if __name__ == "__main__":
    preparar(forcar=True)
    for k, p in HTML.items():
        print(f"{k}: {p} ({os.path.getsize(p) / 1e6:.1f} MB)")
