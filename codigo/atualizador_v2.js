// Atualizador do painel LAI V2: lê, no navegador, os ZIPs de um ano baixados da CGU
// e gera os mesmos dados que codigo/processar_v2.py gera para esse ano.
window.FBUpd2 = (() => {
  const ALVO = /DATAPREV/i;
  const CTRL = /[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]/g;

  async function abrirZip(file) {
    const buf = await file.arrayBuffer();
    const dv = new DataView(buf);
    let e = buf.byteLength - 22;
    while (e >= 0 && dv.getUint32(e, true) !== 0x06054b50) e--;
    if (e < 0) throw new Error(file.name + ' não é um ZIP válido.');
    const n = dv.getUint16(e + 10, true);
    let p = dv.getUint32(e + 16, true);
    const td = new TextDecoder();
    const entradas = [];
    for (let i = 0; i < n; i++) {
      if (dv.getUint32(p, true) !== 0x02014b50) throw new Error(file.name + ': ZIP corrompido.');
      const nl = dv.getUint16(p + 28, true), xl = dv.getUint16(p + 30, true), cl = dv.getUint16(p + 32, true);
      entradas.push({metodo: dv.getUint16(p + 10, true), tam: dv.getUint32(p + 20, true), off: dv.getUint32(p + 42, true),
        nome: td.decode(new Uint8Array(buf, p + 46, nl)).split('/').pop()});
      p += 46 + nl + xl + cl;
    }
    return {buf, dv, entradas, arquivo: file.name};
  }

  async function textoDe(zip, ent) {
    const {buf, dv} = zip;
    const nl = dv.getUint16(ent.off + 26, true), xl = dv.getUint16(ent.off + 28, true);
    const bruto = new Uint8Array(buf, ent.off + 30 + nl + xl, ent.tam);
    const abrir = () => {
      let s = new Blob([bruto]).stream();
      if (ent.metodo === 8) s = s.pipeThrough(new DecompressionStream('deflate-raw'));
      else if (ent.metodo !== 0) throw new Error('Compressão do ZIP não suportada (' + ent.metodo + ').');
      return s;
    };
    // Descobre a codificação pelos primeiros bytes (os arquivos da CGU costumam vir em UTF-16).
    const rd = abrir().getReader();
    const {value} = await rd.read();
    rd.cancel();
    const h = value || new Uint8Array();
    let enc = 'utf-8';
    if ((h[0] === 0xff && h[1] === 0xfe) || h.slice(0, 200).includes(0)) enc = 'utf-16le';
    else { try { new TextDecoder('utf-8', {fatal: true}).decode(h.slice(0, Math.max(0, h.length - 4))); } catch (e) { enc = 'windows-1252'; } }
    return abrir().pipeThrough(new TextDecoderStream(enc));
  }

  // CSV com ';' e aspas, lido em fluxo. porLinha(get) recebe uma função get(nomeDaColuna).
  async function lerCsv(stream, porLinha) {
    const rd = stream.getReader();
    let campo = '', linha = [], aspas = false, idx = null, inicio = true;
    const get = (nome) => { const i = idx[nome]; return i === undefined ? undefined : linha[i]; };
    const fim = () => {
      if (campo.endsWith('\r')) campo = campo.slice(0, -1);
      linha.push(campo); campo = '';
      if (!idx) { idx = {}; linha.forEach((h, i) => { idx[h.replace(/^﻿/, '').trim()] = i; }); }
      else if (linha.length > 1) porLinha(get);
      linha = [];
    };
    for (;;) {
      const {done, value: t} = await rd.read();
      if (done) break;
      let s0 = 0;
      for (let i = 0, L = t.length; i < L; i++) {
        const c = t.charCodeAt(i);
        if (aspas) {
          if (c === 34) {
            if (t.charCodeAt(i + 1) === 34) { campo += t.slice(s0, i + 1); i++; s0 = i + 1; }
            else { campo += t.slice(s0, i); aspas = false; s0 = i + 1; }
          }
        } else if (c === 34 && inicio) { aspas = true; inicio = false; s0 = i + 1; }
        else if (c === 59) { campo += t.slice(s0, i); linha.push(campo); campo = ''; s0 = i + 1; inicio = true; }
        else if (c === 10) { campo += t.slice(s0, i); fim(); s0 = i + 1; inicio = true; }
        else inicio = false;
        // Como no módulo csv do Python: aspas só abrem um campo no início dele; no meio do texto são literais.
      }
      campo += t.slice(s0);
    }
    if (campo || linha.length) fim();
  }

  // --- mesmas regras de processar_v2.py ---
  const data = (s) => { const m = /^(\d{2})\/(\d{2})\/(\d{4})/.exec((s || '').trim()); return m ? new Date(Date.UTC(+m[3], +m[2] - 1, +m[1])) : null; };
  const iso = (d) => (d ? d.toISOString().slice(0, 10) : null);
  const dias = (a, b) => Math.round((a - b) / 86400000);
  const limpo = (s, vazio = '(não informado)') => ((s || '').replace(/\0/g, '').replace(CTRL, ' ').trim() || vazio);
  const texto = (s) => (s || '').replace(/\0/g, '').replace(CTRL, ' ').replace(/[ \t]+/g, ' ').trim();
  const novoM = () => ({n: 0, comDec: 0, conc: 0, parc: 0, neg: 0, resp: 0, dias: 0, prazo: 0, prorr: 0});
  function somarM(m, dec, prorr, dreg, dresp, prazo) {
    m.n++;
    if (dec !== '(sem decisão)') m.comDec++;
    if (dec === 'Acesso Concedido') m.conc++;
    else if (dec === 'Acesso Parcialmente Concedido') m.parc++;
    else if (dec === 'Acesso Negado') m.neg++;
    if (prorr) m.prorr++;
    if (dresp) { m.resp++; m.dias += Math.max(0, dias(dresp, dreg)); if (prazo && dresp <= prazo) m.prazo++; }
  }
  const achar = (zip, re) => zip.entradas.find((e) => re.test(e.nome));

  // Classifica os ZIPs escolhidos: pedidos do FalaBR, recursos do FalaBR ou Busca LAI.
  async function classificar(files) {
    const zips = {};
    for (const [i, f] of files.entries()) {
      const z = await abrirZip(f);
      z.idx = i;
      if (achar(z, /PedidosLinkArquivo/i)) zips.busca = z;
      else if (achar(z, /Recursos_Reclamacoes/i)) zips.recursos = z;
      else if (achar(z, /_Pedidos_csv_/i)) zips.pedidos = z;
      else throw new Error(f.name + ' não parece ser um arquivo de dados abertos do FalaBR.');
    }
    if (!zips.pedidos) throw new Error('Falta o arquivo de pedidos do FalaBR (Pedidos_csv_AAAA.zip).');
    return zips;
  }

  async function processar(files, aviso = () => {}) {
    aviso('Abrindo os arquivos…');
    const zips = await classificar(files);
    const ep = achar(zips.pedidos, /_Pedidos_csv_\d{4}/i);
    const ano = Number(/_csv_(\d{4})/.exec(ep.nome)[1]);
    const mRef = /^(\d{4})(\d{2})(\d{2})/.exec(ep.nome);
    const out = {ano, ref: mRef ? `${mRef[1]}-${mRef[2]}-${mRef[3]}` : null, fed: novoM(), dp: novoM(), recFed: {}, recDp: {},
      dpCubo: [], pedDp: [], recursos: [], pedidos: [], fontes: {pedidos: ep.nome}};
    Object.defineProperty(out, 'idxPedidos', {value: zips.pedidos.idx, enumerable: false});

    // 1) FalaBR, pedidos
    aviso('Lendo os pedidos do FalaBR…');
    const solDp = new Map();
    const cubo = new Map();
    let lidos = 0;
    await lerCsv(await textoDe(zips.pedidos, ep), (g) => {
      const dreg = data(g('DataRegistro'));
      if (!dreg) return;
      if (++lidos % 25000 === 0) aviso('Lendo os pedidos do FalaBR… ' + lidos.toLocaleString('pt-BR'));
      const dec = limpo(g('Decisao'), '(sem decisão)');
      const prorr = (g('FoiProrrogado') || '').trim().toLowerCase().startsWith('s');
      const dresp = data(g('DataResposta')), prazo = data(g('PrazoAtendimento'));
      if (limpo(g('Esfera'), 'Federal') === 'Federal') somarM(out.fed, dec, prorr, dreg, dresp, prazo);
      if (!ALVO.test(g('OrgaoDestinatario') || '')) return;
      somarM(out.dp, dec, prorr, dreg, dresp, prazo);
      out.pedDp.push([(g('IdPedido') || '').trim(), dec]);
      const idSol = (g('IdSolicitante') || '').trim();
      solDp.set((g('IdPedido') || '').trim(), idSol);
      const espec = (dec === 'Acesso Negado' || dec === 'Acesso Parcialmente Concedido') ? limpo(g('EspecificacaoDecisao'), '') : '';
      const k = [dreg.getUTCMonth() + 1, limpo(g('AssuntoPedido')), dec, espec, limpo(g('Situacao')), limpo(g('OrigemSolicitacao')), idSol];
      const ks = JSON.stringify(k);
      let c = cubo.get(ks);
      if (!c) { c = [k, 0, 0, 0, 0, 0]; cubo.set(ks, c); }
      c[1]++; if (prorr) c[2]++;
      if (dresp) { c[3]++; c[4] += Math.max(0, dias(dresp, dreg)); if (prazo && dresp <= prazo) c[5]++; }
    });
    const tipoSol = new Map();
    const es = achar(zips.pedidos, /Solicitantes/i);
    if (es) {
      const precisa = new Set(solDp.values());
      await lerCsv(await textoDe(zips.pedidos, es), (g) => { const i = (g('IdSolicitante') || '').trim(); if (precisa.has(i)) tipoSol.set(i, limpo(g('TipoDemandante')).replace('Juridica', 'Jurídica')); });
    }
    const cubo2 = new Map();
    for (const [k, ...v] of cubo.values()) {
      const k2 = [...k.slice(0, 6), tipoSol.get(k[6]) || '(não informado)'];
      const ks = JSON.stringify(k2);
      let c = cubo2.get(ks);
      if (!c) { c = [k2, 0, 0, 0, 0, 0]; cubo2.set(ks, c); }
      for (let i = 0; i < 5; i++) c[i + 1] += v[i];
    }
    out.dpCubo = [...cubo2.values()].map(([k, ...v]) => [...k, ...v]);

    // 2) FalaBR, recursos
    if (zips.recursos) {
      aviso('Lendo os recursos do FalaBR…');
      const er = achar(zips.recursos, /Recursos_Reclamacoes_csv_/i) || achar(zips.recursos, /Recursos/i);
      out.fontes.recursos = er.nome;
      await lerCsv(await textoDe(zips.recursos, er), (g) => {
        const inst = limpo(g('Instancia'));
        if (limpo(g('Esfera'), 'Federal') === 'Federal') out.recFed[inst] = (out.recFed[inst] || 0) + 1;
        if (!(ALVO.test(g('OrgaoPedido') || '') || ALVO.test(g('OrgaoDestinatario') || ''))) return;
        out.recDp[inst] = (out.recDp[inst] || 0) + 1;
        const dresp = data(g('DataResposta'));
        out.recursos.push([(g('IdPedido') || '').trim(), inst, limpo(g('TipoRecurso')), limpo(g('TipoResposta'), '(sem resposta)'),
          iso(data(g('DataRegistro'))), dresp ? iso(dresp) : '', limpo(g('Situacao'))]);
      });
    }

    // 3) Busca LAI
    if (zips.busca) {
      const z = zips.busca;
      const anexos = new Map(), recTxt = new Map();
      const ea = achar(z, /PedidosLinkArquivo/i);
      if (ea) {
        aviso('Lendo os anexos da Busca LAI…');
        await lerCsv(await textoDe(z, ea), (g) => {
          if (!ALVO.test(g('OrgaoDestinatario') || '')) return;
          const id = (g('IdPedido') || '').trim(), url = (g('UrlArquivo') || '').trim();
          if (!anexos.has(id)) anexos.set(id, []);
          anexos.get(id).push([limpo(g('NomeArquivo'), 'anexo'), url.startsWith('https://') ? url : '', limpo(g('TipoAnexo'), '')]);
        });
      }
      const err = achar(z, /_Recursos_csv_/i);
      if (err) {
        aviso('Lendo os recursos da Busca LAI…');
        await lerCsv(await textoDe(z, err), (g) => {
          if (!(ALVO.test(g('OrgaoPedido') || '') || ALVO.test(g('OrgaoDestinatario') || ''))) return;
          const id = (g('IdPedido') || '').trim();
          if (!recTxt.has(id)) recTxt.set(id, []);
          recTxt.get(id).push({inst: limpo(g('Instancia')), tipo: limpo(g('TipoRecurso')), data: iso(data(g('DataRegistro'))),
            decisao: limpo(g('TipoResposta'), '(sem resposta)'), texto: texto(g('DescRecurso')), resposta: texto(g('RespostaRecurso'))});
        });
      }
      const epb = achar(z, /_Pedidos_csv_/i);
      if (epb) {
        out.fontes.busca = epb.nome;
        aviso('Lendo os textos dos pedidos da Busca LAI (arquivo grande, pode levar até um minuto)…');
        await lerCsv(await textoDe(z, epb), (g) => {
          if (!ALVO.test(g('OrgaoDestinatario') || '')) return;
          const id = (g('IdPedido') || '').trim();
          out.pedidos.push({id, prot: (g('ProtocoloPedido') || '').trim(), data: iso(data(g('DataRegistro'))), dataResp: iso(data(g('DataResposta'))),
            assunto: limpo(g('AssuntoPedido')), decisao: limpo(g('Decisao'), '(sem decisão)'), espec: limpo(g('EspecificacaoDecisao'), ''),
            resumo: texto(g('ResumoSolicitacao')), pedido: texto(g('DetalhamentoSolicitacao')), resposta: texto(g('Resposta')),
            anexos: anexos.get(id) || [], recursos: recTxt.get(id) || []});
        });
      }
    }
    return out;
  }

  return {processar};
})();
