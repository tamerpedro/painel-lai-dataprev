// Assistente de respostas LAI (painel V2, modo "respostas").
// - Busca local (BM25) no histórico de respostas da Dataprev SEM nenhum recurso e na legislação embutida.
// - Chama a IA direto do navegador (AWS Bedrock, API compatível com OpenAI) com a chave do próprio usuário.
// - A chave fica só em sessionStorage/localStorage deste navegador: nunca no HTML nem no arquivo salvo.
(() => {
  const IA = {url: 'https://bedrock-mantle.sa-east-1.api.aws/v1/chat/completions', modelo: 'zai.glm-5', maxTokens: 2000, timeoutMs: 150000};
  const PROMPT = /*__PROMPT__*/'';
  const LIM = {pedido: 4000, hist: 8, leg: 6, histPedido: 900, histResp: 1800, legTexto: 1800, total: 60000};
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

  // Base do histórico: só pedidos com decisão, com resposta publicada e SEM NENHUM recurso (FalaBR ou Busca LAI).
  let IX_H = null, IX_L = null, BASE_N = 0, EXCL_REC = 0;
  function base() {
    if (IX_H) return;
    const D = window.Painel.dados();
    const RP = window.Painel.recursosPorPedido();
    const docs = [];
    for (const a of D.anos.map(String)) for (const p of D.pedidos[a] || []) {
      if (!p.decisao || p.decisao === '(sem decisão)' || (p.resposta || '').trim().length < 40) continue;
      if ((RP.get(p.id) || []).length > 0 || (p.recursos || []).length > 0) { EXCL_REC++; continue; }
      docs.push(p);
    }
    BASE_N = docs.length;
    IX_H = indice(docs, (p) => `${p.resumo} ${p.resumo} ${p.pedido} ${p.assunto}`);
    IX_L = indice(LEG, (l) => `${l.norma} ${l.artigo} ${l.texto}`);
  }
  window.addEventListener('painel-dados-atualizados', () => { IX_H = null; EXCL_REC = 0; descreverBase(); });
  function descreverBase() {
    base();
    $('ia-base').textContent = `Base: ${nf.format(BASE_N)} respostas sem recurso (${nf.format(EXCL_REC)} descartadas por terem gerado recurso) e ` +
      (LEG.length ? `${nf.format(LEG.length)} trechos de legislação.` : 'nenhuma legislação carregada ainda (a IA usará só o histórico).');
  }

  // ---------- montagem da consulta ----------
  function montar(pedido) {
    base();
    const anoAtual = new Date().getFullYear();
    const recencia = (p) => Math.max(0, 1 - (anoAtual - (+String(p.data).slice(0, 4) || 2012)) / 12);
    // BM25 decide a semelhança; entre parecidos, um leve bônus (até 20%) para as respostas mais recentes,
    // que mostram a área e o formato usados hoje.
    const hist = buscar(IX_H, pedido, LIM.hist * 2).map((r) => ({...r, s: r.score * (1 + 0.2 * recencia(r.doc))}))
      .sort((x, y) => y.s - x.s).slice(0, LIM.hist).map((r, i) => ({tag: 'H' + (i + 1), tipo: 'H', p: r.doc}));
    const leg = buscar(IX_L, pedido, LIM.leg).map((r, i) => ({tag: 'L' + (i + 1), tipo: 'L', l: r.doc}));
    const partes = [`NOVO PEDIDO RECEBIDO:\n${pedido}\n`];
    partes.push('TRECHOS DE LEGISLAÇÃO:' + (leg.length ? '' : '\n(nenhum trecho de legislação disponível)'));
    for (const r of leg) partes.push(`[${r.tag}] ${r.l.norma}${r.l.artigo ? ' — ' + r.l.artigo : ''}\n${corta(r.l.texto, LIM.legTexto)}`);
    partes.push('\nRESPOSTAS ANTERIORES DA DATAPREV A PEDIDOS PARECIDOS (todas sem recurso):' + (hist.length ? '' : '\n(nenhuma resposta anterior parecida)'));
    for (const r of hist) {
      const anx = (r.p.anexos || []).filter((x) => /resposta/i.test(x[2] || '')).map((x) => x[0]);
      partes.push(`[${r.tag}] Protocolo ${r.p.prot}, pedido em ${dbr(r.p.data)}, respondido em ${dbr(r.p.dataResp)}, assunto: ${r.p.assunto}, decisão: ${r.p.decisao}\n` +
        `Pedido: ${corta((r.p.resumo && r.p.resumo !== '-' ? r.p.resumo + ' — ' : '') + r.p.pedido, LIM.histPedido)}\n` +
        `Resposta (${(r.p.resposta || '').length} caracteres): ${corta(r.p.resposta, LIM.histResp)}` +
        (anx.length ? `\nArquivos anexados à resposta: ${anx.join(', ')}` : '\nArquivos anexados à resposta: nenhum'));
    }
    let msg = partes.join('\n\n');
    if (msg.length > LIM.total) msg = msg.slice(0, LIM.total);
    return {refs: [...hist, ...leg], msg};
  }

  // ---------- chamada à IA ----------
  async function chamar(msg) {
    const k = chave.ler();
    const ctl = new AbortController(); const t = setTimeout(() => ctl.abort(), IA.timeoutMs);
    let r;
    try {
      r = await fetch(IA.url, {method: 'POST', signal: ctl.signal, headers: {'Content-Type': 'application/json', Authorization: 'Bearer ' + k},
        body: JSON.stringify({model: IA.modelo, max_tokens: IA.maxTokens, temperature: 0.2, messages: [{role: 'system', content: PROMPT}, {role: 'user', content: msg}]})});
    } catch (e) {
      throw new Error(e.name === 'AbortError' ? 'A IA demorou demais para responder. Tente de novo.' : 'Não foi possível falar com o serviço de IA. Verifique a conexão com a internet.');
    } finally { clearTimeout(t); }
    if (!r.ok) {
      let det = ''; try { const j = await r.json(); det = (j.error && (j.error.message || j.error)) || j.message || ''; } catch (e) {}
      if (r.status === 401 || r.status === 403) throw new Error('Chave recusada pelo serviço de IA (sem permissão ou expirada). Clique em "Configurar IA" e confira a chave.');
      if (r.status === 429) throw new Error('Limite de uso da IA atingido. Aguarde um pouco e tente de novo.');
      throw new Error(`O serviço de IA respondeu com erro ${r.status}${det ? ': ' + String(det).slice(0, 200) : ''}.`);
    }
    const j = await r.json();
    let txt = (j.choices && j.choices[0] && j.choices[0].message && j.choices[0].message.content) || '';
    if (Array.isArray(txt)) txt = txt.map((x) => x.text || '').join('');
    txt = String(txt).replace(/<think>[\s\S]*?<\/think>/gi, '').trim();
    if (!txt) throw new Error('A IA não devolveu texto. Tente de novo.');
    return txt;
  }

  // ---------- exibição ----------
  let ULT = null; // {pedido, texto, refs, citadas}
  const URL_BUSCA = (id) => 'https://buscalai.cgu.gov.br/busca/' + encodeURIComponent(id);
  const resumoUtil = (p) => ((p.resumo || '').replace(/[^\p{L}\p{N}]/gu, '').length >= 4 ? p.resumo : p.pedido) || '';
  const rotuloRef = (r) => (r.tipo === 'H'
    ? `Resposta anterior — protocolo ${r.p.prot}, ${dbr(r.p.data)}, ${r.p.assunto}, ${r.p.decisao}: ${corta(resumoUtil(r.p), 120)}`
    : `${r.l.norma}${r.l.artigo ? ' — ' + r.l.artigo : ''}`);
  // A IA devolve: resposta ao cidadão, "NOTAS PARA O RESPONDENTE:" e "Referências usadas:". Separa as partes;
  // a lista de referências mostrada continua vindo só dos trechos enviados.
  function separar(texto) {
    let resto = texto.replace(/\n*\s*Refer[êe]ncias usadas:[^\n]*\s*$/i, '').trim();
    let notas = '';
    const m = resto.match(/\n\s*NOTAS PARA O RESPONDENTE:?\s*\n?/i);
    if (m) { notas = resto.slice(m.index + m[0].length).trim(); resto = resto.slice(0, m.index).trim(); }
    return {resposta: resto, notas};
  }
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
  function mostrar(pedido, texto, refs) {
    const citadas = new Set((texto.match(/\[(?:H|L)\d+\]/g) || []).map((x) => x.slice(1, -1)).filter((t) => refs.some((r) => r.tag === t)));
    const {resposta, notas} = separar(texto);
    ULT = {pedido, texto: resposta, notas, refs, citadas};
    comCitacoes($('ia-texto'), resposta, refs);
    $('ia-notas-box').hidden = !notas;
    comCitacoes($('ia-notas'), notas, refs);
    const ol = $('ia-refs'); ol.replaceChildren();
    const ordem = [...refs.filter((r) => citadas.has(r.tag)), ...refs.filter((r) => !citadas.has(r.tag))];
    if (!ordem.length) ol.append(el('li', {textContent: 'Nenhuma referência foi encontrada para este pedido.'}));
    for (const r of ordem) {
      const li = el('li', {id: 'ref-' + r.tag, className: citadas.has(r.tag) ? 'citada' : ''}, el('span', {className: 'tag', textContent: `[${r.tag}]`}), rotuloRef(r));
      if (r.tipo === 'H') li.append(' · ', el('a', {href: URL_BUSCA(r.p.id), target: '_blank', rel: 'noopener', textContent: 'abrir na Busca LAI'}));
      li.append(el('span', {className: 'muted', textContent: citadas.has(r.tag) ? ' · citada na sugestão' : ' · consultada, não citada'}));
      ol.append(li);
    }
    const av = $('ia-aviso-ref');
    const inventadas = [...new Set((texto.match(/\[(?:H|L)\d+\]/g) || []).filter((x) => !refs.some((r) => `[${r.tag}]` === x)))];
    const msgs = [];
    if (!citadas.size) msgs.push('A IA não indicou nenhuma referência válida no texto. Revise com atenção redobrada.');
    if (inventadas.length) msgs.push(`A IA citou ${inventadas.join(', ')}, que não estão entre as fontes enviadas: confira e remova essas marcações.`);
    av.hidden = !msgs.length;
    av.textContent = msgs.join(' ');
    $('ia-saida').hidden = false;
  }
  function refsParaTexto() {
    const lista = ULT.refs.filter((r) => ULT.citadas.size === 0 || ULT.citadas.has(r.tag));
    return lista.map((r) => `[${r.tag}] ${rotuloRef(r)}${r.tipo === 'H' ? ' — ' + URL_BUSCA(r.p.id) : ''}`);
  }
  function textoCompleto() {
    return `SUGESTÃO DE RESPOSTA (rascunho gerado com IA)\n\n${ULT.texto}\n\n` + (ULT.notas ? `NOTAS PARA O RESPONDENTE (não enviar ao cidadão):\n${ULT.notas}\n\n` : '') + `Referências:\n${refsParaTexto().join('\n')}\n\nAviso: ${AVISO}`;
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
      par('Sugestão de resposta', {b: true, sz: 24, depois: 80}), pars(ULT.texto, {}),
      par('', {}),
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
  const podeGerar = () => { $('ia-gerar').disabled = !($('ia-ciente').checked && $('ia-pedido').value.trim().length >= 20); };
  $('ia-pedido').addEventListener('input', () => { $('ia-cont').textContent = `${nf.format($('ia-pedido').value.length)} / 4.000`; podeGerar(); });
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
    const pedido = $('ia-pedido').value.trim().slice(0, LIM.pedido);
    if (!$('ia-ciente').checked) { st('Marque a caixa de ciência antes de gerar.', true); return; }
    if (!chave.ler()) { abrirConfig(); return; }
    $('ia-gerar').disabled = true;
    try {
      st('Buscando referências no histórico e na legislação…');
      const {refs, msg} = montar(pedido);
      st(`Gerando sugestão com ${refs.filter((r) => r.tipo === 'H').length} respostas anteriores e ${refs.filter((r) => r.tipo === 'L').length} trechos de legislação… (pode levar até 1 minuto)`);
      const texto = await chamar(msg);
      mostrar(pedido, texto, refs);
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
  window.PainelIA = {montar, buscar: (q, k = 8) => { base(); return buscar(IX_H, q, k); }, termos, docx: () => docx(), mostrar, textoCompleto, base: () => ({n: BASE_N, excluidos: EXCL_REC, leg: LEG.length})};
})();
