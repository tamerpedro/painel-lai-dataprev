"""Baixa os dados abertos LAI do FalaBR (pedidos) de um ano e gera um cubo
agregado compacto em JSON para o painel.

Uso:  python codigo/agregar_falabr.py [ANO] [--zip caminho_local.zip] [--out dados_ANO.json]   (ANO padrão: o ano corrente)
"""
import argparse, csv, io, json, os, re, sys, urllib.request, zipfile
from collections import defaultdict
from datetime import date, datetime

BASE = "https://dadosabertos-download.cgu.gov.br/FalaBR/Arquivos_FalaBR/Pedidos_csv_{ano}.zip"


def parse_data(s):
    s = (s or "").strip()
    if not s:
        return None
    try:
        return datetime.strptime(s, "%d/%m/%Y").date()
    except ValueError:
        return None


def titulo(s):
    s = s.title()
    for p in (" Do ", " Da ", " Dos ", " Das ", " De "):
        s = s.replace(p, p.lower())
    return s


def limpo(s, vazio="(não informado)"):
    s = (s or "").replace("\x00", "").strip()
    return s or vazio


class Dic:
    """Dicionário valor -> índice, para codificar dimensões como inteiros."""
    def __init__(self):
        self.idx, self.vals = {}, []

    def __call__(self, v):
        if v not in self.idx:
            self.idx[v] = len(self.vals)
            self.vals.append(v)
        return self.idx[v]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("ano", type=int, nargs="?", default=date.today().year)
    ap.add_argument("--zip")
    ap.add_argument("--out")
    a = ap.parse_args()

    if a.zip:
        raw = open(a.zip, "rb").read()
    else:
        url = BASE.format(ano=a.ano)
        print("Baixando", url, file=sys.stderr)
        raw = urllib.request.urlopen(url, timeout=300).read()
    zf = zipfile.ZipFile(io.BytesIO(raw))
    nomes = zf.namelist()
    f_ped = next(n for n in nomes if re.search(r"_Pedidos_csv_", n))
    f_sol = next((n for n in nomes if "Solicitantes" in n), None)
    data_ref = re.match(r"(\d{8})", f_ped.split("/")[-1])
    data_ref = datetime.strptime(data_ref.group(1), "%Y%m%d").date().isoformat() if data_ref else None

    def ler(nome):
        return csv.DictReader(io.TextIOWrapper(zf.open(nome), encoding="utf-16", newline=""), delimiter=";")

    # Tipo de solicitante (PF/PJ) por IdSolicitante
    tipo_sol = {}
    if f_sol:
        for r in ler(f_sol):
            tipo_sol[r["IdSolicitante"].strip()] = limpo(r.get("TipoDemandante"))

    D = {k: Dic() for k in ["esfera", "orgao", "uf", "assunto", "decisao", "situacao", "espec", "origem", "tipo"]}
    # chave -> [n, prorrogados, respondidos, somaDias, noPrazo]
    cubo = defaultdict(lambda: [0, 0, 0, 0, 0])
    total = 0
    for r in ler(f_ped):
        dreg = parse_data(r["DataRegistro"])
        if not dreg:
            continue
        total += 1
        esfera = limpo(r["Esfera"])
        orgao = limpo(r["OrgaoDestinatario"])
        uf = limpo(r["UF"], "")
        mun = limpo(r["Municipio"], "")
        if esfera in ("Municipal", "Estadual") and orgao.lower().startswith(("prefeitura", "câmara", "camara", "governo")) and (mun or uf):
            orgao = f"{orgao} — {titulo(mun) if mun else titulo(uf)}"
        dec = limpo(r["Decisao"], "(sem decisão)")
        espec = limpo(r["EspecificacaoDecisao"], "") if dec in ("Acesso Negado", "Acesso Parcialmente Concedido") else ""
        key = (
            dreg.month,
            D["esfera"](esfera),
            D["orgao"](orgao),
            D["uf"](titulo(uf) if uf else "Federal / não se aplica"),
            D["assunto"](limpo(r["AssuntoPedido"])),
            D["decisao"](dec),
            D["situacao"](limpo(r["Situacao"])),
            D["espec"](espec),
            D["origem"](limpo(r["OrigemSolicitacao"])),
            D["tipo"](tipo_sol.get(r["IdSolicitante"].strip(), "(não informado)")),
        )
        c = cubo[key]
        c[0] += 1
        if r["FoiProrrogado"].strip().lower().startswith("s"):
            c[1] += 1
        dresp = parse_data(r["DataResposta"])
        if dresp:
            c[2] += 1
            c[3] += max(0, (dresp - dreg).days)
            prazo = parse_data(r["PrazoAtendimento"])
            if prazo and dresp <= prazo:
                c[4] += 1

    out = {
        "ano": a.ano,
        "dataReferencia": data_ref,
        "geradoEm": date.today().isoformat(),
        "total": total,
        "dims": {k: v.vals for k, v in D.items()},
        "campos": ["mes", "esfera", "orgao", "uf", "assunto", "decisao", "situacao", "espec", "origem", "tipo",
                   "n", "prorrogados", "respondidos", "somaDias", "noPrazo"],
        "linhas": [list(k) + v for k, v in cubo.items()],
        "meta": [
            {"label": "agregar_falabr.py", "value": open(__file__, encoding="utf-8").read(), "type": "code", "lang": "python"},
            {"label": "Entrada", "value": BASE.format(ano=a.ano) + " (" + f_ped.split("/")[-1] + ")"},
            {"label": "Data de referência dos dados", "value": data_ref or ""},
        ],
    }
    dest = a.out or os.path.join(os.path.dirname(os.path.abspath(__file__)), f"dados_{a.ano}.json")
    with open(dest, "w", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False, separators=(",", ":"))
    print(f"{total} pedidos -> {len(cubo)} linhas no cubo -> {dest}", file=sys.stderr)


if __name__ == "__main__":
    main()
