// Assistente de respostas LAI (painel V2, modo "respostas").
// - Busca local (BM25) no histórico de respostas da Dataprev (com ou sem recurso; os recursos vão junto como informação).
// - Legislação escolhida pelo mapa temático (temas_legislacao.json), pelos dispositivos citados nas respostas mais parecidas
//   e, só se faltar, por BM25 no núcleo LAI + Decreto 7.724 + Enunciados. Mesmas regras de lai/ia.py.
// - A saída é conferida (minuta vazia, genérica ou que só remete a pedidos anteriores → uma nova tentativa) e as
//   citações legais são comparadas com as fontes enviadas.
// - Chama a IA direto do navegador (AWS Bedrock, API compatível com OpenAI) com a chave do próprio usuário.
// - A chave fica só em sessionStorage/localStorage deste navegador: nunca no HTML nem no arquivo salvo.
(() => {
  const IA = {url: 'https://bedrock-mantle.sa-east-1.api.aws/v1/chat/completions', modelo: 'zai.glm-5', maxTokens: 8000, timeoutMs: 240000};
  const PROMPT = /*__PROMPT__*/'';
  const TEMAS = /*__TEMAS__*/{normas: {}, temas: [], nucleo: [], outraNorma: '$^'};
  const MIN_PERGUNTAS = 3;
  // Pedidos com muitas perguntas numeradas (>= blocoMin) vão em blocos de ~blocoTam perguntas (no máximo blocoMax
  // blocos), cada um com a sua busca e a sua chamada à IA, até `paralelo` ao mesmo tempo; depois são consolidados.
  const LIM = {blocoMin: 16, blocoTam: 12, blocoMax: 8, paralelo: 3, pedido: 8000, hist: 8, histTop: 3, leg: 8, legTema: 5, legPrec: 3, legBusca: 3,
    histPedido: 900, histResp: 1800, histRespTop: 3500, legTexto: 2000, total: 60000};
  const AVISO = 'A IA pode cometer erros. O respondente é responsável pela revisão e pela versão final da resposta.';
  const CH = 'painel-lai-ia-chave';

  const $ = (id) => document.getElementById(id);
  const el = (tag, props = {}, ...f) => { const e = document.createElement(tag); Object.assign(e, props); e.append(...f.filter((x) => x != null)); return e; };
  const dbr = (iso) => (iso ? iso.slice(8, 10) + '/' + iso.slice(5, 7) + '/' + iso.slice(0, 4) : '');
  const corta = (s, n) => { s = (s || '').replace(/\s+/g, ' ').trim(); return s.length > n ? s.slice(0, n) + '…' : s; };
  const nf = new Intl.NumberFormat('pt-BR');
  let LEG = [];
  try { LEG = JSON.parse($('legislacao').textContent) || []; } catch (e) { LEG = []; }

  // ---------- chave ----------
  const chave = {
    ler() { try { return sessionStorage.getItem(CH) || localStorage.getItem(CH) || ''; } catch (e) { return chave.mem || ''; } },
    gravar(v, lembrar) {
      chave.mem = v;
      try { sessionStorage.setItem(CH, v); if (lembrar) localStorage.setItem(CH, v); else localStorage.removeItem(CH); } catch (e) {}
    },
    esquecer() { chave.mem = ''; try { sessionStorage.removeItem(CH); localStorage.removeItem(CH); } catch (e) {} },
    lembrada() { try { return !!localStorage.getItem(CH); } catch (e) { return false; } },
  };

  // ---------- BM25 ----------
  const STOP = new Set(('a o e de da do das dos em no na nos nas um uma uns umas para pra por com sem que se ao aos as os ou mais menos como qual quais ' +
    'sobre entre ate pelo pela pelos pelas este esta estes estas esse essa esses essas isso isto aquele aquela seu sua seus suas meu minha meus minhas ' +
    'ja nao sim ser sao foi era tem ter ha sera seja sejam the of and solicito solicita solicitar gostaria venho vem favor prezados prezado prezada ' +
    'senhor senhora att atenciosamente obrigado obrigada cordialmente lei acesso informacao informacoes pedido pedidos dataprev empresa nos voce voces ' +
    'tambem cada todo todos toda todas qualquer onde quando quem porque pois assim entao muito muita ainda apenas sendo forma bem desde').split(' '));
  const SUF = ['amentos', 'imentos', 'amento', 'imento', 'mente', 'idades', 'idade', 'coes', 'soes', 'cao', 'sao', 'oes', 'aes', 'ais', 'eis', 'ois', 'res', 'les', 'es', 's'];
  const norm = (s) => (s || '').normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase();
  function termos(s) {
    const out = [];
    for (let t of norm(s).split(/[^a-z0-9]+/)) {
      if (t.length < 3 || STOP.has(t) || /^\d+$/.test(t) && t.length < 4) continue;
      for (const x of SUF) if (t.length - x.length >= 4 && t.endsWith(x)) { t = t.slice(0, -x.length); break; }
      out.push(t.slice(0, 10));
    }
    return out;
  }
  function indice(docs, textoDe) {
    const tf = [], df = new Map(); let soma = 0;
    for (const d of docs) {
      const m = new Map(); const ts = termos(textoDe(d));
      for (const t of ts) m.set(t, (m.get(t) || 0) + 1);
      for (const t of m.keys()) df.set(t, (df.get(t) || 0) + 1);
      tf.push({m, len: ts.length}); soma += ts.length;
    }
    return {docs, tf, df, N: docs.length, avg: soma / Math.max(1, docs.length)};
  }
  function buscar(ix, consulta, k) {
    const q = [...new Set(termos(consulta))];
    const k1 = 1.2, b = 0.75, res = [];
    if (!q.length || !ix.N) return res;
    const idf = new Map(q.map((t) => { const n = ix.df.get(t) || 0; return [t, Math.log(1 + (ix.N - n + 0.5) / (n + 0.5))]; }));
    ix.tf.forEach(({m, len}, i) => {
      let s = 0;
      for (const t of q) { const f = m.get(t); if (f) s += idf.get(t) * f * (k1 + 1) / (f + k1 * (1 - b + b * len / ix.avg)); }
      if (s > 0) res.push([s, i]);
    });
    return res.sort((x, y) => y[0] - x[0]).slice(0, k).map(([s, i]) => ({doc: ix.docs[i], score: s}));
  }

  // ---------- legislação: mapa temático e citações ----------
  const palavras = (s) => ' ' + norm(s).replace(/[^a-z0-9]+/g, ' ').trim() + ' ';
  const NORMAS = TEMAS.normas;
  const RE_NORMA = Object.entries(NORMAS).filter(([k]) => k !== 'ENUN').map(([k, v]) => [k, new RegExp(v.padrao, 'g')]);
  const RE_OUTRA = new RegExp(TEMAS.outraNorma, 'g');
  const RE_ART = /\bart(?:igo)?s?\.?\s*(\d+(?:\s*[oº°])?(?:-[a-z]\b)?(?:\s*(?:,|e)\s*\d+(?:\s*[oº°])?(?:-[a-z]\b)?)*)/g;
  const RE_NUM = /(\d+)(?:\s*[oº°])?(-[a-z]\b)?/g;
  const RE_PAR = /^\s*,?\s*(?:caput|§\s*(\d+)|paragrafo unico)/;
  // Continuação de lista: "arts. 173 da Constituição, 155 da Lei 6.404 e 86, § 4º da Lei 13.303".
  const RE_CONT = /(?:,|\be\b)\s*(\d+)(?:\s*[oº°])?(-[a-z]\b)?\s*(?:,\s*(?:§\s*(\d+)\s*[oº°]?|inciso\s+[ivxlc]+|[ivxlc]+\b)\s*)?,?\s*(?:da|do)\s/g;
  const RE_ENUN = /\benunciados?\s*(?:da\s*)?(?:cgu\s*)?(?:n[oº°.]*\s*)?(\d+)\s*\/\s*(\d{4})/g;
  const chaveNorma = (nome) => { for (const [k, v] of Object.entries(NORMAS)) if ((nome || '').includes(v.nome)) return k; return null; };
  const artRotulo = (num, suf) => { const n = +num; return `Art. ${n}${n < 10 ? 'º' : ''}${(suf || '').toUpperCase()}`; };
  const artBase = (a) => (a || '').replace(/ \(parte \d+\)$/, '').split(' — ')[0].trim();
  function normaEm(txt, paraTras) {
    let ach = [];
    for (const [k, rx] of RE_NORMA) for (const m of txt.matchAll(rx)) ach.push([m.index, 0, k]);
    for (const m of txt.matchAll(RE_OUTRA)) ach.push([m.index, 1, 'OUTRA']);
    if (!ach.length) return null;
    ach.sort((a, b) => a[0] - b[0] || a[1] - b[1]);
    if (paraTras) ach.reverse();
    const [pos, , k] = ach[0];
    if (k === 'OUTRA') {
      // "Lei nº 12.527" começa com "Lei nº": se uma norma conhecida vem logo depois, é ela.
      const c = ach.find((a) => a[2] !== 'OUTRA' && a[0] - pos >= 0 && a[0] - pos <= 30);
      if (c) return c[2];
    }
    return k;
  }
  // Norma escrita logo antes do artigo ("Lei nº 12.527/2011, art. 22").
  function colada(tras) {
    let melhor = null, fim = -1;
    for (const [k, rx] of RE_NORMA) for (const m of tras.matchAll(rx)) {
      const e = m.index + m[0].length;
      if (e > fim && /^[^a-z]{0,14}$/.test(tras.slice(e))) { melhor = k; fim = e; }
    }
    return melhor;
  }
  function citacoes(texto) {
    const t = norm(texto), out = [], vistos = new Set();
    const arts = [...t.matchAll(RE_ART)];
    arts.forEach((m, i) => {
      const mEnd = m.index + m[0].length;
      const fim = i + 1 < arts.length ? arts[i + 1].index : t.length;
      const frente = t.slice(mEnd, Math.min(mEnd + 160, fim));
      const ini = i ? arts[i - 1].index + arts[i - 1][0].length : 0;
      const tras = t.slice(Math.max(ini, m.index - 60), m.index);
      const k = colada(tras) || normaEm(frente) || normaEm(tras, true);
      const nums = [...m[1].matchAll(RE_NUM)];
      const pm = nums.length === 1 ? frente.match(RE_PAR) : null;
      const achados = nums.map((n) => [k, n[1], n[2], pm && pm[1] ? pm[1] : null]);
      if (nums.length === 1 && /^art(?:igo)?s/.test(m[0])) {
        for (const cm of frente.matchAll(RE_CONT)) {
          const e = cm.index + cm[0].length, k2 = normaEm(frente.slice(e, e + 80));
          if (k2) achados.push([k2, cm[1], cm[2] || '', cm[3] || null]);
        }
      }
      for (const [kk, num, suf, par] of achados) {
        const art = artRotulo(num, suf), ch = kk + '|' + art;
        if (!vistos.has(ch)) { vistos.add(ch); out.push({norma: kk, artigo: art, par}); }
      }
    });
    for (const m of t.matchAll(RE_ENUN)) {
      const art = `Enunciado nº ${+m[1]}/${m[2]}`, ch = 'ENUN|' + art;
      if (!vistos.has(ch)) { vistos.add(ch); out.push({norma: 'ENUN', artigo: art, par: null}); }
    }
    return out;
  }
  const nomeCitacao = (c) => {
    if (c.norma === 'ENUN') return c.artigo + ' da CGU';
    const r = c.norma && NORMAS[c.norma] ? NORMAS[c.norma].rotulo : null;
    return c.artigo.replace('Art.', 'art.') + (r ? (/^(Decreto|ADCT)/.test(r) ? ' do ' : ' da ') + r : '');
  };

  // ---------- perguntas numeradas ----------
  const RE_PERG = /(?:^|[\s:;?!.])\(?(\d{1,3})\s*[).\-–]\s+(?=\S)/g;
  const RE_RESP_NUM = /^[ \t]*(?:[-•*][ \t]*)?(?:(?:pergunta|item|quest[aã]o)[ \t]*(?:n[º°o.]*[ \t]*)?)?(\d{1,3})[ \t]*[).\-–:º°]/gim;
  // Quantas perguntas numeradas em sequência (1, 2, 3…) o pedido tem; 0 se forem menos de MIN_PERGUNTAS.
  function perguntas(pedido) {
    let esperado = 1;
    for (const m of (pedido || '').matchAll(RE_PERG)) if (+m[1] === esperado) esperado++;
    return esperado - 1 >= MIN_PERGUNTAS ? esperado - 1 : 0;
  }
  function faixas(nums) {
    nums = [...nums].sort((a, b) => a - b); const out = [];
    for (let i = 0; i < nums.length;) {
      let j = i; while (j + 1 < nums.length && nums[j + 1] === nums[j] + 1) j++;
      out.push(i === j ? String(nums[i]) : `${nums[i]}–${nums[j]}`); i = j + 1;
    }
    return out.join(', ');
  }
  // Números (de 1 a n, ou da lista n) que não aparecem como item na minuta.
  function semResposta(resposta, n) {
    const vistos = new Set([...(resposta || '').matchAll(RE_RESP_NUM)].map((m) => +m[1]));
    const lista = Array.isArray(n) ? n : Array.from({length: n}, (_, k) => k + 1);
    return lista.filter((k) => !vistos.has(k));
  }
  // Pedido com LIM.blocoMin ou mais perguntas numeradas -> blocos [{i, m, n, de, ate, texto}], cada um com a abertura
  // do pedido (contexto) e as suas perguntas com a numeração original; [] se não precisar dividir.
  // Posição de início de cada pergunta da sequência numerada 1, 2, 3…
  function inicios(pedido) {
    const out = []; let esperado = 1;
    for (const m of (pedido || '').matchAll(RE_PERG)) if (+m[1] === esperado) {
      const ini = m.index + m[0].search(/\d/);
      out.push(ini > 0 && pedido[ini - 1] === '(' ? ini - 1 : ini); esperado++;
    }
    return out;
  }
  // true se, depois da última pergunta numerada, o pedido continua com outros pedidos: uma nova numeração
  // (ex.: pedido subsidiário "1. … 2. …") ou um trecho final bem mais longo que as perguntas.
  function fecho(pedido) {
    const n = perguntas(pedido);
    if (!n) return false;
    const ini = inicios(pedido), cauda = pedido.slice(ini[ini.length - 1]);
    if ([...cauda.matchAll(RE_PERG)].some((m) => m[1] === '1')) return true;
    const tams = []; for (let k = 0; k < n - 1; k++) tams.push(ini[k + 1] - ini[k]);
    tams.sort((a, b) => a - b);
    return cauda.length > Math.max(400, 4 * tams[Math.floor(tams.length / 2)]);
  }
  const avisoFecho = (n) => `ATENÇÃO: depois da pergunta ${n}, o pedido continua com outros pedidos ou condições (por exemplo, um pedido ` +
    `subsidiário com numeração própria). Atenda também a eles, depois do item ${n}, num trecho à parte com a numeração ` +
    'desse trecho, sem renumerar as perguntas principais.';
  const RE_ANEXO = /\b(?:em|como) anexos?\b|\banexad[oa]s?\b|\bsegue(?:m)? anex/i;
  // Itens da minuta que dizem que algo segue em anexo sem o marcador [COMPLETAR] do arquivo; 0 = minuta sem itens numerados.
  function anexos(resposta) {
    const itens = [...(resposta || '').matchAll(/^[ \t]*(\d{1,3})[ \t]*[).\-–:º°]([\s\S]*?)(?=^[ \t]*\d{1,3}[ \t]*[).\-–:º°]|(?![\s\S]))/gm)];
    const partes = itens.length ? itens.map((m) => [+m[1], m[2]]) : [[0, resposta || '']];
    return [...new Set(partes.filter(([, t]) => RE_ANEXO.test(t) && !/\[COMPLETAR[^\]]*\]/i.test(t)).map(([k]) => k))];
  }
  const RE_SECAO = /\s(?:_{5,}\s*(?:[IVXLC]{1,6}\s*[–-]\s+)?|[IVXLC]{1,6}\s*[–-]\s+(?=[A-ZÀ-Ú]))/g;
  // Título da última seção ("VII – Auditorias") que aparece no texto, sem os traços de separação.
  function secaoDe(texto) {
    let t = null;
    for (const m of (texto || '').matchAll(/(?:^|\s)([IVXLC]{1,6}\s*[–-]\s+[A-ZÀ-Ú][^\n]*?)(?=\s+\(?\d{1,3}\s*[).\-–]\s|\s*$)/g)) t = m[1].replace(/\s*_{3,}[\s\S]*$/, '').trim();
    return t || '';
  }
  function dividir(pedido) {
    const n = perguntas(pedido);
    if (n < LIM.blocoMin) return [];
    const ini = inicios(pedido);
    const abertura = pedido.slice(0, ini[0]).trim();
    const itens = ini.map((x, k) => pedido.slice(x, k + 1 < n ? ini[k + 1] : pedido.length).trim());
    // Título de seção colado no fim de uma pergunta vai para a pergunta seguinte; cada bloco leva o título da seção em que começa.
    const secoes = [], comTitulo = new Set(); let secao = secaoDe(abertura);
    for (let k = 0; k < n; k++) {
      let mt = null;
      if (k + 1 < n) { RE_SECAO.lastIndex = 3; mt = RE_SECAO.exec(itens[k]); }
      secoes.push(secao);
      if (mt) {
        const titulo = itens[k].slice(mt.index).trim();
        itens[k] = itens[k].slice(0, mt.index).trim();
        itens[k + 1] = titulo + '\n' + itens[k + 1];
        secao = secaoDe(titulo); comTitulo.add(k + 1);
      }
    }
    const tam = Math.ceil(n / Math.min(LIM.blocoMax, Math.ceil(n / LIM.blocoTam)));
    const out = [];
    for (let de = 1; de <= n; de += tam) {
      const ate = Math.min(n, de + tam - 1);
      const sec = de > 1 && !comTitulo.has(de - 1) ? secoes[de - 1] : '';
      out.push({i: out.length + 1, n, de, ate, texto: (abertura ? abertura + '\n\n' : '') + (sec ? `(seção do pedido: ${sec})\n` : '') + itens.slice(de - 1, ate).join('\n')});
    }
    out.forEach((b) => { b.m = out.length; });
    return out;
  }

  // ---------- recursos ----------
  function recursosDe(p) {
    const rows = (RP.get(p.id) || []).slice().sort((a, b) => ((a[4] || '') < (b[4] || '') ? -1 : (a[4] || '') > (b[4] || '') ? 1 : 0));
    if (rows.length) return rows.map((r) => ({inst: r[1], tipo: r[2], decisao: r[3], data: r[4]}));
    return (p.recursos || []).map((r) => ({inst: r.inst, tipo: r.tipo, decisao: r.decisao, data: r.data}));
  }
  const recursosTxt = (rec) => (!rec.length ? 'nenhum registrado' : `${rec.length} — ` + rec.map((r) =>
    `${r.inst}${r.tipo && r.tipo !== '-' ? ' (' + r.tipo + ')' : ''}: ${r.decisao}${r.data ? ', em ' + dbr(r.data) : ''}`).join('; '));
  const recursosCurto = (rec) => rec.map((r) => `${r.inst}: ${r.decisao}`).join('; ');

  // Base do histórico: pedidos com decisão e com resposta publicada, COM ou SEM recurso (o recurso não exclui a resposta).
  let IX_H = null, IX_L = null, BASE_N = 0, COM_REC = 0, RP = new Map(), POR_ART = new Map();
  function base() {
    if (IX_H) return;
    const D = window.Painel.dados();
    RP = window.Painel.recursosPorPedido();
    const docs = [];
    COM_REC = 0;
    for (const a of D.anos.map(String)) for (const p of D.pedidos[a] || []) {
      if (!p.decisao || p.decisao === '(sem decisão)' || (p.resposta || '').trim().length < 40) continue;
      if ((RP.get(p.id) || []).length > 0 || (p.recursos || []).length > 0) COM_REC++;
      docs.push(p);
    }
    BASE_N = docs.length;
    IX_H = indice(docs, (p) => `${p.resumo} ${p.resumo} ${p.pedido} ${p.assunto}`);
    POR_ART = new Map();
    LEG.forEach((l, i) => { l._i = i; const ch = chaveNorma(l.norma) + '|' + artBase(l.artigo); if (!POR_ART.has(ch)) POR_ART.set(ch, []); POR_ART.get(ch).push(l); });
    const nucleo = LEG.filter((l) => TEMAS.nucleo.includes(chaveNorma(l.norma)) && !['', 'Quadro-resumo', 'Observação'].includes(artBase(l.artigo)));
    IX_L = indice(nucleo, (l) => `${l.norma} ${l.artigo} ${l.texto}`);
  }
  window.addEventListener('painel-dados-atualizados', () => { IX_H = null; COM_REC = 0; descreverBase(); });
  function descreverBase() { base(); }
  function trechos(normaK, artigo, contem, par) {
    let partes = POR_ART.get(normaK + '|' + artigo) || [];
    if (contem) { const c = partes.filter((l) => l.texto.includes(contem)); partes = c.length ? c : partes.slice(0, 1); }
    else if (par) { const rx = new RegExp('§\\s*' + par + '\\b'); const c = partes.filter((l) => rx.test(l.texto)).slice(0, 1); partes = c.length ? c : partes.slice(0, 1); }
    else partes = partes.slice(0, 1);
    return partes;
  }
  function temasDe(pedido) {
    const t = palavras(pedido);
    return TEMAS.temas.filter((tm) => tm.gatilhos.some((g) => t.includes(' ' + palavras(g).trim())));
  }
  function escolherLeg(pedido, hist) {
    const motivos = new Map(), grupos = {T: [], P: [], B: []};
    const add = (l, motivo, g) => {
      if (!motivos.has(l._i)) { motivos.set(l._i, [l, []]); grupos[g].push(l._i); }
      const ms = motivos.get(l._i)[1]; if (!ms.includes(motivo)) ms.push(motivo);
    };
    for (const tm of temasDe(pedido)) for (const d of tm.dispositivos) for (const l of trechos(d.norma, d.artigo, d.contem)) add(l, `tema do pedido: ${tm.nome}`, 'T');
    for (const r of hist.slice(0, LIM.histTop)) for (const c of citacoes(corta(r.p.resposta, LIM.histRespTop))) {
      if (c.norma && NORMAS[c.norma]) for (const l of trechos(c.norma, c.artigo, null, c.par)) add(l, `citado na resposta anterior [${r.tag}]`, 'P');
    }
    const {T, P} = grupos;
    let ordem = [...T.slice(0, LIM.legTema), ...P.slice(0, LIM.legPrec), ...T.slice(LIM.legTema)].slice(0, LIM.leg);
    if (!ordem.length) {
      // Sem tema reconhecido nem citação nos precedentes: completa com a busca textual, só no núcleo
      // (LAI, Decreto 7.724, Enunciados) e só com trechos próximos do melhor resultado.
      const ach = buscar(IX_L, pedido, LIM.legBusca);
      for (const r of ach) if (r.score >= 0.5 * ach[0].score && !motivos.has(r.doc._i)) add(r.doc, 'semelhança de palavras com o pedido (sem tema reconhecido)', 'B');
      ordem = ordem.concat(grupos.B.filter((i) => !ordem.includes(i)).slice(0, LIM.legBusca));
    }
    return ordem.map((i) => motivos.get(i));
  }

  // ---------- montagem da consulta ----------
  // Nada é cortado em silêncio: pedido acima do limite é recusado e, se a mensagem passar do total,
  // saem respostas anteriores inteiras (das menos parecidas), que então também saem das referências.
  // Com `bloco` (de dividir), a busca e a mensagem usam só o texto do bloco (abertura + as suas perguntas).
  function montar(pedido, bloco = null) {
    if (pedido.length > LIM.pedido) throw new Error(`O pedido tem ${nf.format(pedido.length)} caracteres; o limite é ${nf.format(LIM.pedido)}.`);
    base();
    const anoAtual = new Date().getFullYear();
    const texto = bloco ? bloco.texto : pedido;
    const recencia = (p) => Math.max(0, 1 - (anoAtual - (+String(p.data).slice(0, 4) || 2012)) / 12);
    // BM25 decide a semelhança; entre parecidos, um leve bônus (até 20%) para as respostas mais recentes,
    // que mostram a área e o formato usados hoje. Ter tido recurso não muda a ordem.
    const hist = buscar(IX_H, texto, LIM.hist * 2).map((r) => ({...r, s: r.score * (1 + 0.2 * recencia(r.doc))}))
      .sort((x, y) => y.s - x.s).slice(0, LIM.hist).map((r, i) => ({tag: 'H' + (i + 1), tipo: 'H', p: r.doc, rec: recursosDe(r.doc)}));
    const leg = escolherLeg(texto, hist).map(([l, m], i) => ({tag: 'L' + (i + 1), tipo: 'L', l, motivos: m}));
    const n = perguntas(pedido);
    let partes;
    if (bloco) {
      const b = bloco;
      partes = [`NOVO PEDIDO RECEBIDO (bloco ${b.i} de ${b.m}: perguntas ${b.de} a ${b.ate} de um pedido com ${b.n} perguntas ` +
        `numeradas; a abertura do pedido vem junto como contexto):\n${texto}\n`,
      `ATENÇÃO: responda SOMENTE às perguntas ${b.de} a ${b.ate}, uma por item e com a numeração original; as demais são ` +
        'respondidas em outros blocos e juntadas depois. ' +
        (b.i === 1 ? 'Comece com a saudação e uma frase de introdução; não escreva encerramento nem assinatura.'
          : b.i === b.m ? 'Não escreva saudação nem introdução; termine com o encerramento e a assinatura.'
            : 'Não escreva saudação, introdução, encerramento nem assinatura: só os itens.')];
      if (b.i === b.m && fecho(pedido)) partes.push(avisoFecho(b.n));
    } else partes = [`NOVO PEDIDO RECEBIDO:\n${pedido}\n`];
    if (bloco) { /* a instrução do bloco já diz quais perguntas responder */ } else if (n) {
      partes.push(`ATENÇÃO: o pedido tem ${n} perguntas numeradas (1 a ${n}). Responda a todas, na mesma ordem e com a mesma numeração.`);
      if (fecho(pedido)) partes.push(avisoFecho(n));
    }
    else if ((pedido.match(/\?/g) || []).length >= MIN_PERGUNTAS) partes.push('ATENÇÃO: o pedido tem várias perguntas. Responda a cada uma, em itens numerados na ordem em que aparecem.');
    partes.push('TRECHOS DE LEGISLAÇÃO (use só os que se aplicam ao pedido):' + (leg.length ? '' : '\n(nenhum trecho de legislação pertinente encontrado)'));
    for (const r of leg) partes.push(`[${r.tag}] ${r.l.norma}${r.l.artigo ? ' — ' + r.l.artigo : ''}\nMotivo da seleção: ${r.motivos.join('; ')}\n${corta(r.l.texto, LIM.legTexto)}`);
    partes.push('\nRESPOSTAS ANTERIORES DA DATAPREV A PEDIDOS PARECIDOS (em ordem de semelhança; ter havido recurso não indica, por si só, ' +
      'que a resposta estava errada):' + (hist.length ? '' : '\n(nenhuma resposta anterior parecida)'));
    const blocos = [];
    hist.forEach((r, i) => {
      const anx = (r.p.anexos || []).filter((x) => /resposta/i.test(x[2] || '')).map((x) => x[0]);
      blocos.push(`[${r.tag}] Protocolo ${r.p.prot}, pedido em ${dbr(r.p.data)}, respondido em ${dbr(r.p.dataResp)}, assunto: ${r.p.assunto}, decisão: ${r.p.decisao}\n` +
        `Pedido: ${corta((r.p.resumo && r.p.resumo !== '-' ? r.p.resumo + ' — ' : '') + (r.p.pedido || ''), LIM.histPedido)}\n` +
        `Resposta (${(r.p.resposta || '').length} caracteres): ${corta(r.p.resposta, i < LIM.histTop ? LIM.histRespTop : LIM.histResp)}\n` +
        `Arquivos anexados à resposta: ${anx.length ? anx.join(', ') : 'nenhum'}\n` +
        `Recursos: ${recursosTxt(r.rec)}`);
    });
    while (blocos.length && [...partes, ...blocos].join('\n\n').length > LIM.total) { blocos.pop(); hist.pop(); }
    const msg = [...partes, ...blocos].join('\n\n');
    return {refs: [...hist, ...leg], msg};
  }

  // ---------- conferência das citações legais ----------
  function conferir(texto, refs) {
    base();
    const env = new Set();
    for (const r of refs) {
      if (r.tipo === 'L') env.add(chaveNorma(r.l.norma) + '|' + artBase(r.l.artigo));
      else for (const c of citacoes(r.p.resposta || '')) env.add(c.norma + '|' + c.artigo);
    }
    const av = [];
    for (const c of citacoes(texto)) {
      const nome = nomeCitacao(c), a = c.artigo.replace('Art.', 'art.');
      if (c.norma && NORMAS[c.norma] && env.has(c.norma + '|' + c.artigo)) continue;
      if (c.norma === null) av.push(`${a}: a norma não foi identificada — indique a norma ou retire a citação.`);
      else if (c.norma === 'OUTRA') av.push(`${a} de norma que não está na biblioteca de legislação do app — confira o texto oficial ou retire.`);
      else if (POR_ART.has(c.norma + '|' + c.artigo)) av.push(`${nome}: não estava entre as fontes enviadas à IA — confira o texto e a pertinência.`);
      else av.push(`${nome}: não foi encontrado no texto da norma — provavelmente incorreto.`);
    }
    if (/legisla[cç][aã]o (vigente|aplic[aá]vel|pertinente|em vigor)|normas? (vigentes|aplic[aá]veis)/i.test(texto)) av.push('há fundamento genérico ("legislação vigente/aplicável"): indique o dispositivo ou retire.');
    return av;
  }

  // ---------- chamada à IA ----------
  async function post(mensagens) {
    const k = chave.ler();
    const ctl = new AbortController(); const t = setTimeout(() => ctl.abort(), IA.timeoutMs);
    let r;
    try {
      r = await fetch(IA.url, {method: 'POST', signal: ctl.signal, headers: {'Content-Type': 'application/json', Authorization: 'Bearer ' + k},
        body: JSON.stringify({model: IA.modelo, max_tokens: IA.maxTokens, temperature: 0.2, messages: [{role: 'system', content: PROMPT}, ...mensagens]})});
    } catch (e) {
      throw new Error(e.name === 'AbortError' ? 'A IA demorou demais para responder. Tente de novo.' : 'Não foi possível falar com o serviço de IA. Verifique a conexão com a internet.');
    } finally { clearTimeout(t); }
    if (!r.ok) {
      let det = ''; try { const j = await r.json(); det = (j.error && (j.error.message || j.error)) || j.message || ''; } catch (e) {}
      if (r.status === 401 || r.status === 403) throw new Error('Chave recusada pelo serviço de IA (sem permissão ou expirada). Clique em "Configurar IA" e confira a chave.');
      if (r.status === 429) throw new Error('Limite de uso da IA atingido. Aguarde um pouco e tente de novo.');
      throw new Error(`O serviço de IA respondeu com erro ${r.status}${det ? ': ' + String(det).slice(0, 200) : ''}.`);
    }
    let j;
    try { j = await r.json(); } catch (e) { throw new Error('A IA respondeu num formato inesperado.'); }
    const esc = (j.choices && j.choices[0]) || {};
    let txt = (esc.message && esc.message.content) || '';
    if (Array.isArray(txt)) txt = txt.map((x) => x.text || '').join('');
    txt = String(txt).replace(/<think>[\s\S]*?<\/think>/gi, '').trim();
    return {txt, fim: esc.finish_reason || null};
  }
  // Chama a IA, separa as partes e confere a minuta; se ela vier vazia, genérica ou só com referências,
  // pede uma nova versão uma única vez.
  async function gerar(msg, refs, pedido, nums = null) {
    const msgs = [{role: 'user', content: msg}], n = nums || perguntas(pedido);
    for (const tentativa of [1, 2]) {
      const {txt, fim} = await post(msgs);
      const partes = separar(txt);
      const probs = problemas(partes, refs, fim, n);
      if (!probs.length || tentativa === 2) {
        if (!txt) throw new Error('A IA não devolveu texto. Tente de novo.');
        delete partes.bruta;
        return {texto: txt, ...partes, problemas: probs, tentativas: tentativa, faltando: (Array.isArray(n) ? n.length : n) ? semResposta(partes.resposta, n) : []};
      }
      if (!nums) st('A primeira versão não serviu como minuta; pedindo uma nova versão à IA…');
      msgs.push({role: 'assistant', content: txt || '(vazio)'}, {role: 'user', content: pedidoCorrecao(probs)});
    }
  }

  // Junta os blocos numa minuta só: itens na ordem, referências renumeradas sem repetição ([H#]/[L#] de cada bloco
  // viram as etiquetas da lista única), fundamentação sem linhas repetidas, notas marcadas com as perguntas do bloco
  // e as perguntas sem resposta. res = [{bloco, refs, resposta, fundamentacao, notas, problemas, tentativas, erro?}].
  // Mesmo formato de item em todos os blocos ("12) …") e uma linha em branco entre os itens do bloco.
  const itensUniformes = (resposta, de, ate) => resposta.replace(/(?:^|\n+)[ \t]*(\d{1,3})[ \t]*[.)][ \t]+/g,
    (m, k) => (+k >= de && +k <= ate ? `\n\n${+k}) ` : m)).replace(/^\n+/, '');
  function consolidar(res, n) {
    const novas = [], chaves = new Map(), conta = {H: 0, L: 0}, vistas = new Set();
    let probs = []; const resp = [], fund = [], notas = new Map(), posTag = new Map(), tambem = new Map(), base = new Map(), semBase = new Set();
    const faixaNums = (b) => Array.from({length: b.ate - b.de + 1}, (_, k) => b.de + k);
    const junta = (m, k, nums) => { if (!m.has(k)) m.set(k, new Set()); nums.forEach((x) => m.get(k).add(x)); };
    for (const r of res) {
      const b = r.bloco, mapa = new Map();
      for (const ref of r.refs) {
        const k = ref.tipo + '|' + (ref.tipo === 'H' ? ref.p.id : ref.l._i);
        if (!chaves.has(k)) { conta[ref.tipo]++; const nv = {...ref, tag: ref.tipo + conta[ref.tipo]}; chaves.set(k, nv); novas.push(nv); }
        mapa.set(ref.tag, chaves.get(k).tag);
      }
      const estranhas = [];
      const retag = (s) => (s || '').replace(/\[((?:H|L)\d+)\]/g, (m, t) => { if (mapa.has(t)) return `[${mapa.get(t)}]`; estranhas.push(t); return `[${t}?]`; });
      const faixa = `perguntas ${b.de}–${b.ate}`;
      if (r.erro) {
        resp.push(`[COMPLETAR: respostas às perguntas ${b.de} a ${b.ate}]`);
        junta(notas, `a IA não respondeu este bloco: ${r.erro}`, faixaNums(b));
        continue;
      }
      if (r.resposta.trim()) resp.push(itensUniformes(r.resposta.trim(), b.de, b.ate));
      // fundamentação: uma linha por fonte (a primeira descrição), com as outras perguntas em que foi usada
      for (const l of retag(r.fundamentacao).split('\n')) {
        const t = l.trim(), mt = t.match(/^(?:[-•*]\s*)?\[((?:H|L)\d+\??)\]/);
        if (!t || (vistas.has(t) && !mt)) continue;
        vistas.add(t);
        if (mt && posTag.has(mt[1])) { const k = posTag.get(mt[1]); if (fund[k][1] !== b.de) junta(tambem, k, faixaNums(b)); continue; }
        if (mt) posTag.set(mt[1], fund.length);
        fund.push([t, b.de]);
      }
      // notas: "Base:" e "Perguntas sem base:" de todos os blocos viram uma linha só cada
      for (const l of retag(r.notas).split('\n')) {
        let t = l.trim().replace(/^[-•*]\s*/, '');
        if (!t) continue;
        const mb = t.match(/^base\s*:\s*(suficiente|parcial|insuficiente)\b[\s.;:,—–-]*(.*)$/i), ms = t.match(/^perguntas? sem base\s*:\s*(.*)$/i);
        if (mb) { junta(base, mb[1].toLowerCase(), faixaNums(b)); t = mb[2].trim(); }
        else if (ms) {
          const lista = ms[1].split(/\s[—–-]\s|\.\s|;\s/)[0];
          for (const m of lista.matchAll(/(\d{1,3})(?:\s*(?:a|até|–|-)\s*(\d{1,3}))?/g)) for (let k = +m[1]; k <= +(m[2] || m[1]); k++) if (k >= b.de && k <= b.ate) semBase.add(k);
          t = '';
        }
        if (t) junta(notas, t, faixaNums(b)); // a mesma nota em vários blocos aparece uma vez, com todas as perguntas a que se refere
      }
      // as perguntas que faltaram aparecem uma vez só, em "faltando", para o pedido todo
      probs = probs.concat(r.problemas.filter((p) => !p.startsWith('faltou responder')).map((p) => `bloco ${b.i} (${faixa}): ${p}`));
      if (estranhas.length) probs.push(`bloco ${b.i} (${faixa}): citou ${[...new Set(estranhas)].map((t) => '[' + t + ']').join(', ')}, que não estavam entre as fontes enviadas`);
    }
    const fundL = fund.map(([t], k) => t + (tambem.has(k) ? ` Também usada nas perguntas ${faixas(tambem.get(k))}.` : ''));
    const topo = [];
    if (base.size) topo.push('- Base: ' + ['suficiente', 'parcial', 'insuficiente'].filter((x) => base.has(x)).map((x) => `${x} nas perguntas ${faixas(base.get(x))}`).join('; ') + '.');
    if (semBase.size) topo.push(`- Perguntas sem base: ${faixas(semBase)}.`);
    const notasL = topo.concat([...notas].map(([t, nums]) => `- (perguntas ${faixas(nums)}) ${t}`));
    let resposta = resp.join('\n\n');
    const fundamentacao = fundL.join('\n'), notasTxt = notasL.join('\n');
    resposta = resposta.replace(/\n+(?=(?:atenciosamente|cordialmente|respeitosamente)\b)/gi, '\n\n');
    if ((resposta.match(/^\s*(?:atenciosamente|cordialmente|respeitosamente)\b/gim) || []).length > 1) probs.push('a minuta juntada tem mais de um encerramento ou assinatura; deixe só o do fim');
    return {texto: `RESPOSTA AO CIDADÃO:\n${resposta}\n\nFUNDAMENTAÇÃO (uso interno):\n${fundamentacao}\n\nNOTAS PARA O RESPONDENTE:\n${notasTxt}`,
      resposta, fundamentacao, notas: notasTxt, problemas: probs, tentativas: res.reduce((a, r) => a + (r.tentativas || 0), 0),
      faltando: semResposta(resposta, n), refs: novas, blocos: res.length};
  }
  // Gera a sugestão. Pedidos com muitas perguntas numeradas vão em blocos (até LIM.paralelo ao mesmo tempo),
  // consolidados numa minuta só; progresso(feitos, total) é chamado a cada bloco pronto.
  async function sugerir(pedido, progresso = null) {
    const blocos = dividir(pedido);
    if (!blocos.length) {
      const {refs, msg} = montar(pedido);
      return {...await gerar(msg, refs, pedido), refs, blocos: 0};
    }
    const res = new Array(blocos.length); let prox = 0, feitos = 0;
    const um = async (b) => {
      const {refs, msg} = montar(pedido, b);
      const nums = Array.from({length: b.ate - b.de + 1}, (_, k) => b.de + k);
      try { return {...await gerar(msg, refs, pedido, nums), refs, bloco: b}; }
      catch (e) { return {refs, bloco: b, erro: e.message || String(e), resposta: '', fundamentacao: '', notas: '', problemas: [], tentativas: 0}; }
    };
    const trabalhador = async () => {
      while (prox < blocos.length) {
        const k = prox++;
        res[k] = await um(blocos[k]);
        feitos++; if (progresso) progresso(feitos, blocos.length);
      }
    };
    await Promise.all(Array.from({length: Math.min(LIM.paralelo, blocos.length)}, trabalhador));
    if (res.every((r) => r.erro)) throw new Error(res[0].erro);
    return consolidar(res, blocos[0].n);
  }

  // ---------- exibição ----------
  let ULT = null; // {pedido, texto, refs, citadas}
  const URL_BUSCA = (id) => 'https://buscalai.cgu.gov.br/busca/' + encodeURIComponent(id);
  const resumoUtil = (p) => ((p.resumo || '').replace(/[^\p{L}\p{N}]/gu, '').length >= 4 ? p.resumo : p.pedido) || '';
  const rotuloRef = (r) => (r.tipo === 'H'
    ? `Resposta anterior — protocolo ${r.p.prot}, ${dbr(r.p.data)}, ${r.p.assunto}, ${r.p.decisao}: ${corta(resumoUtil(r.p), 120)}` +
      ((r.rec || []).length ? ` · teve recurso (${recursosCurto(r.rec)})` : '')
    : `${r.l.norma}${r.l.artigo ? ' — ' + r.l.artigo : ''}`);
  // A IA devolve três partes: resposta ao cidadão, fundamentação (uso interno) e notas para o respondente.
  // A lista de referências mostrada continua vindo só dos trechos enviados.
  const TITULOS = [
    ['resposta', 'RESPOSTA AO CIDAD[ÃA]O|MINUTA(?: DE RESPOSTA)?|SUGEST[ÃA]O DE RESPOSTA'],
    ['fundamentacao', 'FUNDAMENTA[ÇC][ÃA]O(?: E FONTES)?(?: \\(?USO INTERNO\\)?)?|FONTES (?:UTILIZADAS|CONSULTADAS|USADAS)'],
    ['notas', 'NOTAS PARA O RESPONDENTE|OBSERVA[ÇC][ÕO]ES INTERNAS'],
    ['refs', 'REFER[ÊE]NCIAS(?: USADAS| UTILIZADAS)?'],
  ];
  const RE_TIT = new RegExp('^[ \\t>#*_-]*(' + TITULOS.map(([k, v]) => `(?<${k}>${v})`).join('|') + ')[ \\t*_]*(?::[ \\t*_]*|$)', 'gim');
  const RE_TAG = /\[((?:H|L)\d+(?:\s*[,;]\s*(?:H|L)?\d+)*)\]/g;
  // '[H1, L2]' e '[H1; H2]' viram '[H1][L2]', para destacar e contar cada etiqueta.
  const etiquetas = (texto) => (texto || '').replace(RE_TAG, (_, g) => {
    let letra = 'H';
    return g.split(/\s*[,;]\s*/).map((t) => { if ('HL'.includes(t[0])) letra = t[0]; return `[${letra}${t.replace(/^[HL]/, '')}]`; }).join('');
  });
  const semMarkdown = (s) => (s || '').replace(/\*\*|__/g, '').replace(/^[ \t]*#{1,6}[ \t]+/gm, '').trim();
  const semEtiquetas = (s) => s.replace(/[ \t]*\[(?:H|L)\d+\]/g, '').replace(/[ \t]+([.,;:])/g, '$1').trim();
  const semRefsUsadas = (s) => s.replace(/\n*\s*Refer[êe]ncias usadas:[^\n]*\s*$/i, '');
  function separar(texto) {
    const t = etiquetas(texto).replace(/\r\n/g, '\n');
    const marcas = [...t.matchAll(RE_TIT)].map((m) => [m.index, m.index + m[0].length, TITULOS.find(([k]) => m.groups[k] !== undefined)[0]]);
    const sec = {resposta: '', fundamentacao: '', notas: '', refs: ''};
    if (!marcas.length) sec.resposta = t;
    else {
      if (marcas[0][0] > 0 && t.slice(0, marcas[0][0]).trim() && marcas[0][2] !== 'resposta') sec.resposta = t.slice(0, marcas[0][0]);
      marcas.forEach(([, fim, k], i) => {
        const corpo = t.slice(fim, i + 1 < marcas.length ? marcas[i + 1][0] : t.length);
        sec[k] = sec[k] ? sec[k] + '\n' + corpo : corpo;
      });
    }
    const bruta = semMarkdown(semRefsUsadas(sec.resposta));
    return {resposta: semEtiquetas(bruta), fundamentacao: semMarkdown(sec.fundamentacao), notas: semMarkdown(semRefsUsadas(sec.notas)), bruta};
  }
  const letras = (s) => (s || '').replace(/[^A-Za-zÀ-ÿ]/g, '').length;
  const RE_COMPLETAR = /\[COMPLETAR[^\]]*\]/gi;
  const RE_MODELO = /\[(?:sauda[cç][aã]o|corpo|texto da resposta|inserir|nome do|assinatura\]|resposta\])|^\s*(?:sauda[cç][aã]o|corpo da resposta|encerramento|assinatura)\s*:/im;
  const RE_REMETE = /(?:conforme|vide|ver|consulte|mesma) (?:a )?(?:resposta|respondido|informado) (?:ao|no|do|dada ao) (?:pedido|protocolo|nup)/i;
  // Motivos para não aceitar a minuta (lista vazia = ok).
  function problemas(partes, refs, fim, n = 0) {
    const r = partes.resposta, bruta = partes.bruta !== undefined ? partes.bruta : r, out = [];
    if (fim === 'length' && !partes.notas) out.push('a saída foi interrompida por limite de tamanho; seja mais conciso');
    const insuf = /base\s*:\s*insuficiente/i.test(partes.notas || '');
    const corpo = r.replace(RE_COMPLETAR, '');
    if (letras(r) < 80 || letras(corpo) < 40) out.push('a resposta ao cidadão veio vazia ou curta demais');
    else if (!insuf && letras(corpo) < 0.4 * letras(r)) out.push('a resposta ao cidadão é quase só marcadores [COMPLETAR], sem o conteúdo que as fontes permitem dar');
    if (RE_MODELO.test(r)) out.push('veio um modelo ou roteiro genérico em vez de uma minuta redigida');
    const dig = r.replace(/\D/g, '');
    if (refs.some((x) => x.tipo === 'H' && x.p.prot && dig.includes(x.p.prot)) || RE_REMETE.test(r)) out.push('a resposta ao cidadão remete a protocolos ou respostas de outros pedidos em vez de dar a informação');
    if ((bruta.match(/^\s*(?:[-•*]\s*)?(?:\[(?:H|L)\d+\]|Resposta anterior|Protocolo\s+\d)/gm) || []).length >= 2) out.push('a resposta ao cidadão lista referências em vez de responder');
    const falta = n && r ? semResposta(r, n) : [];
    if (falta.length) out.push('faltou responder, com a numeração do pedido, ' + (falta.length === 1 ? `à pergunta ${falta[0]}` : `às perguntas ${faixas(falta)}`));
    return out;
  }
  const pedidoCorrecao = (probs) => 'A saída anterior não pode ser usada como minuta porque ' + probs.join('; ') + '. Reescreva a saída completa no formato pedido ' +
    '(RESPOSTA AO CIDADÃO: / FUNDAMENTAÇÃO (uso interno): / NOTAS PARA O RESPONDENTE:), com uma minuta que responda ao pedido usando ' +
    'o conteúdo das fontes. Continue sem inventar: onde faltar dado, use [COMPLETAR: …]; se as fontes forem insuficientes, diga ' +
    '"Base: insuficiente" nas notas.';
  function comCitacoes(box, texto, refs) {
    box.replaceChildren();
    for (const parte of texto.split(/(\[(?:H|L)\d+\])/)) {
      const t = parte.slice(1, -1);
      if (/^\[(?:H|L)\d+\]$/.test(parte) && refs.some((r) => r.tag === t)) {
        const a = el('a', {href: '#ref-' + t, className: 'cit', textContent: parte, title: rotuloRef(refs.find((r) => r.tag === t))});
        a.addEventListener('click', (e) => { e.preventDefault(); const li = $('ref-' + t); li.classList.add('alvo'); setTimeout(() => li.classList.remove('alvo'), 1500); li.scrollIntoView({behavior: 'smooth', block: 'center'}); });
        box.append(a);
      } else box.append(parte);
    }
  }
  function mostrar(pedido, texto, refs, g) {
    texto = etiquetas(texto);
    const citadas = new Set((texto.match(/\[(?:H|L)\d+\]/g) || []).map((x) => x.slice(1, -1)).filter((t) => refs.some((r) => r.tag === t)));
    const {resposta, fundamentacao, notas} = g || separar(texto);
    const probs = g ? g.problemas : problemas(separar(texto), refs);
    ULT = {pedido, texto: resposta, fundamentacao, notas, refs, citadas};
    comCitacoes($('ia-texto'), resposta, refs);
    $('ia-fund-box').hidden = !fundamentacao;
    comCitacoes($('ia-fund'), fundamentacao, refs);
    $('ia-notas-box').hidden = !notas;
    comCitacoes($('ia-notas'), notas, refs);
    const ol = $('ia-refs'); ol.replaceChildren();
    const ordem = [...refs.filter((r) => citadas.has(r.tag)), ...refs.filter((r) => !citadas.has(r.tag))];
    if (!ordem.length) ol.append(el('li', {textContent: 'Nenhuma referência foi encontrada para este pedido.'}));
    for (const r of ordem) {
      const li = el('li', {id: 'ref-' + r.tag, className: citadas.has(r.tag) ? 'citada' : ''}, el('span', {className: 'tag', textContent: `[${r.tag}]`}), rotuloRef(r));
      if (r.tipo === 'H') li.append(' · ', el('a', {href: URL_BUSCA(r.p.id), target: '_blank', rel: 'noopener', textContent: 'abrir na Busca LAI'}));
      if (r.tipo === 'L' && r.motivos) li.append(el('span', {className: 'muted', textContent: ' · ' + r.motivos.join('; ')}));
      li.append(el('span', {className: 'muted', textContent: citadas.has(r.tag) ? ' · citada na sugestão' : ' · consultada, não citada'}));
      ol.append(li);
    }
    const av = $('ia-aviso-ref');
    const inventadas = [...new Set((texto.match(/\[(?:H|L)\d+\]/g) || []).filter((x) => !refs.some((r) => `[${r.tag}]` === x)))];
    const msgs = [];
    if (g && g.blocos) msgs.push(`Pedido com muitas perguntas: a minuta foi gerada em ${g.blocos} partes e juntada numa só. Confira a transição entre os itens e se a introdução e o encerramento estão adequados.`);
    if (probs.length) msgs.push('Atenção: ' + probs.join('; ') + '. Revise ou gere de novo.');
    const nPerg = perguntas(pedido);
    if (nPerg && !probs.some((p) => p.startsWith('faltou responder'))) {
      const falta = semResposta(resposta, nPerg);
      if (falta.length) msgs.push(`Perguntas sem resposta numerada na minuta: ${faixas(falta)}.`);
    }
    const anx = anexos(resposta);
    if (anx.length) msgs.push('A minuta diz que segue anexo' + (anx[0] === 0 ? '' : ` nos itens ${faixas(anx)}`) + ': confirme que o arquivo existe e anexe-o, ou ajuste o texto.');
    if (!citadas.size) msgs.push('A IA não indicou nenhuma referência válida. Revise com atenção redobrada.');
    if (inventadas.length) msgs.push(`A IA citou ${inventadas.join(', ')}, que não estão entre as fontes enviadas: confira e remova essas marcações.`);
    const leg = conferir(resposta + '\n' + fundamentacao, refs);
    if (leg.length) msgs.push('Confira a fundamentação legal: ' + leg.join(' '));
    av.hidden = !msgs.length;
    av.textContent = msgs.join(' ');
    $('ia-saida').hidden = false;
  }
  function refsParaTexto() {
    const lista = ULT.refs.filter((r) => ULT.citadas.size === 0 || ULT.citadas.has(r.tag));
    return lista.map((r) => `[${r.tag}] ${rotuloRef(r)}${r.tipo === 'H' ? ' — ' + URL_BUSCA(r.p.id) : ''}`);
  }
  function textoCompleto() {
    return `SUGESTÃO DE RESPOSTA AO CIDADÃO (rascunho gerado com IA)\n\n${ULT.texto}\n\n` +
      (ULT.fundamentacao ? `FUNDAMENTAÇÃO E FONTES USADAS (uso interno, não enviar ao cidadão):\n${ULT.fundamentacao}\n\n` : '') +
      (ULT.notas ? `NOTAS PARA O RESPONDENTE (não enviar ao cidadão):\n${ULT.notas}\n\n` : '') + `Referências:\n${refsParaTexto().join('\n')}\n\nAviso: ${AVISO}`;
  }

  // ---------- Word (.docx) gerado no navegador: OOXML mínimo + ZIP sem compressão ----------
  const CRC = (() => { const t = new Uint32Array(256); for (let n = 0; n < 256; n++) { let c = n; for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1; t[n] = c >>> 0; } return t; })();
  const crc32 = (u) => { let c = 0xffffffff; for (let i = 0; i < u.length; i++) c = CRC[(c ^ u[i]) & 0xff] ^ (c >>> 8); return (c ^ 0xffffffff) >>> 0; };
  function zip(arquivos) {
    const enc = new TextEncoder(), partes = [], central = []; let off = 0;
    for (const {nome, texto} of arquivos) {
      const n = enc.encode(nome), d = enc.encode(texto), c = crc32(d);
      const h = new DataView(new ArrayBuffer(30));
      h.setUint32(0, 0x04034b50, true); h.setUint16(4, 20, true); h.setUint16(6, 0x0800, true); h.setUint16(8, 0, true);
      h.setUint32(14, c, true); h.setUint32(18, d.length, true); h.setUint32(22, d.length, true); h.setUint16(26, n.length, true);
      partes.push(new Uint8Array(h.buffer), n, d);
      const cd = new DataView(new ArrayBuffer(46));
      cd.setUint32(0, 0x02014b50, true); cd.setUint16(4, 20, true); cd.setUint16(6, 20, true); cd.setUint16(8, 0x0800, true);
      cd.setUint32(16, c, true); cd.setUint32(20, d.length, true); cd.setUint32(24, d.length, true); cd.setUint16(28, n.length, true); cd.setUint32(42, off, true);
      central.push(new Uint8Array(cd.buffer), n);
      off += 30 + n.length + d.length;
    }
    const tam = central.reduce((s, x) => s + x.length, 0);
    const fim = new DataView(new ArrayBuffer(22));
    fim.setUint32(0, 0x06054b50, true); fim.setUint16(8, arquivos.length, true); fim.setUint16(10, arquivos.length, true);
    fim.setUint32(12, tam, true); fim.setUint32(16, off, true);
    return new Blob([...partes, ...central, new Uint8Array(fim.buffer)], {type: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'});
  }
  const xesc = (s) => String(s).replace(/[\x00-\x08\x0b\x0c\x0e-\x1f]/g, '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  function par(texto, o = {}) {
    const rpr = (o.b ? '<w:b/>' : '') + (o.i ? '<w:i/>' : '') + (o.cor ? `<w:color w:val="${o.cor}"/>` : '') + `<w:sz w:val="${o.sz || 22}"/>`;
    const ppr = `<w:pPr><w:spacing w:after="${o.depois ?? 120}"/></w:pPr>`;
    return `<w:p>${ppr}<w:r><w:rPr><w:rFonts w:ascii="Calibri" w:hAnsi="Calibri"/>${rpr}</w:rPr><w:t xml:space="preserve">${xesc(texto)}</w:t></w:r></w:p>`;
  }
  const pars = (texto, o) => texto.split(/\r?\n/).map((l) => par(l, o)).join('');
  function docx() {
    const hoje = new Date().toLocaleDateString('pt-BR');
    const corpo = [
      par('Sugestão de resposta a pedido LAI', {b: true, sz: 32, cor: '0066B3', depois: 80}),
      par(`Rascunho gerado com IA em ${hoje} · Painel LAI · Dataprev`, {i: true, sz: 18, cor: '5D6874'}),
      par('Aviso: ' + AVISO, {b: true, sz: 20, cor: 'B5650A', depois: 240}),
      par('Pedido recebido', {b: true, sz: 24, depois: 80}), pars(ULT.pedido, {sz: 20, cor: '444444'}),
      par('', {}),
      par('Sugestão de resposta ao cidadão', {b: true, sz: 24, depois: 80}), pars(ULT.texto, {}),
      par('', {}),
      ...(ULT.fundamentacao ? [par('Fundamentação e fontes usadas (uso interno, não enviar ao cidadão)', {b: true, sz: 24, depois: 80}), pars(ULT.fundamentacao, {sz: 20, cor: '444444'}), par('', {})] : []),
      ...(ULT.notas ? [par('Notas para o respondente (não enviar ao cidadão)', {b: true, sz: 24, depois: 80}), pars(ULT.notas, {sz: 20, cor: '444444'}), par('', {})] : []),
      par('Referências', {b: true, sz: 24, depois: 80}), ...refsParaTexto().map((t) => par(t, {sz: 20})),
    ].join('');
    const doc = `<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>${corpo}<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1418" w:right="1418" w:bottom="1418" w:left="1418" w:header="709" w:footer="709" w:gutter="0"/></w:sectPr></w:body></w:document>`;
    return zip([
      {nome: '[Content_Types].xml', texto: '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>'},
      {nome: '_rels/.rels', texto: '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>'},
      {nome: 'word/document.xml', texto: doc},
    ]);
  }
  function baixar(blob, nome) {
    const a = el('a', {href: URL.createObjectURL(blob), download: nome});
    document.body.append(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 5000);
  }

  // ---------- interface ----------
  const st = (t, erro) => { $('ia-status').textContent = t; $('ia-status').className = erro ? 'erro' : 'muted'; };
  const podeGerar = () => {
    const n = $('ia-pedido').value.trim().length;
    $('ia-gerar').disabled = !($('ia-ciente').checked && n >= 20 && n <= LIM.pedido);
  };
  $('ia-pedido').addEventListener('input', () => {
    const n = $('ia-pedido').value.trim().length, acima = n > LIM.pedido;
    $('ia-cont').textContent = `${nf.format(n)} / ${nf.format(LIM.pedido)}` + (acima ? ` — passou ${nf.format(n - LIM.pedido)} do limite; resuma ou divida o pedido` : '');
    $('ia-cont').classList.toggle('erro', acima);
    podeGerar();
  });
  $('ia-ciente').addEventListener('change', podeGerar);
  $('ia-modelo').textContent = IA.modelo;
  function abrirConfig() {
    $('ia-chave').value = '';
    $('ia-lembrar').checked = chave.lembrada();
    $('ia-chave-st').textContent = chave.ler() ? 'Há uma chave configurada' + (chave.lembrada() ? ' e lembrada neste computador.' : ' para esta sessão.') + ' Deixe o campo vazio para mantê-la.' : 'Nenhuma chave configurada.';
    const dlg = $('ia-dlg');
    if (document.documentElement.hasAttribute('data-embutido')) {
      // Dentro do painel unificado o iframe não rola: posiciona a janela perto do botão, e não no meio do iframe.
      Object.assign(dlg.style, {top: Math.max(0, $('ia-config').getBoundingClientRect().top - 120) + 'px', bottom: 'auto', margin: '0 auto'});
    }
    dlg.showModal();
  }
  $('ia-config').addEventListener('click', abrirConfig);
  $('ia-dlg').addEventListener('close', () => {
    const v = $('ia-dlg').returnValue, k = $('ia-chave').value.trim();
    if (v === 'salvar') {
      if (k) chave.gravar(k, $('ia-lembrar').checked);
      else if (chave.ler()) chave.gravar(chave.ler(), $('ia-lembrar').checked);
      st(chave.ler() ? 'Chave configurada.' : 'Nenhuma chave informada.');
    } else if (v === 'esquecer') { chave.esquecer(); st('Chave apagada deste navegador.'); }
    $('ia-chave').value = '';
  });
  $('ia-gerar').addEventListener('click', async () => {
    const pedido = $('ia-pedido').value.trim();
    if (pedido.length > LIM.pedido) { st(`O pedido tem ${nf.format(pedido.length)} caracteres; o limite é ${nf.format(LIM.pedido)}. Resuma ou divida o pedido: nada é cortado automaticamente.`, true); return; }
    if (!$('ia-ciente').checked) { st('Marque a caixa de ciência antes de gerar.', true); return; }
    if (!chave.ler()) { abrirConfig(); return; }
    $('ia-gerar').disabled = true;
    try {
      st('Buscando referências no histórico e na legislação…');
      const nb = dividir(pedido).length;
      st(nb ? `Pedido com muitas perguntas: gerando a minuta em ${nb} partes (até ${LIM.paralelo} ao mesmo tempo)… Partes prontas: 0 de ${nb}.`
        : 'Gerando a sugestão com as respostas anteriores e os trechos de legislação mais parecidos… (pode levar até 1 minuto)');
      const g = await sugerir(pedido, (f, t) => st(`Pedido com muitas perguntas: gerando a minuta em ${t} partes… Partes prontas: ${f} de ${t}.`));
      const refs = g.refs;
      mostrar(pedido, g.texto, refs, g);
      st('Sugestão pronta. Revise antes de usar.');
      $('ia-saida').scrollIntoView({behavior: 'smooth', block: 'start'});
    } catch (e) { st(e.message || String(e), true); }
    finally { podeGerar(); }
  });
  $('ia-copiar').addEventListener('click', async () => {
    if (!ULT) return;
    try { await navigator.clipboard.writeText(textoCompleto()); st('Texto copiado.'); }
    catch (e) {
      const ta = el('textarea', {value: textoCompleto()}); ta.style.position = 'fixed'; ta.style.opacity = '0';
      document.body.append(ta); ta.select(); const ok = document.execCommand('copy'); ta.remove();
      st(ok ? 'Texto copiado.' : 'Não foi possível copiar automaticamente; selecione o texto e copie.', !ok);
    }
  });
  $('ia-word').addEventListener('click', () => { if (ULT) baixar(docx(), `sugestao_resposta_LAI_${new Date().toISOString().slice(0, 10)}.docx`); });
  // window.Painel só existe depois do script principal, que vem depois deste.
  if (window.Painel) descreverBase(); else document.addEventListener('DOMContentLoaded', descreverBase);
  window.PainelIA = {montar, buscar: (q, k = 8) => { base(); return buscar(IX_H, q, k); }, termos, docx: () => docx(), mostrar, textoCompleto,
    separar, problemas, conferir, citacoes, gerar, sugerir, dividir, consolidar, fecho, anexos, perguntas, semResposta, ultimo: () => ULT, base: () => ({n: BASE_N, comRecurso: COM_REC, leg: LEG.length})};
})();
