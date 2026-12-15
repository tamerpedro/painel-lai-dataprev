"""Gera, a partir dos JSON versionados, os arquivos derivados que não vão para o Git:
codigo/dados_v2.json (junção de codigo/v2_anos/*.json) e os HTMLs painel_lai_*.html.

Roda no início do app Streamlit e de novo sempre que uma entrada muda (por exemplo, quando a rotina de
atualização grava dados novos no repositório e o Streamlit Cloud baixa o commit). Pode ser chamado à mão:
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


V2 = os.path.join(COD, "dados_v2.json")
GERADOS = {V2, *HTML.values()}
LEG = os.path.join(RAIZ, "legislacao")


def entradas():
    """Arquivos de que os derivados dependem: dados, modelos, scripts e prompt em codigo/, e a legislação."""
    for pasta in (COD, os.path.join(COD, "v2_anos"), LEG):
        if os.path.isdir(pasta):
            for nome in os.listdir(pasta):
                p = os.path.join(pasta, nome)
                if os.path.isfile(p) and p not in GERADOS:
                    yield p


def assinatura():
    """Muda sempre que alguma entrada muda; serve de chave para os caches do app."""
    return max((os.path.getmtime(p) for p in entradas()), default=0.0)


def _velho(caminho, desde):
    return not os.path.exists(caminho) or os.path.getmtime(caminho) < desde


def preparar(forcar=False):
    desde = assinatura()
    if forcar or _velho(V2, desde):
        juntar_v2()
    if forcar or any(_velho(p, desde) for p in HTML.values()):
        # gerar_unificado.py gera os dois painéis e o arquivo unificado (uso offline).
        subprocess.run([sys.executable, os.path.join(COD, "gerar_unificado.py")], check=True, cwd=RAIZ,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return HTML


if __name__ == "__main__":
    preparar(forcar=True)
    for k, p in HTML.items():
        print(f"{k}: {p} ({os.path.getsize(p) / 1e6:.1f} MB)")
