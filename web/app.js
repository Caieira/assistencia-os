'use strict';
const $=s=>document.querySelector(s);
const fOS=$('#vOS'), fLoja=$('#vLoja'), campoAut=fOS.elements.autorizado;
const LIMITE_VALOR=9999999999, LIMITE_ITENS=200;
const CAMPOS={cliente:'Cliente',telefone:'Telefone',categoria:'Categoria',equipamento:'Equipamento',atendente:'Atendente',tecnico:'Técnico',entregue:'Entregue por',
  senha:'Senha do S.O',pecas:'Peças',relato:'Relato',tampaSup:'Tampa superior',tampaInf:'Tampa inferior',teclado:'Base teclado',tela:'Tela',
  prazo:'Prazo de entrega',autorizado:'Valor autorizado',status:'Status',interno:'Detalhes internos',prioridade:'Prioridade',expresso:'Balcão expresso',reentrada:'Re-entrada',garantia:'Garantia',anterior:'OS anterior',motivo:'Motivo do cancelamento'};
const MARCAS=['prioridade','expresso','reentrada','garantia']; // caixas de marcar da ficha: true ou false
// "Sem técnico" não é gravado: é a OS em andamento que ainda não tem técnico
const SITUACOES={sem_tecnico:'Sem técnico',andamento:'Em andamento',aprovacao:'Aguardando aprovação',pecas:'Aguardando peças',
  retirada:'Aguardando retirada',concluido:'Concluído',cancelado:'Cancelado'};
const PRAZO_CORRE=['andamento','pecas']; // só nestas o prazo de entrega pode vencer; esperando aprovação, não
const CATEGORIAS={notebook:'Notebook',computador:'Computador',notebook_gamer:'Notebook gamer',computador_gamer:'Computador gamer',all_in_one:'All in One',mini_pc:'Mini PC'};
// categoria junto do equipamento, sem repetir quando já foi escrita nele ("NOTEBOOK DELL")
const equipamento=o=>{
  const c=CATEGORIAS[o.categoria]||'', e=o.equipamento||'';
  return (c&&!(e.toLowerCase().replace(/-/g,' ')+' ').startsWith(c.toLowerCase()+' ')?c+' '+e:e).toUpperCase();
};
const FINAIS=['concluido','cancelado'];
const situacao=o=>o.status==='andamento'&&!o.tecnico?'sem_tecnico':o.status;

// ---------- texto, datas e dinheiro ----------
const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const data=s=>s?String(s).split('-').reverse().join('/'):'';
const hoje=()=>new Date(Date.now()-new Date().getTimezoneOffset()*6e4).toISOString().slice(0,10);
// dias do calendário entre um dia e hoje, e um dia somado de tantos outros
const diasDesde=d=>d?Math.round((Date.parse(hoje())-Date.parse(String(d).slice(0,10)))/864e5):0;
const somaDias=(d,n)=>new Date(Date.parse(d)+n*864e5).toISOString().slice(0,10);
const haDias=d=>{const n=diasDesde(d);return n<1?'hoje':n===1?'ontem':`há ${n} dias`};
const maiuscula=t=>t.charAt(0).toUpperCase()+t.slice(1);
// 90 dias depois da entrega: é o prazo que a loja consulta quando a máquina volta. Só conta, não marca garantia sozinho
const DIAS_GARANTIA=90;
function noventaDias(saida){
  const fim=somaDias(saida,DIAS_GARANTIA), dentro=hoje()<=fim;
  return {dentro,texto:dentro?`${DIAS_GARANTIA} dias até ${data(fim)}`:`os ${DIAS_GARANTIA} dias acabaram em ${data(fim)}`};
}
// Lê UM valor bem escrito e devolve centavos inteiros; vazio = 0; null = não dá para entender.
// Regras no CONTRATO.md, iguais às do servidor. Nunca adivinha: "100+50" e "1.250.50" são inválidos.
function leValor(v){
  const t=String(v??'').replace(/\s/g,' ').replace(/[\u2212\u2013\u2014]/g,'-').trim();
  if(!t)return 0;
  const m=/^(-?) *(?:r\$\.?)? *(-?) *([0-9.,]+) *(?:reais)?$/i.exec(t);
  if(!m||(m[1]&&m[2]))return null;
  const n=m[3];
  let partes; // grupo de milhar nunca começa com zero: 0.125 é decimal
  if(/^[1-9]\d{0,2}(\.\d{3})+(,\d*)?$/.test(n))partes=n.replace(/\./g,'').split(',');
  else if(/^[1-9]\d{0,2}(,\d{3})+\.\d*$/.test(n)||/^[1-9]\d{0,2}(,\d{3}){2,}$/.test(n))partes=n.replace(/,/g,'').split('.');
  else if(/^(\d+([.,]\d*)?|[.,]\d+)$/.test(n))partes=n.split(/[.,]/);
  else return null;
  const [inteiro,fracao='']=partes;
  const c=BigInt(inteiro||'0')*100n+BigInt((fracao+'00').slice(0,2))+(fracao[2]>='5'?1n:0n);
  if(c>BigInt(LIMITE_VALOR))return null;
  return Number(m[1]||m[2]?-c:c);
}
const lerCentavos=v=>leValor(v)??0;
// forma única em que os valores são mostrados, enviados e comparados; o que não dá para entender fica como está
function arruma(v){
  const t=String(v??'').trim(), c=leValor(t);
  return !t||c===null?t:formata(c);
}
// ano digitado com 2 algarismos (0027) é 2027
const arrumaPrazo=v=>String(v??'').replace(/^00(?=\d\d-)/,'20');
function formata(centavos){
  const a=Math.abs(centavos);
  return (centavos<0?'-':'')+String(Math.floor(a/100)).replace(/\B(?=(\d{3})+(?!\d))/g,'.')+','+String(a%100).padStart(2,'0');
}
const brl=c=>(c<0?'-':'')+'R$\u00a0'+formata(Math.abs(c));
const dec=v=>formata(lerCentavos(v));
// ---------- telefone ----------
const campoTel=fOS.elements.telefone, DDD_LOJA='11', DDD=`(${DDD_LOJA}) `; // troque pelo DDD da sua cidade
const numeros=v=>String(v??'').replace(/\D/g,'');
// Escreve o telefone como (11) 91234-5678 e completa o DDD da loja. Só mexe quando não há dúvida:
// o que não reconhece fica exatamente como foi digitado.
function arrumaTel(v){
  const t=limpa('telefone',v), d=numeros(t);
  if(!/^[\d\s()+.-]+$/.test(t)||/^0[38]00/.test(d))return t;
  // o DDD já estava no campo e a pessoa digitou o número com DDD, com 0 ou com +55
  const m=new RegExp(`^(?:${DDD_LOJA})?(?:55)?0?([1-9]\\d9\\d{8})$`).exec(d)||/^0?([1-9]\d[2-5]\d{7})$/.exec(d)
    ||(t.includes('+')&&new RegExp(`^(?:${DDD_LOJA})?55([1-9]\\d[2-5]\\d{7})$`).exec(d));
  const n=m?m[1]:/^(9\d{8}|[2-5]\d{7})$/.test(d)?DDD_LOJA+d:'';
  return n?`(${n.slice(0,2)}) ${n.slice(2,-4)}-${n.slice(-4)}`:t;
}
// '' = quantidade de números certa
function problemaTel(v){
  const d=numeros(limpa('telefone',v)), n=d.length;
  if(!limpa('telefone',v)||/^0[38]00\d{6,7}$/.test(d))return '';
  if(n===10&&d[2]>='6')return 'Telefone com 10 números, mas celular tem 11 com o DDD. Parece que falta um.';
  if(n===11&&d[2]!=='9')return 'Telefone com 11 números, mas fixo tem 10 com o DDD. Parece que sobra um.';
  return n===10||n===11?'':`Telefone com ${n} número${n===1?'':'s'}. O certo, com o DDD, é 11 (celular) ou 10 (fixo).`;
}
// endereço que abre a conversa no aplicativo do WhatsApp (o normal ou o Beta), sem passar pelo navegador.
// '' = não dá para ter certeza do número
function linkZap(v){
  const m=/^\((\d\d)\) (\d{4,5})-(\d{4})$/.exec(arrumaTel(v));
  return m&&!problemaTel(m[0])?'whatsapp://send?phone=55'+m[1]+m[2]+m[3]:'';
}
const iconeZap='<svg viewBox="0 0 24 24" aria-hidden="true"><use href="#iZap"/></svg>';
function mostraZap(){
  const url=linkZap(campoTel.value), b=$('#bZap');
  if(url)b.href=url;else b.removeAttribute('href');
}
let indoZap=0; // abrir o aplicativo não é sair da página: não pergunta das alterações não salvas
addEventListener('click',e=>{if(e.target.closest?.('a.zap[href]'))indoZap=performance.now()+1500});
const mostraAvisoTel=()=>{$('#avisoTel').textContent=problemaTel(campoTel.value)};
campoTel.onfocus=()=>setTimeout(()=>{if(campoTel.value===DDD)campoTel.setSelectionRange(9,9)}); // continua depois do DDD
campoTel.onchange=()=>poeTel();
campoTel.onblur=mostraAvisoTel;
function poeTel(){const v=arrumaTel(campoTel.value);if(v)poeValor(campoTel,v)}

// código único, sem funções que só existem em HTTPS
function codigoUnico(){
  const n=crypto.getRandomValues(new Uint32Array(4));
  return Date.now().toString(36)+[...n].map(x=>x.toString(36).padStart(7,'0')).join('');
}

// ---------- avisos ----------
let relogioAviso;
let itensRemovidos=[]; // para o "Desfazer": [{tr,pos}], o último removido volta primeiro
function escondeAviso(){clearTimeout(relogioAviso);$('#aviso').hidden=true;itensRemovidos=[]}
function avisa(texto,tipo='info'){
  const a=$('#aviso');
  escondeAviso();
  $('#avisoTexto').textContent=texto;$('#bDesfazer').hidden=true;a.className=tipo;a.hidden=false;
  if(tipo!=='erro')relogioAviso=setTimeout(escondeAviso,6000);
}
$('#avisoFecha').onclick=escondeAviso;
function mostraMudou(texto){$('#mudou').textContent=texto||'';$('#mudou').hidden=!texto}

// ---------- servidor ----------
class ErroApi extends Error{
  constructor(mensagem,status=0,dados=null){super(mensagem);this.status=status;this.dados=dados}
}
async function api(caminho,{metodo='GET',json,corpo,cabecalhos={},prazo=20000}={}){
  const c=new AbortController(), relogio=setTimeout(()=>c.abort(),prazo);
  let r, texto;
  try{
    r=await fetch(caminho,{method:metodo,cache:'no-store',signal:c.signal,
      headers:{'X-Assistencia':'1',...(json===undefined?{}:{'Content-Type':'application/json'}),...cabecalhos},
      body:json===undefined?corpo:JSON.stringify(json)});
    texto=await r.text();
  }catch(e){
    $('#semConexao').hidden=false;
    throw new ErroApi('Sem conexão com o servidor.');
  }finally{clearTimeout(relogio)}
  $('#semConexao').hidden=true;
  let d=null;
  try{d=JSON.parse(texto)}catch(e){}
  if(r.status===401&&caminho!=='/api/entrar')mostraEntrar(true);
  if(!r.ok)throw new ErroApi(d?.erro||'O servidor respondeu com erro '+r.status+'.',r.status,d);
  if(!d||typeof d!=='object')throw new ErroApi('O servidor deu uma resposta que não entendi.',r.status);
  Object.defineProperty(d,'status_http',{value:r.status});
  return d;
}

// ---------- estado da tela ----------
let atual=null;            // última versão da OS aberta recebida do servidor; null = OS nova
let chave=codigoUnico();   // identifica o formulário novo: salvar de novo não duplica
let enviados=new Set();    // conteúdos já enviados deste formulário, para reconhecer uma gravação cuja resposta se perdeu
let sujoDados=false, sujoLoja=false;
let mudancas=0, mudancasFotos=0; // contam cada alteração, para saber se algo mudou durante uma espera
let edicao=0;              // muda a cada vez que o formulário é preenchido
let pedido=0, pedidoLista=0;
let ocupado=false;
let manual=false;          // valor autorizado digitado à mão
let telSozinho=false;      // o telefone na tela foi preenchido pelo programa, a partir do cliente
let abertaEm=-1e9;         // quando a OS apareceu na tela, para ignorar o 2º clique de um clique duplo
let folhaDe=null;          // de qual conteúdo é a folha montada em #print
let esperaCampo=false;     // há novidade de outro computador esperando a pessoa sair do campo
let fotos=[], removidas=[], preparando=0, preparo=Promise.resolve();
let revVista=null, listaVelha=true, limite=200, clientes=[], loja=null;
const SEM_FILTRO={situacao:'',atencao:'',ordem:'',de:'',ate:'',tecnico:'',atendente:'',categoria:''};
let filtros={...SEM_FILTRO}; // escolhidos na barra lateral, com os nomes que o servidor usa
let telaVista=null;        // versão dos arquivos da tela quando esta página abriu
let equipe=null, pedidoEquipe=0; // funcionários; null = a lista ainda não chegou
let telAceito=null;        // telefone fora do padrão que a pessoa já confirmou

const fotosPendentes=()=>preparando>0||removidas.length>0||fotos.some(f=>f.nova);
const sujo=()=>sujoDados||sujoLoja||fotosPendentes();
function podeSair(){
  if(ocupado){avisa('Aguarde: ainda estou salvando.');return false}
  return !sujo()||confirm('Descartar as alterações não salvas?');
}
function ir(id){
  for(const v of ['vLista','vOS','vLoja','vLogs'])$('#'+v).hidden=v!==id;
  $('#filtros').hidden=$('#bFiltros').hidden=id!=='vLista';
  for(const [b,v] of [['bLista','vLista'],['bLoja','vLoja'],['bLogs','vLogs']])$('#'+b).toggleAttribute('aria-current',v===id);
  sujoLoja=false;escondeAviso(); // o aviso era da tela anterior
  if(id!=='vOS')preencher(null);
}
function trava(sim){
  for(const b of document.querySelectorAll('#menu button,header button,header input,.bar button,#bSalvarLoja,#bCodigo,#bImp'))
    if(!b.closest('dialog'))b.disabled=sim;
}
// uma ação por vez: clique duplo não grava duas vezes
async function comTrava(acao){
  if(ocupado)return null;
  const foco=document.activeElement;
  ocupado=true;trava(true);
  try{return await acao()}
  catch(e){console.error(e);avisa('Algo deu errado: '+e.message+'\nO que você digitou continua na tela.','erro');return null}
  finally{
    ocupado=false;trava(false);
    if(foco?.isConnected&&document.activeElement===document.body)foco.focus({preventScroll:true});
  }
}

// ---------- lista e busca ----------
const consulta=mais=>new URLSearchParams({busca:$('#busca').value.trim(),...filtros,...mais});
const diaMes=p=>p?p.slice(8)+'/'+p.slice(5,7):'';
// dia/mês do prazo, com destaque quando vence hoje ou já venceu
function prazoCurto(o){
  const p=o.prazo||'', h=hoje(), classe=!p||!PRAZO_CORRE.includes(o.status)||p>h?'':p===h?'vence':'venceu';
  return `<span class="${classe}"${classe?` title="${classe==='vence'?'Entregar hoje':'Prazo vencido'}"`:''}>${esc(diaMes(p))}</span>`;
}
// OS finalizadas em meses que já passaram ficam em abas, uma por mês, no fim da lista.
// Ao abrir o programa, só a do mês atual, com tudo o que está em aberto, vem expandida
const NOMES_MES=['Janeiro','Fevereiro','Março','Abril','Maio','Junho','Julho','Agosto','Setembro','Outubro','Novembro','Dezembro'];
const nomeMes=m=>(NOMES_MES[+m.slice(5)-1]||m.slice(5))+' de '+m.slice(0,4);
const mesesAbertos=new Set();
let atualFechado=false; // a pessoa minimizou a aba do mês atual
let mesVisto=''; // o mês em que a lista foi montada: quando vira, ela é refeita sozinha
const virouMes=()=>!$('#vLista').hidden&&mesVisto!==hoje().slice(0,7);
// embaixo do status: há quanto tempo está parada, ou se o cliente já sabe que a máquina está pronta
function passo(o){
  if(FINAIS.includes(o.status))return '';
  const desde=o.status_em||o.data, n=diasDesde(desde);
  if(o.status==='retirada')return o.avisado_em?`<small class="passo">cliente avisado ${haDias(o.avisado_em)}</small>`:'<small class="passo falta">cliente não avisado</small>';
  return n>1?`<small class="passo" title="Sem mudar de status desde ${esc(data(desde.slice(0,10)))}">parada há ${n} dias</small>`:'';
}
const linhaOS=o=>`<tr data-n="${esc(o.num)}" data-s="${esc(situacao(o))}" class="${MARCAS.filter(k=>o[k]).join(' ')}" title="${esc(MARCAS.filter(k=>o[k]).map(k=>CAMPOS[k]).join(' e '))}" tabindex="0"><td>${esc(o.num)}</td><td>${esc(data(o.data))}</td><td>${esc(o.cliente)}</td><td><span class="tel">${esc(o.telefone)}${linkZap(o.telefone)?`<a class="zap" href="${esc(linkZap(o.telefone))}" title="Abrir a conversa no WhatsApp" aria-label="WhatsApp de ${esc(o.cliente)}">${iconeZap}</a>`:''}</span></td><td>${esc(o.tecnico||'—')}</td><td>${esc(equipamento(o))}</td><td>${esc(brl(Number(o.total_centavos)||0))}</td><td>${prazoCurto(o)}</td><td><span title="${esc(data(o.saida)+(o.saida&&o.status==='concluido'?` (${noventaDias(o.saida).texto})`:''))}">${esc(diaMes(o.saida))}</span></td><td><button type="button" class="st ${esc(situacao(o))}" title="Mudar o status" aria-haspopup="dialog">${esc(SITUACOES[situacao(o)]||o.status)}</button>${o.prioridade?'<b class="urgente" role="img" aria-label="Prioridade">!</b>':''}${o.reentrada?' <span class="st reentrada">Re-entrada</span>':''}${o.garantia?' <span class="st garantia">Garantia</span>':''}${o.expresso?' <span class="st expresso">Balcão expresso</span>':''}${passo(o)}</td></tr>`;
const abaMes=m=>`<tr class="mes"><td colspan="10"><button type="button" data-mes="${esc(m.mes)}" aria-expanded="${!!(m.os||m.aberta)}"><i></i>${esc(nomeMes(m.mes))}${m.atual?' (mês atual)':''}<b>${esc(m.quantidade)} OS</b></button></td></tr>`+(m.os||[]).map(linhaOS).join('');
let listaNaTela='';
async function listar(){
  const p=++pedidoLista;
  let r;
  const mes=hoje().slice(0,7), separa=!$('#busca').value.trim()&&!filtrando(); // busca e filtros olham todos os meses, sem abas
  try{r=await api('/api/os?'+consulta({limite,...(separa&&{meses:1,abertos:[...mesesAbertos]})}))}
  catch(e){
    if(p===pedidoLista){
      listaVelha=true;
      if(!$('#lista tbody tr[data-n]'))$('#lista tbody').innerHTML=listaNaTela=`<tr><td colspan="10">${esc(e.message)} Tentando de novo…</td></tr>`;
    }
    return false;
  }
  if(p!==pedidoLista)return true; // já existe uma busca mais nova
  if(mesVisto!==mes)atualFechado=false; // o mês novo começa expandido
  listaVelha=false;mesVisto=mes;
  const corpo=$('#lista tbody'), ativo=document.activeElement?.closest?.('#lista [data-n],#lista [data-mes]')?.dataset, foco=ativo&&(ativo.n?`tr[data-n="${CSS.escape(ativo.n)}"]`+(document.activeElement.matches('button.st')?' button.st':''):`[data-mes="${CSS.escape(ativo.mes)}"]`);
  const meses=r.meses||[];
  const comAba=separa&&(r.os.length||meses.length), some=comAba&&atualFechado;
  const html=(comAba?abaMes({mes,quantidade:r.quantidade,atual:true,aberta:!some}):'')+(some?'':r.os.map(linhaOS).join('')
    ||`<tr><td colspan="10">${meses.length?'Nenhuma OS em aberto nem finalizada neste mês':'Nenhuma OS encontrada'+(filtrando()?' com estes filtros':'')}.</td></tr>`)+meses.map(abaMes).join('');
  // sem novidade não redesenha: trocar as linhas no meio de um clique faria o clique se perder
  if(html!==listaNaTela)corpo.innerHTML=listaNaTela=html;
  const todas=Object.values(r.contagens).reduce((t,n)=>t+n,0);
  for(const b of document.querySelectorAll('#etapas button'))b.lastElementChild.textContent=b.dataset.f?r.contagens[b.dataset.f]:todas;
  for(const b of document.querySelectorAll('#atencao button')){
    const n=r.atencao[b.dataset.a];b.lastElementChild.textContent=n;b.classList.toggle('tem',n>0);
  }
  if(foco)corpo.querySelector(foco)?.focus({preventScroll:true});
  const faltam=r.quantidade>r.os.length;
  $('#contagem').hidden=!faltam||some;
  $('#contagem span').textContent=faltam?`Mostrando ${r.os.length} de ${r.quantidade} OS. Use a busca para achar as outras.`:'';
  $('#bMais').hidden=limite>=1000;
  return true;
}
$('#bMais').onclick=()=>{limite=1000;listar()};

// ---------- filtros da barra lateral ----------
const CAMPOS_FILTRO={ordem:$('#fOrdem'),de:$('#fDe'),ate:$('#fAte'),tecnico:$('#fTecnico'),atendente:$('#fAtendente'),categoria:$('#fCategoria')};
const filtrando=()=>Object.keys(filtros).filter(k=>k!=='ordem'&&filtros[k]).length;
// muda os filtros e mostra o estado deles; quem chama decide quando buscar
function poeFiltros(mais){
  filtros={...filtros,...mais};
  for(const b of document.querySelectorAll('#etapas button'))b.setAttribute('aria-pressed',b.dataset.f===filtros.situacao);
  for(const b of document.querySelectorAll('#atencao button'))b.setAttribute('aria-pressed',b.dataset.a===filtros.atencao);
  for(const [k,el] of Object.entries(CAMPOS_FILTRO))if(el.value!==filtros[k]&&document.activeElement!==el)el.value=filtros[k];
  const n=filtrando();
  $('#bLimpa').hidden=!n;$('#bFiltros').textContent=n?`Filtros (${n})`:'Filtros';
}
function filtra(mais){pedido++;poeFiltros(mais);listar()}
$('#etapas').onclick=e=>{const b=e.target.closest('button');if(b)filtra({situacao:b.dataset.f})};
$('#atencao').onclick=e=>{const b=e.target.closest('button');if(b)filtra({atencao:filtros.atencao===b.dataset.a?'':b.dataset.a})}; // clicar de novo desliga
for(const [k,el] of Object.entries(CAMPOS_FILTRO))el.onchange=()=>filtra({[k]:el.type==='date'?arrumaPrazo(el.value):el.value});
for(const k of ['de','ate'])CAMPOS_FILTRO[k].onblur=()=>{CAMPOS_FILTRO[k].value=filtros[k]};
$('#periodos').onclick=e=>{
  const p=e.target.dataset.p;if(!p)return;
  const [a,m]=hoje().split('-').map(Number), dia=(...d)=>new Date(Date.UTC(...d)).toISOString().slice(0,10);
  filtra(p==='hoje'?{de:hoje(),ate:hoje()}:p==='semana'?{de:dia(a,m-1,+hoje().slice(8)-6),ate:hoje()}
    :p==='mes'?{de:dia(a,m-1,1),ate:dia(a,m,0)}:{de:dia(a,m-2,1),ate:dia(a,m-1,0)});
};
const semFiltros=()=>({...SEM_FILTRO,ordem:filtros.ordem}); // a ordem escolhida continua
$('#bLimpa').onclick=()=>filtra(semFiltros());
$('#bFiltros').onclick=()=>{ // só aparece em tela pequena
  const abre=$('#filtros').classList.toggle('aberto');$('#bFiltros').setAttribute('aria-expanded',abre);
};
let relogioBusca;
$('#busca').oninput=()=>{
  if($('#vLista').hidden){
    if(!podeSair()){$('#busca').value='';return}
    ir('vLista');
  }
  poeFiltros(semFiltros()); // a busca procura em todas
  pedido++; // uma OS que ainda estava abrindo não aparece no meio da digitação
  clearTimeout(relogioBusca);
  pedidoLista++; // respostas de buscas anteriores deixam de valer já
  relogioBusca=setTimeout(listar,120);
};
// Enter abre a primeira OS encontrada
$('#busca').onkeydown=async e=>{
  const busca=e.target.value.trim();
  if(e.key!=='Enter'||!busca||ocupado)return;
  const p=++pedido;
  try{
    const r=await api('/api/os?'+consulta({limite:1}));
    if(p!==pedido||$('#busca').value.trim()!==busca||!r.os[0])return;
    if(await abrir(r.os[0].num)){clearTimeout(relogioBusca);$('#busca').value=''}
  }catch(erro){if(p===pedido)avisa('Não foi possível buscar. '+erro.message,'erro')}
};
$('#lista tbody').onclick=e=>{
  if(e.target.closest('a.zap'))return; // vai para o WhatsApp, não abre a OS
  const st=e.target.closest('button.st');
  if(st){if(!ocupado)abreMenuStatus(st);return} // muda o status sem abrir a OS
  const mes=e.target.closest('[data-mes]')?.dataset.mes, n=e.target.closest('tr')?.dataset.n;
  if(mes){
    if(mes===mesVisto)atualFechado=!atualFechado;
    else if(!mesesAbertos.delete(mes))mesesAbertos.add(mes);
    listar();
  }
  else if(n)abrir(+n);
};
// ---------- mudar o status na própria lista ----------
const menuStatus=$('#menuStatus'), entrega=$('#entrega'), fEntrega=$('#fEntrega');
let escolhida=null; // {num, antes: etapa que a pessoa viu na lista}
function abreMenuStatus(b){
  const tr=b.closest('tr'), perto=!noCelular();
  escolhida={num:+tr.dataset.n,antes:tr.dataset.s};
  $('#menuTitulo').textContent=`OS nº ${escolhida.num} · ${tr.cells[2].textContent}`;
  for(const x of menuStatus.querySelectorAll('button[value]')){
    x.disabled=x.value===(escolhida.antes==='sem_tecnico'?'andamento':escolhida.antes);
    x.toggleAttribute('aria-current',x.disabled);
  }
  $('#menuAvisei').hidden=escolhida.antes!=='retirada';
  menuStatus.classList.toggle('perto',perto);
  menuStatus.showModal();
  menuStatus.querySelector('button:enabled').focus();
  if(perto){ // embaixo da etiqueta; sem espaço, em cima
    const r=b.getBoundingClientRect(), a=menuStatus.offsetHeight, l=menuStatus.offsetWidth;
    menuStatus.style.left=Math.max(8,Math.min(r.left,innerWidth-l-8))+'px';
    menuStatus.style.top=Math.max(8,r.bottom+4+a>innerHeight?r.top-a-4:r.bottom+4)+'px';
  }else menuStatus.style.left=menuStatus.style.top='';
}
for(const t of ['scroll','resize'])addEventListener(t,()=>{if(menuStatus.open&&menuStatus.classList.contains('perto'))menuStatus.close()});
menuStatus.onclick=e=>{
  if(e.detail>1)return; // sobra do clique duplo que abriu o menu
  const b=e.target.closest('button[value]');
  if(b||e.target===menuStatus)menuStatus.close();
  if(b)comTrava(()=>trocaStatus(escolhida,b.value));
};
$('#menuAvisei').onclick=e=>{
  if(e.detail>1)return;
  menuStatus.close();
  const {num}=escolhida;
  comTrava(async()=>{
    try{
      await gravaAviso(await api('/api/os/'+num),true);await listar();
      $(`#lista tr[data-n="${num}"] button.st`)?.focus({preventScroll:true});avisa(`OS nº ${num}: cliente avisado hoje.`,'ok');
    }catch(erro){avisa(`O aviso da OS nº ${num} não foi gravado. ${erro.message}`,'erro');listar()}
  });
};
// manda só o aviso ao cliente. Mudou outra coisa em outro aparelho: tenta de novo sobre a versão nova
async function gravaAviso(o,avisado){
  for(let vez=0;;vez++){
    try{return await api('/api/os/'+o.num,{metodo:'PUT',json:{versao:o.versao,avisado}})}
    catch(e){
      const a=e.status===409&&e.dados?.atual;
      if(!a||a.ident!==o.ident||vez>2)throw e;
      o=a;
    }
  }
}
async function trocaStatus({num,antes},st){
  let o;
  try{o=await api('/api/os/'+num)}
  catch(e){avisa(`O status da OS nº ${num} não mudou. ${e.message}`,'erro');listar();return}
  if(situacao(o)!==antes){
    avisa(`O status da OS nº ${num} não mudou: em outro aparelho, ela já passou para "${SITUACOES[situacao(o)]}". Confira e escolha de novo.`,'erro');listar();return;
  }
  if(FINAIS.includes(st)){abreEntrega(o,st);return}
  if(FINAIS.includes(o.status)&&!confirm(`Reabrir a OS nº ${num}?\n\nSaem da OS: ${o.status==='cancelado'?'o motivo do cancelamento, ':''}o nome de quem entregou e a data de saída.`))return;
  const erro=await gravaStatus(o,{status:st});
  if(erro)avisa(`O status da OS nº ${num} não mudou. ${erro}`,'erro');
}
// manda só o que muda, para não mexer no resto da OS. Devolve o texto do erro, ou '' se gravou
async function gravaStatus(o,campos){
  const chaves=['status','entregue','motivo'];
  for(let vez=0;;vez++){
    try{await api('/api/os/'+o.num,{metodo:'PUT',json:{versao:o.versao,...campos}});break}
    catch(e){
      const a=e.status===409&&e.dados?.atual;
      if(!a||a.ident!==o.ident)return e.message;
      if(chaves.every(k=>a[k]===(campos[k]??o[k])))break; // já tinha gravado: só a resposta se perdeu
      if(vez>2||chaves.some(k=>a[k]!==o[k]))return 'Ela mudou em outro aparelho agora há pouco. Feche e escolha de novo.';
      o=a; // mudou outra coisa, como uma foto: tenta de novo sobre a versão nova
    }
  }
  await listar();
  $(`#lista tr[data-n="${o.num}"] button.st`)?.focus({preventScroll:true});
  avisa(`OS nº ${o.num}: ${SITUACOES[campos.status]}.`,'ok');
  return '';
}
// concluir ou cancelar pela lista: só o que falta saber quando a máquina sai
let entregando=null;
function mostraEntrega(){
  const cancela=fEntrega.elements.fim.value==='cancelado', quem=fEntrega.elements.quem.value.trim();
  $('#entregaMotivo').hidden=!cancela;
  $('#entregaQuem').textContent=cancela?'Quem entregou a máquina (se ela já saiu)':'Quem entregou a máquina *';
  for(const b of $('#entregaNomes').children)b.setAttribute('aria-pressed',b.value.toUpperCase()===quem.toUpperCase());
}
function abreEntrega(o,st){
  entregando=o;
  $('#entregaTitulo').textContent='OS nº '+o.num;
  $('#entregaOS').textContent=o.cliente+' · '+equipamento(o);
  fEntrega.elements.fim.value=st;fEntrega.elements.quem.value=o.entregue;fEntrega.elements.motivo.value=o.motivo;
  $('#entregaNomes').replaceChildren(...(equipe||[]).filter(f=>f.ativo).map(f=>{
    const b=document.createElement('button');b.type='button';b.value=f.nome;b.textContent=f.nome.toUpperCase();
    b.onclick=()=>{fEntrega.elements.quem.value=f.nome;$('#entregaErro').textContent='';mostraEntrega()};
    return b;
  }));
  $('#entregaErro').textContent='';mostraEntrega();
  entrega.showModal();
  if(!noCelular())fEntrega.elements[st==='cancelado'?'motivo':'quem'].focus(); // no celular, o teclado cobriria os nomes
}
fEntrega.oninput=()=>{$('#entregaErro').textContent='';mostraEntrega()};
$('#entregaVolta').onclick=()=>entrega.close();
fEntrega.onsubmit=e=>{
  e.preventDefault();
  const {fim:como,quem,motivo}=fEntrega.elements, campos={status:como.value,entregue:quem.value.trim(),motivo:como.value==='cancelado'?motivo.value.trim():''};
  const falta=campos.status==='concluido'&&!campos.entregue?[quem,'Diga quem entregou a máquina ao cliente.']:campos.status==='cancelado'&&!campos.motivo?[motivo,'Escreva o motivo do cancelamento.']:null;
  if(falta){$('#entregaErro').textContent=falta[1];falta[0].focus();return}
  comTrava(async()=>{
    const b=fEntrega.querySelector('button.p');b.disabled=true;
    try{
      const erro=await gravaStatus(entregando,campos);
      if(erro)$('#entregaErro').textContent='Não foi salvo. '+erro;else entrega.close();
    }finally{b.disabled=false}
  });
};
$('#lista tbody').onkeydown=e=>{if(e.key==='Enter'&&e.target.dataset.n)abrir(+e.target.dataset.n)};
$('#bLista').onclick=()=>{if(podeSair()){pedido++;ir('vLista');listar()}};
// a logo volta ao início: lista do começo, sem busca, filtros nem ordem escolhida
$('#marca').onclick=()=>{
  if(!podeSair())return;
  pedido++;clearTimeout(relogioBusca);
  $('#busca').value='';limite=200;mesesAbertos.clear();atualFechado=false;poeFiltros(SEM_FILTRO);
  $('#filtros').classList.remove('aberto');$('#bFiltros').setAttribute('aria-expanded',false);
  ir('vLista');$('#lateral').scrollTop=0;window.scrollTo(0,0);listar();
};
$('#bNova').onclick=()=>abrir(null);
// a máquina entregue voltou: OS nova, com os dados do cliente e do aparelho e ligada à antiga, que fica como está
$('#bReentrada').onclick=()=>{
  if(!atual||!podeSair())return;
  const v=atual;
  pedido++;preencher(null);
  for(const k of ['cliente','telefone','senha','categoria','equipamento'])fOS.elements[k].value=v[k]??'';
  fOS.elements.reentrada.checked=true;fOS.elements.anterior.value=v.num;
  marcaSujo();valida();mostraAvisoTel();window.scrollTo(0,0);abertaEm=performance.now();
  avisa(`Re-entrada da OS nº ${v.num}: escolha o atendente e o técnico, escreva o problema no relato e salve.`);
};
$('#bAnterior').onclick=()=>abrir(limpa('anterior',fOS.elements.anterior.value));

// ---------- funcionários ----------
const simples=t=>String(t??'').normalize('NFD').replace(/[\u0300-\u036f]/g,'').toLowerCase().trim();
// opções do campo Atendente ou Técnico. O nome que já está na OS continua nela, mesmo fora da lista
function montaPapel(papel,valor){
  const el=fOS.elements[papel], v=String(valor??'');
  const nomes=(equipe||[]).filter(f=>f.ativo&&f[papel]).map(f=>simples(f.nome)===simples(v)?v:f.nome);
  if(v&&!nomes.includes(v))nomes.push(v);
  const marca=JSON.stringify(nomes);
  if(el.dataset.nomes!==marca){ // sem novidade não mexe: a lista pode estar aberta na tela
    el.dataset.nomes=marca;
    el.replaceChildren(new Option('Escolha…',''),...nomes.map(n=>new Option(n.toUpperCase(),n)));
  }
  el.value=v;
}
function recebeEquipe(lista){
  equipe=lista;
  for(const papel of ['atendente','tecnico'])montaPapel(papel,fOS.elements[papel].value);
  for(const papel of ['atendente','tecnico']){
    const el=CAMPOS_FILTRO[papel], nomes=equipe.filter(f=>f[papel]).map(f=>f.nome), marca=JSON.stringify(nomes);
    if(el.dataset.nomes===marca)continue;
    el.dataset.nomes=marca;
    el.replaceChildren(new Option('Todos',''),...nomes.map(n=>new Option(n.toUpperCase(),n)));
    if(nomes.includes(filtros[papel]))el.value=filtros[papel];
    else if(filtros[papel])filtra({[papel]:''}); // o nome escolhido foi corrigido ou saiu da lista
  }
  $('#nomes').replaceChildren(...equipe.filter(f=>f.ativo).map(f=>new Option('',f.nome)));
  $('#equipe').replaceChildren(...equipe.map(f=>{
    const li=document.createElement('li'), nome=document.createElement('strong'), papeis=document.createElement('span'), b=document.createElement('button'), x=document.createElement('button');
    nome.textContent=f.nome.toUpperCase();
    papeis.textContent=[f.atendente&&'Atendente',f.tecnico&&'Técnico'].filter(Boolean).join(' e ')+(f.ativo?'':' (não trabalha mais na loja)');
    b.type='button';b.textContent='Editar';b.setAttribute('aria-label','Editar '+f.nome);b.onclick=()=>abreFunc(f);
    x.type='button';x.className='exclui';x.textContent='Excluir';x.setAttribute('aria-label','Excluir '+f.nome);x.onclick=e=>{if(e.detail<2)excluiFunc(f)};
    li.className=f.ativo?'':'saiu';li.append(nome,papeis,b,x);
    return li;
  }));
}
async function carregaEquipe(){
  const p=++pedidoEquipe;
  try{
    const r=await api('/api/funcionarios');
    if(p===pedidoEquipe)recebeEquipe(r.funcionarios);
    return true;
  }catch(e){return false}
}
let editando=null; // {f: funcionário ou null, papel: campo da OS que pediu o cadastro}
function abreFunc(f,papel=''){
  editando={f,papel,salvando:false};
  $('#func h2').textContent=f?'Editar funcionário':'Novo funcionário';
  $('#funcNome').value=f?.nome??'';
  $('#funcAtendente').checked=f?f.atendente:papel==='atendente';
  $('#funcTecnico').checked=f?f.tecnico:papel==='tecnico';
  $('#funcAtivo').checked=f?f.ativo:true;$('#funcSoEditar').hidden=!f;
  $('#funcErro').textContent='';
  $('#func').showModal();$('#funcNome').focus();
}
const excluiFunc=f=>comTrava(async()=>{
  const nome=f.nome.toUpperCase();
  if(!confirm(`Excluir ${nome} da lista de funcionários?\n\nAs OS que já têm este nome continuam iguais. Ele sai das listas de escolha e do filtro da lista de OS.`))return;
  try{await api('/api/funcionarios/'+f.id,{metodo:'DELETE'})}
  catch(e){if(e.status!==404){avisa(`${nome} não foi excluído. ${e.message}`,'erro');return}} // 404: já tinha sido excluído
  pedidoEquipe++; // uma lista pedida antes não vale mais
  recebeEquipe((equipe||[]).filter(x=>x.id!==f.id));
  avisa(`${nome} excluído da lista.`,'ok');
});
$('#bFunc').onclick=()=>abreFunc(null);
for(const b of document.querySelectorAll('[data-novo]'))b.onclick=()=>abreFunc(null,b.dataset.novo);
$('#funcCancela').onclick=()=>$('#func').close();
$('#fFunc').onsubmit=async e=>{
  e.preventDefault();
  const ed=editando, erro=$('#funcErro');
  if(ed.salvando)return;
  const d={nome:$('#funcNome').value.trim(),atendente:$('#funcAtendente').checked,tecnico:$('#funcTecnico').checked};
  if(ed.f)d.ativo=$('#funcAtivo').checked;
  if(!d.nome){erro.textContent='Digite o nome.';$('#funcNome').focus();return}
  if(!d.atendente&&!d.tecnico){erro.textContent='Marque Atendente, Técnico ou os dois.';return}
  ed.salvando=true;erro.textContent='';
  try{
    const r=await api('/api/funcionarios'+(ed.f?'/'+ed.f.id:''),{metodo:ed.f?'PUT':'POST',json:d});
    pedidoEquipe++; // uma lista pedida antes de salvar não vale mais
    recebeEquipe([...(equipe||[]).filter(f=>f.id!==r.id),r].sort((a,b)=>simples(a.nome)<simples(b.nome)?-1:1));
    if(editando!==ed)return;
    $('#func').close();
    if(ed.papel&&!fOS.hidden){montaPapel(ed.papel,r.nome);marcaSujo();valida();fOS.elements[ed.papel].focus()}
    avisa(`${r.nome.toUpperCase()} ${ed.f?'atualizado':'cadastrado'}.`,'ok');
  }catch(x){erro.textContent=x.message}
  finally{ed.salvando=false}
};

// ---------- formulário da OS ----------
function linhaItem(i){
  const tr=document.createElement('tr');
  tr.innerHTML='<td><input class="desc" aria-label="Peça ou serviço"></td><td><input class="valor" inputmode="decimal" aria-label="Valor (R$)"></td><td><button type="button" title="Remover">✕</button></td>';
  tr.querySelector('.desc').value=i?.desc??'';
  tr.querySelector('.valor').value=arruma(i?.valor);
  tr.querySelector('button').onclick=e=>{
    if(e.detail>1)return; // 2º clique de um clique duplo: já é o ✕ de outro item
    const pos=[...tr.parentNode.children].indexOf(tr), cheio=[...tr.querySelectorAll('input')].some(c=>c.value.trim());
    tr.remove();marcaSujo();atualizaSoma();
    if(!cheio)return;
    const outros=itensRemovidos;
    avisa('Item removido');
    itensRemovidos=[...outros,{tr,pos}];$('#bDesfazer').hidden=false;
    clearTimeout(relogioAviso);relogioAviso=setTimeout(escondeAviso,12000);
  };
  $('#itens tbody').append(tr);
  return tr;
}
$('#bDesfazer').onclick=()=>{
  const {tr,pos}=itensRemovidos.pop(), corpo=$('#itens tbody');
  corpo.insertBefore(tr,corpo.children[pos]||null);
  marcaSujo();atualizaSoma();
  if(!itensRemovidos.length)escondeAviso();
};
const limpa=(campo,v)=>{
  if(MARCAS.includes(campo))return !!v;
  if(campo==='autorizado'||campo==='valor')return arruma(v);
  const t=String(v??'').replace(/\r\n?/g,'\n');
  if(campo==='telefone'&&new RegExp(`^\\(?${DDD_LOJA}\\)?$`).test(t.trim()))return ''; // só o DDD que já vem no campo
  if(campo==='status')return t||'andamento';
  if(campo==='anterior')return t.trim().replace(/^0+/,'');
  if(campo==='cliente'||campo==='equipamento')return t.trim().toUpperCase(); // gravado assim também pelo servidor
  return campo==='senha'?t:campo==='prazo'?arrumaPrazo(t.trim()):t.trim();
};
// o que o usuário digitou, em uma forma que dá para comparar
const conteudo=o=>JSON.stringify([Object.keys(CAMPOS).map(k=>limpa(k,o[k])),
  (o.itens||[]).map(i=>[limpa('desc',i.desc),limpa('valor',i.valor)]).filter(i=>i[0]||i[1])]);
const lerItens=()=>[...document.querySelectorAll('#itens tbody tr')]
  .map(tr=>({desc:limpa('desc',tr.querySelector('.desc').value),valor:limpa('valor',tr.querySelector('.valor').value)})).filter(i=>i.desc||i.valor);
function lerOS(){
  const o={};
  for(const k of Object.keys(CAMPOS))o[k]=limpa(k,MARCAS.includes(k)?fOS.elements[k].checked:fOS.elements[k].value);
  if(!manual)o.autorizado=''; // automático = soma dos itens
  if(!o.reentrada)o.anterior='';
  if(o.status!=='cancelado')o.motivo='';
  if(o.entregue&&FINAIS.includes(o.status))o.senha=''; // entregue: o servidor também apaga a senha
  o.itens=lerItens();
  return o;
}
const somaItens=()=>lerItens().reduce((t,i)=>t+lerCentavos(i.valor),0);
function mostraTitulo(estado=''){$('#titulo').textContent=(atual?'OS nº '+atual.num:'Nova OS')+(estado?' — '+estado:'')}
function marcaSujo(){
  mudancas++;desmontaFolha();
  if(!sujoDados){sujoDados=true;mostraTitulo(atual?'alterações não salvas':'')}
}
// valor autorizado: acompanha a soma dos itens até alguém digitar outro valor.
// digitando=true enquanto a pessoa escreve no próprio campo: o texto dela não é mexido
function atualizaSoma(digitando=false){
  const soma=somaItens(), t=campoAut.value.trim();
  $('#total').textContent=brl(soma);
  if(digitando)manual=!!t&&leValor(t)!==soma;
  else if(!manual)poeValor(campoAut,formata(soma));
  const ruim=manual&&problemaValor(campoAut.value);
  $('#origemTexto').textContent=manual?`Digitado à mão. Soma dos itens: ${brl(soma)}`+(ruim?'. '+ruim:''):'Automático: soma dos itens.';
  $('#origemTexto').className=ruim?'ruim':'';
  $('#bSoma').hidden=!manual;
  valida();
}
// só mexe no campo se o texto mudar, para não perder o Desfazer (Ctrl+Z) à toa
function poeValor(campo,v){if(campo.value!==v)campo.value=v}
// ao sair do campo, o valor aparece na forma única: 1.250,50
$('#itens').addEventListener('focusout',e=>{if(e.target.className==='valor')poeValor(e.target,arruma(e.target.value))});
campoAut.onblur=()=>{if(manual)poeValor(campoAut,arruma(campoAut.value));atualizaSoma()};
// no modo automático, entrar no campo seleciona o valor: digitar já substitui
let entrou=false;
campoAut.onfocus=()=>{entrou=true;if(!manual)campoAut.select()};
campoAut.onclick=()=>{if(entrou&&!manual&&campoAut.selectionStart===campoAut.selectionEnd)campoAut.select();entrou=false};
$('#bSoma').onclick=()=>{manual=false;marcaSujo();atualizaSoma()};
fOS.elements.prazo.onblur=e=>{const v=arrumaPrazo(e.target.value);if(v!==e.target.value){e.target.value=v;valida()}};

function problemaValor(t){
  t=t.trim();
  return leValor(t)!==null?'':(t.length>30?t.slice(0,30)+'…':t)+': não entendi este valor. Escreva um só, até 99.999.999,99. Exemplo: 1.250,50';
}
function valida(){
  mostraZap();
  for(const k of Object.keys(CAMPOS)){
    const el=fOS.elements[k], t=k==='telefone'?limpa(k,el.value):el.value.trim(), maximo=k==='relato'||k==='interno'?20000:5000;
    el.setCustomValidity(el.required&&!t?(k==='tecnico'?'Escolha o técnico.':k==='atendente'?'Escolha o atendente.':'Preencha este campo.')
      :k==='motivo'&&fOS.elements.status.value!=='cancelado'?''
      :k==='motivo'&&!t?'Para cancelar, escreva o motivo do cancelamento.'
      :t.length>maximo?`Texto longo demais: ${t.length} letras. O máximo é ${maximo}.`
      :k==='prazo'&&t&&!/^20\d\d-/.test(arrumaPrazo(t))?'O ano do prazo tem que ser de 2000 a 2099.'
      :k==='entregue'&&!t&&fOS.elements.status.value==='concluido'?'Para concluir, coloque o nome de quem entregou a máquina ao cliente.'
      :k==='anterior'&&fOS.elements.reentrada.checked&&t&&(!/^\d{1,9}$/.test(t)||!+t||+t===atual?.num)?'Escreva só o número da OS que voltou.'
      :k==='autorizado'&&manual?problemaValor(t):'');
  }
  $('#quadroRe').hidden=!fOS.elements.reentrada.checked;
  $('#quadroMotivo').hidden=fOS.elements.status.value!=='cancelado';
  $('#avisoMotivo').hidden=!!fOS.elements.motivo.value.trim();
  $('#bAnterior').hidden=!limpa('anterior',fOS.elements.anterior.value);
  $('#bReentrada').hidden=atual?.status!=='concluido';
  $('#obrigaEntregue').hidden=fOS.elements.status.value!=='concluido';
  fOS.elements.prioridade.disabled=semPrioridade();
  $('#avisoEntregue').hidden=!entregueSemFim()&&($('#obrigaEntregue').hidden||!!fOS.elements.entregue.value.trim());
  $('#avisoEntregue').textContent=entregueSemFim()?'Se já saiu, mude o status para Concluído ou Cancelado':'Quem entregou a máquina ao cliente?';
  mostraLinks();mostraSaida();mostraPecas();mostraAvisado();mostraAnterior();pedeHistorico();
  let ruim='';
  for(const el of document.querySelectorAll('#itens .valor')){
    const p=problemaValor(el.value);el.setCustomValidity(p);ruim||=p;
  }
  $('#itensErro').textContent=ruim&&ruim+' (por enquanto conta 0 na soma)';
  $('#avisoTecnico').hidden=!atual||!!fOS.elements.tecnico.value;
  $('#avisoAtendente').hidden=!atual||!!fOS.elements.atendente.value;
  for(const el of document.querySelectorAll('#itens .desc'))el.setCustomValidity(el.value.trim().length>5000?'Texto longo demais. O máximo é 5000 letras.':'');
}
// ---------- atalhos do campo Peças ----------
// o campo continua livre: o botão só põe ou tira um trecho, sem mexer no resto do que foi escrito
const campoPecas=fOS.elements.pecas, OUTRA_FONTE={'COM FONTE':'SEM FONTE','SEM FONTE':'COM FONTE'};
// onde está o trecho, entre vírgulas, barras ou ponto e vírgula, sem diferenciar acento
function achaPeca(t,peca){
  for(const m of t.matchAll(/[^,;\/]+/g))if(simples(m[0]).replace(/\s+/g,' ')===simples(peca)){
    const i=m.index+m[0].length-m[0].trimStart().length;
    return {i,f:i+m[0].trim().length};
  }
  return null;
}
function mostraPecas(){for(const b of $('#bPecas').children)b.setAttribute('aria-pressed',!!achaPeca(campoPecas.value,b.value))}
$('#bPecas').onclick=e=>{
  const b=e.target.closest('button');if(!b||e.detail>1)return;
  let t=campoPecas.value;
  const tem=achaPeca(t,b.value), outra=!tem&&OUTRA_FONTE[b.value]&&achaPeca(t,OUTRA_FONTE[b.value]);
  if(tem){ // tira o trecho e um separador
    const antes=t.slice(0,tem.i).replace(/\s*[,;\/]\s*$/,''), depois=t.slice(tem.f);
    t=antes.trim()?antes+depois:depois.replace(/^\s*[,;\/]\s*/,'');
  }
  else if(outra)t=t.slice(0,outra.i)+b.value+t.slice(outra.f); // com e sem fonte: um troca o outro
  else t=t.trim()?t.trimEnd().replace(/\s*[,;\/]$/,'')+', '+b.value:b.value;
  campoPecas.value=t;marcaSujo();valida();
};
// ---------- aviso ao cliente de que a máquina está pronta ----------
function mostraAvisado(){
  const em=atual?.avisado_em, pronta=atual?.status==='retirada'&&fOS.elements.status.value==='retirada'&&!atual.excluida;
  $('#quadroAviso').hidden=!pronta;
  if(!pronta)return;
  $('#quadroAviso').classList.toggle('falta',!em);
  $('#avisoCliente').textContent=em?`Cliente avisado ${haDias(em)}, ${data(em.slice(0,10))} às ${em.slice(11,16)}`:'O cliente ainda não foi avisado que a máquina está pronta';
  $('#bAvisei').textContent=em?'Avisei de novo':'Avisei o cliente';$('#bNaoAvisei').hidden=!em;
}
// grava na hora, sem salvar nem perder o que está sendo digitado na ficha
const marcaAviso=sim=>comTrava(async()=>{
  const base=atual, e=edicao;
  let r;
  try{r=await gravaAviso(base,sim)}
  catch(erro){avisa(`O aviso não foi gravado. ${erro.message}`,'erro');return}
  if(atual!==base||edicao!==e)return;
  if(conteudo(r)===conteudo(base)){atual=r;juntaFotos(r);mostraAvisado()}
  else recarrega(r); // outro aparelho mudou a ficha no mesmo momento
  avisa(sim?`OS nº ${r.num}: cliente avisado hoje.`:`OS nº ${r.num}: aviso desfeito.`,'ok');
});
$('#bAvisei').onclick=e=>{if(e.detail<2)marcaAviso(true)};
$('#bNaoAvisei').onclick=e=>{if(e.detail<2)marcaAviso(false)};
// ---------- re-entrada: a OS anterior ainda está nos 90 dias? ----------
let anteriorVista=null, relogioAnterior;
function mostraAnterior(){
  const n=fOS.elements.reentrada.checked?limpa('anterior',fOS.elements.anterior.value):'';
  if(n===anteriorVista)return;
  anteriorVista=n;clearTimeout(relogioAnterior);$('#infoAnterior').textContent='';
  if(!/^\d{1,9}$/.test(n)||+n===atual?.num)return;
  relogioAnterior=setTimeout(async()=>{
    let t;
    try{
      const o=await api('/api/os/'+n), v=o.status==='concluido'&&o.saida&&noventaDias(o.saida);
      t=`OS nº ${o.num}, ${o.cliente}, ${equipamento(o)}: `+(v?`entregue ${haDias(o.saida)}, ${v.texto}`:o.saida?`${SITUACOES[o.status].toLowerCase()}, saiu ${haDias(o.saida)}`:`ainda não foi entregue (${SITUACOES[situacao(o)]})`);
    }catch(e){
      if(e.status!==404){if(anteriorVista===n)anteriorVista=null;return} // sem conexão: pergunta de novo na próxima vez
      t=`A OS nº ${n} não está neste programa.`;
    }
    if(anteriorVista===n)$('#infoAnterior').textContent=t;
  },300);
}
// ---------- outras OS do mesmo cliente ----------
let historicoDe='', relogioHistorico;
function pedeHistorico(){
  const cliente=limpa('cliente',fOS.elements.cliente.value), telefone=fOS.elements.telefone.value.replace(/\D/g,''), chaveH=[cliente,telefone,atual?.num||''].join('|');
  if(fOS.hidden&&!atual&&!cliente){historicoDe='';$('#historico').hidden=true;return}
  if(chaveH===historicoDe)return;
  historicoDe=chaveH;clearTimeout(relogioHistorico);
  if(cliente.length<3&&telefone.length<10){$('#historico').hidden=true;return}
  relogioHistorico=setTimeout(async()=>{
    let r;
    try{r=await api('/api/clientes/historico?'+new URLSearchParams({cliente,telefone,num:atual?.num||''}))}
    catch(e){if(historicoDe===chaveH){historicoDe='';$('#historico').hidden=true}return}
    if(historicoDe===chaveH)mostraHistorico(r,cliente,telefone);
  },350);
}
function mostraHistorico(r,cliente,telefone){
  const q=$('#historico'), n=r.quantidade;
  q.hidden=!n;if(!n){q.replaceChildren();return}
  const titulo=document.createElement('b'), ul=document.createElement('ul');
  titulo.textContent=atual?`Outras OS deste cliente: ${n}`:`Este cliente já tem ${n} OS`;
  ul.replaceChildren(...r.os.map(o=>{
    const li=document.createElement('li'), b=document.createElement('button');
    b.type='button';b.textContent='nº '+o.num;b.title='Abrir a OS nº '+o.num;b.onclick=e=>{if(e.detail<2)abrir(o.num)};
    // pessoas diferentes podem ter o mesmo nome, e uma família, o mesmo telefone
    const outro=simples(o.cliente)!==simples(cliente)?`mesmo telefone, em nome de ${o.cliente}`:telefone.length>=10&&o.telefone.replace(/\D/g,'')!==telefone?`mesmo nome, outro telefone: ${o.telefone}`:'';
    li.append(b,[data(o.data),equipamento(o),SITUACOES[o.status]+(o.saida?`, saiu ${haDias(o.saida)}`:''),outro].filter(Boolean).join(' · '));
    return li;
  }));
  if(n>r.os.length){const li=document.createElement('li');li.textContent=`e mais ${n-r.os.length}. Para ver todas, busque pelo nome ou pelo telefone.`;ul.append(li)}
  q.replaceChildren(titulo,ul);
}
// endereços escritos nos detalhes internos viram links para clicar; só http e https
let linksNaTela='';
function mostraLinks(){
  const lista=[...new Set(fOS.elements.interno.value.match(/https?:\/\/[^\s<>"']+/gi)||[])].map(t=>t.replace(/[.,;:!?)\]]+$/,'')).filter(t=>URL.canParse(t)).slice(0,20);
  if(lista.join(' ')===linksNaTela)return;
  linksNaTela=lista.join(' ');
  $('#links').replaceChildren(...lista.map(t=>{
    const a=document.createElement('a');a.href=t;a.target='_blank';a.rel='noopener noreferrer';a.textContent='Abrir '+t;a.title=t;
    return a;
  }));
}
// concluir pede o nome de quem entregou, e cancelar, o motivo: já leva o cursor até lá
// aguardando retirada, concluída ou cancelada não tem prioridade: a caixa se desmarca sozinha. Desistiu antes de salvar: volta como estava
const semPrioridade=()=>['retirada','concluido','cancelado'].includes(fOS.elements.status.value);
let tinhaPrioridade=false;
// máquina entregue é OS concluída ou cancelada. Voltou para outra etapa: o nome sai. Desistiu antes de salvar: volta
let nomeTirado='';
const entregueSemFim=()=>!!fOS.elements.entregue.value.trim()&&!FINAIS.includes(fOS.elements.status.value);
fOS.elements.status.onchange=()=>{
  const caixa=fOS.elements.prioridade, quem=fOS.elements.entregue;
  if(entregueSemFim()){nomeTirado=quem.value;quem.value=''}
  else if(FINAIS.includes(fOS.elements.status.value)&&nomeTirado&&!quem.value.trim()){quem.value=nomeTirado;nomeTirado=''}
  if(semPrioridade()){tinhaPrioridade||=caixa.checked;caixa.checked=false}
  else if(tinhaPrioridade){caixa.checked=true;tinhaPrioridade=false}
  valida();if(!$('#avisoEntregue').hidden)fOS.elements.entregue.focus();
  if(fOS.elements.status.value==='cancelado'&&!fOS.elements.motivo.value.trim())fOS.elements.motivo.focus();
};
// preencheu quem entregou sem mudar a etapa: pergunta na hora como o serviço terminou
let tocou={};
document.addEventListener('pointerdown',e=>{tocou={botao:e.target.closest?.('button'),quando:performance.now()}},true);
fOS.elements.entregue.onchange=()=>{
  if(tocou.botao&&performance.now()-tocou.quando<700)return; // saiu do campo para clicar em um botão: o Salvar pergunta
  if(entregueSemFim())perguntaFim();
};
const fim=$('#fim');
function perguntaFim(){ // devolve true quando a etapa e o nome passam a combinar
  if(fim.open)return Promise.resolve(false);
  $('#fimTitulo').textContent='Entregue por '+fOS.elements.entregue.value.trim().toUpperCase();
  fim.returnValue='';fim.showModal();
  return new Promise(pronto=>{fim.onclose=()=>{
    const r=fim.returnValue;
    if(!r)return pronto(false);
    if(r==='nao'){fOS.elements.entregue.value='';valida()}
    else{fOS.elements.status.value=r;fOS.elements.status.onchange()}
    marcaSujo();pronto(true);
  }});
}
fim.onclick=e=>{const b=e.target.closest('button');if(b&&e.detail<2)fim.close(b.value)};
$('#bItem').onclick=()=>{linhaItem().querySelector('.desc').focus();marcaSujo()};
// clique que sobrou de um clique duplo na lista não pode acertar nada dentro da OS que acabou de abrir
for(const t of ['mousedown','click','dblclick'])fOS.addEventListener(t,e=>{
  const passou=performance.now()-abertaEm;
  // clique simples em um campo só põe o cursor nele: ignorar faria a pessoa digitar sem nada aparecer
  if(e.detail===1&&e.target.closest('input,select,textarea,label'))return;
  if(passou<400||(e.detail>1&&passou<900)){e.preventDefault();e.stopPropagation()}
},true);
fOS.oninput=e=>{
  if(e.target.id==='imgs')return;
  if(e.target.name==='telefone'){telSozinho=false;$('#avisoTel').textContent=''} // o aviso volta ao sair do campo
  marcaSujo();
  atualizaSoma(e.target===campoAut);
};
fLoja.oninput=e=>{if(e.target.id!=='arq')sujoLoja=true};

// OS nova usa sempre o dia atual; OS já salva mantém a data de abertura
function mostraData(){$('#data').textContent=data(atual?atual.data:hoje());mostraSaida()}
// data de saída: o dia em que preencheram "Entregue por". Quem grava é o servidor, com esta mesma regra
function mostraSaida(){
  const nome=limpa('entregue',fOS.elements.entregue.value), status=fOS.elements.status.value, concluida=atual?.status==='concluido';
  let dia='';
  if(nome)dia=atual?.saida||(!atual||nome!==atual.entregue||status==='concluido'&&!concluida?hoje():'');
  $('#saida').textContent=data(dia)||'—';
  const v=dia&&status==='concluido'?noventaDias(dia):null;
  $('#garantia90').textContent=v?`Entregue ${haDias(dia)}. ${maiuscula(v.texto)}`:'';$('#garantia90').className=v?.dentro?'dentro':'';
}
setInterval(mostraData,30000);

// depois de uma restauração, o mesmo número pode ser outra OS: o ident diferente denuncia
const outraOS=o=>!!(atual&&o&&atual.num===o.num&&atual.ident!==o.ident);
const mesmoCliente=(a,b)=>String(a.cliente).trim().toLowerCase()===String(b.cliente).trim().toLowerCase();
function preencher(o,pendentes=[],apagar=[]){
  fechaEstado();
  if(outraOS(o)){pendentes.forEach(f=>f.confirmar=true);apagar=[]} // foto da OS antiga só vai para esta se a pessoa confirmar
  esperaCampo=false;
  edicao++;atual=o;chave=codigoUnico();enviados=new Set();anteriorVista=null;historicoDe='';$('#historico').hidden=true;
  sujoDados=false;tinhaPrioridade=false;nomeTirado='';telSozinho=false;telAceito=null;itensRemovidos=[];$('#bDesfazer').hidden=true;
  const v=o||{telefone:DDD};
  for(const k of Object.keys(CAMPOS)){
    if(k==='atendente'||k==='tecnico')montaPapel(k,v[k]);
    else if(MARCAS.includes(k))fOS.elements[k].checked=!!v[k];
    else fOS.elements[k].value=k==='autorizado'?arruma(v[k]):k==='status'?limpa(k,v[k]):v[k]??'';
  }
  manual=!!String(v.autorizado??'').trim();
  $('#itens tbody').replaceChildren();
  (o?.itens?.length?o.itens:[null]).forEach(linhaItem);
  removidas=[...apagar];
  for(const f of fotos)if(f.blob&&!pendentes.includes(f))URL.revokeObjectURL(f.url);
  fotos=uneFotos(o,pendentes);
  mostraFotos();mostraData();mostraTitulo(o&&fotosPendentes()?'alterações não salvas':'');mostraMudou('');atualizaSoma();mostraAvisoTel();
  $('#bDel').hidden=!o;
  desmontaFolha(); // nunca imprimir a folha de outra OS
}
const fotosDe=o=>(o?.fotos||[]).filter(f=>!removidas.includes(f.id)).map(f=>({id:f.id,url:f.url}));

// fotos do servidor + as que ainda faltam enviar, sem repetir a que chegou lá mas cuja resposta se perdeu
function uneFotos(o,novas){
  const la=fotosDe(o);
  return [...la,...novas.filter(f=>!la.some(x=>x.id===f.id))];
}

async function abrir(n){
  if(!podeSair())return false;
  const p=++pedido, m=mudancas+mudancasFotos;
  let o=null;
  if(n!==null){
    try{o=await api('/api/os/'+n)}
    catch(e){
      if(p===pedido){avisa(`Não foi possível abrir a OS nº ${n}. ${e.message}`,'erro');if(e.status===404)listar()}
      return false;
    }
    // outra tela foi pedida nesse meio tempo: esta resposta chegou atrasada
    if(p!==pedido||ocupado||(m!==mudancas+mudancasFotos&&!podeSair()))return false;
  }
  preencher(o);ir('vOS');window.scrollTo(0,0);abertaEm=performance.now();
  carregaClientes();carregaEstados();
  return true;
}
async function carregaClientes(){
  try{
    clientes=(await api('/api/clientes')).clientes||[];
    if(sugerindo)sugere(); // a pessoa começou a digitar antes de a lista chegar
  }catch(e){}
}
// cliente conhecido traz o telefone. Se depois o cliente mudar, o telefone que o programa pôs muda junto (ou sai);
// o que a pessoa digitou nunca é trocado
function telefoneDoCliente(){
  const nome=fOS.elements.cliente.value.trim().toLowerCase(), tel=fOS.elements.telefone;
  if(limpa('telefone',tel.value)&&!telSozinho)return;
  const c=nome&&clientes.find(x=>String(x.cliente).trim().toLowerCase()===nome), novo=c&&arrumaTel(c.telefone)||DDD;
  if(tel.value===novo||(novo===DDD&&!tel.value))return;
  tel.value=novo;telSozinho=novo!==DDD;marcaSujo();valida();mostraAvisoTel();
}
fOS.elements.cliente.onchange=telefoneDoCliente;
// nomes de outras OS, para escolher em vez de digitar de novo: cada palavra digitada tem que aparecer no nome, sem diferenciar acento
const campoCli=fOS.elements.cliente, caixaCli=$('#sugestoes');
let sugerindo=false, marcada=-1;
function fechaSugestoes(){
  sugerindo=false;marcada=-1;caixaCli.hidden=true;caixaCli.replaceChildren();
  campoCli.setAttribute('aria-expanded','false');campoCli.removeAttribute('aria-activedescendant');
}
function sugere(){
  sugerindo=true;marcada=-1;campoCli.removeAttribute('aria-activedescendant');
  const q=simples(campoCli.value), partes=q.split(/\s+/);
  const nota=n=>n.startsWith(q)?0:partes.every(p=>(' '+n).includes(' '+p))?1:2; // começo do nome, começo de palavra, meio
  const achados=!q?[]:clientes.map(c=>({c,n:simples(c.cliente)})).filter(x=>partes.every(p=>x.n.includes(p)))
    .sort((a,b)=>nota(a.n)-nota(b.n)||(a.n<b.n?-1:a.n>b.n?1:0)).slice(0,8);
  const mostra=achados.length>0&&!(achados.length===1&&achados[0].n===q); // já é esse nome: nada a escolher
  caixaCli.replaceChildren(...(mostra?achados:[]).map(({c},i)=>{
    const li=document.createElement('li'), nome=document.createElement('b'), tel=document.createElement('small');
    li.id='sugestao'+i;li.setAttribute('role','option');nome.textContent=c.cliente;tel.textContent=c.telefone;
    li.append(nome,tel);li.onclick=()=>escolheCliente(c);return li;
  }));
  const abriu=mostra&&caixaCli.hidden;
  caixaCli.hidden=!mostra;caixaCli.scrollTop=0;
  // no celular, a lista ficaria atrás do teclado: sobe a página até o campo ficar no alto
  const v=window.visualViewport, fundo=v?v.offsetTop+v.height:innerHeight;
  if(abriu&&caixaCli.getBoundingClientRect().bottom>fundo)window.scrollBy(0,campoCli.getBoundingClientRect().top-70);
  campoCli.setAttribute('aria-expanded',String(mostra));
}
function escolheCliente(c){
  poeValor(campoCli,c.cliente);fechaSugestoes();
  telefoneDoCliente();campoCli.focus();
}
campoCli.addEventListener('input',sugere);
campoCli.addEventListener('blur',fechaSugestoes);
caixaCli.onmousedown=e=>e.preventDefault(); // o cursor continua no campo, senão a lista fecharia antes do clique
campoCli.addEventListener('keydown',e=>{
  if(caixaCli.hidden)return;
  const n=caixaCli.children.length;
  if(e.key==='ArrowDown'||e.key==='ArrowUp'){
    e.preventDefault();caixaCli.children[marcada]?.removeAttribute('aria-selected');
    marcada=e.key==='ArrowDown'?(marcada+1)%n:(marcada<=0?n:marcada)-1;
    const li=caixaCli.children[marcada];li.setAttribute('aria-selected','true');li.scrollIntoView({block:'nearest'});campoCli.setAttribute('aria-activedescendant',li.id);
  }else if(e.key==='Enter'&&marcada>=0){e.preventDefault();caixaCli.children[marcada].click()} // só escolhe: não salva a OS
  else if(e.key==='Enter'||e.ctrlKey||e.metaKey)fechaSugestoes();
  else if(e.key==='Escape'){e.preventDefault();fechaSugestoes()}
});
// ---------- estado do equipamento: completa o que está sendo digitado, como no Excel ----------
// Compara com os outros campos da ficha (o de cima primeiro) e com as outras OS. No computador, o resto aparece em cinza e Tab aceita;
// no celular, aparece um bloquinho para tocar. Nada entra no campo sem a pessoa aceitar
const ESTADO=['tampaSup','tampaInf','teclado','tela'], SEPARA=/(\s*[,;\/]\s*)/, LETRA=/[\p{L}\p{N}]/u;
// sem acento e em minúsculas, mas com o mesmo tamanho do original: a posição vale nos dois
const plano=t=>Array.from(t,c=>{const x=c.normalize('NFD').replace(/[\u0300-\u036f]/g,'').toLowerCase();return x.length===c.length?x:c}).join('');
const letras=t=>[...t].filter(c=>LETRA.test(c)).length;
// onde começa cada palavra, e se ela abre um trecho (vem no início ou depois de vírgula)
const inicios=t=>[...t.matchAll(/[^\s,;\/]+/g)].map(m=>({i:m.index,trecho:!m.index||/[,;\/]\s*$/.test(t.slice(0,m.index))}));
function fonte(texto,vezes,longe){
  const t=String(texto??'').normalize('NFC').replace(/\s+/g,' ').replace(/^[\s,;\/]+|[\s,;\/]+$/g,''), p=plano(t);
  return {t,p,vezes,longe,comecos:inicios(p)};
}
let estados=[], usoPalavra=new Map(), usoTrecho=new Map(), sugestao=null, digitando=null, compondo=false, aceitando=false;
async function carregaEstados(){
  try{
    estados=((await api('/api/estados')).textos||[]).map(x=>fonte(x.texto,x.vezes,9));
    contaUso();
    if(digitando&&digitando===document.activeElement&&!sugestao)sugereEstado(digitando); // começou a digitar antes de a lista chegar
  }catch(e){} // sem a lista, ainda completa com os outros campos da ficha
}
// quanto a loja usa cada palavra e cada expressão até a vírgula: a mais comum ganha, e a digitada errado perde
const trechoEm=(f,i)=>/^[^,;\/]*/.exec(f.p.slice(i))[0].trim();
function contaUso(){
  usoPalavra=new Map();usoTrecho=new Map();
  const soma=(m,k,n)=>m.set(k,(m.get(k)||0)+n);
  for(const f of estados)for(const {i} of f.comecos){soma(usoPalavra,/^[^\s,;\/]+/.exec(f.p.slice(i))[0],f.vezes);soma(usoTrecho,trechoEm(f,i),f.vezes)}
}
// o que falta escrever, sem repetir trecho que já está no campo; '' = nada a sugerir
function restoDe(q,resto){
  const antes=q.split(/[,;\/]/).map(x=>x.trim()), aberto=antes.pop(), ja=new Set(antes.filter(Boolean)), partes=resto.split(SEPARA);
  let fica='';
  for(let i=0;i<partes.length;i+=2){
    const chave=(i?'':aberto+(/\s$/.test(q)&&aberto?' ':''))+plano(partes[i]), limpo=chave.replace(/\s+/g,' ').trim();
    if(ja.has(limpo)){if(!i&&aberto)return '';continue} // o trecho que está sendo escrito já existe
    fica+=(i&&(fica||aberto)?partes[i-1]:'')+partes[i];ja.add(limpo);
  }
  return fica;
}
function completaCom(q,fontes,toque){
  const solto=!LETRA.test(q.slice(-1)); // terminou em espaço ou vírgula
  for(const {i,trecho} of inicios(q)){ // do texto inteiro até só a última palavra: quanto mais combina, melhor
    const parte=q.slice(i);
    if(letras(parte)<(trecho?2:solto?4:3))continue;
    let melhor=null;
    for(const f of fontes)for(const c of f.comecos){
      if(!f.p.startsWith(parte,c.i))continue;
      const fim=c.i+parte.length, resto=restoDe(q,f.t.slice(fim));
      if(resto.trim().length<2)continue;
      // palavra já completa: no computador, Tab tem que continuar indo para o próximo campo
      if(!toque&&!solto&&!LETRA.test(resto[0]))continue;
      const palavra=/[^\s,;\/]*$/.exec(q)[0]+plano(/^[^\s,;\/]*/.exec(resto)[0]), nota=[-f.longe,c.trecho?1:0,usoPalavra.get(palavra)||0,usoTrecho.get(trechoEm(f,c.i))||0,f.vezes];
      const k=melhor?nota.findIndex((n,j)=>n!==melhor.nota[j]):0;
      if(!melhor||k>=0&&nota[k]>melhor.nota[k])melhor={nota,resto,trecho:q.slice(i)};
    }
    if(melhor)return melhor;
  }
  return null;
}
const noCelular=()=>matchMedia('(pointer:coarse),(max-width:640px)').matches;
const partesDo=campo=>{const d=campo.closest('.estado');return {cinza:d.querySelector('.fantasma'),bloco:d.querySelector('.completa')}};
function fechaEstado(){
  if(sugestao){const {cinza,bloco}=partesDo(sugestao.campo);cinza.classList.remove('tem');cinza.children[0].textContent=cinza.children[1].textContent='';bloco.hidden=true}
  sugestao=null;digitando=null;
}
const noFim=c=>c.selectionStart===c.value.length&&c.selectionEnd===c.value.length;
function sugereEstado(campo){
  fechaEstado();digitando=campo;
  const v=campo.value.normalize('NFC');
  if(v.length!==campo.value.length||!noFim(campo))return;
  const n=ESTADO.indexOf(campo.name), perto=[...ESTADO.slice(0,n).reverse(),...ESTADO.slice(n+1)].map((k,i)=>fonte(fOS.elements[k].value,1,i));
  const toque=noCelular(), r=completaCom(plano(v),[...perto,...estados],toque);
  if(!r)return;
  sugestao={campo,resto:r.resto};
  const {cinza,bloco}=partesDo(campo), [antes,depois]=cinza.children;
  if(!toque){antes.textContent=campo.value;depois.textContent=r.resto;cinza.classList.add('tem');acompanha(campo)}
  // no computador, o bloquinho só aparece quando o texto em cinza não cabe no campo
  if(toque||cinza.scrollWidth>cinza.clientWidth){
    bloco.children[0].textContent=toque?'Completar':'Tab';
    bloco.children[1].textContent=v.slice(v.length-r.trecho.length)+r.resto;
    bloco.hidden=false;
    // no celular, o bloquinho não pode ficar atrás do teclado
    const j=window.visualViewport, fundo=j?j.offsetTop+j.height:innerHeight;
    if(bloco.getBoundingClientRect().bottom>fundo)window.scrollBy(0,campo.getBoundingClientRect().top-90);
  }
}
const acompanha=campo=>{partesDo(campo).cinza.scrollLeft=campo.scrollLeft}; // texto maior que o campo: os dois rolam juntos
function aceitaEstado(){
  const {campo,resto}=sugestao, v=(campo.value+resto).toUpperCase(), direto=compondo||noCelular();
  fechaEstado();aceitando=true;
  campo.focus();
  if(!direto)campo.select();
  // insertText mantém o Ctrl+Z; no teclado do celular, que ainda está compondo a palavra, ele trocaria só um pedaço
  if(direto||!document.execCommand('insertText',false,v)){campo.value=v;campo.dispatchEvent(new Event('input',{bubbles:true}))}
  aceitando=false;
  campo.setSelectionRange(v.length,v.length);campo.scrollLeft=campo.scrollWidth;
}
for(const k of ESTADO){
  const campo=fOS.elements[k], {bloco}=partesDo(campo);
  campo.addEventListener('input',e=>{
    if(aceitando)return;
    if(/^(delete|history)/.test(e.inputType||''))fechaEstado(); // apagando ou desfazendo: não oferece de volta o que a pessoa tirou
    else sugereEstado(campo);
  });
  campo.addEventListener('compositionstart',()=>{compondo=true});
  campo.addEventListener('compositionend',()=>{compondo=false});
  campo.addEventListener('blur',()=>{compondo=false;fechaEstado()});
  campo.addEventListener('scroll',()=>acompanha(campo));
  for(const t of ['keyup','click'])campo.addEventListener(t,()=>{if(sugestao&&!noFim(campo))fechaEstado()});
  campo.addEventListener('keydown',e=>{
    if(!sugestao)return;
    if(e.key==='Tab'&&!e.shiftKey&&!e.ctrlKey&&!e.altKey&&!e.metaKey&&noFim(campo)){e.preventDefault();aceitaEstado()}
    else if(e.key==='Escape'){e.preventDefault();fechaEstado()}
    else if(e.key==='Enter'||e.ctrlKey||e.metaKey)fechaEstado();
  });
  bloco.onmousedown=e=>e.preventDefault(); // o cursor e o teclado do celular continuam no campo
  bloco.onclick=()=>{if(sugestao)aceitaEstado()};
}
// Enter e Ctrl+S salvam sem sair do campo: faz aqui o que a saída do campo faria
function ajustaCampos(){
  const prazo=fOS.elements.prazo;
  poeValor(prazo,arrumaPrazo(prazo.value));
  telefoneDoCliente();
  if(campoTel.value!==atual?.telefone)poeTel(); // o telefone que já estava gravado não muda sozinho
  valida();mostraAvisoTel();
}

// ---------- salvar ----------
function perguntaConflito(a){
  const meu=lerOS(), d=$('#conflito'), trocada=outraOS(a)&&!mesmoCliente(a,atual), novas=fotos.some(f=>f.nova);
  const campos=Object.keys(CAMPOS).filter(k=>limpa(k,a[k])!==meu[k]).map(k=>CAMPOS[k]);
  if(conteudo({itens:a.itens})!==conteudo({itens:meu.itens}))campos.push('Peças e serviços do cálculo');
  d.querySelector('h2').textContent=trocada?`A OS nº ${a.num} agora é de outro cliente`:`A OS nº ${a.num} mudou em outro computador`;
  $('#conflitoTexto').textContent=(trocada
    ?`Houve uma restauração de backup: no servidor, a OS nº ${a.num} é de ${a.cliente}. Você pode gravar o que está na tela como uma OS nova. Se abrir a versão atual, você perde o que digitou agora.`
    :'Ela foi alterada depois que você abriu. Se abrir a versão atual, você perde o que digitou agora. Se gravar a sua por cima, a alteração do outro computador é substituída.')
    +(novas?' As fotos novas continuam na tela nos dois casos.':'');
  $('#conflitoCampos').textContent=campos.length?'Diferente nas duas: '+campos.join(', ')+'.':'';
  const b=$('#conflitoGravar');b.value=trocada?'nova':'gravar';b.textContent=trocada?'Gravar a minha como OS nova':'Gravar a minha por cima';
  d.returnValue='';
  d.showModal();
  return new Promise(ok=>d.addEventListener('close',()=>ok(d.returnValue),{once:true}));
}
for(const b of document.querySelectorAll('#conflito button'))b.onclick=()=>$('#conflito').close(b.value);
// a OS que estava aberta não existe mais no servidor: o que está na tela passa a ser uma OS nova
function viraNova(){
  atual=null;chave=codigoUnico();enviados=new Set();removidas=[];
  fotos=fotos.filter(f=>f.nova);
  mostraFotos();mostraData();mostraTitulo();mostraMudou('');$('#bDel').hidden=true;
}
// grava os campos digitados; devolve true quando o servidor confirmou
async function gravaDados(){
  for(let vez=0;vez<8;vez++){
    const o=lerOS(), m=mudancas, meu=conteudo(o);
    enviados.add(meu);
    let r;
    try{
      r=atual?await api('/api/os/'+atual.num,{metodo:'PUT',json:{...o,versao:atual.versao}})
             :await api('/api/os',{metodo:'POST',json:{...o,chave}});
      if(!atual&&r.status_http===200&&conteudo(r)!==meu){
        // a primeira tentativa já tinha criado a OS, mas a resposta se perdeu e o texto mudou depois
        if(enviados.has(conteudo(r))){atual=r;continue}
        const escolha=await resolveConflito(r);
        if(escolha==='gravar'){atual=r;continue}
        return false;
      }
    }catch(e){
      const a=e.status===409&&e.dados?.atual;
      if(a){
        const deles=conteudo(a);
        if(deles===meu)r=a; // a gravação anterior tinha dado certo
        else if(atual&&(deles===conteudo(atual)||enviados.has(deles))){atual=a;continue} // só as fotos mudaram, ou era a minha gravação
        else{
          const escolha=await resolveConflito(a);
          if(escolha==='gravar'){atual=a;continue}
          if(escolha==='nova'){viraNova();continue}
          return false;
        }
      }else if(atual&&e.status===404){
        if(!confirm(`A OS nº ${atual.num} foi excluída em outro computador.\n\nGravar o que está na tela como uma OS nova?`))return false;
        viraNova();
        continue;
      }else{
        let nada='\nNada foi perdido: o que você digitou continua na tela.';
        if(!atual&&[404,409,410].includes(e.status)){
          // esta OS tinha sido gravada (a resposta se perdeu) e depois excluída: a chave antiga não serve mais
          chave=codigoUnico();enviados=new Set();
          nada+=' Clique em Salvar para gravar como uma OS nova.';
        }
        avisa(e.status===401?'Este computador precisa do código de acesso. Digite o código e clique em Salvar de novo.'+nada
          :e.status?'A OS não foi salva. '+e.message+nada
          :'A OS não foi salva: sem conexão com o servidor.'+nada+' Clique em Salvar para tentar de novo.','erro');
        return false;
      }
    }
    atual=r;enviados=new Set();
    if(mudancas===m){
      sujoDados=false;tinhaPrioridade=false;nomeTirado='';
      // com o cursor no campo, só o que está vazio é preenchido
      if(!manual&&(document.activeElement!==campoAut||!campoAut.value.trim()))poeValor(campoAut,formata(somaItens()));
    }
    mostraData();mostraMudou('');$('#bDel').hidden=false;valida();
    return true;
  }
  avisa('A OS não foi salva: ela está sendo alterada em outro computador ao mesmo tempo. Tente de novo.','erro');
  return false;
}
async function resolveConflito(a){
  const escolha=await perguntaConflito(a);
  if(escolha==='abrir'){
    const novas=fotos.filter(f=>f.nova);
    preencher(a,novas);abertaEm=performance.now();
    avisa('Aberta a versão atual da OS nº '+a.num+'.'+(novas.length?` ${novas.length} foto(s) nova(s) ainda não foram enviadas: confira e clique em Salvar.`:''));
  }
  else if(!escolha)avisa('A OS não foi salva. O que você digitou continua na tela.','erro');
  return escolha;
}
// envia as fotos novas e tira as removidas; o que falhar continua pendente
async function gravaFotos(){
  const n=atual.num, erros=[], duvida=fotos.filter(f=>f.nova&&f.confirmar);
  let mexeu=false;
  if(duvida.length){
    if(confirm(`${duvida.length} foto(s) foram anexadas antes da restauração do backup.\n\nEnviar para a OS nº ${n}, de ${atual.cliente}?`))duvida.forEach(f=>f.confirmar=false);
    else erros.push(new ErroApi('Elas continuam na tela. Para descartar uma foto, clique no ✕ dela.',400));
  }
  for(const f of fotos.filter(f=>f.nova&&!f.confirmar)){
    f.tentou=true;
    try{
      const r=await api(`/api/os/${n}/fotos`,{metodo:'POST',corpo:f.blob,prazo:60000,cabecalhos:{'Content-Type':f.blob.type,'X-Foto-Id':f.id,'X-Os-Ident':atual.ident||''}});
      URL.revokeObjectURL(f.url);
      f.nova=false;f.blob=null;f.url=r.url||'/api/fotos/'+f.id;mexeu=true;
    }catch(e){
      let erro=e;
      if(e.status===409)try{
        // ou o código da foto já existe, ou houve uma restauração e a OS com este número é outra
        const o=await api('/api/os/'+n);
        if(outraOS(o)){
          recarrega(o);
          erro=new ErroApi(`A foto não foi enviada. Houve uma restauração de backup e a OS nº ${n} do servidor não é mais a mesma: agora é de ${o.cliente}.\nA foto continua na tela, pendente. Confira o cliente antes de salvar de novo.`,409);
          erro.trocada=true;erros.unshift(erro);
          return erros;
        }
        f.id=codigoUnico();
      }catch(x){erro=x}
      erros.push(erro);
      if(erro.status===404){sujoDados=true;break} // a OS foi excluída: o próximo Salvar oferece gravar como nova
      if(!erro.status||erro.status===401)break;
    }
  }
  if(!erros.some(e=>!e.status||e.status===401))for(const id of [...removidas]){
    try{await api('/api/fotos/'+id,{metodo:'DELETE'});mexeu=true}
    catch(e){if(e.status!==404){erros.push(e);if(!e.status||e.status===401)break;continue}}
    removidas=removidas.filter(x=>x!==id);
  }
  if(mexeu)try{
    const o=await api('/api/os/'+n);
    if(conteudo(o)===conteudo(atual)){atual=o;juntaFotos(o)}
    else recarrega(o);
  }catch(e){}
  mostraFotos();
  return erros;
}function juntaFotos(o){
  const antes=fotos.map(f=>f.id).join();
  fotos=uneFotos(o,fotos.filter(f=>f.nova));
  if(fotos.map(f=>f.id).join()!==antes)mostraFotos();
}
// só pode ser chamada dentro de comTrava(); devolve true se a OS está no servidor
async function salvar(){
  ajustaCampos();
  if(entregueSemFim()&&!await perguntaFim())return false;
  if(!fOS.reportValidity())return false;
  if(lerItens().length>LIMITE_ITENS){avisa(`A OS não foi salva: o máximo é de ${LIMITE_ITENS} itens.`,'erro');return false}
  const ruim=problemaTel(campoTel.value);
  if(ruim&&campoTel.value!==atual?.telefone&&campoTel.value!==telAceito){
    if(!confirm(ruim+'\n\nSalvar assim mesmo?')){campoTel.focus();return false}
    telAceito=campoTel.value;
  }
  await preparo; // fotos que ainda estão sendo reduzidas
  if(!atual||sujoDados||atual.excluida){
    mostraTitulo('salvando…');
    if(!await gravaDados()){
      if(sujoDados||!atual)mostraTitulo('NÃO SALVA');
      return false;
    }
  }else if(!fotosPendentes()){
    mostraTitulo('salva');avisa(`A OS nº ${atual.num} já está salva.`,'ok');
    return true;
  }
  const erros=fotosPendentes()?await gravaFotos():[];
  mostraTitulo(sujoDados?'alterações não salvas':fotosPendentes()?'salva, com fotos pendentes':'salva');
  if(erros[0]?.trocada)avisa(erros[0].message,'erro');
  else if(erros.length){
    const novas=fotos.filter(f=>f.nova).length;
    avisa(`A OS nº ${atual.num} foi salva, mas ${novas?`${novas} foto(s) não foram enviadas`:'uma foto não foi removida'}. ${erros[0].message}\nClique em Salvar para tentar de novo.`,'erro');
  }else avisa(`OS nº ${atual.num} salva.`+(sujoDados?' O que você digitou depois ainda não foi salvo.':''),sujoDados?'info':'ok');
  return true;
}
fOS.onsubmit=e=>{e.preventDefault();comTrava(salvar)};

$('#bDel').onclick=()=>comTrava(async()=>{
  const n=atual.num;
  if(!confirm('Excluir definitivamente a OS nº '+n+'?'))return;
  for(let vez=0;;vez++){
    try{await api(`/api/os/${n}?versao=${atual.versao}`,{metodo:'DELETE'});break}
    catch(e){
      if(e.status===404)break; // já estava excluída
      if(e.status!==409){avisa(`A OS nº ${n} não foi excluída. ${e.message}`,'erro');return}
      let a=e.dados?.atual;
      try{a??=await api('/api/os/'+n)}catch(erro){avisa(`A OS nº ${n} não foi excluída. ${erro.message}`,'erro');return}
      if(vez<3&&conteudo(a)===conteudo(atual)){atual=a;continue}
      if(!sujoDados)preencher(a,fotos.filter(f=>f.nova),removidas);
      avisa(`A OS nº ${n} não foi excluída: ela mudou em outro computador. Confira a OS antes de excluir.`,'erro');
      return;
    }
  }
  pedido++;ir('vLista');listar();avisa(`OS nº ${n} excluída.`,'ok');
});

// ---------- fotos ----------
function mostraFotos(){
  $('#fotos').replaceChildren(...fotos.map(f=>{
    const d=document.createElement('div');d.className='foto';
    const img=new Image();img.src=f.url;img.alt='Foto do aparelho';
    img.onclick=()=>{$('#zoom img').src=f.url;$('#zoom').showModal()};
    const x=document.createElement('button');x.type='button';x.textContent='✕';x.title='Remover foto';
    x.onclick=e=>{
      if(e.detail>1)return;
      if(ocupado){avisa('Aguarde: ainda estou salvando.');return}
      if(!confirm('Remover esta foto?'))return;
      fotos=fotos.filter(y=>y!==f);
      // a que já foi (ou pode ter sido) enviada só sai do servidor ao salvar
      if(!f.nova||f.tentou)removidas.push(f.id);
      if(f.nova)URL.revokeObjectURL(f.url);
      mudouFotos();
    };
    d.append(img,x);
    if(f.nova){const s=document.createElement('small');s.textContent=f.tentou?'envio pendente':'salva junto com a OS';d.append(s)}
    return d;
  }));
}
// reduz a foto antes de guardar: no máximo 1600 px, em JPEG
async function reduzFoto(arquivo){
  const bmp=await createImageBitmap(arquivo,{imageOrientation:'from-image'});
  const k=Math.min(1,1600/Math.max(bmp.width,bmp.height));
  const c=document.createElement('canvas');
  c.width=Math.max(1,Math.round(bmp.width*k));c.height=Math.max(1,Math.round(bmp.height*k));
  const g=c.getContext('2d');g.fillStyle='#fff';g.fillRect(0,0,c.width,c.height);
  g.drawImage(bmp,0,0,c.width,c.height);bmp.close();
  return new Promise((ok,erro)=>c.toBlob(b=>b?ok(b):erro(new Error('imagem inválida')),'image/jpeg',.8));
}
function mudouFotos(){mudancasFotos++;mostraFotos();if(atual&&!ocupado)mostraTitulo('alterações não salvas')}
function anexar(arquivos){
  if(!arquivos.length)return;
  const e=edicao;
  preparando++;
  preparo=preparo.then(async()=>{
    const falhas=[];
    for(const a of arquivos){
      try{
        const blob=await reduzFoto(a);
        if(e!==edicao)return; // outra OS foi aberta nesse meio tempo
        fotos.push({id:codigoUnico(),blob,url:URL.createObjectURL(blob),nova:true});
        mudouFotos();
      }catch(erro){falhas.push(a.name)}
    }
    if(falhas.length)avisa('Não consegui abrir como imagem (use JPG ou PNG):\n'+falhas.join('\n'),'erro');
  }).finally(()=>preparando--);
}
// No Android, escolher imagem abre direto a galeria: a tela pergunta antes, câmera ou galeria.
// O iPhone já pergunta sozinho, e no computador não há o que escolher
const deOnde=$('#deOnde');
$('#bFoto').onclick=()=>{
  if(matchMedia('(pointer:coarse)').matches&&!noIphone())deOnde.showModal();
  else $('#imgs').click();
};
$('#fotoCamera').onclick=()=>{deOnde.close();$('#camera').click()};
$('#fotoGaleria').onclick=()=>{deOnde.close();$('#imgs').click()};
$('#fotoCancela').onclick=()=>deOnde.close();
deOnde.onclick=e=>{if(e.target===deOnde)deOnde.close()}; // tocar fora fecha
for(const c of ['#imgs','#camera'])$(c).onchange=e=>{const l=[...e.target.files];e.target.value='';anexar(l)};
const area=$('#area');
area.ondragover=e=>{e.preventDefault();area.classList.add('sobre')};
area.ondragleave=()=>area.classList.remove('sobre');
area.ondrop=e=>{e.preventDefault();area.classList.remove('sobre');anexar([...e.dataTransfer.files])};
// arquivo solto fora do quadro não pode tirar a página da tela
for(const t of ['dragover','drop'])window.addEventListener(t,e=>{if([...(e.dataTransfer?.types||[])].includes('Files'))e.preventDefault()});
$('#zoom button').onclick=()=>$('#zoom').close();

// ---------- impressão ----------
let LOGO='/logo.png';
// guarda o logo na memória: a impressão sai completa mesmo se o servidor cair
fetch(LOGO).then(r=>r.ok?r.blob():Promise.reject()).then(b=>{LOGO=URL.createObjectURL(b)}).catch(()=>{});
function folha(o,textos){
  const l=(a,b,cl='')=>`<div class="l"><b>${esc(a)}</b><span class="${cl}">${esc(b)}</span></div>`;
  // valores na coluna da esquerda, ao lado do relato; itens descritos logo abaixo
  const lista=o.itens||[];
  const valores=lista.filter(i=>i.valor).map(i=>dec(i.valor));
  const relato=(o.relato||'').split('\n').filter(t=>t.trim());
  const calculo=Array.from({length:Math.max(valores.length,relato.length)},(_,i)=>l(valores[i]||'',relato[i]||'')).join('');
  const itens=lista.map(i=>`<div class="l"><b></b><span>${[esc(i.desc),i.valor&&`<em class="preco">${esc(dec(i.valor))}</em>`].filter(Boolean).join(' - ')}</span></div>`).join('');
  const total=String(o.autorizado??'').trim()?lerCentavos(o.autorizado):lista.reduce((t,i)=>t+lerCentavos(i.valor),0);
  return `<div class="folha">
    <img class="logo" src="${esc(LOGO)}" alt="Logo">
    <div class="l nos"><b>OS Nº</b><span>${esc(o.num)}</span>${o.reentrada||o.garantia||o.expresso?`<div class="avisos">${o.reentrada||o.garantia?`<div class="pilha">${o.reentrada?`<em class="re">Re-entrada${o.anterior?' da OS nº '+esc(o.anterior):''}</em>`:''}${o.garantia?'<em class="re ga">Garantia</em>':''}</div>`:''}${o.expresso?'<em class="re ex">Balcão expresso</em>':''}</div>`:''}</div>
    <div class="topo">
      ${l('Atendente',o.atendente)}${l('Data',data(o.data))}${l('Cliente',o.cliente)}${l('Telefone',o.telefone)}${l('Senha do S.O',o.senha,'senha')}
      <div class="l"></div><div class="l"></div>
      ${l('Equipamento',equipamento(o))}${l('Peças',o.pecas)}
      <div class="rot">Técnico:</div><div class="cx"><span>${esc(o.tecnico)}</span></div>
      <div class="rot dois">Entregue por:</div><div class="cx dois"><span>${esc(o.entregue)}</span></div>
    </div>
    <div class="sec">${l('Cálculo','')}</div>
    <div class="sec vals">${calculo}</div>
    <div class="sec">${itens}</div>
    <div class="cond">${l('Tampa superior:',o.tampaSup)}${l('Tampa inferior:',o.tampaInf)}${l('Base teclado:',o.teclado)}${l('Tela:',o.tela)}</div>
    <div class="aviso">${esc(textos.aviso)}</div>
    <div class="atencao">${esc(textos.atencao)}</div>
    <div class="fim">${l('Prazo de entrega:',data(o.prazo))}${l('Valor autorizado:',brl(total))}</div>
    <div class="assina">Assinatura do cliente</div>
    <div class="retira"><b>Retirada sem ordem de serviço</b><p>Para retirar, apresente esta via.<br>Em caso de extravio, preencha os dados abaixo, confirmando que recebeu o serviço e a máquina desta O.S.</p><div><span>Assinatura</span><span>CPF</span><span>Data</span></div></div>
    <div class="nomeFim">${esc(o.cliente)}</div>
  </div>`;
}
// sem folha pronta para o que está na tela, a impressão pelo menu do navegador sai só com este aviso
function desmontaFolha(){
  const p=$('#print');
  folhaDe=null;p.className='';p.style.paddingTop='';p.innerHTML='<p class="semFolha">Use o botão Imprimir (A4)</p>';
}
const estaFolha=()=>atual&&[edicao,mudancas,atual.num,conteudo(atual)].join('/');
window.addEventListener('beforeprint',()=>{if(!folhaDe||folhaDe!==estaFolha())desmontaFolha()});
const MARGEM=15, ESCALA=.85; // margem em volta da folha, em mm, e tamanho normal da letra (1 = 13 pt)
// devolve a escala usada, ou 0 se a folha foi desmontada no meio porque algo mudou na tela
async function montaFolha(o,textos){
  const p=$('#print');
  desmontaFolha();
  p.innerHTML=folha(o,textos);
  const f=p.firstElementChild, max=(297-2*MARGEM-2)*96/25.4;
  // com limite de tempo: se o navegador não responder, a folha sai assim mesmo
  await Promise.race([Promise.all([...[...p.querySelectorAll('img')].map(i=>i.decode().catch(()=>{})),document.fonts.ready]),new Promise(r=>setTimeout(r,2500))]);
  if(p.firstElementChild!==f)return 0;
  p.className='medir';

  // com muitos itens, reduz a folha para continuar em uma única página A4
  const reduz=z=>{f.style.zoom=z;f.style.width=(210-2*MARGEM)/z+'mm'};
  const cabe=z=>{reduz(z);return f.getBoundingClientRect().height<=max};
  let escala=ESCALA;
  if(!cabe(escala)){
    let menor=.01;
    while(escala-menor>.005){const z=(escala+menor)/2;if(cabe(z))menor=z;else escala=z}
    escala=menor;
    while(escala>.02&&!cabe(escala))escala-=.01;
    // folga extra: em escalas pequenas as linhas finas não encolhem junto
    if(escala<.75)reduz(escala*.95);
  }
  // nomes compridos nos quadros da direita: diminui a letra até caber, com folga
  for(const cx of p.querySelectorAll('.cx')){
    const s=cx.firstElementChild, q=cx.getBoundingClientRect();
    const passa=()=>{const r=s.getBoundingClientRect();return r.height>q.height*.92||r.width>q.width*.99};
    for(let t=13;t>.5&&passa();t-=t>4?.5:.25)s.style.fontSize=t+'pt';
  }
  // sobrou espaço: sobe o logo e desce as assinaturas, até a margem
  const sobra=297-2*MARGEM-f.getBoundingClientRect().height*25.4/96;
  f.style.setProperty('--folga',Math.max(0,Math.min(13.5,sobra*.48))/f.style.zoom+'mm');
  // no meio da folha: o mesmo espaço em cima e embaixo (6 mm já são da página)
  p.style.paddingTop=(297-f.getBoundingClientRect().height*25.4/96)/2-6+'mm';
  p.className='';folhaDe=estaFolha();
  return escala;
}
// o Safari do iPhone só abre a impressão no próprio toque: a folha, que demora por causa do servidor, fica pronta antes, e outro botão imprime
const noIphone=()=>/iPhone|iPad|iPod/.test(navigator.userAgent)||/Macintosh/.test(navigator.userAgent)&&navigator.maxTouchPoints>1;
const folhaPronta=$('#folhaPronta');
let tituloDaTela='';
function mostraFolhaPronta(nome){
  tituloDaTela=document.title;document.title=nome; // lá a impressão não segura a página: o nome fica até fechar
  $('#folhaDica').textContent=navigator.standalone
    ?'Não abriu? Abra o programa pelo Safari, em '+location.host+', e imprima por lá.'
    :'Não abriu? Com este aviso aberto, toque em Compartilhar no Safari (o quadrado com a seta) e escolha Imprimir.';
  const b=$('#folhaImprime');b.disabled=vigiando;
  folhaPronta.showModal();
  // um pedido ao servidor no meio pode fazer o Safari adiar a impressão: espera terminar. Com o aviso aberto, a tela não faz outros
  const t=setInterval(()=>{if(!vigiando||!folhaPronta.open){clearInterval(t);b.disabled=false}},60);
}
$('#folhaImprime').onclick=()=>window.print(); // nada antes: tem que ser no próprio toque
$('#folhaFecha').onclick=()=>folhaPronta.close();
folhaPronta.onclose=()=>{document.title=tituloDaTela};
const imprimir=()=>comTrava(async()=>{
  ajustaCampos();
  const m=mudancas;
  const mudou=()=>{
    if(mudancas===m)return false;
    avisa('Não imprimi: a OS mudou na tela depois que você clicou em Imprimir. Confira e clique de novo.','erro');
    return true;
  };
  // OS sem alterações não precisa ser gravada de novo
  if((!atual||sujo())&&!await salvar())return;
  if(mudou())return;
  // a folha sai sempre com a versão mais recente do servidor; sem conexão, com a que está na tela
  const n=atual.num;
  let nova=null;
  try{nova=await api('/api/os/'+n)}
  catch(e){
    if(e.status===404){
      if(!confirm(`A OS nº ${n} foi excluída em outro computador.\n\nImprimir mesmo assim o que está na tela?`))return;
    }else if(e.status){avisa('Não foi possível imprimir. '+e.message,'erro');return}
  }
  if(mudou())return;
  if(nova&&conteudo(nova)!==conteudo(atual)){
    const trocada=outraOS(nova)&&!mesmoCliente(nova,atual);
    poeNova(nova);
    if(trocada){avisa(`Não imprimi: houve uma restauração de backup e a OS nº ${n} agora é de ${nova.cliente}. Confira antes de imprimir.`,'erro');return}
    avisa(`A OS nº ${n} mudou em outro computador. A tela foi atualizada e a folha sai com a versão nova.`);
  }else if(nova){atual=nova;juntaFotos(nova)}
  try{loja=await api('/api/config')}
  catch(e){if(!loja){avisa('Não foi possível imprimir: não consegui ler os textos da impressão. '+e.message,'erro');return}}
  if(mudou())return;
  const o=atual, escala=await montaFolha(o,loja);
  if(mudou())return;
  if(escala<.5)avisa('Esta OS tem muito texto: para caber em uma página, a letra da impressão ficou pequena.');
  // nome sugerido ao salvar em PDF: cliente, data e equipamento
  const [a,mes,d]=String(o.data).split('-');
  const nome=`${o.cliente} ${d}${mes}${a.slice(2)} ${equipamento(o)}`.toUpperCase().replace(/[\\/:*?"<>|\n]/g,'-').slice(0,150);
  if(noIphone())return mostraFolhaPronta(nome);
  const titulo=document.title;
  document.title=nome;
  window.print();
  document.title=titulo;
});$('#bA4').onclick=imprimir;
window.addEventListener('keydown',e=>{
  if(!(e.ctrlKey||e.metaKey)||e.altKey||e.shiftKey)return;
  const k=e.key.toLowerCase(), aberta=!fOS.hidden&&$('#vEntrar').hidden&&!document.querySelector('dialog[open]');
  if(k==='p'){e.preventDefault();if(aberta)imprimir();else avisa('Para imprimir, abra uma OS.')}
  if(k==='s'){e.preventDefault();if(aberta)comTrava(salvar)}
});

// ---------- configurações ----------
function dataHora(v){
  const m=/^(\d{4})-(\d\d)-(\d\d)[T ](\d\d:\d\d)/.exec(String(v??''));
  return m?`${m[3]}/${m[2]}/${m[1]} às ${m[4]}`:v?String(v):'nenhum ainda';
}
function mostraLoja(c){
  loja=c;
  for(const k of ['aviso','atencao','proximo','copia_extra'])fLoja.elements[k].value=c[k]??'';
  const servidor=c.codigo!==undefined;
  $('#soServidor').hidden=!servidor;$('#soNoServidor').hidden=servidor;
  $('#codigo').textContent=c.codigo??'';
  $('#pasta').textContent=c.pasta??'';
  $('#ultimoBackup').textContent=dataHora(c.ultimo_backup);
  $('#enderecos').replaceChildren(...(c.enderecos||[]).map(t=>{const li=document.createElement('li');li.textContent=t;return li}));
  sujoLoja=false;
}
$('#bLoja').onclick=async()=>{
  if(!podeSair())return;
  const p=++pedido, m=mudancas+mudancasFotos;
  try{
    const c=await api('/api/config');
    if(p!==pedido||ocupado||(m!==mudancas+mudancasFotos&&!podeSair()))return;
    ir('vLoja');mostraLoja(c);window.scrollTo(0,0);
  }catch(e){if(p===pedido)avisa('Não foi possível abrir as configurações. '+e.message,'erro')}
};
fLoja.onsubmit=e=>{
  e.preventDefault();
  comTrava(async()=>{
    if(!fLoja.reportValidity())return;
    // envia só o que mudou, para não desfazer o que outro computador fez
    const novo={}, v=k=>fLoja.elements[k].value;
    for(const k of ['aviso','atencao'])if(v(k)!==String(loja[k]??''))novo[k]=v(k);
    if(+v('proximo')!==loja.proximo)novo.proximo=+v('proximo');
    if(novo.proximo-loja.proximo>1000&&!confirm(`O próximo número vai pular de ${loja.proximo} para ${novo.proximo}.\n\nDepois de usado, não dá para voltar atrás. Está certo?`)){
      fLoja.elements.proximo.select();return;
    }
    if(loja.codigo!==undefined&&v('copia_extra').trim()!==(loja.copia_extra??''))novo.copia_extra=v('copia_extra').trim();
    try{
      if(Object.keys(novo).length)await api('/api/config',{metodo:'PUT',json:novo});
      sujoLoja=false;
      let texto='Configurações salvas.';
      if(novo.proximo)try{
        loja=await api('/api/config');
        if(loja.proximo!==novo.proximo)texto+=` O próximo número ficou ${loja.proximo}, porque os anteriores já foram usados.`;
      }catch(erro){}
      pedido++;ir('vLista');listar();avisa(texto,'ok');
    }catch(erro){avisa('As configurações não foram salvas. '+erro.message,'erro')}
  });
};
$('#bCodigo').onclick=()=>comTrava(async()=>{
  if(!confirm('Trocar o código de acesso?\n\nOs outros computadores vão precisar digitar o código novo.'))return;
  try{
    const r=await api('/api/codigo',{metodo:'POST'});
    loja.codigo=r.codigo??(await api('/api/config')).codigo;
    $('#codigo').textContent=loja.codigo;
    avisa('Código trocado.','ok');
  }catch(e){avisa('Não foi possível trocar o código. '+e.message,'erro')}
});

// ---------- logs: registro de alterações ----------
const FEZ={os_nova:'Abriu a OS',os_alterada:'Alterou a OS',os_excluida:'Excluiu a OS',funcionario_novo:'Cadastrou o funcionário',funcionario_alterado:'Alterou o funcionário',funcionario_excluido:'Excluiu o funcionário',
  config:'Alterou as configurações',codigo:'Trocou o código de acesso',restauracao:'Restaurou um backup',aparelho_entrou:'Entrou com o código de acesso',aparelho_nome:'Mudou o nome de um aparelho'};
const LOG={busca:$('#lBusca'),tipo:$('#lTipo'),aparelho:$('#lAparelho'),de:$('#lDe'),ate:$('#lAte')};
let aparelhos=[], limiteLogs=100, pedidoLogs=0, logsNaTela='', relogioLogs;
// texto grande fica recolhido, para não esconder os outros registros
const textoLog=t=>t.length>160?`<details><summary>${esc(t.slice(0,120))}… <u>ver tudo</u></summary>${esc(t)}</details>`:`<span>${esc(t||'(vazio)')}</span>`;
function mudancaLog(d,acao){
  const campo=`<b>${esc(d.campo)}:</b> `;
  if(d.depois===undefined)return `<li>${campo}<span>alterada</span></li>`; // senha: o texto não é guardado
  if(['os_nova','funcionario_novo','restauracao'].includes(acao))return `<li>${campo}${textoLog(d.depois)}</li>`;
  if(acao==='os_excluida')return `<li>${campo}${textoLog(d.antes)}</li>`;
  return `<li>${campo}<span class="antes">${textoLog(d.antes)}</span> <i aria-label="mudou para">→</i> <span class="depois">${textoLog(d.depois)}</span></li>`;
}
// fotos enviadas em seguida, na mesma OS e no mesmo aparelho, viram uma linha só
function juntaRegistros(lista){
  const r=[];
  for(const x of lista){
    const u=r.at(-1);
    if(u&&x.acao.startsWith('foto_')&&u.acao===x.acao&&u.os_num===x.os_num&&u.aparelho===x.aparelho&&Date.parse(u.quando)-Date.parse(x.quando)<6e5)u.quantas++;
    else r.push({...x,quantas:1});
  }
  return r;
}
function linhaLog(x){
  const a=aparelhos.find(a=>a.id===x.aparelho), n=x.quantas, fotos=n+(n>1?' fotos':' foto');
  const fez=x.acao==='foto_nova'?`Incluiu ${fotos} na OS`:x.acao==='foto_excluida'?`Retirou ${fotos} da OS`:FEZ[x.acao]||x.acao;
  const os=x.os_num===null?'':x.existe?` <button type="button" class="verOS" data-n="${esc(x.os_num)}">nº ${esc(x.os_num)}</button>`:` nº ${esc(x.os_num)}`;
  return `<li><div class="quando"><b>${esc(data(x.quando.slice(0,10)))}</b> ${esc(x.quando.slice(11))}</div>`
    +`<div class="onde"><b>${esc(a?.nome||'Aparelho '+x.aparelho)}</b><small>${esc(a?.servidor?'':x.ip)}</small></div>`
    +`<div class="fez"><strong>${esc(fez)}${os}</strong>${x.cliente?(x.os_num===null?' ':' · ')+esc(x.cliente.toUpperCase()):''}${x.detalhes.length?`<ul>${x.detalhes.map(d=>mudancaLog(d,x.acao)).join('')}</ul>`:''}</div></li>`;
}
const logsFiltrados=()=>Object.values(LOG).some(e=>e.value);
async function listaLogs(){
  const p=++pedidoLogs;
  const v=k=>k==='de'||k==='ate'?arrumaPrazo(LOG[k].value):LOG[k].value.trim();
  let r;
  try{r=await api('/api/registros?'+new URLSearchParams({...Object.fromEntries(Object.keys(LOG).map(k=>[k,v(k)])),limite:limiteLogs}))}
  catch(e){
    if(p===pedidoLogs){revVista=null;if(!$('#registros .quando'))$('#registros').innerHTML=logsNaTela=`<li>${esc(e.message)} Tentando de novo…</li>`}
    return false;
  }
  if(p!==pedidoLogs)return true;
  aparelhos=r.aparelhos;
  const html=juntaRegistros(r.registros).map(linhaLog).join('')||`<li>${logsFiltrados()?'Nada encontrado com estes filtros.':'Nenhuma alteração registrada ainda. O que for feito a partir de agora aparece aqui.'}</li>`;
  if(html!==logsNaTela)$('#registros').innerHTML=logsNaTela=html; // sem novidade não redesenha
  $('#lMais').hidden=!r.mais||limiteLogs>=5000;$('#lLimpa').hidden=!logsFiltrados();
  $('#esteNome').textContent=aparelhos.find(a=>a.este)?.nome||'';
  const marca=JSON.stringify(aparelhos.map(a=>[a.id,a.nome,a.ip,a.visto]));
  if($('#aparelhos').dataset.lista!==marca){
    $('#aparelhos').dataset.lista=marca;
    const escolhido=LOG.aparelho.value;
    LOG.aparelho.replaceChildren(new Option('Todos',''),...aparelhos.map(a=>new Option(a.nome,a.id)));LOG.aparelho.value=escolhido;
    $('#aparelhos').replaceChildren(...aparelhos.map(a=>{
      const li=document.createElement('li'), nome=document.createElement('strong'), mais=document.createElement('span'), b=document.createElement('button');
      nome.textContent=a.nome;
      mais.textContent=[a.servidor?'Computador servidor':a.tipo,a.ip,'visto em '+dataHora(a.visto),a.este&&'este aparelho'].filter(Boolean).join(' · ');
      b.type='button';b.textContent='Mudar nome';b.setAttribute('aria-label','Mudar o nome de '+a.nome);b.onclick=()=>abreApar(a);
      li.append(nome,mais,b);return li;
    }));
  }
  return true;
}
$('#bLogs').onclick=()=>{if(!podeSair())return;pedido++;limiteLogs=100;ir('vLogs');window.scrollTo(0,0);listaLogs()};
$('#lMais').onclick=()=>{limiteLogs=Math.min(5000,limiteLogs+300);listaLogs()};
$('#lLimpa').onclick=()=>{for(const e of Object.values(LOG))e.value='';limiteLogs=100;listaLogs()};
LOG.busca.oninput=()=>{clearTimeout(relogioLogs);pedidoLogs++;relogioLogs=setTimeout(()=>{limiteLogs=100;listaLogs()},200)};
for(const k of ['tipo','aparelho','de','ate'])LOG[k].onchange=()=>{limiteLogs=100;listaLogs()};
$('#registros').onclick=e=>{const n=e.target.closest('.verOS')?.dataset.n;if(n)abrir(+n)};
let aparAberto=null;
function abreApar(a){
  aparAberto={a,salvando:false};$('#aparNome').value=a.nomeado?a.nome:'';$('#aparErro').textContent='';
  $('#apar').showModal();$('#aparNome').focus();
}
$('#bEste').onclick=()=>{const a=aparelhos.find(a=>a.este);if(a)abreApar(a)};
$('#aparCancela').onclick=()=>$('#apar').close();
$('#fApar').onsubmit=async e=>{
  e.preventDefault();
  const x=aparAberto;if(x.salvando)return;
  x.salvando=true;$('#aparErro').textContent='';
  try{
    const r=await api('/api/aparelhos/'+x.a.id,{metodo:'PUT',json:{nome:$('#aparNome').value.trim().toUpperCase()}});
    if(aparAberto===x)$('#apar').close();
    await listaLogs();avisa(`Este nome vale para todos os registros do aparelho: ${r.nome}.`,'ok');
  }catch(erro){$('#aparErro').textContent=erro.message}
  finally{x.salvando=false}
};

// ---------- backup ----------
$('#bExp').onclick=()=>comTrava(async()=>{
  try{
    if(!(await api('/api/estado')).autorizado){mostraEntrar(true);return}
    avisa('Conferindo as fotos antes do backup…');
    let ruins=[], nota='';
    try{ruins=(await api('/api/backup/conferir',{prazo:600000})).fotos_com_defeito||[]}
    catch(e){
      if(!e.status||e.status===401)throw e;
      nota='\nNão consegui conferir as fotos: '+e.message;
    }
    if(ruins.length){
      const os=[...new Set(ruins.map(f=>f.num))].sort((x,y)=>x-y);
      nota=`\nATENÇÃO: ${ruins.length} foto(s) com defeito ficam fora do backup. Confira a(s) OS nº ${os.slice(0,20).join(', ')}${os.length>20?` e mais ${os.length-20}`:''}.`;
    }
    const a=document.createElement('a');
    a.href='/api/backup';a.download='';a.click();
    avisa((sujo()?'Backup em andamento. As alterações ainda não salvas não entram nele.':'Backup em andamento. O arquivo vai para a pasta Downloads.')+nota,nota?'erro':'info');
  }catch(e){avisa('Falha ao fazer o backup. '+e.message,'erro')}
});
async function primeiraLinha(arquivo){
  const leitor=arquivo.stream().pipeThrough(new TextDecoderStream()).getReader(), partes=[];
  for(;;){
    const {value,done}=await leitor.read();
    if(done)break;
    const fim=value.indexOf('\n');
    partes.push(fim<0?value:value.slice(0,fim));
    if(fim>=0){leitor.cancel().catch(()=>{});break}
  }
  return partes.join('').replace(/^\ufeff/,'');
}
$('#bImp').onclick=()=>$('#arq').click();
$('#arq').onchange=e=>{
  const arquivo=e.target.files[0];
  // o campo só é limpo no fim: antes disso o arquivo deixaria de estar escolhido
  if(arquivo)comTrava(()=>restaurar(arquivo)).finally(()=>e.target.value='');
};
async function restaurar(arquivo){
  let d=null;
  try{d=JSON.parse(await primeiraLinha(arquivo))}catch(erro){}
  if(!Array.isArray(d?.os)){avisa('Falha ao restaurar: o arquivo não é um backup deste sistema.','erro');return}
  try{
    const {quantidade}=await api('/api/os?busca=&limite=1');
    if(!confirm(`Substituir TODOS os dados atuais (${quantidade} OS) pelos do backup (${d.os.length} OS)?`))return;
    avisa('Restaurando. Não feche esta página…');
    const r=await api('/api/restaurar',{metodo:'POST',corpo:arquivo,prazo:1800000,cabecalhos:{'Content-Type':'application/octet-stream'}});
    pedido++;ir('vLista');listar();
    mostraResultado(r);
  }catch(erro){
    avisa(erro.status?'Falha ao restaurar: '+erro.message+'\nNada foi alterado.':'A conexão caiu durante a restauração. Confira a lista de OS antes de tentar de novo.','erro');
  }
}

// o resultado da restauração só fecha no botão: os avisos precisam ser lidos
let resultadoLido=true;
function mostraResultado(r){
  const d=$('#resultado'), avisos=r.avisos||[], faltam=r.fotos_faltando||0;
  $('#resultadoTexto').textContent=`Backup restaurado: ${r.os} OS e ${r.fotos} foto(s).`;
  $('#resultadoFaltam').textContent=faltam?`${faltam} foto(s) citadas nas OS não estavam no arquivo. Essas OS voltaram sem elas.`:'Nenhuma foto ficou faltando.';
  $('#resultadoFaltam').className=faltam?'ruim':'';
  $('#resultadoTitulo').textContent=avisos.length?`Confira ${avisos.length===1?'este aviso':`estes ${avisos.length} avisos`}:`:'Nenhum aviso: tudo voltou como estava no arquivo.';
  $('#resultadoAvisos').hidden=!avisos.length;
  $('#resultadoAvisos').replaceChildren(...avisos.map(t=>{const li=document.createElement('li');li.textContent=t;return li}));
  $('#resultadoArquivo').textContent=r.arquivo_avisos?'Esta lista também ficou guardada em: '+r.arquivo_avisos:'';
  resultadoLido=false;d.showModal();
}
$('#resultado button').onclick=()=>{resultadoLido=true;$('#resultado').close()};
$('#resultado').oncancel=e=>e.preventDefault();
$('#resultado').onclose=()=>{if(!resultadoLido)$('#resultado').showModal()}; // o Esc repetido fecha mesmo assim: abre de novo

// ---------- código de acesso ----------
// fica por cima de tudo: a OS que estava sendo digitada continua atrás, intacta
function mostraEntrar(sim){
  const v=$('#vEntrar');
  if(v.hidden!==sim)return;
  v.hidden=!sim;
  for(const el of document.querySelectorAll('header,#corpo,#faixas'))el.inert=sim;
  if(sim){
    document.querySelectorAll('dialog[open]:not(#resultado)').forEach(d=>d.close(''));
    $('#codigoEntrada').value='';$('#erroEntrar').textContent='';$('#codigoEntrada').focus();
  }
}
$('#fEntrar').onsubmit=async e=>{
  e.preventDefault();
  const b=$('#bEntrar'), erro=$('#erroEntrar'), codigo=$('#codigoEntrada').value.replace(/\D/g,'');
  if(b.disabled)return;
  if(codigo.length!==6){erro.textContent='O código tem 6 números.';return}
  b.disabled=true;erro.textContent='';
  try{
    await api('/api/entrar',{metodo:'POST',json:{codigo}});
    mostraEntrar(false);
    if($('#vLista').hidden&&sujo())avisa('Código aceito. Clique em Salvar para gravar o que está na tela.');
    revVista=null;vigia();
  }catch(x){erro.textContent=x.message;$('#codigoEntrada').select()}
  finally{b.disabled=false}
};

// ---------- novidades dos outros computadores ----------
const campoEmUso=()=>{const a=document.activeElement;return fOS.contains(a)&&a.matches('input:not([type=file]),select,textarea')};
// troca o que está na tela pela versão do servidor, sem tirar o cursor do lugar
function poeNova(o){
  const foco=document.activeElement, linhas=()=>[...document.querySelectorAll('#itens input')], i=linhas().indexOf(foco);
  preencher(o,fotos.filter(f=>f.nova),removidas);
  if(i>=0)linhas()[i]?.focus({preventScroll:true});
}
// versão nova vinda de outro computador: nunca por cima do que foi digitado nem com o cursor em um campo.
// Devolve false se ficou esperando a pessoa sair do campo
function recarrega(o){
  if(sujoDados){
    mostraMudou(`A OS nº ${o.num} foi alterada em outro computador enquanto você digitava. Ao salvar, você escolhe qual versão fica.`);
    desmontaFolha();
    return true;
  }
  if(campoEmUso()){
    mostraMudou(`A OS nº ${o.num} foi alterada em outro computador. Ela será atualizada aqui quando você sair do campo.`);
    esperaCampo=true;desmontaFolha();
    return false;
  }
  poeNova(o);
  return true;
}
fOS.addEventListener('focusout',()=>setTimeout(()=>{if(esperaCampo&&!campoEmUso())vigia()}));
// confere a OS aberta; devolve false se precisar conferir de novo depois
async function confere(){
  const e=edicao, base=atual, n=atual.num;
  let o;
  try{o=await api('/api/os/'+n)}
  catch(erro){
    if(erro.status!==404)return false;
    if(e===edicao&&atual===base){
      atual={...base,excluida:true};
      mostraMudou(`A OS nº ${n} foi excluída em outro computador. Para gravar de novo o que está na tela, clique em Salvar.`);
    }
    return true;
  }
  // enquanto a resposta vinha, a OS foi salva ou trocada
  if(e!==edicao||atual!==base||ocupado||preparando)return false;
  if(conteudo(o)===conteudo(base)){atual=o;juntaFotos(o);mostraMudou('');return true}
  const trocada=outraOS(o)&&!mesmoCliente(o,base), certo=recarrega(o);
  if(edicao!==e)avisa(trocada?`Houve uma restauração de backup: a OS nº ${n} agora é de ${o.cliente}. A tela já mostra a versão do servidor.`
    :`A OS nº ${n} foi atualizada com o que mudou em outro computador.`,trocada?'erro':'info');
  return certo;
}
let vigiando=false;
async function vigia(){
  if(document.visibilityState!=='visible'||vigiando||folhaPronta.open)return;
  vigiando=true;
  try{
    const s=await api('/api/estado',{prazo:3500});
    mostraEntrar(!s.autorizado);
    if(s.tela&&s.tela!==(telaVista??=s.tela)){
      // na lista, sem nada digitado, a página se atualiza sozinha; no meio de uma OS, só avisa
      if(!ocupado&&!sujo()&&!$('#vLista').hidden&&!$('#busca').value&&!document.querySelector('dialog[open]')){location.reload();return}
      $('#telaNova').hidden=false;
    }
    if(!s.autorizado||ocupado||(s.revisao===revVista&&!listaVelha&&!virouMes()))return;
    let certo=await carregaEquipe();
    if(!$('#vLista').hidden)certo=await listar()&&certo;
    if(!$('#vLogs').hidden)certo=await listaLogs()&&certo;
    if(!fOS.hidden&&atual)certo=await confere()&&certo;
    if(certo)revVista=s.revisao;
  }catch(e){}
  finally{vigiando=false}
}
setInterval(vigia,4000);
document.addEventListener('visibilitychange',()=>{mostraData();vigia()});
window.addEventListener('focus',()=>{mostraData();vigia()});
window.onbeforeunload=e=>{if(performance.now()>indoZap&&(sujo()||ocupado)){e.preventDefault();e.returnValue='1'}};
preencher(null);
vigia();
