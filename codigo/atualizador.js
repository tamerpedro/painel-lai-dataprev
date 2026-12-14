// Atualizador do painel LAI: lê o ZIP Pedidos_csv_AAAA.zip baixado do FalaBR
// e gera, no navegador, o mesmo cubo agregado que agregar_falabr.py gera.
window.FBUpd = (() => {
  const UF_FED = 'Federal / não se aplica';
  const URL_BASE = 'https://dadosabertos-download.cgu.gov.br/FalaBR/Arquivos_FalaBR/Pedidos_csv_';

  // --- ZIP (sem bibliotecas: diretório central + DecompressionStream) ---
  async function abrirZip(file) {
    const buf = await file.arrayBuffer();
    const dv = new DataView(buf);
    let e = buf.byteLength - 22;
    while (e >= 0 && dv.getUint32(e, true) !== 0x06054b50) e--;
    if (e < 0) throw new Error('O arquivo escolhido não é um ZIP válido.');
    const n = dv.getUint16(e + 10, true);
    let p = dv.getUint32(e + 16, true);
    const td = new TextDecoder();
    const entradas = [];
    for (let i = 0; i < n; i++) {
      if (dv.getUint32(p, true) !== 0x02014b50) throw new Error('ZIP corrompido.');
      const nl = dv.getUint16(p + 28, true), xl = dv.getUint16(p + 30, true), cl = dv.getUint16(p + 32, true);
      entradas.push({
        metodo: dv.getUint16(p + 10, true),
        tam: dv.getUint32(p + 20, true),
        off: dv.getUint32(p + 42, true),
        nome: td.decode(new Uint8Array(buf, p + 46, nl)),
      });
      p += 46 + nl + xl + cl;
    }
    return {buf, dv, entradas};
  }

  function textoDe(zip, ent) {
    const {buf, dv} = zip;
    const nl = dv.getUint16(ent.off + 26, true), xl = dv.getUint16(ent.off + 28, true);
    let s = new Blob([new Uint8Array(buf, ent.off + 30 + nl + xl, ent.tam)]).stream();
    if (ent.metodo === 8) s = s.pipeThrough(new DecompressionStream('deflate-raw'));
    else if (ent.metodo !== 0) throw new Error('Compressão do ZIP não suportada (' + ent.metodo + ').');
    return s.pipeThrough(new TextDecoderStream('utf-16le')); // os CSVs da CGU vêm em UTF-16 com BOM
  }

  // --- CSV com ';' e aspas, lido em fluxo ---
  async function lerCsv(stream, porLinha) {
    const rd = stream.getReader();
    let campo = '', linha = [], aspas = false, idx = null, n = 0;
    const fim = () => {
      if (campo.endsWith('\r')) campo = campo.slice(0, -1);
      linha.push(campo); campo = '';
      if (!idx) {
        idx = {};
        linha.forEach((h, i) => { idx[h.replace(/^﻿/, '').trim()] = i; });
      } else if (linha.length > 1) { porLinha(linha, idx); n++; }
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
        } else if (c === 34) { campo += t.slice(s0, i); aspas = true; s0 = i + 1; }
        else if (c === 59) { campo += t.slice(s0, i); linha.push(campo); campo = ''; s0 = i + 1; }
        else if (c === 10) { campo += t.slice(s0, i); fim(); s0 = i + 1; }
      }
      campo += t.slice(s0);
    }
    if (campo || linha.length) fim();
    return n;
  }

  // --- Mesmas regras de agregar_falabr.py ---
  const data = (s) => {
    const m = /^(\d{2})\/(\d{2})\/(\d{4})$/.exec((s || '').trim());
    return m ? Date.UTC(+m[3], +m[2] - 1, +m[1]) : null;
  };
  const limpo = (s, vazio = '(não informado)') => ((s || '').replace(/\0/g, '').trim() || vazio);
  const titulo = (s) => {
    let t = s.toLowerCase().replace(/(^|[^\p{L}])(\p{L})/gu, (m, a, b) => a + b.toUpperCase());
    for (const p of [' Do ', ' Da ', ' Dos ', ' Das ', ' De ']) t = t.split(p).join(p.toLowerCase());
    return t;
  };
  class Dic {
    constructor() { this.idx = new Map(); this.vals = []; }
    id(v) { let i = this.idx.get(v); if (i === undefined) { i = this.vals.length; this.idx.set(v, i); this.vals.push(v); } return i; }
  }

  async function processar(file, aviso = () => {}) {
    aviso('Abrindo o ZIP…');
    const zip = await abrirZip(file);
    const entPed = zip.entradas.find((e) => /_Pedidos_csv_\d{4}/.test(e.nome));
    if (!entPed) throw new Error('Este ZIP não tem o arquivo de pedidos. Use o Pedidos_csv_AAAA.zip do FalaBR.');
    const entSol = zip.entradas.find((e) => /Solicitantes/i.test(e.nome));
    const ano = Number(/_csv_(\d{4})/.exec(entPed.nome)[1]);
    const mRef = /^(\d{4})(\d{2})(\d{2})/.exec(entPed.nome.split('/').pop());
    const dataRef = mRef ? `${mRef[1]}-${mRef[2]}-${mRef[3]}` : null;

    const tipoSol = new Map();
    if (entSol) {
      aviso('Lendo solicitantes…');
      await lerCsv(textoDe(zip, entSol), (r, ix) => tipoSol.set(r[ix.IdSolicitante].trim(), limpo(r[ix.TipoDemandante])));
    }

    const nomes = ['esfera', 'orgao', 'uf', 'assunto', 'decisao', 'situacao', 'espec', 'origem', 'tipo'];
    const D = Object.fromEntries(nomes.map((k) => [k, new Dic()]));
    const cubo = new Map();
    let total = 0;
    aviso('Lendo pedidos…');
    await lerCsv(textoDe(zip, entPed), (r, ix) => {
      const dreg = data(r[ix.DataRegistro]);
      if (dreg == null) return;
      total++;
      if (total % 25000 === 0) aviso('Lendo pedidos… ' + total.toLocaleString('pt-BR'));
      const esfera = limpo(r[ix.Esfera]);
      let orgao = limpo(r[ix.OrgaoDestinatario]);
      const uf = limpo(r[ix.UF], '');
      const mun = limpo(r[ix.Municipio], '');
      if ((esfera === 'Municipal' || esfera === 'Estadual') && /^(prefeitura|câmara|camara|governo)/.test(orgao.toLowerCase()) && (mun || uf)) {
        orgao = `${orgao} — ${mun ? titulo(mun) : titulo(uf)}`;
      }
      const dec = limpo(r[ix.Decisao], '(sem decisão)');
      const espec = (dec === 'Acesso Negado' || dec === 'Acesso Parcialmente Concedido') ? limpo(r[ix.EspecificacaoDecisao], '') : '';
      const chave = [
        new Date(dreg).getUTCMonth() + 1,
        D.esfera.id(esfera), D.orgao.id(orgao), D.uf.id(uf ? titulo(uf) : UF_FED),
        D.assunto.id(limpo(r[ix.AssuntoPedido])), D.decisao.id(dec), D.situacao.id(limpo(r[ix.Situacao])),
        D.espec.id(espec), D.origem.id(limpo(r[ix.OrigemSolicitacao])),
        D.tipo.id(tipoSol.get((r[ix.IdSolicitante] || '').trim()) || '(não informado)'),
      ];
      const k = chave.join(',');
      let c = cubo.get(k);
      if (!c) { c = [chave, 0, 0, 0, 0, 0]; cubo.set(k, c); }
      c[1]++;
      if ((r[ix.FoiProrrogado] || '').trim().toLowerCase().startsWith('s')) c[2]++;
      const dresp = data(r[ix.DataResposta]);
      if (dresp != null) {
        c[3]++;
        c[4] += Math.max(0, Math.round((dresp - dreg) / 86400000));
        const prazo = data(r[ix.PrazoAtendimento]);
        if (prazo != null && dresp <= prazo) c[5]++;
      }
    });

    return {
      ano, dataReferencia: dataRef, geradoEm: new Date().toISOString().slice(0, 10), total,
      dims: Object.fromEntries(nomes.map((k) => [k, D[k].vals])),
      campos: ['mes', ...nomes, 'n', 'prorrogados', 'respondidos', 'somaDias', 'noPrazo'],
      linhas: [...cubo.values()].map(([ch, ...v]) => [...ch, ...v]),
      meta: [
        {label: 'Gerado por', value: 'Botão "Atualizar dados" do painel (atualizador.js), no navegador de quem atualizou'},
        {label: 'Entrada', value: URL_BASE + ano + '.zip (' + entPed.nome.split('/').pop() + ')'},
        {label: 'Data de referência dos dados', value: dataRef || ''},
      ],
    };
  }

  return {processar, URL_BASE};
})();
