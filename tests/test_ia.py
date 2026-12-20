"""Testes do assistente de IA (lai/ia.py), sem chamar o serviço de IA de verdade.

Rodar na raiz do repositório:  python -m unittest discover -s tests -v
Usa os dados versionados (codigo/v2_anos/*.json) e a legislação de legislacao/; gera codigo/dados_v2.json se faltar.
"""
import json, os, re, sys, unittest

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)

from lai import ia  # noqa: E402

if not os.path.exists(os.path.join(RAIZ, "codigo", "dados_v2.json")):
    from lai.preparar import juntar_v2
    juntar_v2()

BASE = ia.Base()

BOA = """RESPOSTA AO CIDADÃO:
Senhor(a) cidadã(o),

Em atenção ao seu pedido, informamos que o Plano de Cargos e Salários da Dataprev, com as tabelas salariais vigentes, está publicado na página de transparência da empresa [H2]. A remuneração individualizada dos empregados é divulgada nos termos do art. 7º, § 3º, VI, do Decreto nº 7.724/2012 [L1]: [COMPLETAR: endereço da página].

Atenciosamente,
DIAI - Divisão de Análise de Informações de Pessoas
Dataprev

FUNDAMENTAÇÃO (uso interno):
- [H2] mesma pergunta; aproveitado o local de publicação do plano.
- [L1] Decreto nº 7.724/2012, art. 7º, § 3º, VI — divulgação de remuneração.

NOTAS PARA O RESPONDENTE:
- Base: suficiente — [H2] respondeu à mesma pergunta.
- Confirmar o endereço atual da página.
"""
MODELO = """RESPOSTA AO CIDADÃO:
[Saudação]
Corpo da resposta: informar o que foi pedido conforme as referências.
[Assinatura]

NOTAS PARA O RESPONDENTE:
- Base: parcial.
"""
SO_REFS = """RESPOSTA AO CIDADÃO:
Senhor(a) cidadã(o), seguem as respostas anteriores que tratam do assunto:
- [H1] Protocolo {p1}, resposta sobre o tema.
- [H2] Protocolo {p2}, resposta sobre o tema.
Atenciosamente, Dataprev

NOTAS PARA O RESPONDENTE:
- Base: parcial.
"""


class Sessao:
    """Imita requests: devolve as saídas da lista, uma por chamada, e guarda o que foi enviado."""

    def __init__(self, *saidas, fim="stop"):
        self.saidas, self.fim, self.enviados = list(saidas), fim, []

    def post(self, url, timeout, headers, json):
        assert url == ia.URL and json["model"] == ia.MODELO
        self.enviados.append(json)
        txt = self.saidas.pop(0)
        sessao = self

        class R:
            ok, status_code = True, 200

            def json(self_):
                return {"choices": [{"message": {"content": txt}, "finish_reason": sessao.fim}]}
        return R()


class TestRecursos(unittest.TestCase):
    """Etapa 3: respostas com recurso entram na base, com a informação do recurso preservada."""

    def test_base_inclui_respostas_com_recurso(self):
        self.assertGreater(BASE.com_recurso, 0)
        ids = {p["id"] for p in BASE.ih.docs}
        com = [i for i in BASE.rp if i in ids]
        self.assertTrue(com, "nenhum pedido com recurso entrou na base")

    def test_recurso_vai_na_mensagem_e_no_rotulo(self):
        p = next(p for p in BASE.ih.docs if p["id"] in BASE.rp)
        refs, msg = BASE.montar((p.get("resumo") or "") + " " + (p.get("pedido") or ""))
        h = next((r for r in refs if r["tipo"] == "H" and r["p"]["id"] == p["id"]), None)
        self.assertIsNotNone(h, "o próprio pedido com recurso deveria ser o mais parecido")
        self.assertTrue(h["rec"])
        self.assertIn("teve recurso", ia.rotulo(h))
        self.assertIn(ia.URL_BUSCA.format(p["id"]), ia.refs_texto(refs, {h["tag"]})[0])
        self.assertRegex(msg, r"Recursos: \d+ — ")
        self.assertIn("não indica, por si só, que a resposta estava errada", msg)

    def test_sem_recurso_registrado(self):
        refs, msg = BASE.montar("Solicito o relatório anual de gestão da Dataprev")
        self.assertIn("Recursos: nenhum registrado", msg)


class TestLegislacao(unittest.TestCase):
    """Etapa 2: só dispositivos pertinentes, com o motivo da seleção."""

    def legs(self, pedido):
        refs, msg = BASE.montar(pedido)
        return [(ia.chave_norma(r["l"]["norma"]), ia.art_base(r["l"]["artigo"]), r["motivos"]) for r in refs if r["tipo"] == "L"], msg

    def assertTem(self, legs, norma, artigo):
        self.assertIn((norma, artigo), [(n, a) for n, a, _ in legs])

    def test_temas(self):
        casos = [
            ("Solicito meus dados pessoais armazenados no CNIS e quem os acessou.", [("LAI", "Art. 31"), ("DEC", "Art. 60"), ("ENUN", "Enunciado nº 12/2023")]),
            ("Solicito todos os e-mails trocados pela diretoria nos últimos 10 anos.", [("DEC", "Art. 13"), ("ENUN", "Enunciado nº 11/2023")]),
            ("Solicito o código-fonte do sistema e a política de preços praticada.", [("LAI", "Art. 22"), ("DEC", "Art. 6º")]),
            ("Quantos aprovados no concurso foram convocados?", [("ENUN", "Enunciado nº 8/2023")]),
            ("Há processo disciplinar ou sindicância contra o gerente?", [("DEC", "Art. 20"), ("ENUN", "Enunciado nº 14/2016")]),
            ("Solicito cópia do contrato com o INSS e os valores pagos.", [("ENUN", "Enunciado nº 5/2023"), ("EST", "Art. 88")]),
            ("Solicito a relação de salários dos empregados.", [("DEC", "Art. 7º")]),
            ("Por que meu benefício foi bloqueado e quando sai minha aposentadoria?", [("LAI", "Art. 11")]),
        ]
        for pedido, esperados in casos:
            with self.subTest(pedido=pedido):
                legs, msg = self.legs(pedido)
                for n, a in esperados:
                    self.assertTem(legs, n, a)
                self.assertLessEqual(len(legs), ia.LIM["leg"])
                self.assertIn("Motivo da seleção:", msg)

    def test_sem_ruido_de_normas_alheias(self):
        """Antes: salários → CF arts. 239/240; contrato → Lei 6.404. Agora só entra o que tem tema ou precedente."""
        for pedido in ("Solicito a relação de salários de todos os empregados da Dataprev, com nome e cargo.",
                       "Gostaria de cópia do contrato firmado entre a Dataprev e o INSS, com valores.",
                       "Solicito todos os e-mails trocados pela diretoria nos últimos 10 anos."):
            with self.subTest(pedido=pedido):
                legs, _ = self.legs(pedido)
                for n, a, motivos in legs:
                    if n in ("CF", "SA", "ADCT"):
                        self.assertTrue(any(m.startswith("citado na resposta anterior") for m in motivos), (n, a, motivos))

    def test_remuneracao_pega_a_parte_certa_do_artigo(self):
        refs, _ = BASE.montar("Solicito a remuneração dos empregados")
        l = next(r["l"] for r in refs if r["tipo"] == "L" and ia.art_base(r["l"]["artigo"]) == "Art. 7º")
        self.assertIn("remuneração e subsídio", l["texto"])

    def test_citacoes(self):
        c = lambda t: [(x["norma"], x["artigo"]) for x in ia.citacoes(t)]
        self.assertEqual(c("nos termos do art. 13, inciso III, do Decreto nº 7.724/2012"), [("DEC", "Art. 13")])
        self.assertEqual(c("arts. 3º e 31 da Lei nº 12.527/2011"), [("LAI", "Art. 3º"), ("LAI", "Art. 31")])
        self.assertEqual(c("Decreto nº 7.724/2012, art. 13, III"), [("DEC", "Art. 13")])
        self.assertEqual(c("art. 7º, § 3º, da Lei 12.527, regulamentado pelo art. 20 do Decreto 7.724"), [("LAI", "Art. 7º"), ("DEC", "Art. 20")])
        self.assertEqual(c("art. 116 da Lei nº 8.112/1990"), [("OUTRA", "Art. 116")])
        self.assertEqual(c("Enunciado CGU nº 11/2023"), [("ENUN", "Enunciado nº 11/2023")])
        self.assertEqual(c("arts.173 da Constituição Federal"), [("CF", "Art. 173")])
        # casos reais de respostas da Dataprev
        self.assertEqual(c("previsto nos arts.173 da Constituição Federal de 1988, 155 da Lei 6.404/76 e 86, § 4º da Lei das Estatais (13.303/16)."),
                         [("CF", "Art. 173"), ("SA", "Art. 155"), ("EST", "Art. 86")])
        self.assertEqual(c("como previsto na Lei nº 12.527/2011, art. 22, e no Decreto nº 7.724/2012, art. 6º, em que"),
                         [("LAI", "Art. 22"), ("DEC", "Art. 6º")])

    def test_conferir_citacoes_legais(self):
        refs, _ = BASE.montar("Solicito todos os e-mails trocados pela diretoria nos últimos 10 anos.")
        self.assertEqual(BASE.conferir("com base no art. 13, inciso II, do Decreto nº 7.724/2012", refs), [])
        av = BASE.conferir("conforme o art. 99 da Lei nº 12.527/2011, o art. 116 da Lei nº 8.112/1990 e a legislação vigente", refs)
        self.assertEqual(len(av), 3, av)
        self.assertIn("não foi encontrado no texto da norma", av[0])
        self.assertIn("não está na biblioteca", av[1])
        self.assertIn("fundamento genérico", av[2])
        av = BASE.conferir("nos termos do art. 31 da Lei nº 12.527/2011", refs)
        self.assertIn("não estava entre as fontes enviadas", av[0])


class TestMinuta(unittest.TestCase):
    """Etapa 1: minuta efetiva, separada da fundamentação e das notas; nova tentativa se vier vazia ou genérica."""

    def setUp(self):
        self.refs, self.msg = BASE.montar("Solicito o plano de cargos e salários da Dataprev e a tabela salarial")

    def test_separar(self):
        p = ia.separar(BOA)
        self.assertTrue(p["resposta"].startswith("Senhor(a) cidadã(o)"))
        self.assertNotRegex(p["resposta"], r"\[(H|L)\d+\]")
        self.assertNotIn("NOTAS", p["resposta"])
        self.assertIn("[H2]", p["fundamentacao"])
        self.assertTrue(p["notas"].startswith("- Base: suficiente"))
        self.assertEqual(ia.problemas(p, self.refs), [])

    def test_separar_formato_antigo_e_markdown(self):
        p = ia.separar("Senhor cidadão,\n\nSeguem, em anexo, as informações solicitadas sobre o quadro de empregados [H1].\n\n"
                       "Atenciosamente,\nDIAI\nDataprev\n\n**NOTAS PARA O RESPONDENTE:**\n- anexar a planilha [H1]\n\nReferências usadas: H1")
        self.assertIn("Seguem, em anexo", p["resposta"])
        self.assertNotIn("[H1]", p["resposta"])
        self.assertEqual(p["notas"], "- anexar a planilha [H1]")
        self.assertEqual(ia.etiquetas("ver [H1, L2; H3]"), "ver [H1][L2][H3]")

    def test_detecta_minutas_ruins(self):
        prots = [r["p"]["prot"] for r in self.refs if r["tipo"] == "H"]
        ruins = {
            "vazia": "",
            "modelo": MODELO,
            "só referências": SO_REFS.format(p1=prots[0], p2=prots[1]),
            "remete": "RESPOSTA AO CIDADÃO:\nSenhor(a) cidadã(o),\nA informação solicitada é a mesma que foi dada anteriormente, conforme resposta ao pedido "
                      "registrado em outro protocolo, que pode ser consultada na Busca LAI.\nAtenciosamente,\nDataprev\n",
            "só marcadores": "RESPOSTA AO CIDADÃO:\nPrezado,\n[COMPLETAR: resposta completa ao pedido, com todos os dados solicitados pelo cidadão e a explicação "
                             "sobre a forma de entrega]\n[COMPLETAR: área responsável]\nDataprev\n\nNOTAS PARA O RESPONDENTE:\n- Base: parcial.",
        }
        for nome, txt in ruins.items():
            with self.subTest(nome):
                self.assertTrue(ia.problemas(ia.separar(txt), self.refs), nome)

    def test_base_insuficiente_aceita_marcadores(self):
        txt = ("RESPOSTA AO CIDADÃO:\nPrezado(a) senhor(a),\nEm atenção ao seu pedido, informamos que [COMPLETAR: dado solicitado, a levantar com a área "
               "responsável pelo assunto, com o período pedido].\nAtenciosamente,\n[COMPLETAR: área]\nDataprev\n\n"
               "NOTAS PARA O RESPONDENTE:\n- Base: insuficiente — nenhuma resposta anterior trata do tema.")
        self.assertEqual(ia.problemas(ia.separar(txt), self.refs), [])

    def test_gerar_aceita_boa_de_primeira(self):
        s = Sessao(BOA)
        g = ia.gerar(self.msg, self.refs, "chave-falsa", s)
        self.assertEqual((g["tentativas"], g["problemas"]), (1, []))
        self.assertEqual(len(s.enviados), 1)
        self.assertEqual(s.enviados[0]["max_tokens"], ia.MAX_TOKENS)
        self.assertIn("RESPOSTA AO CIDADÃO:", s.enviados[0]["messages"][0]["content"])

    def test_gerar_pede_nova_versao_uma_vez(self):
        s = Sessao(MODELO, BOA)
        g = ia.gerar(self.msg, self.refs, "chave-falsa", s)
        self.assertEqual((g["tentativas"], g["problemas"]), (2, []))
        seg = s.enviados[1]["messages"]
        self.assertEqual([m["role"] for m in seg], ["system", "user", "assistant", "user"])
        self.assertIn("modelo ou roteiro genérico", seg[-1]["content"])
        self.assertTrue(g["resposta"].startswith("Senhor(a) cidadã(o)"))

    def test_gerar_avisa_se_continuar_ruim(self):
        s = Sessao("", MODELO)
        g = ia.gerar(self.msg, self.refs, "chave-falsa", s)
        self.assertEqual(g["tentativas"], 2)
        self.assertTrue(g["problemas"])
        with self.assertRaises(ia.ErroIA):
            ia.gerar(self.msg, self.refs, "chave-falsa", Sessao("", ""))

    def test_saida_cortada(self):
        corte = BOA.split("NOTAS")[0]
        probs = ia.problemas(ia.separar(corte), self.refs, "length")
        self.assertTrue(any("limite de tamanho" in p for p in probs))

    def test_texto_copiado_e_word(self):
        p = ia.separar(BOA)
        cit, inv = ia.citadas(BOA, self.refs)
        self.assertEqual(inv, [])
        t = ia.texto_completo(p["resposta"], p["notas"], self.refs, cit, p["fundamentacao"])
        self.assertLess(t.index("SUGESTÃO DE RESPOSTA AO CIDADÃO"), t.index("FUNDAMENTAÇÃO E FONTES USADAS"))
        self.assertLess(t.index("FUNDAMENTAÇÃO E FONTES USADAS"), t.index("NOTAS PARA O RESPONDENTE"))
        self.assertIn("Aviso: " + ia.AVISO, t)
        self.assertIn("https://buscalai.cgu.gov.br/busca/", t)
        d = ia.docx("pedido", p["resposta"], p["notas"], self.refs, cit, p["fundamentacao"])
        self.assertEqual(d[:2], b"PK")


PEDIDO_LONGO = open(os.path.join(RAIZ, "tests", "dados", "pedido_8000.txt"), encoding="utf-8").read()


def minuta_numerada(nums, extra=""):
    itens = "\n".join(f"{k}) Em resposta ao item {k}, informamos que [COMPLETAR: dado do item {k}] conforme levantamento da área responsável." for k in nums)
    return (f"RESPOSTA AO CIDADÃO:\nSenhor(a) cidadã(o),\n\nEm atenção ao seu pedido, seguem as respostas aos itens solicitados.\n\n{itens}\n\n"
            f"Atenciosamente,\nOuvidoria\nDataprev\n\nFUNDAMENTAÇÃO (uso interno):\n- [H1] formato.\n\nNOTAS PARA O RESPONDENTE:\n- Base: parcial.{extra}")


class TestPedidosLongos(unittest.TestCase):
    """Limite de 8.000 caracteres, sem corte silencioso, e cobertura das perguntas numeradas."""

    def test_limite_e_pedido_de_8000(self):
        self.assertEqual(ia.LIM["pedido"], 8000)
        self.assertLessEqual(len(PEDIDO_LONGO), 8000)
        self.assertGreater(len(PEDIDO_LONGO), 7500)
        refs, msg = BASE.montar(PEDIDO_LONGO)
        self.assertIn(PEDIDO_LONGO, msg)  # o pedido vai inteiro
        self.assertIn("40 perguntas numeradas (1 a 40)", msg)
        self.assertLessEqual(len(msg), ia.LIM["total"])
        with self.assertRaises(ia.ErroIA) as e:
            BASE.montar(PEDIDO_LONGO + "x" * 100)
        self.assertIn("o limite é 8.000", str(e.exception))

    def test_sem_corte_silencioso_da_mensagem(self):
        """Se a mensagem passar do total, saem respostas anteriores inteiras, e elas saem também das referências."""
        antigo = ia.LIM["total"]
        try:
            ia.LIM["total"] = 20000
            refs, msg = BASE.montar(PEDIDO_LONGO)
        finally:
            ia.LIM["total"] = antigo
        self.assertLessEqual(len(msg), 20000)
        hs = [r for r in refs if r["tipo"] == "H"]
        self.assertLess(len(hs), ia.LIM["hist"])
        for r in hs:
            self.assertIn(f"[{r['tag']}] Protocolo {r['p']['prot']}", msg)
        self.assertNotIn(f"[H{len(hs) + 1}] Protocolo", msg)
        self.assertTrue(msg.rstrip().endswith(ia.recursos_txt(hs[-1]["rec"])))

    def test_perguntas(self):
        self.assertEqual(ia.perguntas(PEDIDO_LONGO), 40)
        self.assertEqual(ia.perguntas("Solicito: 1) o contrato; 2) os aditivos; 3. as notas fiscais; 4 - os pagamentos."), 4)
        self.assertEqual(ia.perguntas("Solicito o contrato nº 12.527/2011, de 2023. Grato."), 0)
        self.assertEqual(ia.perguntas("1) só uma 2) e duas"), 0)  # menos de 3: não confere
        self.assertEqual(ia.faixas([1, 2, 3, 7, 9, 10]), "1–3, 7, 9–10")

    def test_minuta_que_pula_perguntas(self):
        refs, _ = BASE.montar(PEDIDO_LONGO)
        completa = ia.separar(minuta_numerada(range(1, 41)))
        self.assertEqual(ia.problemas(completa, refs, None, 40), [])
        falha = ia.separar(minuta_numerada([k for k in range(1, 41) if k not in (7, 8, 9, 30)]))
        self.assertIn("faltou responder, com a numeração do pedido, às perguntas 7–9, 30", ia.problemas(falha, refs, None, 40))

    def test_gerar_pede_as_perguntas_que_faltaram(self):
        refs, msg = BASE.montar(PEDIDO_LONGO)
        s = Sessao(minuta_numerada(range(1, 21)), minuta_numerada(range(1, 41)))
        g = ia.gerar(msg, refs, "chave-falsa", s, pedido=PEDIDO_LONGO)
        self.assertEqual((g["tentativas"], g["problemas"], g["faltando"]), (2, [], []))
        self.assertIn("perguntas 21–40", s.enviados[1]["messages"][-1]["content"])
        self.assertEqual(s.enviados[0]["max_tokens"], 8000)
        g = ia.gerar(msg, refs, "chave-falsa", Sessao(minuta_numerada(range(1, 21)), minuta_numerada(range(1, 36))), pedido=PEDIDO_LONGO)
        self.assertEqual(g["faltando"], list(range(36, 41)))


PEDIDO_92 = ("Prezados, com base na Lei de Acesso à Informação, solicito sobre a Dataprev:\n"
             + "\n".join(f"{k}) Qual o número de empregados lotados na unidade {k} em dezembro?" for k in range(1, 93)))


class SessaoBlocos:
    """Imita requests para os blocos: responde às perguntas pedidas na mensagem (de forma segura entre threads)."""

    def __init__(self, pular=(), falhar=()):
        import threading
        self.pular, self.falhar, self.enviados, self.trava = set(pular), set(falhar), [], threading.Lock()

    def post(self, url, timeout, headers, json):
        assert url == ia.URL and json["model"] == ia.MODELO
        with self.trava:
            self.enviados.append(json)
        de, ate = map(int, re.search(r"responda SOMENTE às perguntas (\d+) a (\d+)", json["messages"][1]["content"]).groups())
        if de in self.falhar:
            class Erro:
                ok, status_code = False, 500

                def json(self_):
                    return {"message": "falha simulada"}
            return Erro()
        nums = [k for k in range(de, ate + 1) if k not in self.pular]
        txt = (minuta_numerada(nums).replace("- [H1] formato.", "- [H1] formato.\n- [L1] Lei nº 12.527/2011, art. 11.")
               .replace("- Base: parcial.", f"- Base: parcial; conferir [H2] (bloco {de})."))

        class R:
            ok, status_code = True, 200

            def json(self_):
                return {"choices": [{"message": {"content": txt}, "finish_reason": "stop"}]}
        return R()


class TestBlocos(unittest.TestCase):
    """Pedidos com muitas perguntas numeradas: divisão em blocos, uma chamada por bloco e consolidação."""

    def test_dividir(self):
        self.assertEqual(ia.dividir(minuta_numerada(range(1, 16))), [])  # menos de 16: um passo só
        bs = ia.dividir(PEDIDO_LONGO)
        self.assertEqual([(b["de"], b["ate"]) for b in bs], [(1, 10), (11, 20), (21, 30), (31, 40)])
        abertura = PEDIDO_LONGO[: PEDIDO_LONGO.index("1)")].strip()
        for b in bs:
            self.assertTrue(b["texto"].startswith(abertura))  # a abertura vai em todos, como contexto
            for k in range(b["de"], b["ate"] + 1):
                self.assertRegex(b["texto"], rf"(?m)^\(?{k}\)")
        # nenhuma pergunta perdida nem repetida: juntando as perguntas dos blocos, volta o pedido
        so = lambda t: " ".join(t[len(abertura):].split())
        self.assertEqual(" ".join(so(b["texto"]) for b in bs), so(PEDIDO_LONGO))
        bs = ia.dividir(PEDIDO_92)
        self.assertEqual(len(bs), 8)
        self.assertEqual([b["ate"] for b in bs][-1], 92)
        self.assertTrue(all(b["ate"] - b["de"] + 1 <= 12 for b in bs))

    def test_mensagem_do_bloco(self):
        bs = ia.dividir(PEDIDO_LONGO)
        _, m1 = BASE.montar(PEDIDO_LONGO, bs[0])
        _, m2 = BASE.montar(PEDIDO_LONGO, bs[1])
        _, m4 = BASE.montar(PEDIDO_LONGO, bs[3])
        self.assertIn("bloco 1 de 4: perguntas 1 a 10 de um pedido com 40", m1)
        self.assertIn("responda SOMENTE às perguntas 11 a 20", m2)
        self.assertIn("Comece com a saudação", m1)
        self.assertIn("Não escreva saudação, introdução, encerramento nem assinatura", m2)
        self.assertIn("termine com o encerramento e a assinatura", m4)
        self.assertNotIn("21)", m2.split("TRECHOS DE LEGISLAÇÃO")[0])
        self.assertNotIn("perguntas numeradas (1 a 40)", m2)

    def test_sugerir_em_blocos(self):
        s = SessaoBlocos()
        vistos = []
        g = BASE.sugerir(PEDIDO_LONGO, "chave-falsa", s, progresso=lambda f, t: vistos.append((f, t)))
        self.assertEqual(len(s.enviados), 4)
        self.assertEqual(vistos, [(1, 4), (2, 4), (3, 4), (4, 4)])
        self.assertEqual((g["blocos"], g["faltando"]), (4, []))
        # a sessão falsa põe saudação e assinatura em todo bloco: a junção avisa
        self.assertEqual(g["problemas"], ["a minuta juntada tem mais de um encerramento ou assinatura; deixe só o do fim"])
        nums = [int(x) for x in re.findall(r"(?m)^(\d+)\)", g["resposta"])]
        self.assertEqual(nums, list(range(1, 41)))  # na ordem, sem repetir
        # referências: lista única, sem repetição, e etiquetas renumeradas apontando para elas
        chaves = [(r["tipo"], r["p"]["id"] if r["tipo"] == "H" else r["l"]["_i"]) for r in g["refs"]]
        self.assertEqual(len(chaves), len(set(chaves)))
        tags = {r["tag"] for r in g["refs"]}
        self.assertTrue(set(re.findall(r"\[((?:H|L)\d+)\]", g["texto"])) <= tags)
        self.assertEqual(len([l for l in g["fundamentacao"].splitlines() if "[L" in l]),
                         len({l for l in g["fundamentacao"].splitlines() if "[L" in l}))  # sem linhas repetidas
        self.assertIn("(perguntas 11–20)", g["notas"])
        cit, inventadas = ia.citadas(g["texto"], g["refs"])
        self.assertEqual(inventadas, [])

    def test_etiquetas_do_bloco_apontam_para_a_mesma_fonte(self):
        bs = ia.dividir(PEDIDO_LONGO)
        res = []
        for b in bs:
            refs, _ = BASE.montar(PEDIDO_LONGO, b)
            res.append({"bloco": b, "refs": refs, "resposta": minuta_numerada(range(b["de"], b["ate"] + 1)).split("\n\nFUNDAMENTAÇÃO")[0],
                        "fundamentacao": "- [H2] fonte do bloco.", "notas": "", "problemas": [], "tentativas": 1})
        g = ia.consolidar(res, 40)
        por_tag = {r["tag"]: r for r in g["refs"]}
        linhas = g["fundamentacao"].splitlines()
        for r in res:
            h2 = next(x for x in r["refs"] if x["tag"] == "H2")
            nova = next(t for t, x in por_tag.items() if x["tipo"] == "H" and x["p"]["id"] == h2["p"]["id"])
            self.assertIn(f"- [{nova}] fonte do bloco.", linhas)

    def test_pergunta_pulada_e_bloco_com_erro(self):
        g = BASE.sugerir(PEDIDO_LONGO, "chave-falsa", SessaoBlocos(pular={15}))
        self.assertEqual(g["faltando"], [15])
        self.assertFalse(any(p.startswith("faltou") or "faltou responder" in p for p in g["problemas"]))
        g = BASE.sugerir(PEDIDO_LONGO, "chave-falsa", SessaoBlocos(falhar={21}))
        self.assertIn("[COMPLETAR: respostas às perguntas 21 a 30]", g["resposta"])
        self.assertIn("(perguntas 21–30) a IA não respondeu este bloco", g["notas"])
        self.assertEqual(g["faltando"], list(range(21, 31)))
        with self.assertRaises(ia.ErroIA):
            BASE.sugerir(PEDIDO_LONGO, "chave-falsa", SessaoBlocos(falhar={1, 11, 21, 31}))

    def test_92_perguntas(self):
        s = SessaoBlocos()
        g = BASE.sugerir(PEDIDO_92, "chave-falsa", s)
        self.assertEqual((len(s.enviados), g["blocos"], g["faltando"]), (8, 8, []))
        tam = [len(e["messages"][1]["content"]) for e in s.enviados]
        self.assertTrue(all(t <= ia.LIM["total"] for t in tam))

    def test_pedido_curto_um_passo(self):
        pedido = "Solicito: 1) o contrato; 2) os aditivos; 3) as notas fiscais."
        g = BASE.sugerir(pedido, "chave-falsa", Sessao(minuta_numerada(range(1, 4))))
        self.assertEqual((g["blocos"], g["faltando"]), (0, []))


PEDIDO_REAL_92 = open(os.path.join(RAIZ, "tests", "dados", "pedido_92.txt"), encoding="utf-8").read().strip()


class TestAjustesBlocos(unittest.TestCase):
    """Ajustes após o teste real com o pedido de 92 perguntas (seções, pedido subsidiário, junção, anexos)."""

    def test_pedido_real(self):
        self.assertEqual(ia.perguntas(PEDIDO_REAL_92), 92)
        bs = ia.dividir(PEDIDO_REAL_92)
        self.assertEqual([(b["de"], b["ate"]) for b in bs][-1], (85, 92))
        self.assertEqual(len(bs), 8)

    def test_secao_vai_com_o_bloco(self):
        bs = {b["de"]: b["texto"] for b in ia.dividir(PEDIDO_REAL_92)}
        self.assertIn("(seção do pedido: VII – Auditorias)\n49. Relatórios de qualidade.", bs[49])
        self.assertIn("(seção do pedido: IX – Contratos)\n73.", bs[73])
        # título colado no fim da pergunta anterior passa para a pergunta seguinte, sem repetir
        self.assertIn("VI – Governança\n37. Estrutura", bs[37])
        self.assertNotIn("(seção do pedido: VI", bs[37])
        self.assertTrue(bs[1].rstrip().endswith("12. Manual do administrador."))

    def test_pedido_subsidiario(self):
        self.assertTrue(ia.fecho(PEDIDO_REAL_92))
        self.assertFalse(ia.fecho(PEDIDO_LONGO))
        self.assertFalse(ia.fecho("Solicito: 1) o contrato; 2) os aditivos; 3) as notas fiscais."))
        bs = ia.dividir(PEDIDO_REAL_92)
        _, ultimo = BASE.montar(PEDIDO_REAL_92, bs[-1])
        _, primeiro = BASE.montar(PEDIDO_REAL_92, bs[0])
        self.assertIn("depois da pergunta 92, o pedido continua com outros pedidos", ultimo)
        self.assertIn("Pedido subsidiário", ultimo)
        self.assertNotIn("depois da pergunta 92", primeiro)
        curto = "Solicito: 1) o contrato; 2) os aditivos; 3) as notas. Caso haja sigilo, requer-se: 1. a versão tarjada; 2. o fundamento."
        self.assertIn("depois da pergunta 3, o pedido continua", BASE.montar(curto)[1])

    def test_juncao(self):
        bs = ia.dividir(PEDIDO_REAL_92)[:3]
        res = []
        for i, b in enumerate(bs):
            refs, _ = BASE.montar(PEDIDO_REAL_92, b)
            fmt = "{k}) Item {k}.\n\n" if i % 2 == 0 else "{k}. Item {k}.\n"
            res.append({"bloco": b, "refs": refs, "resposta": "".join(fmt.format(k=k) for k in range(b["de"], b["ate"] + 1)).strip(),
                        "fundamentacao": "- [H1] pedido idêntico; formato com anexo.\n- [H1] mesma pergunta, outra redação.\n- [L1] lei.",
                        "notas": f"- Base: {'parcial' if i == 0 else 'insuficiente'} — fontes sem o conteúdo.\n"
                                 f"- Perguntas sem base: {b['de'] + 1} a {b['de'] + 2}, {b['ate']}.\n- Conferir com a área técnica.",
                        "problemas": [], "tentativas": 1})
        g = ia.consolidar(res, 36)
        self.assertEqual(re.findall(r"(?m)^(\d+)\. ", g["resposta"]), [])  # todos no formato "N) "
        self.assertEqual(len(re.findall(r"(?m)^\d+\) ", g["resposta"])), 36)
        self.assertNotIn("\n\n\n", g["resposta"])
        self.assertIn(".\n\n14) ", g["resposta"])  # linha em branco entre itens também no bloco que vinha sem
        linhas = g["fundamentacao"].splitlines()
        h1 = [l for l in linhas if l.startswith("- [H1]")]
        self.assertEqual(len(h1), 1)  # uma linha por fonte
        self.assertTrue(h1[0].endswith("Também usada nas perguntas 13–36."))
        notas = g["notas"].splitlines()
        self.assertEqual(notas[0], "- Base: parcial nas perguntas 1–12; insuficiente nas perguntas 13–36.")
        self.assertEqual(notas[1], "- Perguntas sem base: 2–3, 12, 14–15, 24, 26–27, 36.")
        self.assertIn("- (perguntas 1–36) Conferir com a área técnica.", notas)
        self.assertEqual(sum("Conferir com a área técnica" in l for l in notas), 1)

    def test_anexos(self):
        self.assertEqual(ia.anexos("1) Segue em anexo a relação.\n2) Item dois.\n3) Segue anexo. [COMPLETAR: arquivo a anexar]"), [1])
        self.assertEqual(ia.anexos("Prezado, segue resposta em anexo."), [0])
        self.assertEqual(ia.anexos("Prezado, segue resposta em anexo [COMPLETAR: arquivo a anexar]."), [])
        self.assertEqual(ia.anexos("1) Os dados estão publicados.\n2) Não há."), [])


class TestPrompt(unittest.TestCase):
    def test_prompt_pede_as_tres_partes_e_proibe_invencao(self):
        pr = ia.prompt()
        for t in ("RESPOSTA AO CIDADÃO:", "FUNDAMENTAÇÃO (uso interno):", "NOTAS PARA O RESPONDENTE:", "NÃO INVENTE", "[COMPLETAR:",
                  "Ter havido recurso NÃO significa", "PEDIDO COM VÁRIAS PERGUNTAS"):
            self.assertIn(t, pr)
        self.assertNotIn("sem recurso", pr)


if __name__ == "__main__":
    unittest.main()
