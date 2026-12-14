"""Painel LAI V2 — foco na Dataprev, histórico desde 2012.

Junta três arquivos de dados abertos da CGU por ano:
  1. FalaBR, pedidos ............ Arquivos_FalaBR/Pedidos_csv_AAAA.zip            (todos os pedidos, sem texto)
  2. FalaBR, recursos ........... Arquivos_FalaBR/Recursos_Reclamacoes_csv_AAAA.zip (todos os recursos, por instância)
  3. Busca LAI (InformaBR) ...... Arquivos_FalaBR_Filtrado/Arquivos_csv_AAAA.zip   (pedidos publicados, com texto, anexos e recursos)

Uso:
  python codigo/processar_v2.py                      # todos os anos, 2012 até o ano atual
  python codigo/processar_v2.py 2026                 # só reprocessa 2026 (os outros anos vêm do cache)
  opções: --cache PASTA (onde ficam os ZIPs baixados), --sem-baixar

Gera codigo/v2_anos/AAAA.json (um por ano) e codigo/dados_v2.json (tudo junto).
"""
import argparse, csv, io, json, os, re, sys, urllib.request, zipfile
from collections import Counter, defaultdict
from datetime import date, datetime

csv.field_size_limit(2**31 - 1)
AQUI = os.path.dirname(os.path.abspath(__file__))
BASE = "https://dadosabertos-download.cgu.gov.br/FalaBR/"
FONTES = {
    "pedidos": "Arquivos_FalaBR/Pedidos_csv_{a}.zip",
    "recursos": "Arquivos_FalaBR/Recursos_Reclamacoes_csv_{a}.zip",
    "busca": "Arquivos_FalaBR_Filtrado/Arquivos_csv_{a}.zip",
}
ALVO = re.compile(r"DATAPREV", re.I)
CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


# ---------- utilidades ----------
def baixar(cache, chave, ano, offline):
    rel = FONTES[chave].format(a=ano)
    dest = os.path.join(cache, rel.replace("/", "__"))
    if not os.path.exists(dest) and not offline:
        print(f"  baixando {rel}", file=sys.stderr)
        tmp = dest + ".part"
        try:
            with urllib.request.urlopen(BASE + rel, timeout=900) as r, open(tmp, "wb") as f:
                while True:
                    b = r.read(1 << 20)
                    if not b:
                        break
                    f.write(b)
            os.replace(tmp, dest)
        except Exception as e:  # a CGU não publica todos os arquivos para todos os anos (a Busca LAI começa em 2015)
            print(f"  não disponível: {rel} ({e})", file=sys.stderr)
            return None
    if os.path.exists(dest) and not zipfile.is_zipfile(dest):
        print(f"  ignorado (não é ZIP): {rel}", file=sys.stderr)
        return None
    return dest if os.path.exists(dest) else None


def abrir_csv(z, nome):
    head = z.open(nome).read(200)
    if head[:2] in (b"\xff\xfe", b"\xfe\xff") or b"\x00" in head:
        enc = "utf-16" if head[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-16-le"
    else:
        try:
            z.open(nome).read(1 << 20).decode("utf-8")
            enc = "utf-8-sig"
        except UnicodeDecodeError:
            enc = "cp1252"
    return csv.DictReader(io.TextIOWrapper(z.open(nome), encoding=enc, errors="replace", newline=""), delimiter=";")


def achar(z, padrao):
    for n in z.namelist():
        if re.search(padrao, n.split("/")[-1], re.I):
            return n
    return None


def data(s):
    s = (s or "").strip()[:10]
    try:
        return datetime.strptime(s, "%d/%m/%Y").date()
    except ValueError:
        return None


def limpo(s, vazio="(não informado)"):
    s = CTRL.sub(" ", (s or "").replace("\x00", "")).strip()
    return s or vazio


def texto(s):
    s = CTRL.sub(" ", (s or "").replace("\x00", ""))
    return re.sub(r"[ \t]+", " ", s).strip()


def novo_m():
    return {"n": 0, "comDec": 0, "conc": 0, "parc": 0, "neg": 0, "resp": 0, "dias": 0, "prazo": 0, "prorr": 0}


def somar_m(m, dec, prorr, dreg, dresp, prazo):
    m["n"] += 1
    if dec != "(sem decisão)":
        m["comDec"] += 1
    if dec == "Acesso Concedido":
        m["conc"] += 1
    elif dec == "Acesso Parcialmente Concedido":
        m["parc"] += 1
    elif dec == "Acesso Negado":
        m["neg"] += 1
    if prorr:
        m["prorr"] += 1
    if dresp:
        m["resp"] += 1
        m["dias"] += max(0, (dresp - dreg).days)
        if prazo and dresp <= prazo:
            m["prazo"] += 1


# ---------- processamento de um ano ----------
def processar_ano(ano, cache, offline):
    print(f"Ano {ano}", file=sys.stderr)
    out = {"ano": ano, "ref": None, "fed": novo_m(), "dp": novo_m(), "recFed": Counter(), "recDp": Counter(),
           "dpCubo": [], "pedDp": [], "recursos": [], "pedidos": [], "fontes": {}}

    # 1) FalaBR, pedidos
    zp = baixar(cache, "pedidos", ano, offline)
    if not zp:
        print("  sem arquivo de pedidos", file=sys.stderr)
        return None
    z = zipfile.ZipFile(zp)
    n_ped = achar(z, r"_Pedidos_csv_")
    n_sol = achar(z, r"Solicitantes")
    m = re.match(r"(\d{8})", n_ped.split("/")[-1])
    out["ref"] = datetime.strptime(m.group(1), "%Y%m%d").date().isoformat() if m else None
    out["fontes"]["pedidos"] = n_ped.split("/")[-1]
    ids_dp = set()
    sol_dp = {}
    cubo = defaultdict(lambda: [0, 0, 0, 0, 0])
    for r in abrir_csv(z, n_ped):
        dreg = data(r.get("DataRegistro"))
        if not dreg:
            continue
        dec = limpo(r.get("Decisao"), "(sem decisão)")
        prorr = (r.get("FoiProrrogado") or "").strip().lower().startswith("s")
        dresp, prazo = data(r.get("DataResposta")), data(r.get("PrazoAtendimento"))
        esfera = limpo(r.get("Esfera"), "Federal")
        if esfera == "Federal":
            somar_m(out["fed"], dec, prorr, dreg, dresp, prazo)
        if not ALVO.search(r.get("OrgaoDestinatario") or ""):
            continue
        somar_m(out["dp"], dec, prorr, dreg, dresp, prazo)
        out["pedDp"].append([(r.get("IdPedido") or "").strip(), dec])
        ids_dp.add((r.get("IdPedido") or "").strip())
        sol_dp[(r.get("IdPedido") or "").strip()] = (r.get("IdSolicitante") or "").strip()
        espec = limpo(r.get("EspecificacaoDecisao"), "") if dec in ("Acesso Negado", "Acesso Parcialmente Concedido") else ""
        k = (dreg.month, limpo(r.get("AssuntoPedido")), dec, espec, limpo(r.get("Situacao")),
             limpo(r.get("OrigemSolicitacao")), (r.get("IdSolicitante") or "").strip())
        c = cubo[k]
        c[0] += 1
        c[1] += prorr
        if dresp:
            c[2] += 1
            c[3] += max(0, (dresp - dreg).days)
            if prazo and dresp <= prazo:
                c[4] += 1
    tipo_sol = {}
    if n_sol:
        precisa = set(sol_dp.values())
        for r in abrir_csv(z, n_sol):
            i = (r.get("IdSolicitante") or "").strip()
            if i in precisa:
                tipo_sol[i] = limpo(r.get("TipoDemandante")).replace("Juridica", "Jurídica")
    cub2 = defaultdict(lambda: [0, 0, 0, 0, 0])
    for (mes, ass, dec, esp, sit, ori, ids), v in cubo.items():
        c = cub2[(mes, ass, dec, esp, sit, ori, tipo_sol.get(ids, "(não informado)"))]
        for i in range(5):
            c[i] += v[i]
    out["dpCubo"] = [list(k) + v for k, v in cub2.items()]

    # 2) FalaBR, recursos
    zr = baixar(cache, "recursos", ano, offline)
    if zr:
        z = zipfile.ZipFile(zr)
        n_rec = achar(z, r"Recursos_Reclamacoes_csv_") or achar(z, r"Recursos")
        out["fontes"]["recursos"] = n_rec.split("/")[-1]
        for r in abrir_csv(z, n_rec):
            inst = limpo(r.get("Instancia"))
            if limpo(r.get("Esfera"), "Federal") == "Federal":
                out["recFed"][inst] += 1
            if not (ALVO.search(r.get("OrgaoPedido") or "") or ALVO.search(r.get("OrgaoDestinatario") or "")):
                continue
            out["recDp"][inst] += 1
            dreg = data(r.get("DataRegistro"))
            out["recursos"].append([
                (r.get("IdPedido") or "").strip(), inst, limpo(r.get("TipoRecurso")), limpo(r.get("TipoResposta"), "(sem resposta)"),
                dreg.isoformat() if dreg else None, (data(r.get("DataResposta")) or "") and data(r.get("DataResposta")).isoformat(),
                limpo(r.get("Situacao")),
            ])

    # 3) Busca LAI: textos dos pedidos publicados, anexos e recursos com texto
    zb = baixar(cache, "busca", ano, offline)
    if zb:
        z = zipfile.ZipFile(zb)
        n_p = achar(z, r"_Pedidos_csv_")
        out["fontes"]["busca"] = n_p.split("/")[-1] if n_p else None
        anexos = defaultdict(list)
        n_a = achar(z, r"PedidosLinkArquivo")
        if n_a:
            for r in abrir_csv(z, n_a):
                if ALVO.search(r.get("OrgaoDestinatario") or ""):
                    url = (r.get("UrlArquivo") or "").strip()
                    anexos[(r.get("IdPedido") or "").strip()].append([limpo(r.get("NomeArquivo"), "anexo"), url if url.startswith("https://") else "", limpo(r.get("TipoAnexo"), "")])
        rec_txt = defaultdict(list)
        n_r = achar(z, r"_Recursos_csv_")
        if n_r:
            for r in abrir_csv(z, n_r):
                if ALVO.search(r.get("OrgaoPedido") or "") or ALVO.search(r.get("OrgaoDestinatario") or ""):
                    d = data(r.get("DataRegistro"))
                    rec_txt[(r.get("IdPedido") or "").strip()].append({
                        "inst": limpo(r.get("Instancia")), "tipo": limpo(r.get("TipoRecurso")), "data": d.isoformat() if d else None,
                        "decisao": limpo(r.get("TipoResposta"), "(sem resposta)"), "texto": texto(r.get("DescRecurso")),
                        "resposta": texto(r.get("RespostaRecurso")),
                    })
        if n_p:
            for r in abrir_csv(z, n_p):
                if not ALVO.search(r.get("OrgaoDestinatario") or ""):
                    continue
                i = (r.get("IdPedido") or "").strip()
                dreg, dresp = data(r.get("DataRegistro")), data(r.get("DataResposta"))
                out["pedidos"].append({
                    "id": i, "prot": (r.get("ProtocoloPedido") or "").strip(), "data": dreg.isoformat() if dreg else None,
                    "dataResp": dresp.isoformat() if dresp else None, "assunto": limpo(r.get("AssuntoPedido")),
                    "decisao": limpo(r.get("Decisao"), "(sem decisão)"), "espec": limpo(r.get("EspecificacaoDecisao"), ""),
                    "resumo": texto(r.get("ResumoSolicitacao")), "pedido": texto(r.get("DetalhamentoSolicitacao")),
                    "resposta": texto(r.get("Resposta")), "anexos": anexos.get(i, []), "recursos": rec_txt.get(i, []),
                })
    out["recFed"] = dict(out["recFed"])
    out["recDp"] = dict(out["recDp"])
    print(f"  federal {out['fed']['n']}, Dataprev {out['dp']['n']} pedidos, {len(out['recursos'])} recursos, {len(out['pedidos'])} com texto", file=sys.stderr)
    return out


def juntar(pasta_anos, codigo_meta):
    anos = sorted(int(f[:4]) for f in os.listdir(pasta_anos) if re.match(r"\d{4}\.json$", f))
    partes = [json.load(open(os.path.join(pasta_anos, f"{a}.json"), encoding="utf-8")) for a in anos]
    return {
        "versao": 2, "orgao": "Dataprev", "geradoEm": date.today().isoformat(), "anos": anos,
        "porAno": {str(p["ano"]): {k: p[k] for k in ("ref", "fed", "dp", "recFed", "recDp", "fontes")} for p in partes},
        "cuboCampos": ["mes", "assunto", "decisao", "espec", "situacao", "origem", "tipo", "n", "prorrogados", "respondidos", "somaDias", "noPrazo"],
        "cubo": {str(p["ano"]): p["dpCubo"] for p in partes},
        "recursosCampos": ["idPedido", "instancia", "tipoRecurso", "decisao", "dataRegistro", "dataResposta", "situacao"],
        "recursos": {str(p["ano"]): p["recursos"] for p in partes},
        "pedidosDp": {str(p["ano"]): p.get("pedDp", []) for p in partes},
        "pedidos": {str(p["ano"]): p["pedidos"] for p in partes},
        "meta": codigo_meta,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("anos", nargs="*", type=int)
    ap.add_argument("--cache", default=os.path.join(AQUI, "cache_cgu"))
    ap.add_argument("--sem-baixar", action="store_true")
    a = ap.parse_args()
    os.makedirs(a.cache, exist_ok=True)
    pasta = os.path.join(AQUI, "v2_anos")
    os.makedirs(pasta, exist_ok=True)
    anos = a.anos or list(range(2012, date.today().year + 1))
    for ano in anos:
        r = processar_ano(ano, a.cache, a.sem_baixar)
        if r:
            json.dump(r, open(os.path.join(pasta, f"{ano}.json"), "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    tudo = juntar(pasta, [{"label": "Gerado por", "value": "codigo/processar_v2.py"}])
    dest = os.path.join(AQUI, "dados_v2.json")
    json.dump(tudo, open(dest, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    print(f"{dest}: {os.path.getsize(dest) / 1e6:.1f} MB", file=sys.stderr)


if __name__ == "__main__":
    main()
