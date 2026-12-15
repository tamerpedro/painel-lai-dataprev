"""Dispara e acompanha a rotina de atualização de dados (GitHub Actions) a partir do app.

Usa o segredo GITHUB_TOKEN: token "fine-grained" do GitHub com acesso só a este repositório e a
permissão "Actions: Read and write". Nada mais é feito com ele.
"""
from datetime import datetime, timedelta, timezone

import requests

WORKFLOW = "atualizar-dados.yml"
API = "https://api.github.com/repos/{repo}/actions/workflows/" + WORKFLOW
BRT = timezone(timedelta(hours=-3))


class ErroRotina(Exception):
    pass


def _cab(token):
    h = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "painel-lai"}
    if token:
        h["Authorization"] = f"Bearer {token}"
    return h


def _erro(r):
    if r.status_code in (401, 403, 404):
        return ErroRotina("O GitHub recusou o token. Confira GITHUB_TOKEN nos secrets do app: ele precisa ter acesso a este "
                          "repositório com a permissão \"Actions: Read and write\" e não pode estar vencido.")
    return ErroRotina(f"O GitHub respondeu com erro {r.status_code}. Tente de novo em alguns minutos.")


def disparar(repo, token, ref="main"):
    try:
        r = requests.post(API.format(repo=repo) + "/dispatches", headers=_cab(token), json={"ref": ref}, timeout=20)
    except requests.RequestException:
        raise ErroRotina("Não foi possível falar com o GitHub agora. Tente de novo em alguns minutos.")
    if r.status_code != 204:
        raise _erro(r)


def ultima(repo, token):
    """Última execução da rotina: dict com situacao, quando (horário de Brasília), url; ou None se nunca rodou."""
    try:
        r = requests.get(API.format(repo=repo) + "/runs", headers=_cab(token), params={"per_page": 1}, timeout=20)
    except requests.RequestException:
        raise ErroRotina("Não foi possível consultar o GitHub agora.")
    if r.status_code != 200:
        raise _erro(r)
    runs = r.json().get("workflow_runs") or []
    if not runs:
        return None
    x = runs[0]
    quando = datetime.fromisoformat(x["created_at"].replace("Z", "+00:00")).astimezone(BRT)
    if x["status"] != "completed":
        situacao = "andamento"
    else:
        situacao = "ok" if x["conclusion"] == "success" else "falhou" if x["conclusion"] == "failure" else (x["conclusion"] or "falhou")
    return {"situacao": situacao, "quando": quando, "url": x["html_url"], "origem": x.get("event")}
