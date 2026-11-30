/**
 * Nextor GTD & Framework de Produtividade (Issues #42, #43, #44, #45, #46, #47)
 * Sem emojis, navegacao pelo polegar, metodos intercambiaveis, notificacoes e configuracao completa.
 */

// Estado Central
const estado = {
  token: '',
  abaAtiva: 'aba-inbox',
  metodoAtivo: 'gtd',
  contextoSelecionado: '@qualquer',
  itemSendoProcessado: null,
  dadosHoje: null,
  filtroEstadoLeitura: '',
  tema: 'escuro',
  paleta: 'azul',
  configCompleta: null,
  pomodoroTimer: null,
  pomodoro: null,
  visaoAtual: null,
  passoWizard: 1,
  loteOcrPendente: null,
  projetosAtivos: [],
  reconhecimentoVoz: null,
  ouvindoVoz: false
};

// Inicializacao
document.addEventListener('DOMContentLoaded', () => {
  carregarToken();
  carregarTemaEPaleta();
  configurarEventosNavegacao();
  configurarEventosAcoes();
  configurarEventosPomodoro();
  configurarEventosWizard();
  registrarServiceWorker();

  if (estado.token) {
    inicializarApp();
  } else {
    mudarAba('aba-config');
  }
});

// Autenticacao
function carregarToken() {
  if (window.location.hash.startsWith('#token=')) {
    const tk = window.location.hash.substring(7).trim();
    if (tk) {
      localStorage.setItem('nextor_gtd_token', tk);
      history.replaceState(null, '', window.location.pathname);
    }
  }
  estado.token = localStorage.getItem('nextor_gtd_token') || '';
  const inputTk = document.getElementById('input-token-mestre');
  if (inputTk) inputTk.value = estado.token;
}

function salvarToken(novoToken) {
  estado.token = (novoToken || '').trim();
  localStorage.setItem('nextor_gtd_token', estado.token);
  mostrarToast('Token salvo com sucesso');
  inicializarApp();
}

async function inicializarApp() {
  await carregarConfiguracoesServidor();
  await sincronizarEstadoPomodoro();
  carregarAbaAtual();
}

// Requisicoes com Cabecalho Seguro
async function api(caminho, metodo = 'GET', dados = null) {
  if (!estado.token) {
    mudarAba('aba-config');
    throw new Error('Token ausente');
  }

  const opcoes = {
    method: metodo,
    headers: {
      'Content-Type': 'application/json',
      'X-Nextor-Token': estado.token
    }
  };

  if (dados && (metodo === 'POST' || metodo === 'PUT' || metodo === 'PATCH')) {
    opcoes.body = JSON.stringify(dados);
  }

  try {
    const res = await fetch(caminho, opcoes);
    if (res.status === 401 || res.status === 403) {
      mostrarToast('Token invalido ou ausente no header');
      mudarAba('aba-config');
      throw new Error('Nao autorizado');
    }
    const json = await res.json();
    return json;
  } catch (err) {
    if (err.message !== 'Nao autorizado') {
      mostrarToast('Erro de conexao com o servidor');
    }
    throw err;
  }
}

// Service Worker
function registrarServiceWorker() {
  if ('serviceWorker' in navigator) {
    navigator.serviceWorker.register('/gtd/sw.js').catch(() => {});
  }
}

// Temas e Paletas (#46)
function carregarTemaEPaleta() {
  estado.tema = localStorage.getItem('nextor_gtd_tema') || 'escuro';
  estado.paleta = localStorage.getItem('nextor_gtd_paleta') || 'azul';
  aplicarTemaEPaleta();
}

function aplicarTemaEPaleta() {
  document.documentElement.setAttribute('data-tema', estado.tema);
  document.documentElement.setAttribute('data-paleta', estado.paleta);
  localStorage.setItem('nextor_gtd_tema', estado.tema);
  localStorage.setItem('nextor_gtd_paleta', estado.paleta);

  // Atualiza controles na tela de ajustes se existirem
  const selTema = document.getElementById('config-select-tema');
  if (selTema) selTema.value = estado.tema;

  document.querySelectorAll('.btn-paleta').forEach((btn) => {
    btn.classList.toggle('ativa', btn.getAttribute('data-paleta') === estado.paleta);
  });
}

function alternarTema() {
  estado.tema = estado.tema === 'claro' ? 'escuro' : 'claro';
  aplicarTemaEPaleta();
}

// Navegacao
function configurarEventosNavegacao() {
  document.querySelectorAll('.nav-tab').forEach((tab) => {
    tab.addEventListener('click', () => {
      const alvo = tab.getAttribute('data-alvo');
      mudarAba(alvo);
    });
  });

  document.querySelectorAll('#filtro-contextos .chip').forEach((chip) => {
    chip.addEventListener('click', () => {
      document.querySelectorAll('#filtro-contextos .chip').forEach(c => c.classList.remove('ativo'));
      chip.classList.add('ativo');
      estado.contextoSelecionado = chip.getAttribute('data-ctx');
      carregarContextos();
    });
  });

  // Seletor de Metodo na aba Visao (#45): abas montadas em renderizarSeletoresMetodo()
  renderizarSeletoresMetodo();
}

function mudarAba(idAba) {
  estado.abaAtiva = idAba;
  document.querySelectorAll('.tela-secao').forEach(sec => sec.classList.remove('ativa'));
  document.querySelectorAll('.nav-tab').forEach(tab => tab.classList.remove('ativa'));

  const secAlvo = document.getElementById(idAba);
  const tabAlvo = document.querySelector(`.nav-tab[data-alvo="${idAba}"]`);
  if (secAlvo) secAlvo.classList.add('ativa');
  if (tabAlvo) tabAlvo.classList.add('ativa');

  carregarAbaAtual();
}

function carregarAbaAtual() {
  switch (estado.abaAtiva) {
    case 'aba-inbox':
      carregarInbox();
      break;
    case 'aba-hoje':
      carregarVisaoMetodo();
      break;
    case 'aba-contextos':
      carregarContextos();
      break;
    case 'aba-leitura':
      carregarLeituras();
      break;
    case 'aba-config':
      preencherTelaConfig();
      break;
  }
}

// Botoes e Acoes
function configurarEventosAcoes() {
  document.getElementById('btn-tema').addEventListener('click', alternarTema);
  document.getElementById('btn-sync').addEventListener('click', dispararSincronizacao);

  // Modal Processar
  document.getElementById('btn-fechar-modal').addEventListener('click', fecharModalProcessar);
  document.querySelectorAll('.btn-acao-modal').forEach((btn) => {
    btn.addEventListener('click', () => {
      const destino = btn.getAttribute('data-destino');
      tratarEscolhaProcessamento(destino);
    });
  });
  document.getElementById('btn-confirmar-processar').addEventListener('click', confirmarAcaoComAjustes);

  // Captura no Inbox (texto, voz e foto/OCR - #50)
  document.getElementById('btn-capturar').addEventListener('click', executarCaptura);
  document.getElementById('btn-capturar-voz').addEventListener('click', alternarCapturaVoz);
  document.getElementById('input-foto-ocr').addEventListener('change', tratarUploadFotoOcr);
  document.getElementById('btn-confirmar-ocr').addEventListener('click', confirmarPreviaOcr);
  document.getElementById('btn-cancelar-ocr').addEventListener('click', cancelarPreviaOcr);
  document.getElementById('btn-aceitar-sugestao-modal').addEventListener('click', aceitarSugestaoNoModal);

  // Criar Leitura
  document.getElementById('btn-adicionar-leitura').addEventListener('click', executarAdicionarLeitura);

  // Puxar artigos cientificos para "quero ler"
  document.getElementById('btn-importar-artigos').addEventListener('click', executarImportarArtigos);

  // Filtro por estado da leitura
  document.querySelectorAll('#filtro-estado-leitura .chip').forEach((chip) => {
    chip.addEventListener('click', () => {
      document.querySelectorAll('#filtro-estado-leitura .chip').forEach(c => c.classList.remove('ativo'));
      chip.classList.add('ativo');
      estado.filtroEstadoLeitura = chip.dataset.estado || '';
      carregarLeituras();
    });
  });

  // Somar Leitura no Hoje
  document.getElementById('btn-somar-leitura').addEventListener('click', executarSomarLeituraHoje);

  // Revisao semanal (#43)
  document.getElementById('btn-revisao-semanal').addEventListener('click', carregarRevisao);

  // Tela de Ajustes (#47)
  document.getElementById('config-select-tema').addEventListener('change', (e) => {
    estado.tema = e.target.value;
    aplicarTemaEPaleta();
  });

  document.querySelectorAll('.btn-paleta').forEach((btn) => {
    btn.addEventListener('click', () => {
      estado.paleta = btn.getAttribute('data-paleta');
      aplicarTemaEPaleta();
    });
  });

  document.getElementById('btn-salvar-tudo-config').addEventListener('click', salvarConfiguracoesTela);
  document.getElementById('config-select-metodo').addEventListener('change', atualizarDescricaoMetodo);
  document.getElementById('btn-disparar-teste-notificacao').addEventListener('click', dispararTesteNotificacao);
  document.getElementById('btn-ativar-push').addEventListener('click', ativarPushNoAparelho);
  document.getElementById('btn-abrir-wizard').addEventListener('click', abrirWizard);
}

// -------------------------------------------------------------
// Configuracoes do Servidor (#47)
// -------------------------------------------------------------
async function carregarConfiguracoesServidor() {
  try {
    const res = await api('/gtd/config');
    estado.configCompleta = res;
    const cfg = res.config || {};
    estado.metodoAtivo = cfg.metodo_ativo || 'gtd';
    if (cfg.tema) estado.tema = cfg.tema;
    if (cfg.paleta) estado.paleta = cfg.paleta;
    aplicarTemaEPaleta();

    // Abas e selects do metodo vem do registro do servidor
    renderizarSeletoresMetodo();

    // Pomodoro e opcional e funciona por cima de qualquer metodo
    const barraPomo = document.getElementById('barra-pomodoro');
    if (barraPomo) barraPomo.classList.toggle('oculto', cfg.pomodoro_ativo === false);

    // Se primeira vez, abre wizard automaticamente
    if (cfg.wizard_concluido === false) {
      abrirWizard();
    }
  } catch (err) {}
}

function preencherTelaConfig() {
  if (!estado.configCompleta) return;
  const cfg = estado.configCompleta.config || {};

  document.getElementById('config-select-metodo').value = cfg.metodo_ativo || 'gtd';
  atualizarDescricaoMetodo();
  document.getElementById('config-wip-limite').value = cfg.kanban_wip_limite || 3;
  document.getElementById('config-pomodoro-ativo').checked = cfg.pomodoro_ativo !== false;
  document.getElementById('config-pomodoro-minutos').value = cfg.pomodoro_duracao_min || 25;
  const rotina = Array.isArray(cfg.rotina) ? cfg.rotina : [];
  document.getElementById('config-rotina').value = rotina.map((b) => `${b.inicio}-${b.fim} ${b.contexto}`).join('\n');

  const sil = cfg.horario_silencio || {};
  document.getElementById('config-silencio-ativo').checked = sil.ativo !== false;
  document.getElementById('config-silencio-inicio').value = sil.inicio || '22:00';
  document.getElementById('config-silencio-fim').value = sil.fim || '07:00';

  // Lista canais de notificacao com badges
  const listaCanais = document.getElementById('lista-canais-config');
  listaCanais.innerHTML = '';
  const canais = estado.configCompleta.canais || [];
  const ativos = new Set(cfg.canais_ativos || []);

  canais.forEach((cn) => {
    const div = document.createElement('div');
    div.className = 'linha-config';
    const marcado = ativos.has(cn.slug);
    div.innerHTML = `
      <div>
        <strong>${escaparHtml(cn.nome)}</strong>
        <span class="badge ${cn.configurado ? '' : 'alerta'}">${cn.configurado ? 'Pronto' : 'Variaveis .env ausentes'}</span>
      </div>
      <label class="toggle-switch">
        <input type="checkbox" class="chk-canal" data-slug="${cn.slug}" ${marcado ? 'checked' : ''}>
        <span class="toggle-slider"></span>
      </label>
    `;
    listaCanais.appendChild(div);
  });
  preencherEventosNotificacao(cfg, canais);

  // Lista integracoes
  const listaInt = document.getElementById('lista-integracoes-config');
  listaInt.innerHTML = '';
  const integracoes = estado.configCompleta.integracoes || {};
  const direcoes = estado.configCompleta.direcoes_sincronizacao || [];
  const rotulosDirecao = {
    bidirecional: 'Mao dupla',
    importar: 'So importar',
    exportar: 'So exportar',
    desligado: 'Desligado'
  };
  Object.keys(integracoes).forEach((chave) => {
    const itemInt = integracoes[chave];
    const div = document.createElement('div');
    div.className = 'linha-config';
    let seletorDirecao = '';
    if (itemInt.direcao && direcoes.length) {
      const opcoes = direcoes.map((d) =>
        `<option value="${escaparHtml(d)}" ${d === itemInt.direcao ? 'selected' : ''}>${escaparHtml(rotulosDirecao[d] || d)}</option>`
      ).join('');
      seletorDirecao = `<select class="select-padrao sel-direcao" data-chave="${escaparHtml(chave)}" aria-label="Direcao de ${escaparHtml(chave)}">${opcoes}</select>`;
    }
    div.innerHTML = `
      <div>
        <strong>${escaparHtml(chave.toUpperCase())}</strong>
        <p class="linha-config-descricao">${escaparHtml(itemInt.descricao || '')}</p>
        <span class="badge ${itemInt.configurado ? '' : 'alerta'}">${itemInt.configurado ? 'Configurado' : 'Pendente de credencial'}</span>
        ${seletorDirecao}
      </div>
      <label class="toggle-switch">
        <input type="checkbox" class="chk-integracao" data-chave="${escaparHtml(chave)}" ${itemInt.ativo ? 'checked' : ''}>
        <span class="toggle-slider"></span>
      </label>
    `;
    listaInt.appendChild(div);
  });

  const sinc = (estado.configCompleta.config || {}).sincronizacao || {};
  const selConflito = document.getElementById('config-conflito');
  if (selConflito) selConflito.value = sinc.conflito || 'remoto';
  const inputRepos = document.getElementById('config-github-repos');
  if (inputRepos) inputRepos.value = (sinc.github_repos || []).join(', ');

  // Lista agentes, com as skills de que cada um depende
  const listaAgentes = document.getElementById('lista-agentes-config');
  listaAgentes.innerHTML = '';
  const agentes = estado.configCompleta.agentes || [];
  const nomesSkills = {};
  (estado.configCompleta.skills || []).forEach((s) => { nomesSkills[s.id] = s.nome; });
  agentes.forEach((ag) => {
    const usa = (ag.skills || []).map((s) => nomesSkills[s] || s).join(', ');
    let aviso = '';
    if (ag.ativo && ag.efetivo === false) aviso = 'Pausado: ligue as skills que ele usa';
    listaAgentes.appendChild(criarLinhaToggle({
      titulo: ag.nome,
      descricao: ag.descricao,
      detalhe: usa ? `Usa: ${usa}` : '',
      aviso: aviso,
      classe: 'chk-agente',
      atributo: 'data-id',
      valor: ag.id,
      marcado: ag.ativo
    }));
  });

  // Skills
  const listaSkills = document.getElementById('lista-skills-config');
  listaSkills.innerHTML = '';
  (estado.configCompleta.skills || []).forEach((sk) => {
    const qtd = (sk.ferramentas || []).length;
    listaSkills.appendChild(criarLinhaToggle({
      titulo: sk.nome,
      descricao: sk.descricao,
      detalhe: qtd ? `${qtd} ferramenta(s) MCP` : '',
      classe: 'chk-skill',
      atributo: 'data-id',
      valor: sk.id,
      marcado: sk.ativo
    }));
  });

  // Ferramentas MCP agrupadas pela skill
  const listaMcp = document.getElementById('lista-mcp-config');
  listaMcp.innerHTML = '';
  const ferramentas = estado.configCompleta.mcp_ferramentas || [];
  (estado.configCompleta.skills || []).forEach((sk) => {
    const doGrupo = ferramentas.filter((f) => f.skill === sk.id);
    if (!doGrupo.length) return;
    const titulo = document.createElement('p');
    titulo.className = 'grupo-config-titulo';
    titulo.textContent = sk.nome;
    listaMcp.appendChild(titulo);
    doGrupo.forEach((f) => {
      listaMcp.appendChild(criarLinhaToggle({
        titulo: f.nome,
        descricao: f.descricao,
        aviso: sk.ativo ? '' : 'Skill desligada: nao sera exposta',
        classe: 'chk-mcp',
        atributo: 'data-nome',
        valor: f.nome,
        marcado: f.ativo
      }));
    });
  });
}

// Mostra o que o metodo escolhido faz, com a descricao que vem do registro de metodos.
function atualizarDescricaoMetodo() {
  const slug = document.getElementById('config-select-metodo').value;
  const metodo = ((estado.configCompleta || {}).metodos || []).find((m) => m.slug === slug);
  document.getElementById('config-metodo-desc').textContent = metodo ? metodo.descricao : '';
}

// Linha com titulo, descricao do que o item faz e um interruptor.
function criarLinhaToggle(op) {
  const div = document.createElement('div');
  div.className = 'linha-config';
  const detalhe = op.detalhe ? `<p class="linha-config-descricao">${escaparHtml(op.detalhe)}</p>` : '';
  const aviso = op.aviso ? `<span class="badge alerta">${escaparHtml(op.aviso)}</span>` : '';
  const rotulo = escaparHtml(op.titulo || op.valor);
  div.innerHTML = `
    <div class="linha-config-texto">
      <strong>${rotulo}</strong>
      <p class="linha-config-descricao">${escaparHtml(op.descricao || '')}</p>
      ${detalhe}
      ${aviso}
    </div>
    <label class="toggle-switch">
      <input type="checkbox" class="${op.classe}" ${op.atributo}="${escaparHtml(op.valor)}" aria-label="${rotulo}" ${op.marcado ? 'checked' : ''}>
      <span class="toggle-slider"></span>
    </label>
  `;
  return div;
}

const ROTULOS_EVENTOS = {
  lembrete: 'Lembretes',
  agenda_do_dia: 'Agenda do dia',
  tarefa_atrasada: 'Tarefa atrasada',
  pr_para_revisar: 'PR para revisar',
  pomodoro_fim: 'Fim do pomodoro',
  reuniao_lembrete: 'Reuniao chegando',
  reuniao_inicio: 'Reuniao comecando'
};

// Matriz evento x canal: cada evento lista os canais como chips marcaveis.
function preencherEventosNotificacao(cfg, canais) {
  const lista = document.getElementById('lista-eventos-config');
  lista.innerHTML = '';
  const mapa = cfg.eventos_notificacao || {};
  (estado.configCompleta.eventos || []).forEach((ev) => {
    const marcados = new Set(mapa[ev] || []);
    const bloco = document.createElement('div');
    bloco.className = 'linha-evento';
    const chips = canais.map((cn) => `
      <label class="chip-canal">
        <input type="checkbox" class="chk-evento" data-evento="${escaparHtml(ev)}" data-slug="${escaparHtml(cn.slug)}" ${marcados.has(cn.slug) ? 'checked' : ''}>
        <span>${escaparHtml(cn.nome)}</span>
      </label>`).join('');
    bloco.innerHTML = `<strong>${escaparHtml(ROTULOS_EVENTOS[ev] || ev)}</strong><div class="chips-canais">${chips}</div>`;
    lista.appendChild(bloco);
  });
}

async function salvarConfiguracoesTela() {
  const novoTk = document.getElementById('input-token-mestre').value.trim();
  if (novoTk && novoTk !== estado.token) {
    salvarToken(novoTk);
  }

  const metodo = document.getElementById('config-select-metodo').value;
  const wip = parseInt(document.getElementById('config-wip-limite').value, 10) || 3;
  const silAtivo = document.getElementById('config-silencio-ativo').checked;
  const silInicio = document.getElementById('config-silencio-inicio').value;
  const silFim = document.getElementById('config-silencio-fim').value;

  const canaisAtivos = [];
  document.querySelectorAll('.chk-canal:checked').forEach((chk) => {
    canaisAtivos.push(chk.getAttribute('data-slug'));
  });

  const integracoes = {};
  document.querySelectorAll('.chk-integracao').forEach((chk) => {
    integracoes[chk.getAttribute('data-chave')] = chk.checked;
  });

  const sincronizacao = {};
  document.querySelectorAll('.sel-direcao').forEach((sel) => {
    sincronizacao[sel.getAttribute('data-chave')] = sel.value;
  });
  const selConflito = document.getElementById('config-conflito');
  if (selConflito) sincronizacao.conflito = selConflito.value;
  const inputRepos = document.getElementById('config-github-repos');
  if (inputRepos) {
    sincronizacao.github_repos = inputRepos.value.split(',').map((r) => r.trim()).filter((r) => r);
  }

  const agentes = {};
  document.querySelectorAll('.chk-agente').forEach((chk) => {
    agentes[chk.getAttribute('data-id')] = chk.checked;
  });

  const skills = {};
  document.querySelectorAll('.chk-skill').forEach((chk) => {
    skills[chk.getAttribute('data-id')] = chk.checked;
  });

  const mcpFerramentas = {};
  document.querySelectorAll('.chk-mcp').forEach((chk) => {
    mcpFerramentas[chk.getAttribute('data-nome')] = chk.checked;
  });

  const eventosNotificacao = {};
  document.querySelectorAll('.chk-evento').forEach((chk) => {
    const ev = chk.getAttribute('data-evento');
    if (!eventosNotificacao[ev]) eventosNotificacao[ev] = [];
    if (chk.checked) eventosNotificacao[ev].push(chk.getAttribute('data-slug'));
  });

  const payload = {
    metodo_ativo: metodo,
    tema: estado.tema,
    paleta: estado.paleta,
    kanban_wip_limite: wip,
    pomodoro_ativo: document.getElementById('config-pomodoro-ativo').checked,
    pomodoro_duracao_min: parseInt(document.getElementById('config-pomodoro-minutos').value, 10) || 25,
    horario_silencio: {
      ativo: silAtivo,
      inicio: silInicio,
      fim: silFim
    },
    canais_ativos: canaisAtivos,
    eventos_notificacao: eventosNotificacao,
    integracoes: integracoes,
    sincronizacao: sincronizacao,
    agentes: agentes,
    skills: skills,
    mcp_ferramentas: mcpFerramentas,
    rotina: document.getElementById('config-rotina').value.trim()
  };

  try {
    await api('/gtd/config', 'PUT', payload);
    estado.metodoAtivo = metodo;
    mostrarToast('Configuracoes salvas');
    await carregarConfiguracoesServidor();
  } catch (err) {}
}

// -------------------------------------------------------------
// Web Push (#46)
// -------------------------------------------------------------
function chaveVapidParaBytes(base64) {
  const preenchimento = '='.repeat((4 - (base64.length % 4)) % 4);
  const b64 = (base64 + preenchimento).replace(/-/g, '+').replace(/_/g, '/');
  const bruto = atob(b64);
  const bytes = new Uint8Array(bruto.length);
  for (let i = 0; i < bruto.length; i++) bytes[i] = bruto.charCodeAt(i);
  return bytes;
}

async function ativarPushNoAparelho() {
  if (!('serviceWorker' in navigator) || !('PushManager' in window) || !('Notification' in window)) {
    mostrarToast('Este navegador nao suporta web push (no iPhone, adicione o app a Tela de Inicio)');
    return;
  }
  try {
    const info = await api('/gtd/notificacoes/push/chave');
    if (!info.ok || !info.chave_publica) {
      mostrarToast('Web push nao configurado no servidor (VAPID no .env)');
      return;
    }
    const permissao = await Notification.requestPermission();
    if (permissao !== 'granted') {
      mostrarToast('Permissao de notificacao negada');
      return;
    }
    const registro = await navigator.serviceWorker.ready;
    let inscricao = await registro.pushManager.getSubscription();
    if (!inscricao) {
      inscricao = await registro.pushManager.subscribe({
        userVisibleOnly: true,
        applicationServerKey: chaveVapidParaBytes(info.chave_publica)
      });
    }
    const res = await api('/gtd/notificacoes/push/inscrever', 'POST', inscricao.toJSON());
    mostrarToast(res.ok ? 'Notificacoes ativadas neste aparelho' : 'Falha ao registrar o aparelho');
  } catch (err) {
    mostrarToast('Nao foi possivel ativar as notificacoes');
  }
}

async function dispararTesteNotificacao() {
  try {
    mostrarToast('Enviando notificacao de teste...');
    const res = await api('/gtd/notificacoes/teste', 'POST', {
      titulo: 'Nextor GTD',
      corpo: 'Notificacao de teste enviada com sucesso pelos canais ativos.'
    });
    if (res.silenciado) {
      mostrarToast('Notificacao silenciada pelo horario de silencio');
    } else if (res.despachados && res.despachados.length > 0) {
      mostrarToast(`Enviada para: ${res.despachados.join(', ')}`);
    } else {
      mostrarToast('Nenhum canal ativo ou configurado para envio');
    }
  } catch (err) {}
}

// -------------------------------------------------------------
// Metodos Intercambiaveis (#45)
// -------------------------------------------------------------
function catalogoMetodos() {
  const lista = (estado.configCompleta && estado.configCompleta.metodos) || [];
  if (lista.length > 0) return lista;
  return [
    { slug: 'gtd', nome: 'GTD (Getting Things Done)' },
    { slug: 'kanban', nome: 'Kanban Pessoal' },
    { slug: 'eisenhower', nome: 'Matriz de Eisenhower' },
    { slug: 'para', nome: 'P.A.R.A. (Tiago Forte)' }
  ];
}

// Monta abas e selects a partir do registro de metodos do servidor: um metodo novo
// registrado no backend aparece aqui sem mudar o painel.
function renderizarSeletoresMetodo() {
  const metodos = catalogoMetodos();
  const barra = document.getElementById('seletor-metodos');
  if (barra) {
    barra.innerHTML = '';
    metodos.forEach((m) => {
      const tab = document.createElement('button');
      tab.className = 'tab-metodo';
      tab.setAttribute('data-metodo', m.slug);
      tab.textContent = rotuloCurtoMetodo(m);
      tab.classList.toggle('ativa', m.slug === estado.metodoAtivo);
      tab.addEventListener('click', () => trocarMetodoAtivo(m.slug));
      barra.appendChild(tab);
    });
  }
  ['config-select-metodo', 'wizard-metodo'].forEach((idSel) => {
    const sel = document.getElementById(idSel);
    if (!sel) return;
    sel.innerHTML = '';
    metodos.forEach((m) => {
      const opt = document.createElement('option');
      opt.value = m.slug;
      opt.textContent = m.nome || m.slug;
      sel.appendChild(opt);
    });
    sel.value = estado.metodoAtivo;
  });
}

function rotuloCurtoMetodo(m) {
  const curtos = { gtd: 'GTD', kanban: 'Kanban', eisenhower: 'Eisenhower', para: 'P.A.R.A.' };
  if (curtos[m.slug]) return curtos[m.slug];
  const nome = m.nome || m.slug;
  return nome.split('(')[0].trim();
}

async function trocarMetodoAtivo(slug) {
  estado.metodoAtivo = slug;
  document.querySelectorAll('#seletor-metodos .tab-metodo').forEach((tab) => {
    tab.classList.toggle('ativa', tab.getAttribute('data-metodo') === slug);
  });

  try {
    await api('/gtd/config', 'PUT', { metodo_ativo: slug });
  } catch (err) {}
  carregarVisaoMetodo();
}

async function carregarVisaoMetodo() {
  try {
    // 1. Carrega dados do dia gerais (agenda + meta leitura)
    const hojeRes = await api('/gtd/hoje');
    estado.dadosHoje = hojeRes;
    document.getElementById('texto-resumo-dia').textContent = hojeRes.resumo_falado || 'Dia carregado.';
    renderizarOrdemDia(hojeRes.ordem_sugerida);

    // Meta Leitura
    const leit = hojeRes.leitura || {};
    const lidas = leit.paginas_lidas_hoje || 0;
    const meta = leit.meta_diaria || 20;
    const pct = Math.min(100, Math.round((lidas / meta) * 100));
    document.getElementById('progresso-leitura-texto').textContent = `${lidas} / ${meta} pag`;
    document.getElementById('barra-leitura-progresso').style.width = `${pct}%`;
    document.getElementById('texto-leitura-atual').textContent = textoLeituraDoDia(leit);

    // Compromissos da Agenda
    const listaAgenda = document.getElementById('lista-agenda');
    listaAgenda.innerHTML = '';
    const eventos = hojeRes.eventos_agenda || [];
    if (eventos.length === 0) {
      listaAgenda.innerHTML = '<p class="ajuda-texto">Nenhum compromisso marcado para hoje.</p>';
    } else {
      eventos.forEach((ev) => {
        const div = document.createElement('div');
        div.className = 'item-card';
        div.innerHTML = `
          <div class="item-info">
            <div class="item-titulo">${escaparHtml(ev.titulo)}</div>
            <div class="item-meta">
              <span class="tag-prazo">${escaparHtml(ev.horario)}</span>
            </div>
          </div>
        `;
        listaAgenda.appendChild(div);
      });
    }

    // 2. Carrega visao especifica do metodo ativo via /gtd/visao
    const visaoRes = await api(`/gtd/visao?metodo=${encodeURIComponent(estado.metodoAtivo)}`);
    if (visaoRes.ok === false) {
      // Metodo salvo nao existe mais no registro: volta ao padrao sem perder itens.
      estado.metodoAtivo = 'gtd';
      renderizarSeletoresMetodo();
      renderizarVisaoMetodo(await api('/gtd/visao?metodo=gtd'));
      return;
    }
    renderizarVisaoMetodo(visaoRes);
  } catch (err) {}
}

function renderizarVisaoMetodo(dadosVisao) {
  const container = document.getElementById('container-visao-metodo');
  container.innerHTML = '';

  const colunas = dadosVisao.colunas || [];
  const itensPorCol = dadosVisao.itens_por_coluna || {};
  const metodo = dadosVisao.metodo;
  estado.visaoAtual = dadosVisao;

  // Texto explicativo vem do proprio metodo
  const descEl = document.getElementById('metodo-descricao-ativa');
  if (descEl) {
    descEl.textContent = dadosVisao.metodo_descricao || dadosVisao.metodo_nome || '';
  }

  if (metodo === 'kanban') {
    renderizarKanban(container, colunas, itensPorCol, dadosVisao.limite_wip || 3, dadosVisao.coluna_concluida);
  } else if (metodo === 'eisenhower') {
    renderizarEisenhower(container, colunas, itensPorCol, dadosVisao.coluna_concluida);
  } else if (metodo === 'gtd') {
    renderizarGTD(container, colunas, itensPorCol, dadosVisao);
  } else {
    // PARA e qualquer metodo novo usam a visao generica por colunas
    renderizarColunasGenerico(container, colunas, itensPorCol, dadosVisao.coluna_concluida);
  }
}

// Cartao de item comum a todas as visoes: titulo, contexto, prazo, pomodoros,
// seletor "Mover para" com as colunas do metodo e botao de concluir.
function criarCardItem(it, colunas, colunaAtual, colunaConcluida) {
  const card = document.createElement('div');
  card.className = 'item-card';
  const pomos = (it.metadados && it.metadados.pomodoros_concluidos) || 0;
  const opcoes = colunas.map((c) => (
    `<option value="${escaparHtml(c.id)}" ${c.id === colunaAtual ? 'selected' : ''}>${escaparHtml(c.titulo)}</option>`
  )).join('');
  const podeConcluir = colunaConcluida && colunaAtual !== colunaConcluida;
  card.innerHTML = `
    <div class="item-info">
      <div class="item-titulo">${escaparHtml(it.titulo)}</div>
      <div class="item-meta">
        <span class="tag-contexto">${escaparHtml(it.contexto)}</span>
        ${it.prazo ? `<span class="tag-prazo">Prazo: ${escaparHtml(it.prazo)}</span>` : ''}
        ${pomos ? `<span class="tag-prazo">${pomos} pomodoro(s)</span>` : ''}
      </div>
    </div>
    <div class="item-botoes">
      <select class="select-padrao sel-mover" aria-label="Mover para">${opcoes}</select>
      ${podeConcluir ? '<button class="btn-secundario btn-concluir">Feito</button>' : ''}
    </div>
  `;
  card.querySelector('.sel-mover').addEventListener('change', (ev) => moverItem(it.id, ev.target.value));
  const btn = card.querySelector('.btn-concluir');
  if (btn) btn.addEventListener('click', () => moverItem(it.id, colunaConcluida));
  return card;
}

function preencherItens(sub, itens, colunas, colunaAtual, colunaConcluida, textoVazio) {
  if (itens.length === 0) {
    sub.innerHTML = `<p class="ajuda-texto">${escaparHtml(textoVazio)}</p>`;
    return;
  }
  itens.forEach((it) => sub.appendChild(criarCardItem(it, colunas, colunaAtual, colunaConcluida)));
}

async function moverItem(id, coluna) {
  try {
    const res = await api('/gtd/visao/mover', 'POST', {
      item_id: id,
      coluna: coluna,
      metodo: estado.metodoAtivo
    });
    if (res.ok === false) {
      mostrarToast(res.erro || 'Movimento recusado');
    } else {
      mostrarToast('Item movido');
    }
  } catch (err) {}
  carregarVisaoMetodo();
}

function renderizarKanban(container, colunas, itensPorCol, limiteWip, colunaConcluida) {
  const board = document.createElement('div');
  board.className = 'kanban-board';

  colunas.forEach((col) => {
    const itens = itensPorCol[col.id] || [];
    const divCol = document.createElement('div');
    divCol.className = 'kanban-coluna';

    const ehFazendo = col.id === 'fazendo';
    const badgeWip = ehFazendo
      ? `<span class="badge ${itens.length >= limiteWip ? 'alerta' : ''}">${itens.length}/${limiteWip} WIP</span>`
      : `<span class="badge">${itens.length}</span>`;

    divCol.innerHTML = `
      <div class="kanban-coluna-header">
        <span>${escaparHtml(col.titulo)}</span>
        ${badgeWip}
      </div>
      <div class="itens-container itens-kanban"></div>
    `;
    preencherItens(divCol.querySelector('.itens-kanban'), itens, colunas, col.id, colunaConcluida, 'Vazio');
    board.appendChild(divCol);
  });

  container.appendChild(board);
}

function renderizarEisenhower(container, colunas, itensPorCol, colunaConcluida) {
  const grid = document.createElement('div');
  grid.className = 'eisenhower-grid';

  const classesQ = { fazer: 'q1', agendar: 'q2', delegar: 'q3', eliminar: 'q4' };

  colunas.filter(c => c.id !== colunaConcluida).forEach((col) => {
    const itens = itensPorCol[col.id] || [];
    const divQ = document.createElement('div');
    divQ.className = 'eisenhower-quadrante';
    divQ.innerHTML = `
      <div class="quadrante-cabecalho ${classesQ[col.id] || ''}">
        <span>${escaparHtml(col.titulo)}</span>
        <span class="badge">${itens.length}</span>
      </div>
      <div class="itens-container"></div>
    `;
    preencherItens(divQ.querySelector('.itens-container'), itens, colunas, col.id, colunaConcluida,
      'Sem acoes neste quadrante');
    grid.appendChild(divQ);
  });

  container.appendChild(grid);
}

function renderizarColunasGenerico(container, colunas, itensPorCol, colunaConcluida) {
  const lista = document.createElement('div');
  lista.className = 'para-container';

  colunas.forEach((col) => {
    const itens = itensPorCol[col.id] || [];
    const sec = document.createElement('div');
    sec.className = 'para-secao';
    sec.innerHTML = `
      <div class="lista-cabecalho">
        <h4>${escaparHtml(col.titulo)}</h4>
        <span class="badge">${itens.length}</span>
      </div>
      <p class="ajuda-texto">${escaparHtml(col.descricao)}</p>
      <div class="itens-container" style="margin-top: 6px;"></div>
    `;
    preencherItens(sec.querySelector('.itens-container'), itens, colunas, col.id, colunaConcluida, 'Nenhum item');
    lista.appendChild(sec);
  });

  container.appendChild(lista);
}

function renderizarGTD(container, colunas, itensPorCol, dadosVisao) {
  const proximas = itensPorCol['proxima'] || [];
  const revisao = dadosVisao.revisao || {};
  const contextos = dadosVisao.contextos || {};
  const resumoCtx = Object.keys(contextos).map((c) => `${c} (${contextos[c]})`).join(', ');
  const semProxima = (revisao.projetos_sem_proxima_acao || []).length;

  const div = document.createElement('div');
  div.className = 'bloco-lista';
  div.innerHTML = `
    <div class="lista-cabecalho">
      <h3>Proximas Acoes</h3>
      <span class="badge">${proximas.length}</span>
    </div>
    <p class="ajuda-texto">${resumoCtx ? `Por contexto: ${escaparHtml(resumoCtx)}` : ''}</p>
    <p class="ajuda-texto">Inbox para processar: ${revisao.inbox_para_processar || 0}.
      Aguardando: ${revisao.aguardando || 0}. Projetos sem proxima acao: ${semProxima}.</p>
    <div class="itens-container"></div>
  `;
  preencherItens(div.querySelector('.itens-container'), proximas, colunas, 'proxima',
    dadosVisao.coluna_concluida, 'Nenhuma proxima acao pendente.');
  container.appendChild(div);

  // Demais listas do GTD (aguardando, algum dia) para mover entre elas
  ['aguardando', 'algum_dia'].forEach((idCol) => {
    const col = colunas.find((c) => c.id === idCol);
    const itens = itensPorCol[idCol] || [];
    if (!col || itens.length === 0) return;
    const sec = document.createElement('div');
    sec.className = 'bloco-lista';
    sec.innerHTML = `
      <div class="lista-cabecalho">
        <h3>${escaparHtml(col.titulo)}</h3>
        <span class="badge">${itens.length}</span>
      </div>
      <div class="itens-container"></div>
    `;
    preencherItens(sec.querySelector('.itens-container'), itens, colunas, idCol, dadosVisao.coluna_concluida, '');
    container.appendChild(sec);
  });
}

// -------------------------------------------------------------
// Ordem do Dia, Contextos e Revisao Semanal (#43)
// -------------------------------------------------------------
function renderizarOrdemDia(ordem) {
  const lista = document.getElementById('lista-ordem-dia');
  const passo = document.getElementById('texto-proximo-passo');
  lista.innerHTML = '';
  passo.textContent = '';
  if (!ordem) {
    lista.innerHTML = '<p class="ajuda-texto">Planejador do dia desligado ou indisponivel.</p>';
    return;
  }
  if (ordem.proximo_passo) {
    passo.textContent = `Proximo passo: ${ordem.proximo_passo.titulo} as ${ordem.proximo_passo.inicio}`;
  }
  const entradas = (ordem.linha_do_tempo || []).filter((e) => !e.passado);
  if (entradas.length === 0) {
    lista.innerHTML = '<p class="ajuda-texto">A rotina de hoje ja terminou.</p>';
  }
  entradas.forEach((e) => {
    const card = document.createElement('div');
    card.className = 'item-card';
    let detalhe = '';
    if (e.tipo === 'evento') {
      detalhe = '<span class="tag-contexto">Agenda</span>';
    } else if (e.ocupado_pela_agenda) {
      detalhe = '<span>Ocupado pela agenda</span>';
    } else if (typeof e.leitura_faltam_paginas === 'number' && e.leitura_faltam_paginas > 0) {
      detalhe = `<span>Faltam ${e.leitura_faltam_paginas} paginas da meta</span>`;
    }
    const acoes = (e.acoes || []).map((a) => `
      <div class="item-meta">
        <span>${escaparHtml(a.titulo)}</span>
        ${a.atrasada ? '<span class="tag-prazo">Atrasada</span>' : ''}
        ${a.para_hoje ? '<span class="tag-prazo">Hoje</span>' : ''}
        <button class="btn-secundario btn-concluir" data-id="${escaparHtml(a.id)}">Feito</button>
      </div>`).join('');
    card.innerHTML = `
      <div class="item-info">
        <div class="item-titulo">${escaparHtml(e.inicio)}-${escaparHtml(e.fim)} ${escaparHtml(e.titulo)}</div>
        <div class="item-meta">${detalhe}</div>
        ${acoes}
      </div>
    `;
    card.querySelectorAll('.btn-concluir').forEach((btn) => {
      btn.addEventListener('click', async () => {
        await concluirItem(btn.getAttribute('data-id'));
        carregarVisaoMetodo();
      });
    });
    lista.appendChild(card);
  });
  const soltas = ordem.sem_bloco || [];
  if (soltas.length > 0) {
    const div = document.createElement('div');
    div.className = 'item-card';
    div.innerHTML = `
      <div class="item-info">
        <div class="item-titulo">Sem bloco na rotina ou urgentes</div>
        ${soltas.map((a) => `<div class="item-meta"><span class="tag-contexto">${escaparHtml(a.contexto)}</span><span>${escaparHtml(a.titulo)}</span></div>`).join('')}
      </div>
    `;
    lista.appendChild(div);
  }
}

async function atualizarContagemContextos() {
  try {
    const res = await api('/gtd/contextos');
    const contagem = res.contextos || {};
    let total = 0;
    Object.values(contagem).forEach((n) => { total += n; });
    document.querySelectorAll('#filtro-contextos .chip').forEach((chip) => {
      const ctx = chip.getAttribute('data-ctx');
      const n = ctx === '@qualquer' ? total : (contagem[ctx] || 0);
      const nome = ctx === '@qualquer' ? 'Todos' : ctx;
      chip.textContent = `${nome} (${n})`;
    });
  } catch (err) {}
}

async function carregarRevisao() {
  const lista = document.getElementById('lista-revisao');
  try {
    const res = await api('/gtd/revisao');
    lista.innerHTML = '';
    const resumo = document.createElement('p');
    resumo.className = 'ajuda-texto';
    resumo.textContent = res.resumo || '';
    lista.appendChild(resumo);
    const grupos = [
      ['Projetos sem proxima acao', (res.projetos_sem_proxima_acao || []).map((p) => p.nome)],
      ['Parados no inbox ha mais de 2 dias', (res.itens_parados_inbox || []).map((i) => i.titulo)],
      ['Aguardando terceiros', (res.itens_aguardando || []).map((i) => i.titulo)],
      ['Algum dia / talvez', (res.itens_algum_dia || []).map((i) => i.titulo)]
    ];
    grupos.forEach(([titulo, nomes]) => {
      if (nomes.length === 0) return;
      const div = document.createElement('div');
      div.className = 'item-card';
      div.innerHTML = `
        <div class="item-info">
          <div class="item-titulo">${escaparHtml(titulo)} (${nomes.length})</div>
          ${nomes.slice(0, 10).map((n) => `<div class="item-meta"><span>${escaparHtml(n)}</span></div>`).join('')}
        </div>
      `;
      lista.appendChild(div);
    });
  } catch (err) {}
}

// -------------------------------------------------------------
// Timer Pomodoro Integrado (#45)
// -------------------------------------------------------------
function configurarEventosPomodoro() {
  document.getElementById('btn-pomo-start').addEventListener('click', async () => {
    try {
      // Pausado: retoma de onde parou. Senao inicia com a duracao dos ajustes.
      const acao = (estado.pomodoro && estado.pomodoro.ativo && estado.pomodoro.pausado) ? 'retomar' : 'iniciar';
      const res = await api(`/gtd/pomodoro/${acao}`, 'POST', {});
      if (res.ok === false) {
        mostrarToast(res.erro || 'Pomodoro indisponivel');
        return;
      }
      atualizarDisplayPomodoro(res);
      iniciarContadorLocal(res.segundos_restantes || 0);
    } catch (err) {}
  });

  document.getElementById('btn-pomo-pause').addEventListener('click', async () => {
    try {
      const res = await api('/gtd/pomodoro/pausar', 'POST');
      pararContadorLocal();
      atualizarDisplayPomodoro(res);
    } catch (err) {}
  });

  document.getElementById('btn-pomo-stop').addEventListener('click', async () => {
    try {
      const res = await api('/gtd/pomodoro/parar', 'POST');
      pararContadorLocal();
      atualizarDisplayPomodoro(res);
    } catch (err) {}
  });
}

async function sincronizarEstadoPomodoro() {
  try {
    const res = await api('/gtd/pomodoro/estado');
    atualizarDisplayPomodoro(res);
    if (res.ativo && !res.pausado && res.segundos_restantes > 0) {
      iniciarContadorLocal(res.segundos_restantes);
    }
  } catch (err) {}
}

function iniciarContadorLocal(segundos) {
  pararContadorLocal();
  let rest = segundos;
  estado.pomodoroTimer = setInterval(() => {
    rest = Math.max(0, rest - 1);
    const m = Math.floor(rest / 60);
    const s = rest % 60;
    document.getElementById('pomo-tempo').textContent = `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
    if (rest <= 0) {
      pararContadorLocal();
      api('/gtd/pomodoro/concluir', 'POST').then((res) => {
        mostrarToast('Sessao Pomodoro concluida!');
        sincronizarEstadoPomodoro();
      }).catch(() => {});
    }
  }, 1000);
}

function pararContadorLocal() {
  if (estado.pomodoroTimer) {
    clearInterval(estado.pomodoroTimer);
    estado.pomodoroTimer = null;
  }
}

function atualizarDisplayPomodoro(res) {
  estado.pomodoro = res;
  document.getElementById('pomo-tempo').textContent = res.tempo_formatado || '25:00';
  document.getElementById('pomo-modo-label').textContent = res.modo === 'foco' ? 'Foco' : 'Descanso';
  document.getElementById('pomo-ciclos').textContent = `${res.ciclos_concluidos || 0} ciclos`;
}

// -------------------------------------------------------------
// Wizard Passo a Passo (#47)
// -------------------------------------------------------------
function configurarEventosWizard() {
  document.getElementById('btn-pular-wizard').addEventListener('click', fecharWizard);
  document.getElementById('btn-wizard-avancar-1').addEventListener('click', () => mudarPassoWizard(2));
  document.getElementById('btn-wizard-voltar-2').addEventListener('click', () => mudarPassoWizard(1));
  document.getElementById('btn-wizard-avancar-2').addEventListener('click', () => mudarPassoWizard(3));
  document.getElementById('btn-wizard-voltar-3').addEventListener('click', () => mudarPassoWizard(2));
  document.getElementById('btn-wizard-avancar-3').addEventListener('click', () => mudarPassoWizard(4));
  document.getElementById('btn-wizard-voltar-4').addEventListener('click', () => mudarPassoWizard(3));
  document.getElementById('btn-wizard-concluir').addEventListener('click', concluirWizard);
}

function abrirWizard() {
  estado.passoWizard = 1;
  preencherWizardOpcoes();
  mudarPassoWizard(1);
  document.getElementById('modal-wizard').classList.remove('oculto');
}

// Passo 4 do assistente: integracoes e agentes vindos do servidor, ja com o que cada um faz.
function preencherWizardOpcoes() {
  const completa = estado.configCompleta || {};
  const cfg = completa.config || {};
  if (cfg.metodo_ativo) document.getElementById('wizard-metodo').value = cfg.metodo_ativo;
  if (cfg.tema) document.getElementById('wizard-tema').value = cfg.tema;
  if (cfg.paleta) document.getElementById('wizard-paleta').value = cfg.paleta;

  const listaInt = document.getElementById('wizard-lista-integracoes');
  listaInt.innerHTML = '';
  const integracoes = completa.integracoes || {};
  Object.keys(integracoes).forEach((chave) => {
    const it = integracoes[chave];
    listaInt.appendChild(criarLinhaToggle({
      titulo: chave.toUpperCase(),
      descricao: it.descricao,
      classe: 'chk-wizard-integracao',
      atributo: 'data-chave',
      valor: chave,
      marcado: it.ativo
    }));
  });

  const listaAg = document.getElementById('wizard-lista-agentes');
  listaAg.innerHTML = '';
  (completa.agentes || []).forEach((ag) => {
    listaAg.appendChild(criarLinhaToggle({
      titulo: ag.nome,
      descricao: ag.descricao,
      classe: 'chk-wizard-agente',
      atributo: 'data-id',
      valor: ag.id,
      marcado: ag.ativo
    }));
  });
}

function fecharWizard() {
  document.getElementById('modal-wizard').classList.add('oculto');
  api('/gtd/config', 'PUT', { wizard_concluido: true }).catch(() => {});
}

function mudarPassoWizard(passo) {
  estado.passoWizard = passo;
  document.querySelectorAll('.wizard-passo').forEach((p, idx) => {
    p.classList.toggle('ativo', idx + 1 === passo);
  });
  document.querySelectorAll('.wizard-ponto').forEach((pt, idx) => {
    pt.classList.toggle('ativo', idx + 1 === passo);
  });
}

async function concluirWizard() {
  const metodo = document.getElementById('wizard-metodo').value;
  const canal = document.getElementById('wizard-canal').value;
  const tema = document.getElementById('wizard-tema').value;
  const paleta = document.getElementById('wizard-paleta').value;

  estado.metodoAtivo = metodo;
  estado.tema = tema;
  estado.paleta = paleta;
  aplicarTemaEPaleta();

  const integracoes = {};
  document.querySelectorAll('.chk-wizard-integracao').forEach((chk) => {
    integracoes[chk.getAttribute('data-chave')] = chk.checked;
  });
  const agentes = {};
  document.querySelectorAll('.chk-wizard-agente').forEach((chk) => {
    agentes[chk.getAttribute('data-id')] = chk.checked;
  });
  // O canal escolhido passa a receber todos os eventos; a matriz fina fica em Ajustes.
  const eventosNotificacao = {};
  ((estado.configCompleta || {}).eventos || []).forEach((ev) => {
    eventosNotificacao[ev] = [canal];
  });

  try {
    await api('/gtd/config', 'PUT', {
      metodo_ativo: metodo,
      tema: tema,
      paleta: paleta,
      canais_ativos: [canal],
      eventos_notificacao: eventosNotificacao,
      integracoes: integracoes,
      agentes: agentes,
      wizard_concluido: true
    });
    mostrarToast('Assistente inicial concluido!');
    fecharWizard();
    await carregarConfiguracoesServidor();
    carregarVisaoMetodo();
  } catch (err) {
    fecharWizard();
  }
}

// -------------------------------------------------------------
// Inbox, Contextos e Leituras
// -------------------------------------------------------------
async function carregarInbox() {
  try {
    const [res, projRes] = await Promise.all([
      api('/gtd/itens?estado=inbox'),
      api('/gtd/projetos?estado=ativo').catch(() => ({ projetos: [] }))
    ]);
    estado.projetosAtivos = projRes.projetos || [];
    const itens = res.itens || [];
    document.getElementById('badge-inbox-total').textContent = itens.length;

    const lista = document.getElementById('lista-inbox');
    lista.innerHTML = '';

    if (itens.length === 0) {
      lista.innerHTML = '<p class="ajuda-texto">Caixa de entrada limpa. Nada para processar agora.</p>';
      return;
    }

    itens.forEach((it) => {
      const card = document.createElement('div');
      card.className = 'item-card';
      const sug = (it.metadados && it.metadados.sugestao_organizacao) || null;
      const sugHtml = sug
        ? `<div class="item-meta"><span>Sugestao (${escaparHtml(sug.metodo_nome || sug.metodo || 'GTD')}): ${escaparHtml(sug.resumo || '')}</span></div>`
        : '';
      card.innerHTML = `
        <div class="item-info">
          <div class="item-titulo">${escaparHtml(it.titulo)}</div>
          <div class="item-meta">
            <span class="tag-contexto">${escaparHtml(it.contexto)}</span>
            ${it.prazo ? `<span class="tag-prazo">Prazo: ${escaparHtml(it.prazo)}</span>` : ''}
            ${it.nota ? `<span>${escaparHtml(it.nota)}</span>` : ''}
          </div>
          ${sugHtml}
        </div>
        <div class="item-botoes">
          ${sug ? `<button class="btn-primario btn-aceitar-sug" data-id="${escaparHtml(it.id)}">Aceitar</button>` : ''}
          <button class="btn-secundario btn-processar" data-id="${escaparHtml(it.id)}">Esclarecer</button>
        </div>
      `;
      const btnAceitar = card.querySelector('.btn-aceitar-sug');
      if (btnAceitar) {
        btnAceitar.addEventListener('click', () => aceitarSugestaoRapida(it.id));
      }
      card.querySelector('.btn-processar').addEventListener('click', () => abrirModalProcessar(it));
      lista.appendChild(card);
    });
  } catch (err) {}
}

async function aceitarSugestaoRapida(itemId) {
  try {
    const res = await api('/gtd/organizar', 'POST', {
      item_id: itemId,
      aplicar: true,
      aceitar_sugestao: true
    });
    if (res.ok) {
      mostrarToast('Organizado automaticamente');
      carregarInbox();
    } else {
      mostrarToast(res.erro || 'Nao foi possivel organizar');
    }
  } catch (err) {}
}

async function executarCaptura() {
  const input = document.getElementById('input-captura');
  const selectCtx = document.getElementById('select-contexto-captura');
  const texto = input.value.trim();
  if (!texto) {
    mostrarToast('Digite ou fale algo para capturar');
    return;
  }

  try {
    const res = await api('/gtd/capturar/voz', 'POST', {
      texto: texto,
      contexto: selectCtx.value
    });
    input.value = '';
    const sug = res.sugestao;
    mostrarToast(sug ? `Capturado (${sug.contexto} -> ${sug.coluna_titulo})` : 'Capturado no Inbox');
    carregarInbox();
  } catch (err) {}
}

// -------------------------------------------------------------
// Captura por Voz e por Foto / OCR de Listas (#50)
// -------------------------------------------------------------
function alternarCapturaVoz() {
  const statusEl = document.getElementById('status-captura-voz');
  const labelBtn = document.getElementById('label-btn-voz');
  const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;

  if (!SpeechRec) {
    const fraseManual = prompt('Reconhecimento de voz do navegador indisponivel. Digite a frase falada (ex: Anota: comprar caderno):');
    if (fraseManual && fraseManual.trim()) {
      document.getElementById('input-captura').value = fraseManual.trim();
      executarCaptura();
    }
    return;
  }

  if (estado.ouvindoVoz && estado.reconhecimentoVoz) {
    estado.reconhecimentoVoz.stop();
    return;
  }

  const rec = new SpeechRec();
  rec.lang = 'pt-BR';
  rec.interimResults = false;
  rec.maxAlternatives = 1;
  estado.reconhecimentoVoz = rec;
  estado.ouvindoVoz = true;

  labelBtn.textContent = 'Ouvindo...';
  statusEl.textContent = 'Fale a tarefa (ex: "Anota: comprar caderno", "tenho prova quinta")...';
  statusEl.classList.remove('oculto');

  rec.onresult = async (ev) => {
    const transcrito = (ev.results[0] && ev.results[0][0] && ev.results[0][0].transcript) || '';
    if (transcrito.trim()) {
      document.getElementById('input-captura').value = transcrito.trim();
      await executarCaptura();
    }
  };

  rec.onerror = () => {
    mostrarToast('Nao foi possivel ouvir o microfone');
  };

  rec.onend = () => {
    estado.ouvindoVoz = false;
    labelBtn.textContent = 'Voz';
    statusEl.classList.add('oculto');
  };

  rec.start();
}

function lerArquivoComoDataUrl(arquivo) {
  return new Promise((resolve, reject) => {
    const leitor = new FileReader();
    leitor.onload = () => resolve(String(leitor.result || ''));
    leitor.onerror = () => reject(new Error('Falha ao ler imagem'));
    leitor.readAsDataURL(arquivo);
  });
}

async function tratarUploadFotoOcr(ev) {
  const arq = ev.target.files && ev.target.files[0];
  ev.target.value = '';
  if (!arq) return;

  try {
    mostrarToast('Lendo lista da foto com OCR...');
    const dataUrl = await lerArquivoComoDataUrl(arq);
    const res = await api('/gtd/capturar/ocr', 'POST', {
      imagem_base64: dataUrl
    });
    if (!res.ok) {
      mostrarToast(res.aviso || res.erro || 'OCR nao configurado');
      return;
    }
    estado.loteOcrPendente = res;
    renderizarPreviaOcr(res);
  } catch (err) {}
}

function renderizarPreviaOcr(lote) {
  const card = document.getElementById('card-confirmacao-ocr');
  const lista = document.getElementById('lista-previa-ocr');
  const badge = document.getElementById('badge-ocr-total');
  const aviso = document.getElementById('texto-aviso-ocr');

  const itens = (lote && lote.itens) || [];
  if (itens.length === 0) {
    card.classList.add('oculto');
    mostrarToast((lote && lote.aviso) || 'Nenhum item encontrado na foto');
    return;
  }

  badge.textContent = itens.length;
  aviso.textContent = `Revise os ${itens.length} item(ns) lidos por OCR (${lote.provedor || 'local'}) e confirme para salvar no inbox.`;
  lista.innerHTML = '';

  const contextos = ['@qualquer', '@faculdade', '@casa', '@trabalho', '@academia', '@leitura', '@estudo'];

  itens.forEach((it, idx) => {
    const row = document.createElement('div');
    row.className = 'item-card ocr-item-previa';
    row.setAttribute('data-idx', String(idx));
    const optsCtx = contextos.map((c) => (
      `<option value="${escaparHtml(c)}" ${c === it.contexto ? 'selected' : ''}>${escaparHtml(c)}</option>`
    )).join('');

    row.innerHTML = `
      <div class="item-info">
        <div class="linha-controles">
          <input type="checkbox" class="chk-ocr-item" ${it.selecionado !== false ? 'checked' : ''} style="width: auto;">
          <input type="text" class="input-ocr-titulo" value="${escaparHtml(it.titulo)}" aria-label="Titulo do item">
        </div>
        <div class="linha-controles" style="margin-top: 6px;">
          <select class="select-padrao sel-ocr-contexto" aria-label="Contexto sugerido">${optsCtx}</select>
          <input type="date" class="input-ocr-prazo" value="${escaparHtml(it.prazo || '')}" aria-label="Prazo sugerido">
        </div>
        <div class="item-meta" style="margin-top: 4px;">
          <span>Metodo (${escaparHtml(it.metodo)}): ${escaparHtml(it.coluna_titulo)}</span>
          ${it.projeto_nome ? `<span>Projeto: ${escaparHtml(it.projeto_nome)}</span>` : ''}
        </div>
      </div>
    `;
    lista.appendChild(row);
  });

  card.classList.remove('oculto');
}

async function confirmarPreviaOcr() {
  if (!estado.loteOcrPendente) return;
  const originais = estado.loteOcrPendente.itens || [];
  const itensEditados = [];

  document.querySelectorAll('#lista-previa-ocr .ocr-item-previa').forEach((row) => {
    const idx = parseInt(row.getAttribute('data-idx'), 10);
    const base = originais[idx] || {};
    const selecionado = row.querySelector('.chk-ocr-item').checked;
    const titulo = row.querySelector('.input-ocr-titulo').value.trim();
    const contexto = row.querySelector('.sel-ocr-contexto').value;
    const prazo = row.querySelector('.input-ocr-prazo').value || null;
    if (selecionado && titulo) {
      itensEditados.push({
        ...base,
        selecionado: true,
        titulo: titulo,
        contexto: contexto,
        prazo: prazo
      });
    }
  });

  const aplicarOrg = document.getElementById('chk-ocr-aplicar-org').checked;
  try {
    const res = await api('/gtd/capturar/ocr/confirmar', 'POST', {
      lote_id: estado.loteOcrPendente.lote_id,
      itens: itensEditados,
      aplicar_organizacao: aplicarOrg
    });
    estado.loteOcrPendente = null;
    document.getElementById('card-confirmacao-ocr').classList.add('oculto');
    mostrarToast(res.mensagem || `${res.total_salvos || 0} item(ns) salvos`);
    carregarInbox();
  } catch (err) {}
}

async function cancelarPreviaOcr() {
  const loteId = estado.loteOcrPendente ? estado.loteOcrPendente.lote_id : null;
  estado.loteOcrPendente = null;
  document.getElementById('card-confirmacao-ocr').classList.add('oculto');
  if (loteId) {
    api('/gtd/capturar/ocr/cancelar', 'POST', { lote_id: loteId }).catch(() => {});
  }
  mostrarToast('Lista da foto descartada');
}

async function carregarContextos() {
  atualizarContagemContextos();
  try {
    let url = '/gtd/itens?estado=proxima';
    if (estado.contextoSelecionado && estado.contextoSelecionado !== '@qualquer') {
      url += `&contexto=${encodeURIComponent(estado.contextoSelecionado)}`;
    }
    const res = await api(url);
    const itens = res.itens || [];

    const lista = document.getElementById('lista-contextos');
    lista.innerHTML = '';
    if (itens.length === 0) {
      lista.innerHTML = `<p class="ajuda-texto">Nenhuma acao pendente em ${estado.contextoSelecionado}.</p>`;
      return;
    }

    itens.forEach((it) => {
      const div = document.createElement('div');
      div.className = 'item-card';
      div.innerHTML = `
        <div class="item-info">
          <div class="item-titulo">${escaparHtml(it.titulo)}</div>
          <div class="item-meta">
            <span class="tag-contexto">${escaparHtml(it.contexto)}</span>
            ${it.prazo ? `<span class="tag-prazo">Prazo: ${it.prazo}</span>` : ''}
          </div>
        </div>
        <div class="item-botoes">
          <button class="btn-secundario btn-concluir" data-id="${it.id}">Feito</button>
        </div>
      `;
      div.querySelector('.btn-concluir').addEventListener('click', async () => {
        await concluirItem(it.id);
        carregarContextos();
      });
      lista.appendChild(div);
    });
  } catch (err) {}
}

async function carregarLeituras() {
  try {
    const filtro = estado.filtroEstadoLeitura;
    const res = await api(filtro ? `/gtd/leituras?estado=${encodeURIComponent(filtro)}` : '/gtd/leituras');
    const leituras = res.leituras || [];

    const lista = document.getElementById('lista-leituras');
    lista.innerHTML = '';
    if (leituras.length === 0) {
      lista.innerHTML = '<p class="ajuda-texto">Fila de leitura vazia.</p>';
      return;
    }

    leituras.forEach((l) => {
      const div = document.createElement('div');
      div.className = 'item-card';
      const pct = l.paginas_total > 0 ? Math.round((l.paginas_lidas / l.paginas_total) * 100) : 0;
      div.innerHTML = `
        <div class="item-info">
          <div class="item-titulo">${escaparHtml(l.titulo)}</div>
          <div class="item-meta">
            <span class="tag-contexto">${escaparHtml(l.tipo)}</span>
            <span>${escaparHtml(ROTULOS_ESTADO_LEITURA[l.estado] || l.estado)}</span>
            <span>${l.paginas_lidas} / ${l.paginas_total || '?'} pag (${pct}%)</span>
            ${l.autor ? `<span>por ${escaparHtml(l.autor)}</span>` : ''}
          </div>
        </div>
        <div class="item-botoes">
          <select class="select-padrao select-estado-leitura" aria-label="Estado da leitura">
            <option value="quero_ler">Quero ler</option>
            <option value="lendo">Lendo</option>
            <option value="lido">Lido</option>
          </select>
          <button class="btn-secundario btn-add-pag">+ Lidas</button>
          <button class="btn-secundario btn-remover-leitura">Remover</button>
        </div>
      `;
      const seletor = div.querySelector('.select-estado-leitura');
      seletor.value = l.estado;
      seletor.addEventListener('change', () => mudarEstadoLeitura(l.id, seletor.value));
      div.querySelector('.btn-add-pag').addEventListener('click', () => registrarPaginasItem(l.id));
      div.querySelector('.btn-remover-leitura').addEventListener('click', () => removerLeitura(l.id));
      lista.appendChild(div);
    });
  } catch (err) {}
}

async function registrarPaginasItem(id) {
  const pagStr = prompt('Quantas paginas voce leu agora?');
  if (!pagStr) return;
  const pag = parseInt(pagStr, 10);
  if (!pag || pag <= 0) return;

  try {
    await api(`/gtd/leituras/${id}/progresso`, 'POST', { paginas: pag });
    mostrarToast(`Registradas ${pag} paginas`);
    carregarLeituras();
  } catch (err) {}
}

const ROTULOS_ESTADO_LEITURA = { quero_ler: 'Quero ler', lendo: 'Lendo', lido: 'Lido' };

function textoLeituraDoDia(leit) {
  const partes = [];
  if (leit.livro_atual) {
    partes.push(`Lendo agora: ${leit.livro_atual.titulo}.`);
  }
  const fila = leit.fila_quero_ler || [];
  if (fila.length > 0) {
    partes.push(`Proximo da fila: ${fila[0].titulo}.`);
  }
  if (leit.meta_atingida) {
    partes.push('Meta de hoje cumprida.');
  } else if (typeof leit.faltam_paginas === 'number') {
    partes.push(`Faltam ${leit.faltam_paginas} paginas para a meta.`);
  }
  return partes.join(' ');
}

async function mudarEstadoLeitura(id, novoEstado) {
  try {
    const res = await api(`/gtd/leituras/${encodeURIComponent(id)}/estado`, 'POST', { estado: novoEstado });
    if (!res.ok) {
      mostrarToast(res.erro || 'Nao foi possivel mudar o estado');
    } else {
      mostrarToast(`Marcado como ${ROTULOS_ESTADO_LEITURA[novoEstado] || novoEstado}`);
    }
    carregarLeituras();
  } catch (err) {}
}

async function removerLeitura(id) {
  if (!confirm('Remover esta leitura da lista?')) return;
  try {
    const res = await api(`/gtd/leituras/${encodeURIComponent(id)}`, 'DELETE');
    mostrarToast(res.ok ? 'Leitura removida' : (res.erro || 'Nao foi possivel remover'));
    carregarLeituras();
  } catch (err) {}
}

async function executarImportarArtigos() {
  const termoInput = document.getElementById('input-termo-artigos');
  const fonte = document.getElementById('select-fonte-artigos').value;
  const termo = termoInput.value.trim();
  if (!termo) {
    mostrarToast('Informe o tema dos artigos');
    return;
  }
  try {
    const res = await api('/gtd/leituras/importar-artigos', 'POST', { termo, fonte, limite: 5 });
    if (!res.ok) {
      mostrarToast(res.erro || 'Nao foi possivel buscar artigos');
      return;
    }
    termoInput.value = '';
    mostrarToast(res.total > 0 ? `${res.total} artigo(s) em Quero ler` : 'Nenhum artigo novo encontrado');
    carregarLeituras();
  } catch (err) {}
}

async function executarAdicionarLeitura() {
  const titInput = document.getElementById('input-titulo-livro');
  const autInput = document.getElementById('input-autor-livro');
  const pagInput = document.getElementById('input-total-paginas');
  const tipoSelect = document.getElementById('select-tipo-leitura');

  const titulo = titInput.value.trim();
  if (!titulo) {
    mostrarToast('Informe o titulo');
    return;
  }

  try {
    await api('/gtd/leituras', 'POST', {
      titulo: titulo,
      autor: autInput.value.trim(),
      paginas_total: parseInt(pagInput.value, 10) || 0,
      tipo: tipoSelect.value,
      estado: 'quero_ler'
    });
    titInput.value = '';
    autInput.value = '';
    pagInput.value = '';
    mostrarToast('Adicionado a fila de leitura');
    carregarLeituras();
  } catch (err) {}
}

async function executarSomarLeituraHoje() {
  const input = document.getElementById('input-paginas-hoje');
  const paginas = parseInt(input.value, 10);
  if (!paginas || paginas <= 0) {
    mostrarToast('Informe o numero de paginas lidas');
    return;
  }

  try {
    const leiturasRes = await api('/gtd/leituras?estado=lendo');
    const leituras = leiturasRes.leituras || [];
    if (leituras.length > 0) {
      await api(`/gtd/leituras/${leituras[0].id}/progresso`, 'POST', { paginas });
    } else {
      const qlRes = await api('/gtd/leituras?estado=quero_ler');
      const ql = qlRes.leituras || [];
      if (ql.length > 0) {
        await api(`/gtd/leituras/${ql[0].id}/progresso`, 'POST', { paginas });
      } else {
        const nova = await api('/gtd/leituras', 'POST', { titulo: 'Leitura Geral', estado: 'lendo' });
        await api(`/gtd/leituras/${nova.leitura.id}/progresso`, 'POST', { paginas });
      }
    }
    input.value = '';
    mostrarToast(`Registradas ${paginas} paginas`);
    carregarVisaoMetodo();
  } catch (err) {}
}

async function concluirItem(id) {
  try {
    await api('/gtd/processar', 'POST', {
      item_id: id,
      novo_estado: 'feito'
    });
    mostrarToast('Acao concluida');
    carregarAbaAtual();
  } catch (err) {}
}

async function dispararSincronizacao() {
  mostrarToast('Sincronizando...');
  try {
    const res = await api('/gtd/sincronizar', 'POST', {});
    mostrarToast(resumirSincronizacao(res));
    carregarAbaAtual();
  } catch (err) {}
}

function resumirSincronizacao(res) {
  const partes = [];
  ['notion', 'github', 'nextor'].forEach((fonte) => {
    const r = (res || {})[fonte];
    if (!r || r.status === 'desligado') return;
    if (r.status !== 'ok') {
      partes.push(`${fonte}: falhou`);
      return;
    }
    const total = fonte === 'notion'
      ? (r.sincronizados || 0)
      : (r.novas_tarefas || r.novas || 0) + (r.atualizadas_local || 0) + (r.atualizadas_remoto || 0);
    partes.push(`${fonte}: ${total}`);
  });
  return partes.length ? `Sincronizado (${partes.join(', ')})` : 'Nenhuma integracao ativa';
}

// -------------------------------------------------------------
// Modal de Processar
// -------------------------------------------------------------
function abrirModalProcessar(item) {
  estado.itemSendoProcessado = item;
  document.getElementById('modal-item-titulo').textContent = item.titulo;
  document.getElementById('form-ajuste-acao').classList.add('oculto');

  const sug = (item.metadados && item.metadados.sugestao_organizacao) || null;
  const blocoSug = document.getElementById('bloco-sugestao-modal');
  const txtSug = document.getElementById('modal-sugestao-texto');
  if (sug && blocoSug && txtSug) {
    txtSug.textContent = `Sugestao (${sug.metodo_nome || sug.metodo || 'GTD'}): ${sug.resumo || ''}`;
    blocoSug.classList.remove('oculto');
  } else if (blocoSug) {
    blocoSug.classList.add('oculto');
  }

  document.getElementById('modal-select-contexto').value = (sug && sug.contexto) || item.contexto || '@qualquer';
  document.getElementById('modal-input-prazo').value = (sug && sug.prazo) || item.prazo || '';

  const selProj = document.getElementById('modal-select-projeto');
  if (selProj) {
    selProj.innerHTML = '<option value="">Sem projeto</option>';
    (estado.projetosAtivos || []).forEach((p) => {
      const opt = document.createElement('option');
      opt.value = p.id;
      opt.textContent = p.nome;
      selProj.appendChild(opt);
    });
    selProj.value = (sug && sug.projeto_id) || item.projeto_id || '';
  }

  document.getElementById('modal-processar').classList.remove('oculto');
}

async function aceitarSugestaoNoModal() {
  if (!estado.itemSendoProcessado) return;
  const id = estado.itemSendoProcessado.id;
  fecharModalProcessar();
  await aceitarSugestaoRapida(id);
}

function fecharModalProcessar() {
  estado.itemSendoProcessado = null;
  document.getElementById('modal-processar').classList.add('oculto');
}

async function tratarEscolhaProcessamento(destino) {
  if (!estado.itemSendoProcessado) return;
  const id = estado.itemSendoProcessado.id;

  if (destino === 'proxima') {
    document.getElementById('form-ajuste-acao').classList.remove('oculto');
    return;
  }

  try {
    await api('/gtd/processar', 'POST', {
      item_id: id,
      novo_estado: destino
    });
    fecharModalProcessar();
    mostrarToast(`Item movido para ${destino}`);
    carregarInbox();
  } catch (err) {}
}

async function confirmarAcaoComAjustes() {
  if (!estado.itemSendoProcessado) return;
  const id = estado.itemSendoProcessado.id;
  const ctx = document.getElementById('modal-select-contexto').value;
  const prazo = document.getElementById('modal-input-prazo').value;
  const selProj = document.getElementById('modal-select-projeto');
  const projetoId = selProj ? (selProj.value || null) : null;

  try {
    await api('/gtd/processar', 'POST', {
      item_id: id,
      novo_estado: 'proxima',
      novo_contexto: ctx,
      prazo: prazo || null,
      projeto_id: projetoId
    });
    fecharModalProcessar();
    mostrarToast('Movido para Proximas Acoes');
    carregarInbox();
  } catch (err) {}
}

// Utilitarios
function mostrarToast(mensagem) {
  const toast = document.getElementById('toast');
  if (!toast) return;
  toast.textContent = mensagem;
  toast.classList.remove('oculto');
  setTimeout(() => {
    toast.classList.add('oculto');
  }, 2400);
}

function escaparHtml(str) {
  if (!str) return '';
  return String(str)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#039;');
}
