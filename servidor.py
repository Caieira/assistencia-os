"""Servidor do programa de ordens de serviço para assistência técnica.

Só biblioteca padrão do Python 3.
"""
import base64
import binascii
import contextlib
import errno
import hashlib
import hmac
import ipaddress
import json
import logging
import logging.handlers
import math
import os
import re
import secrets
import shutil
import signal
import socket
import socketserver
import sqlite3
import sys
import tempfile
import threading
import time
import unicodedata
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit

if os.name == 'nt':
    import msvcrt

# ---------------------------------------------------------------- configuração

DADOS = Path(os.path.abspath(os.environ.get('ASSISTENCIA_DADOS')
                             or os.path.join(os.path.expanduser('~'), 'AssistenciaOS')))
HOST = os.environ.get('ASSISTENCIA_HOST') or '0.0.0.0'
PORTA = os.environ.get('ASSISTENCIA_PORTA') or '8088'
WEB = Path(os.path.abspath(__file__)).parent / 'web'


def caminho_longo(caminho):
    """Prefixo que libera caminhos com mais de 260 caracteres no Windows."""
    p = os.path.abspath(caminho)
    if os.name != 'nt' or p.startswith('\\\\?\\'):
        return p
    return '\\\\?\\UNC\\' + p[2:] if p.startswith('\\\\') else '\\\\?\\' + p


BANCO = str(DADOS / 'os.db')
BACKUPS = str(DADOS / 'backups')
FOTOS = caminho_longo(DADOS / 'fotos')
EXCLUIDAS = '_excluidas'
TEMPORARIAS = '_tmp'
RESTAURANDO = '_restaurando'

KB, MB = 1024, 1024 * 1024
MAX_JSON = 2 * MB
MAX_FOTO = 15 * MB
MAX_LINHA_OS = 256 * MB
MAX_LINHA_FOTO = 32 * MB
MAX_NUM = 999_999_999
MAX_PROXIMO = 9_999_999
MAX_CENTAVOS = 9_999_999_999
MAX_ITENS = 200
BACKUPS_GUARDADOS = 30
DIAS_GUARDADOS = 60
UM_ANO = 365 * 24 * 3600
TEMPO_OCIOSO = 30

AVISO = 'NÃO SOMOS RESPONSÁVEIS POR DANOS OU PROBLEMAS POSTERIORES DE HARDWARE'
ATENCAO = ('ATENÇÃO\nO EQUIPAMENTO DEIXADO PARA MANUTENÇÃO DEVE SER RETIRADO EM ATÉ 90 DIAS\n'
           'NÃO HAVENDO CONTATO OU RETIRADA, O MESMO SERÁ TIPIFICADO COMO ABANDONO')

# campo: (nome para as mensagens, limite de caracteres)
TEXTOS = {
    'atendente': ('Atendente', 5000), 'tecnico': ('Técnico', 5000),
    'entregue': ('Entregue por', 5000), 'cliente': ('Cliente', 5000),
    'telefone': ('Telefone', 5000), 'senha': ('Senha do S.O', 5000),
    'equipamento': ('Equipamento', 5000), 'pecas': ('Peças', 5000),
    'relato': ('Relato', 20000), 'tampaSup': ('Tampa superior', 5000),
    'tampaInf': ('Tampa inferior', 5000), 'teclado': ('Base teclado', 5000),
    'tela': ('Tela', 5000),
    'interno': ('Detalhes internos', 20000),  # só para a loja: nunca sai na impressão
    'anterior': ('OS anterior', 5000),  # nº da OS que voltou; só existe com a marca Re-entrada
    'motivo': ('Motivo do cancelamento', 5000),  # só existe na OS cancelada
}
OBRIGATORIOS = ('cliente', 'telefone', 'equipamento')
MAIUSCULAS = ('cliente', 'equipamento')  # gravados assim, não importa como foram digitados
CAMPOS = (*TEXTOS, 'categoria', 'prazo', 'autorizado', 'status')
MARCAS = {'prioridade': 'Prioridade', 'expresso': 'Balcão expresso', 'reentrada': 'Re-entrada', 'garantia': 'Garantia'}  # caixas da ficha: sim ou não
CATEGORIAS = ('', 'notebook', 'computador', 'notebook_gamer', 'computador_gamer', 'all_in_one', 'mini_pc',
              'outro')  # '' = não informada

# status gravado: nome na tela. "Sem técnico" não é gravado: é a OS em andamento sem técnico
STATUS = {'andamento': 'Em andamento', 'aprovacao': 'Aguardando aprovação', 'pecas': 'Aguardando peças',
          'retirada': 'Aguardando retirada', 'concluido': 'Concluído', 'cancelado': 'Cancelado'}
SITUACOES = ('sem_tecnico', *STATUS)
SITUACAO = "CASE WHEN status='andamento' AND tecnico='' THEN 'sem_tecnico' ELSE status END"
# só nestas o prazo de entrega pode vencer: esperando a aprovação do cliente, o atraso não é da loja
PRAZO_CORRE = "status IN ('andamento','pecas')"
DIAS_ABANDONO = 90
ATENCOES = {  # filtro: condição, com :hoje e :limite (hoje menos os dias do quadro de atenção)
    'prioridade': "prioridade=1 AND status NOT IN ('concluido','cancelado')",
    # terminado o serviço, saem do destaque; a marca continua na OS
    'expresso': "expresso=1 AND status NOT IN ('concluido','cancelado')",
    'reentrada': 'reentrada=1',
    'garantia': "garantia=1 AND status NOT IN ('concluido','cancelado')",
    'atrasadas': f"prazo<>'' AND prazo<:hoje AND {PRAZO_CORRE}",
    'hoje': f'prazo=:hoje AND {PRAZO_CORRE}',
    'paradas': "status='retirada' AND pronta_em<>'' AND substr(pronta_em,1,10)<=:limite",
}
FINAIS = ('concluido', 'cancelado')
SEM_PRIORIDADE = ('retirada', 'concluido', 'cancelado')  # o serviço acabou: a marca sai sozinha
# na lista: as que estão em aberto (qualquer etapa), depois as finalizadas (concluídas e canceladas, misturadas).
# a ordem escolhida vale dentro de cada parte; na normal, em aberto pelo número e a última finalizada primeiro
FINALIZADA = "status IN ('concluido','cancelado')"
# mês em que a OS foi finalizada. Passado o mês (:mes = o atual), ela sai da lista principal e vai para a aba dele
MES_FINAL = "substr(CASE WHEN status_em<>'' THEN status_em ELSE data END,1,7)"
MES_FECHADO = f"({FINALIZADA} AND {MES_FINAL}<>'' AND {MES_FINAL}<:mes)"
RESUMO = ('num,data,cliente,telefone,categoria,equipamento,tecnico,prazo,saida,status,prioridade,expresso,reentrada,garantia,'
          'status_em,avisado_em,total_centavos,versao')
ORDENS = {
    '': f"CASE WHEN {FINALIZADA} THEN status_em ELSE '' END DESC, num DESC", 'antigas': 'num', 'maior': 'total_centavos DESC, num DESC', 'menor': 'total_centavos, num DESC',
    'prazo': "prazo='', prazo, num DESC", 'cliente': 'busca_cliente, num DESC',
}
PAPEIS = ('atendente', 'tecnico')
MAX_NOME = 60

# registro de alterações (aba Logs): filtro da tela: ações gravadas
ACOES = {
    'criadas': ('os_nova',), 'alteradas': ('os_alterada',), 'excluidas': ('os_excluida',),
    'fotos': ('foto_nova', 'foto_excluida'),
    'ajustes': ('funcionario_novo', 'funcionario_alterado', 'funcionario_excluido', 'config', 'codigo', 'restauracao'),
    'aparelhos': ('aparelho_entrou', 'aparelho_nome'),
}
NOMES_CATEGORIA = {'notebook': 'Notebook', 'computador': 'Computador', 'notebook_gamer': 'Notebook gamer',
                   'computador_gamer': 'Computador gamer', 'all_in_one': 'All in One', 'mini_pc': 'Mini PC', 'outro': 'Outro'}

log = logging.getLogger('assistencia')

# Todas as escritas do processo passam por esta trava: ela também protege a
# troca de lugar dos arquivos de foto, que o SQLite não enxerga.
TRAVA = threading.RLock()
TRAVA_BACKUP = threading.Lock()
TRAVA_EXTRA = threading.Lock()
TRAVA_RESTAURAR = threading.Lock()
PEDIDO_BACKUP = threading.Event()


class ErroHttp(Exception):
    def __init__(self, codigo, mensagem, extra=None, cabecalhos=()):
        super().__init__(mensagem)
        self.codigo, self.mensagem = codigo, mensagem
        self.extra, self.cabecalhos = extra or {}, cabecalhos


class ErroFatal(Exception):
    """Impede o servidor de iniciar."""


# ---------------------------------------------------------------------- dinheiro

VALOR = re.compile(r'(-?) *(?:R\$\.?)? *(-?) *([0-9.,]+) *(?:reais)?', re.I | re.A)


def centavos(t):
    """Lê UM valor bem escrito e devolve centavos inteiros; vazio = 0; None = inválido.

    As regras estão em CONTRATO.md e são iguais às da tela (leValor em app.js).
    """
    t = re.sub(r'[\u2212\u2013\u2014]', '-', re.sub(r'[\s\ufeff]', ' ', t)).strip(' ')
    if not t:
        return 0
    m = VALOR.fullmatch(t)
    if not m or m[1] and m[2]:
        return None
    n = m[3]
    if re.fullmatch(r'[1-9][0-9]{0,2}(\.[0-9]{3})+(,[0-9]*)?', n):
        n = n.replace('.', '').replace(',', '.')
    elif re.fullmatch(r'[1-9][0-9]{0,2}(,[0-9]{3})+\.[0-9]*|[1-9][0-9]{0,2}(,[0-9]{3}){2,}', n):
        n = n.replace(',', '')
    elif re.fullmatch(r'[0-9]+([.,][0-9]*)?|[.,][0-9]+', n):
        n = n.replace(',', '.')
    else:
        return None
    reais, _, fracao = n.partition('.')
    reais, fracao = reais.lstrip('0'), fracao.ljust(3, '0')
    if len(reais) > 8:
        return None
    valor = int(reais or '0') * 100 + int(fracao[:2]) + (fracao[2] >= '5')
    if valor > MAX_CENTAVOS:
        return None
    return -valor if m[1] or m[2] else valor


def formata(cent):
    """Forma única em que os valores são guardados: 1.250,50."""
    a = abs(cent)
    return ('-' if cent < 0 else '') + f'{a // 100:,}'.replace(',', '.') + f',{a % 100:02d}'


def le_valor(t, nome):
    c = centavos(t)
    if c is None:
        raise ErroHttp(400, f'{nome}: "{t[:40]}" não é um valor válido. Digite um número só, como 1.250,50 '
                            '(máximo 99.999.999,99).')
    return formata(c) if t else ''


def centavos_antigo(t):
    """O que o programa antigo entendia: função num(), com parseFloat e Math.round."""
    t = re.sub(r'[^0-9.,-]', '', t)
    if ',' in t:
        t = t.replace('.', '').replace(',', '.', 1)
    elif re.fullmatch(r'[0-9]{1,3}(\.[0-9]{3})+', t):
        t = t.replace('.', '')
    m = re.match(r'-?([0-9]+\.?[0-9]*|\.[0-9]+)', t)
    v = float(m[0]) * 100 if m else 0.0
    if abs(v) > 1e15:  # muito além do limite: só importa que passou
        return 10 ** 15 if v > 0 else -10 ** 15
    baixo = math.floor(v)
    return baixo + (v - baixo >= 0.5)  # Math.round: metade sempre para cima


# -------------------------------------------------------------- textos e validação

def simples(t):
    t = unicodedata.normalize('NFD', t)
    return re.sub('[\u0300-\u036f]', '', t).lower().strip()


def digitos(t):
    return re.sub(r'[^0-9]', '', t)


def texto(v, nome, limite=None, aparar=True):
    if not isinstance(v, str):
        raise ErroHttp(400, f'{nome}: deveria ser um texto.')
    try:
        v.encode('utf-8')
    except UnicodeEncodeError:
        raise ErroHttp(400, f'{nome}: o texto tem caracteres inválidos.') from None
    if aparar:
        v = v.strip()
    if limite and len(v) > limite:
        raise ErroHttp(400, f'{nome}: máximo de {limite} caracteres.')
    return v


def inteiro(v):
    return isinstance(v, int) and not isinstance(v, bool)


def data_real(v):
    try:
        return bool(re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', v)) and bool(date.fromisoformat(v))
    except ValueError:
        return False


def prazo_valido(v):
    return not v or data_real(v) and '2000' <= v[:4] <= '2099'


def le_itens(lista):
    if not isinstance(lista, list):
        raise ErroHttp(400, 'Itens: deveria ser uma lista.')
    itens = []
    for n, i in enumerate(lista, 1):
        if not isinstance(i, dict):
            raise ErroHttp(400, f'Item {n}: formato inválido.')
        desc = texto(i.get('desc', ''), f'Descrição do item {n}', 5000)
        valor = le_valor(texto(i.get('valor', ''), f'Valor do item {n}', 5000), f'Valor do item {n}')
        if desc or valor:
            itens.append({'desc': desc, 'valor': valor})
    if len(itens) > MAX_ITENS:
        raise ErroHttp(400, f'Máximo de {MAX_ITENS} itens por OS.')
    return itens


def le_anterior(v):
    """Número da OS anterior, sem zeros na frente; '' = não informado; None = não é um número de OS.
    A OS não precisa existir: pode ser uma ficha de antes deste programa."""
    if not v:
        return ''
    return str(int(v)) if re.fullmatch('[0-9]{1,9}', v) and int(v) else None


def le_os(corpo, atual=None):
    """Valida a OS enviada pela tela. Campo não enviado numa alteração fica como estava."""
    o = {}
    for c, (nome, limite) in TEXTOS.items():
        if c in corpo:
            o[c] = texto(corpo[c], nome, limite, aparar=c != 'senha')
        else:
            o[c] = atual[c] if atual else ''
        if c in OBRIGATORIOS and not o[c].strip():
            raise ErroHttp(400, f'Preencha o campo {nome}.')
    # OS antiga, de quando estes campos eram opcionais, ainda pode ser alterada sem eles
    for c, nome in (('atendente', 'atendente'), ('tecnico', 'técnico')):
        if not o[c].strip() and not (atual and not atual[c]):
            raise ErroHttp(400, f'Escolha o {nome} da OS. Se a página está aberta desde antes da atualização, aperte F5.')
    for c in MAIUSCULAS:
        o[c] = o[c].upper()
    o['categoria'] = corpo.get('categoria', atual['categoria'] if atual else '')
    if o['categoria'] not in CATEGORIAS:
        raise ErroHttp(400, 'Categoria do equipamento inválida.')
    for c, nome in MARCAS.items():
        o[c] = corpo.get(c, bool(atual[c]) if atual else False)
        if not isinstance(o[c], bool):
            raise ErroHttp(400, f'{nome}: use sim ou não.')
    o['anterior'] = le_anterior(o['anterior']) if o['reentrada'] else ''
    if o['anterior'] is None or atual and o['anterior'] == str(atual['num']):
        raise ErroHttp(400, 'Nº da OS anterior: escreva só o número da OS que voltou.')
    if 'prazo' in corpo:
        o['prazo'] = texto(corpo['prazo'], 'Prazo de entrega')
        if not prazo_valido(o['prazo']):
            raise ErroHttp(400, 'Prazo de entrega: data inválida (use um ano entre 2000 e 2099).')
    else:
        o['prazo'] = atual['prazo'] if atual else ''
    if 'autorizado' in corpo:
        o['autorizado'] = le_valor(texto(corpo['autorizado'], 'Valor autorizado', 5000), 'Valor autorizado')
    else:
        o['autorizado'] = atual['autorizado'] if atual else ''
    if 'itens' in corpo:
        o['itens'] = le_itens(corpo['itens'])
    else:
        o['itens'] = atual['itens'] if atual else []
    o['status'] = corpo.get('status', atual['status'] if atual else 'andamento')
    if not isinstance(o['status'], str) or o['status'] not in STATUS:
        raise ErroHttp(400, 'Status da OS inválido.')
    if o['status'] == 'concluido' and not o['entregue'].strip():
        raise ErroHttp(400, 'Para concluir, preencha em "Entregue por" o nome de quem entregou a máquina ao cliente.')
    if o['entregue'].strip() and o['status'] not in FINAIS:
        if not (atual and atual['status'] in FINAIS and o['entregue'] == atual['entregue']):
            raise ErroHttp(400, '"Entregue por" está preenchido: mude o status para Concluído ou Cancelado. '
                                'Se a máquina ainda não saiu, abra a OS e apague o nome.')
        o['entregue'] = ''  # reaberta: a máquina voltou, e aquela entrega não vale mais
    if o['status'] != 'cancelado':
        o['motivo'] = ''
    elif not o['motivo'].strip() and not (atual and atual['status'] == 'cancelado' and not atual['motivo']):
        # a que já estava cancelada sem motivo, de antes deste campo, ainda pode ser alterada
        raise ErroHttp(400, 'Para cancelar, escreva o motivo do cancelamento. Se este campo não aparece, atualize a página (F5).')
    if o['status'] in SEM_PRIORIDADE:
        o['prioridade'] = False  # terminou: não há mais o que apressar
    o['saida'] = data_de_saida(o, atual)
    if entregue(o):
        o['senha'] = ''  # a máquina já saiu: a loja não precisa mais da senha do cliente
    o['avisado_em'] = quando_avisou(corpo.get('avisado'), o['status'], atual)
    return o


def entregue(o):
    """A máquina saiu da loja. Cancelada sem o nome de quem entregou ainda está aqui."""
    return o['status'] in FINAIS and bool(o['entregue'].strip())


def quando_avisou(avisado, status, atual):
    """Hora em que a loja avisou o cliente que a máquina está pronta. True = avisou agora, False = desfaz."""
    if avisado is not None and not isinstance(avisado, bool):
        raise ErroHttp(400, 'Aviso ao cliente: use sim ou não.')
    if avisado and status != 'retirada':
        raise ErroHttp(400, 'O aviso ao cliente só vale em Aguardando retirada.')
    if avisado:
        return agora()
    # voltou para o serviço: quando ficar pronta de novo, precisa de outro aviso
    if avisado is False or not atual or status not in ('retirada', *FINAIS):
        return ''
    return atual['avisado_em']


def data_de_saida(novo, antes=None):
    """Dia em que preencheram quem entregou a máquina. Corrigir o nome não muda a data; apagar o nome a apaga."""
    if not novo['entregue'].strip():
        return ''
    if antes and antes['saida']:
        return antes['saida']
    concluiu = novo['status'] == 'concluido' and antes and antes['status'] != 'concluido'
    return date.today().isoformat() if not antes or novo['entregue'] != antes['entregue'] or concluiu else ''


def datas_do_status(novo, antes=None):
    """status_em: última mudança. pronta_em: quando o serviço ficou pronto, base do desempenho no mês."""
    if antes and antes['status'] == novo:
        return {}
    pronta = antes['pronta_em'] if antes else ''
    if novo == 'retirada' or novo == 'concluido' and not pronta:
        pronta = agora()
    elif novo not in ('concluido', 'cancelado'):
        pronta = ''  # voltou para o serviço
    return {'status_em': agora(), 'pronta_em': pronta}


def le_nome(v):
    nome = ' '.join(texto(v, 'Nome do funcionário').split())
    if not simples(nome):
        raise ErroHttp(400, 'Digite o nome do funcionário.')
    if len(nome) > MAX_NOME:
        raise ErroHttp(400, f'Nome do funcionário: máximo de {MAX_NOME} letras.')
    return nome


def le_marcas(corpo, atual):
    """Atendente, técnico e ativo: sim ou não. O que não foi enviado fica como estava."""
    r = {}
    for c in (*PAPEIS, 'ativo'):
        r[c] = corpo.get(c, bool(atual[c]))
        if not isinstance(r[c], bool):
            raise ErroHttp(400, 'Funcionário: dados em formato inválido.')
    if not any(r[c] for c in PAPEIS):
        raise ErroHttp(400, 'Marque se o funcionário é atendente, técnico ou os dois.')
    return r


def le_json(dados):
    def constante(_):
        raise ValueError
    try:
        return json.loads(dados.decode('utf-8'), parse_constant=constante)
    except (ValueError, RecursionError):
        raise ErroHttp(400, 'Os dados recebidos não são um JSON válido.') from None


def tipo_da_imagem(b):
    if b[:3] == b'\xff\xd8\xff':
        return 'jpg'
    if b[:8] == b'\x89PNG\r\n\x1a\n':
        return 'png'
    if b[:4] == b'RIFF' and b[8:12] == b'WEBP':
        return 'webp'
    return None


MIME = {'jpg': 'image/jpeg', 'png': 'image/png', 'webp': 'image/webp'}
ID_FOTO = re.compile(r'[a-z0-9]{8,64}')


def nome_seguro(t):
    return re.sub(r'[. ]+$', '', re.sub(r'[\\/:*?"<>|\x00-\x1f]', '-', t)[:60])


def nome_pasta(num, cliente):
    # sempre começa com "OS 0012", então nunca vira um nome reservado (CON, NUL...)
    return nome_seguro(f'OS {num:04d} - {cliente.upper()}')


# ------------------------------------------------------------------------- banco

CAMPOS_1 = ('atendente', 'tecnico', 'entregue', 'cliente', 'telefone', 'senha', 'equipamento', 'pecas', 'relato',
            'tampaSup', 'tampaInf', 'teclado', 'tela', 'prazo', 'autorizado')
ESQUEMA_1 = [
    'CREATE TABLE config(chave TEXT PRIMARY KEY, valor TEXT NOT NULL)',
    'CREATE TABLE os(num INTEGER PRIMARY KEY, versao INTEGER NOT NULL, data TEXT NOT NULL, '
    'ident TEXT NOT NULL, chave TEXT UNIQUE, pasta TEXT, excluida TEXT, '
    + ', '.join(f'{c} TEXT NOT NULL' for c in CAMPOS_1) +
    ', itens TEXT NOT NULL, soma_centavos INTEGER NOT NULL, total_centavos INTEGER NOT NULL, '
    'busca_cliente TEXT NOT NULL, busca_telefone TEXT NOT NULL, alterada TEXT NOT NULL)',
    'CREATE TABLE fotos(seq INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT NOT NULL UNIQUE, '
    'os_num INTEGER NOT NULL REFERENCES os(num), arquivo TEXT NOT NULL, tipo TEXT NOT NULL, '
    'excluida TEXT)',
    'CREATE INDEX fotos_os ON fotos(os_num)',
    # arquivos que já saíram de uma OS e ainda precisam ir para _excluidas
    'CREATE TABLE mover(arquivo TEXT PRIMARY KEY)',
    'CREATE TABLE acessos(hash TEXT PRIMARY KEY, criado INTEGER NOT NULL, ip TEXT NOT NULL)',
]


def migracao_1(con):
    for sql in ESQUEMA_1:
        con.execute(sql)
    con.executemany('INSERT INTO config VALUES(?,?)', [
        ('aviso', AVISO), ('atencao', ATENCAO), ('proximo', '1'), ('maior_usado', '0'),
        ('revisao', '1'), ('versao_base', '1'), ('codigo', novo_codigo()), ('copia_extra', '')])


def migracao_2(con):
    """Status da OS e lista de funcionários, já com os nomes usados nas OS."""
    con.execute("ALTER TABLE os ADD COLUMN status TEXT NOT NULL DEFAULT 'andamento'")
    con.execute("ALTER TABLE os ADD COLUMN status_em TEXT NOT NULL DEFAULT ''")
    # AUTOINCREMENT: um número de funcionário nunca passa para outra pessoa
    con.execute('CREATE TABLE funcionarios(id INTEGER PRIMARY KEY AUTOINCREMENT, nome TEXT NOT NULL, '
                'busca TEXT NOT NULL UNIQUE, atendente INTEGER NOT NULL DEFAULT 0, '
                'tecnico INTEGER NOT NULL DEFAULT 0, ativo INTEGER NOT NULL DEFAULT 1)')
    cadastra_das_os(con)


def migracao_3(con):
    """Etapas novas e detalhes internos. "Concluído" passou a exigir quem entregou a máquina:
    o que estava concluído sem esse nome é o que agora se chama "Aguardando retirada"."""
    con.execute("ALTER TABLE os ADD COLUMN interno TEXT NOT NULL DEFAULT ''")
    con.execute("ALTER TABLE os ADD COLUMN pronta_em TEXT NOT NULL DEFAULT ''")
    con.execute("UPDATE os SET pronta_em=status_em WHERE status='concluido'")
    con.execute("UPDATE os SET status='retirada', versao=versao+1 WHERE status='concluido' AND trim(entregue)=''")


def migracao_4(con):
    con.execute("ALTER TABLE os ADD COLUMN categoria TEXT NOT NULL DEFAULT ''")


def migracao_5(con):
    for c in ('prioridade', 'expresso'):
        con.execute(f'ALTER TABLE os ADD COLUMN {c} INTEGER NOT NULL DEFAULT 0')


def migracao_6(con):
    """Registro de alterações: o que mudou, quando e em qual aparelho."""
    # marca = hash do acesso do aparelho, ou "servidor"
    # sem AUTOINCREMENT: com ele, cada "ON CONFLICT DO UPDATE" gastaria um número
    con.execute('CREATE TABLE aparelhos(id INTEGER PRIMARY KEY, marca TEXT NOT NULL UNIQUE, '
                'nome TEXT NOT NULL, tipo TEXT NOT NULL, ip TEXT NOT NULL, visto TEXT NOT NULL)')
    con.execute('CREATE TABLE registros(id INTEGER PRIMARY KEY AUTOINCREMENT, quando TEXT NOT NULL, '
                'aparelho INTEGER NOT NULL REFERENCES aparelhos(id), ip TEXT NOT NULL, acao TEXT NOT NULL, '
                'os_num INTEGER, cliente TEXT NOT NULL, detalhes TEXT NOT NULL)')
    con.execute('CREATE INDEX registros_os ON registros(os_num)')


def migracao_7(con):
    """Nome do cliente sempre em maiúsculas e nenhuma concluída ou cancelada com prioridade.
    O UPPER do SQLite não muda letra com acento, por isso a conversão aqui.
    A versão da OS não sobe: quem está com ela aberta continua podendo salvar."""
    for num, cliente in con.execute('SELECT num, cliente FROM os').fetchall():
        if cliente != cliente.upper():
            con.execute('UPDATE os SET cliente=? WHERE num=?', (cliente.upper(), num))
    con.execute("UPDATE os SET prioridade=0 WHERE status IN ('concluido','cancelado')")


def migracao_8(con):
    """A prioridade também sai em Aguardando retirada."""
    con.execute("UPDATE os SET prioridade=0 WHERE status='retirada'")


def migracao_9(con):
    """Equipamento sempre em maiúsculas, como o nome do cliente na migração 7."""
    for num, equipamento in con.execute('SELECT num, equipamento FROM os').fetchall():
        if equipamento != equipamento.upper():
            con.execute('UPDATE os SET equipamento=? WHERE num=?', (equipamento.upper(), num))


def migracao_10(con):
    """Data de saída. As que já estavam concluídas ficam com o dia em que foram concluídas."""
    con.execute("ALTER TABLE os ADD COLUMN saida TEXT NOT NULL DEFAULT ''")
    con.execute("UPDATE os SET saida=substr(status_em,1,10) WHERE status='concluido' AND trim(entregue)<>''")


def migracao_11(con):
    """Re-entrada: a máquina voltou depois de entregue."""
    con.execute('ALTER TABLE os ADD COLUMN reentrada INTEGER NOT NULL DEFAULT 0')
    con.execute("ALTER TABLE os ADD COLUMN anterior TEXT NOT NULL DEFAULT ''")


def migracao_12(con):
    """Serviço em garantia."""
    con.execute('ALTER TABLE os ADD COLUMN garantia INTEGER NOT NULL DEFAULT 0')


def migracao_13(con):
    """Motivo do cancelamento. As que já estavam canceladas ficam sem."""
    con.execute("ALTER TABLE os ADD COLUMN motivo TEXT NOT NULL DEFAULT ''")


def migracao_14(con):
    """Aviso ao cliente de que a máquina está pronta. E a senha do cliente sai das OS já entregues."""
    con.execute("ALTER TABLE os ADD COLUMN avisado_em TEXT NOT NULL DEFAULT ''")
    con.execute("UPDATE os SET senha='' WHERE status IN ('concluido','cancelado') AND trim(entregue)<>''")


# Para mudar o esquema: acrescentar uma função aqui, nunca editar as anteriores.
MIGRACOES = [migracao_1, migracao_2, migracao_3, migracao_4, migracao_5, migracao_6, migracao_7, migracao_8, migracao_9,
             migracao_10, migracao_11, migracao_12, migracao_13, migracao_14]


def cadastra_das_os(con):
    """Põe na lista de funcionários os nomes que já aparecem nas OS."""
    for papel in PAPEIS:
        for (nome,) in con.execute(f'SELECT {papel} FROM os WHERE excluida IS NULL GROUP BY {papel} '
                                   'ORDER BY MAX(num) DESC').fetchall():
            nome = ' '.join(nome.split())
            if simples(nome) and len(nome) <= MAX_NOME:
                con.execute(f'INSERT INTO funcionarios(nome,busca,{papel}) VALUES(?,?,1) '
                            f'ON CONFLICT(busca) DO UPDATE SET {papel}=1', (nome, simples(nome)))


def novo_codigo():
    return f'{secrets.randbelow(10 ** 6):06d}'


def agora():
    return datetime.now().isoformat(timespec='seconds')


@contextlib.contextmanager
def conexao():
    con = sqlite3.connect(BANCO, timeout=15, isolation_level=None)
    try:
        con.row_factory = sqlite3.Row
        con.execute('PRAGMA synchronous=FULL')
        con.execute('PRAGMA foreign_keys=ON')
        yield con
    finally:
        con.close()


@contextlib.contextmanager
def transacao(con):
    con.execute('BEGIN IMMEDIATE')
    try:
        yield con
        con.execute('COMMIT')
    except BaseException:
        if con.in_transaction:
            con.execute('ROLLBACK')
        raise


@contextlib.contextmanager
def escrita():
    with TRAVA, conexao() as con, transacao(con):
        yield con


@contextlib.contextmanager
def leitura():
    """Várias consultas enxergando o mesmo momento do banco."""
    with conexao() as con:
        con.execute('BEGIN')
        yield con


def tem_dados_no_disco():
    """Cópias de segurança ou pastas de fotos: sinal de que já houve OS gravadas aqui."""
    if lista_backups():
        return True
    with contextlib.suppress(OSError):
        return any(PASTA_OS.match(n) for n in os.listdir(FOTOS))
    return False


def abre_banco():
    recuperar = 'Nada foi apagado. Abra "Recuperar banco de dados.bat" na pasta do programa.'
    vazio = not os.path.exists(BANCO) or not os.path.getsize(BANCO)
    try:
        if not vazio:
            with conexao() as con:
                versao = con.execute('PRAGMA user_version').fetchone()[0]
                if versao > len(MIGRACOES):
                    raise ErroFatal('O banco de dados foi criado por uma versão mais nova do programa. '
                                    'Atualize o servidor.py.')
                resultado = con.execute('PRAGMA quick_check').fetchone()[0]
                if resultado != 'ok':
                    raise sqlite3.DatabaseError(resultado)
                tabelas = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                vazio = not {'os', 'config', 'fotos'} <= tabelas
        # um banco vazio criado em silêncio pareceria perda total, e as cópias dele
        # acabariam tomando o lugar das boas
        if vazio:
            if tem_dados_no_disco() or os.path.exists(BANCO + '-wal'):
                raise ErroFatal('O banco de dados está faltando ou vazio, mas há cópias ou fotos de OS nesta '
                                f'pasta. {recuperar}')
            versao = 0
        with conexao() as con:
            con.execute('PRAGMA journal_mode=WAL')
        if 0 < versao < len(MIGRACOES):
            faz_backup()
        for n in range(versao, len(MIGRACOES)):
            with escrita() as con:
                MIGRACOES[n](con)
                con.execute(f'PRAGMA user_version={n + 1}')
    except sqlite3.Error as e:
        raise ErroFatal(f'O banco de dados {BANCO} não pôde ser aberto ({e}). {recuperar}') from e


def config(con, chave):
    return con.execute('SELECT valor FROM config WHERE chave=?', (chave,)).fetchone()[0]


def grava_config(con, chave, valor):
    con.execute('UPDATE config SET valor=? WHERE chave=?', (str(valor), chave))


def sobe_revisao(con):
    con.execute("UPDATE config SET valor=CAST(valor AS INTEGER)+1 WHERE chave='revisao'")


def maior_usado(con):
    return int(config(con, 'maior_usado'))


def novo_ident():
    return secrets.token_hex(12)


def busca_os(con, num):
    """Linha da OS como dicionário, com os itens já convertidos; None se não existe."""
    r = con.execute('SELECT * FROM os WHERE num=? AND excluida IS NULL', (num,)).fetchone()
    if not r:
        return None
    o = dict(r)
    o['itens'] = json.loads(o['itens'])
    return o


def exige_os(con, num):
    o = busca_os(con, num)
    if not o:
        raise ErroHttp(404, f'A OS nº {num} não existe ou foi excluída.')
    return o


def os_json(con, num):
    o = exige_os(con, num)
    fotos = con.execute('SELECT id FROM fotos WHERE os_num=? AND excluida IS NULL ORDER BY seq', (num,))
    return {
        'num': o['num'], 'versao': o['versao'], 'ident': o['ident'], 'data': o['data'],
        **{c: o[c] for c in CAMPOS}, **{c: bool(o[c]) for c in MARCAS}, 'itens': o['itens'],
        'fotos': [{'id': f['id'], 'url': '/api/fotos/' + f['id']} for f in fotos],
        'soma_centavos': o['soma_centavos'], 'total_centavos': o['total_centavos'],
        'status_em': o['status_em'], 'pronta_em': o['pronta_em'], 'saida': o['saida'], 'avisado_em': o['avisado_em'],
    }


def colunas_os(o):
    soma = sum(centavos(i['valor']) for i in o['itens'])
    return {
        **{c: o[c] for c in CAMPOS}, **{c: int(o[c]) for c in MARCAS},
        'saida': o['saida'], 'avisado_em': o['avisado_em'], 'itens': json.dumps(o['itens'], ensure_ascii=False),
        'soma_centavos': soma,
        'total_centavos': centavos(o['autorizado']) if o['autorizado'] else soma,
        'busca_cliente': simples(o['cliente']), 'busca_telefone': digitos(o['telefone']),
        'alterada': agora(),
    }


def insere_os(con, o, **extras):
    c = {**colunas_os(o), 'ident': novo_ident(), **extras}
    con.execute(f"INSERT INTO os({','.join(c)}) VALUES({','.join('?' * len(c))})", list(c.values()))


# --------------------------------------------------------- registro de alterações
#
# Gravado na mesma transação da alteração: ou ficam os dois, ou nenhum.

def tipo_do_aparelho(agente):
    """Nome simples do aparelho, a partir do que o navegador diz de si."""
    for trecho, nome in (('iPhone', 'iPhone'), ('iPad', 'iPad'), ('Android', 'Celular Android'), ('Windows', 'PC Windows'),
                         ('Macintosh', 'Mac'), ('Linux', 'PC Linux')):
        if trecho in agente:
            if nome == 'Celular Android' and 'Mobile' not in agente:
                nome = 'Tablet Android'
            break
    else:
        return 'Aparelho'
    for trecho, navegador in (('Edg', 'Edge'), ('OPR/', 'Opera'), ('SamsungBrowser', 'Samsung'), ('Firefox', 'Firefox'),
                              ('FxiOS', 'Firefox'), ('Chrome', 'Chrome'), ('CriOS', 'Chrome'), ('Safari', 'Safari')):
        if trecho in agente:
            return f'{nome} ({navegador})'
    return nome


def marca_do_aparelho(h):
    return 'servidor' if h.local else hash_token(h.token() or '')


def quem(con, h, marca=None):
    """Número do aparelho que fez o pedido; na primeira vez, cadastra."""
    return con.execute(
        'INSERT INTO aparelhos(marca,nome,tipo,ip,visto) VALUES(?,?,?,?,?) ON CONFLICT(marca) DO UPDATE SET '
        'tipo=excluded.tipo, ip=excluded.ip, visto=excluded.visto RETURNING id',
        (marca or marca_do_aparelho(h), '', tipo_do_aparelho(h.headers.get('User-Agent') or ''), h.ip, agora())).fetchall()[0][0]


def anota(con, h, acao, num=None, cliente='', detalhes=(), marca=None):
    con.execute('INSERT INTO registros(quando,aparelho,ip,acao,os_num,cliente,detalhes) VALUES(?,?,?,?,?,?,?)',
                (agora(), quem(con, h, marca), h.ip, acao, num, cliente, json.dumps(list(detalhes), ensure_ascii=False)))


def mudou(campo, antes, depois):
    return [] if antes == depois else [{'campo': campo, 'antes': antes, 'depois': depois}]


def sim_nao(v):
    return 'sim' if v else 'não'


def data_br(v):
    return '/'.join(reversed(v.split('-'))) if v else ''


def momento_br(v):
    return f'{data_br(v[:10])} {v[11:16]}' if v else ''


def mudou_itens(antes, depois):
    """Só as linhas que mudaram. Se só a ordem mudou, a lista toda."""
    if antes == depois:
        return []
    a, d = ([' - '.join(p for p in (i['desc'], i['valor'] and 'R$ ' + i['valor']) if p) for i in lista]
            for lista in (antes, depois))
    so_antes, so_depois = list(a), list(d)
    for linha in a:
        if linha in so_depois:
            so_depois.remove(linha)
            so_antes.remove(linha)
    if not so_antes and not so_depois:
        so_antes, so_depois = a, d
    return mudou('Peças e serviços', '\n'.join(so_antes), '\n'.join(so_depois))


def mudancas_da_os(antes, depois):
    r = mudou('Status', STATUS.get(antes['status'], antes['status']), STATUS[depois['status']])
    for c, (nome, _) in TEXTOS.items():
        if c != 'senha':
            r += mudou(nome, antes[c], depois[c])
        elif antes[c] != depois[c]:
            r.append({'campo': nome})  # a senha do cliente não fica guardada no registro
    r += mudou('Categoria', *(NOMES_CATEGORIA.get(o['categoria'], '') for o in (antes, depois)))
    r += mudou('Prazo de entrega', data_br(antes['prazo']), data_br(depois['prazo']))
    r += mudou('Data de saída', data_br(antes['saida']), data_br(depois['saida']))
    r += mudou('Cliente avisado', momento_br(antes['avisado_em']), momento_br(depois['avisado_em']))
    r += mudou_itens(antes['itens'], depois['itens'])
    r += mudou('Valor autorizado', *('R$ ' + o['autorizado'] if o['autorizado'] else 'soma dos itens' for o in (antes, depois)))
    for c, nome in MARCAS.items():
        r += mudou(nome, sim_nao(antes[c]), sim_nao(depois[c]))
    return r


def mudancas_do_funcionario(antes, nome, marcas):
    r = mudou('Nome', antes['nome'], nome)
    for c, campo in (('atendente', 'Atendente'), ('tecnico', 'Técnico'), ('ativo', 'Trabalha na loja')):
        r += mudou(campo, sim_nao(antes[c]), sim_nao(marcas[c]))
    return r


def aparelho_json(r, marca):
    servidor = r['marca'] == 'servidor'
    return {'id': r['id'], 'nome': r['nome'] or ('Computador servidor' if servidor else f"{r['tipo']} nº {r['id']}"),
            'nomeado': bool(r['nome']), 'tipo': r['tipo'], 'ip': '' if servidor else r['ip'], 'visto': r['visto'],
            'servidor': servidor, 'este': r['marca'] == marca}


# ------------------------------------------------------------------ fotos em disco
#
# Ordem que protege contra queda de energia:
#   incluir: arquivo no lugar definitivo -> depois o registro no banco;
#   retirar: registro sai do banco (com a pendência em "mover") -> depois o arquivo anda.
# Uma queda no meio deixa no máximo um arquivo sobrando, nunca um registro sem arquivo.
# Nenhum arquivo é gravado por cima de outro.

PASTA_OS = re.compile(r'OS ([0-9]{4,9}) -')


def no_disco(relativo):
    return os.path.join(FOTOS, relativo)


def grava_arquivo(caminho, dados):
    with open(caminho, 'xb') as f:
        f.write(dados)
        f.flush()
        os.fsync(f.fileno())


def caminho_livre(con, pasta, base, tipo):
    for n in range(1, 10000):
        rel = os.path.join(pasta, base + (f' ({n})' if n > 1 else '') + '.' + tipo)
        usado = con and con.execute('SELECT 1 FROM fotos WHERE arquivo=? AND excluida IS NULL',
                                    (rel,)).fetchone()
        if not usado and not os.path.exists(no_disco(rel)):
            return rel
    raise OSError('não há nome livre para a foto')


def tipo_no_disco(rel):
    """Tipo da imagem pela assinatura; None se o arquivo falta ou está estragado."""
    with contextlib.suppress(OSError), open(no_disco(rel), 'rb') as f:
        return tipo_da_imagem(f.read(16))
    return None


def pasta_da_os(con, o):
    if not o['pasta']:
        o['pasta'] = nome_pasta(o['num'], o['cliente'])
        con.execute('UPDATE os SET pasta=? WHERE num=?', (o['pasta'], o['num']))
    os.makedirs(no_disco(o['pasta']), exist_ok=True)
    return o['pasta']


def procura_arquivo(pasta, foto):
    """Acha a foto pelo identificador quando o caminho registrado ficou desatualizado."""
    padrao = re.compile(rf'.* - {foto}( \([0-9]+\))?\.(jpg|png|webp)', re.S)
    with contextlib.suppress(OSError):
        for nome in sorted(os.listdir(no_disco(pasta))):
            if padrao.fullmatch(nome):
                return os.path.join(pasta, nome)
    return None


def retira_fotos(con, onde, *valores):
    """Dentro da transação: marca as fotos como excluídas e anota os arquivos a mover."""
    fotos = con.execute(f'SELECT seq, arquivo FROM fotos WHERE excluida IS NULL AND {onde}',
                        valores).fetchall()
    for f in fotos:
        con.execute('UPDATE fotos SET excluida=? WHERE seq=?', (agora(), f['seq']))
        con.execute('INSERT OR IGNORE INTO mover VALUES(?)', (f['arquivo'],))


PRESOS = 0  # quantos ficaram na última vez, para não repetir o aviso a cada minuto


def arruma_fotos(completo=False):
    """Termina as mudanças de lugar pendentes. Pode ser interrompida e repetida à vontade.

    Arquivo preso por outro programa (antivírus, visualizador) não é esperado aqui, porque
    a trava está fechada: fica para a próxima passada do agendador.
    """
    global PRESOS
    with TRAVA, conexao() as con:
        prontos, presos, motivo = [], 0, None
        for (rel,) in con.execute('SELECT arquivo FROM mover').fetchall():
            em_uso = con.execute('SELECT 1 FROM fotos WHERE arquivo=? AND excluida IS NULL', (rel,)).fetchone()
            novo = rel
            if not em_uso and os.path.exists(no_disco(rel)):
                base, ext = os.path.splitext(os.path.basename(rel))
                novo = caminho_livre(None, EXCLUIDAS, base, ext[1:])
                try:
                    os.rename(no_disco(rel), no_disco(novo))
                except OSError as e:
                    presos, motivo = presos + 1, e
                    continue
                with contextlib.suppress(OSError):
                    os.rmdir(os.path.dirname(no_disco(rel)))  # só remove se ficou vazia
            prontos.append((novo, rel))
        if prontos:
            with transacao(con):
                con.executemany('UPDATE fotos SET arquivo=? WHERE arquivo=? AND excluida IS NOT NULL', prontos)
                con.executemany('DELETE FROM mover WHERE arquivo=?', [(r,) for _, r in prontos])

        filtro = '' if completo else f"AND substr(f.arquivo,1,{len(RESTAURANDO)})='{RESTAURANDO}'"
        ativas = con.execute('SELECT f.seq, f.id, f.arquivo, f.tipo, o.num, o.cliente, o.pasta '
                             'FROM fotos f JOIN os o ON o.num=f.os_num '
                             f'WHERE f.excluida IS NULL {filtro} ORDER BY f.seq').fetchall()
        novos = []
        for f in ativas:
            pasta = f['pasta'] or nome_pasta(f['num'], f['cliente'])
            origem = f['arquivo']
            if not os.path.exists(no_disco(origem)):
                # em _excluidas só depois de voltar uma cópia do banco anterior à exclusão
                achado = procura_arquivo(pasta, f['id']) or completo and procura_arquivo(EXCLUIDAS, f['id'])
                if achado and not achado.startswith(EXCLUIDAS):
                    novos.append((achado, f['seq']))
                    continue
                if not achado:
                    log.warning('Foto %s da OS %s não está no disco: %s', f['id'], f['num'], origem)
                    continue
                origem = achado
            if origem.startswith((RESTAURANDO, EXCLUIDAS)):
                try:
                    os.makedirs(no_disco(pasta), exist_ok=True)
                    destino = caminho_livre(con, pasta, f'{pasta} - {f["id"]}', f['tipo'])
                    os.rename(no_disco(origem), no_disco(destino))
                    novos.append((destino, f['seq']))
                except OSError as e:
                    presos, motivo = presos + 1, e
        if novos:
            with transacao(con):
                con.executemany('UPDATE fotos SET arquivo=? WHERE seq=?', novos)
        if presos and presos != PRESOS:
            log.warning('%d foto(s) presas por outro programa mudam de pasta depois: %s', presos, motivo)
        PRESOS = presos


def arruma_sem_falhar():
    # os dados já estão salvos; o que faltar é refeito pelo agendador ou na próxima abertura
    try:
        arruma_fotos()
    except Exception:
        log.exception('Falha ao organizar as pastas de fotos')


def limpa_provisorios():
    """Só ao iniciar: sobras de envios interrompidos, que nenhum registro usa."""
    shutil.rmtree(no_disco(TEMPORARIAS), ignore_errors=True)
    raiz = no_disco(RESTAURANDO)
    with conexao() as con:
        usados = {r[0] for r in con.execute('SELECT arquivo FROM fotos')}
        usados |= {r[0] for r in con.execute('SELECT arquivo FROM mover')}
    for pasta, _, nomes in os.walk(raiz, topdown=False):
        for nome in nomes:
            if os.path.relpath(os.path.join(pasta, nome), FOTOS) not in usados:
                with contextlib.suppress(OSError):
                    os.remove(os.path.join(pasta, nome))
        with contextlib.suppress(OSError):
            os.rmdir(pasta)
    for nome in os.listdir(BACKUPS):
        if nome.endswith('.tmp'):
            with contextlib.suppress(OSError):
                os.remove(os.path.join(BACKUPS, nome))


def le_foto(foto):
    """(bytes, tipo) da foto ativa, ou None se ela não existe ou está estragada."""
    def abre(rel):
        with contextlib.suppress(OSError), open(no_disco(rel), 'rb') as f:
            dados = f.read()
            tipo = tipo_da_imagem(dados)
            return (dados, tipo) if tipo else None
        return None

    def tenta():
        with conexao() as con:
            r = con.execute('SELECT f.arquivo, o.pasta FROM fotos f JOIN os o ON o.num=f.os_num '
                            'WHERE f.id=? AND f.excluida IS NULL', (foto,)).fetchone()
        return r, r and abre(r['arquivo'])

    registro, achada = tenta()
    if achada or not registro:
        return achada
    # o arquivo pode estar mudando de pasta neste instante: espera terminar e olha de novo
    with TRAVA:
        registro, achada = tenta()
        if not achada and registro and registro['pasta']:
            rel = procura_arquivo(registro['pasta'], foto)
            achada = rel and abre(rel)
    return achada or None


def guarda_foto(h, num, ident, foto, dados, tipo):
    """Devolve True se a foto é nova, False se já estava na OS."""
    def registra():
        with escrita() as con:
            o = exige_os(con, num)
            if o['ident'] != ident:
                raise ErroHttp(409, f'A OS nº {num} foi trocada por uma restauração de backup. '
                                    'Abra a OS de novo antes de anexar a foto.')
            r = con.execute('SELECT * FROM fotos WHERE id=?', (foto,)).fetchone()
            if r and r['os_num'] != num:
                raise ErroHttp(409, 'Esta foto já pertence a outra OS.')
            if r and not r['excluida']:
                if tipo_no_disco(r['arquivo']):
                    return False
                if os.path.exists(no_disco(r['arquivo'])):  # estragada: a boa entra no lugar
                    con.execute('INSERT OR IGNORE INTO mover VALUES(?)', (r['arquivo'],))
            pasta = pasta_da_os(con, o)
            destino = caminho_livre(con, pasta, f'{pasta} - {foto}', tipo)
            os.rename(provisorio, no_disco(destino))
            if r:
                con.execute('UPDATE fotos SET arquivo=?, tipo=?, excluida=NULL WHERE id=?', (destino, tipo, foto))
            else:
                con.execute('INSERT INTO fotos(id,os_num,arquivo,tipo) VALUES(?,?,?,?)', (foto, num, destino, tipo))
            anota(con, h, 'foto_nova', num, o['cliente'])
            sobe_revisao(con)
        return True

    os.makedirs(no_disco(TEMPORARIAS), exist_ok=True)
    provisorio = no_disco(os.path.join(TEMPORARIAS, secrets.token_hex(8) + '.tmp'))
    try:
        grava_arquivo(provisorio, dados)
        for tentativa in range(10):
            try:
                return registra()
            except PermissionError:  # antivírus olhando o arquivo recém-gravado: espera fora da trava
                if tentativa == 9:
                    raise
                time.sleep(0.1)
    finally:
        with contextlib.suppress(OSError):
            os.remove(provisorio)


# ------------------------------------------------------------ cópias de segurança

NOME_BACKUP = re.compile(r'os-([0-9]{4}-[0-9]{2}-[0-9]{2})-([0-9]{2})([0-9]{2})([0-9]{2})\.db')


def lista_backups(pasta=BACKUPS):
    """Do mais novo para o mais antigo."""
    try:
        return sorted((n for n in os.listdir(pasta) if NOME_BACKUP.fullmatch(n)), reverse=True)
    except OSError:
        return []


def poda_backups(pasta, manter):
    """Ficam as 30 mais recentes e a última de cada dia dos últimos 60 dias."""
    nomes = lista_backups(pasta)
    desde = (date.today() - timedelta(days=DIAS_GUARDADOS)).isoformat()
    dias = {}
    for n in nomes:
        dia = NOME_BACKUP.fullmatch(n)[1]
        if dia > desde:
            dias.setdefault(dia, n)
    for nome in set(nomes) - {manter, *nomes[:BACKUPS_GUARDADOS], *dias.values()}:
        try:
            os.remove(os.path.join(pasta, nome))
        except OSError as e:
            log.warning('Cópia antiga não pôde ser removida: %s', e)


def ultimo_backup():
    for nome in lista_backups():
        dia, h, m, s = NOME_BACKUP.fullmatch(nome).groups()
        return f'{dia}T{h}:{m}:{s}'
    return ''


def faz_backup():
    with TRAVA_BACKUP:
        os.makedirs(BACKUPS, exist_ok=True)
        quando = datetime.now()
        while True:
            nome = f'os-{quando:%Y-%m-%d-%H%M%S}.db'
            destino = os.path.join(BACKUPS, nome)
            if not os.path.exists(destino):
                break
            quando += timedelta(seconds=1)
        provisorio = destino + '.tmp'
        with contextlib.suppress(FileNotFoundError):
            os.remove(provisorio)
        with conexao() as con:
            copia = sqlite3.connect(provisorio)
            try:
                con.backup(copia)
                # a cópia fica em um arquivo só, sem depender de -wal
                copia.execute('PRAGMA journal_mode=DELETE').fetchone()
                resultado = copia.execute('PRAGMA quick_check').fetchone()[0]
            finally:
                copia.close()
        if resultado != 'ok':
            raise sqlite3.DatabaseError(f'cópia de segurança com defeito: {resultado}')
        with open(provisorio, 'r+b') as f:
            os.fsync(f.fileno())
        os.rename(provisorio, destino)
        poda_backups(BACKUPS, nome)
        log.info('Cópia de segurança feita: %s', nome)
        return destino


def copia_arquivo(origem, destino):
    provisorio = destino + '.tmp'
    shutil.copyfile(origem, provisorio)
    os.replace(provisorio, destino)


def copia_para_extra(arquivo):
    """Nunca levanta erro: pendrive fora do lugar não pode atrapalhar a loja."""
    with TRAVA_EXTRA:
        try:
            with conexao() as con:
                extra = config(con, 'copia_extra')
                fotos = [r[0] for r in con.execute('SELECT arquivo FROM fotos WHERE excluida IS NULL')]
            if not extra:
                return
            if not os.path.isdir(extra):
                log.warning('Cópia extra não feita: a pasta %s não está disponível.', extra)
                return
            raiz = caminho_longo(extra)
            pasta = os.path.join(raiz, 'backups')
            os.makedirs(pasta, exist_ok=True)
            nome = os.path.basename(arquivo)
            copia_arquivo(arquivo, os.path.join(pasta, nome))
            poda_backups(pasta, nome)
            falhas = 0
            for rel in fotos:
                if rel.startswith(RESTAURANDO):
                    continue
                origem, destino = no_disco(rel), os.path.join(raiz, 'fotos', rel)
                try:
                    # a cópia extra nunca é trocada: a foto daqui pode ter se estragado depois
                    if os.path.exists(destino) and os.path.getsize(destino):
                        continue
                    if not tipo_no_disco(rel):
                        raise OSError(f'{rel} falta ou está com defeito')
                    os.makedirs(os.path.dirname(destino), exist_ok=True)
                    copia_arquivo(origem, destino)
                except OSError as e:
                    falhas += 1
                    if falhas == 1:
                        log.warning('Foto não copiada para a cópia extra: %s', e)
            log.info('Cópia extra feita em %s (%d fotos com falha)', extra, falhas)
        except Exception:
            log.exception('Falha na cópia extra')


def agendador():
    proximo = 0
    while True:
        if PEDIDO_BACKUP.is_set() or time.monotonic() >= proximo:
            PEDIDO_BACKUP.clear()
            try:
                copia_para_extra(faz_backup())
                proximo = time.monotonic() + 24 * 3600
            except Exception:
                log.exception('Falha na cópia de segurança automática')
                proximo = time.monotonic() + 600
        try:
            with conexao() as con:
                pendente = con.execute(
                    'SELECT EXISTS(SELECT 1 FROM mover) OR EXISTS(SELECT 1 FROM fotos '
                    'WHERE excluida IS NULL AND substr(arquivo,1,?)=?)',
                    (len(RESTAURANDO), RESTAURANDO)).fetchone()[0]
        except sqlite3.Error:
            log.exception('Falha ao consultar fotos pendentes')
            pendente = False
        if pendente:
            arruma_sem_falhar()
        PEDIDO_BACKUP.wait(60)


# ------------------------------------------------- arquivo de backup (.json)

def numero_js(v):
    """O que `+v||0` daria no programa antigo; None se for um texto que ele não entendia."""
    if isinstance(v, bool):
        return Decimal(int(v))
    if isinstance(v, (int, float)):
        v = repr(v)
    if v is None or isinstance(v, str) and not v.strip():
        return Decimal(0)
    if isinstance(v, str) and re.fullmatch(r'\s*[+-]?([0-9]+\.?[0-9]*|\.[0-9]+)([eE][+-]?[0-9]{1,3})?\s*', v):
        return Decimal(v.strip())
    return None


def texto_js(x):
    """String(número) do JavaScript, para reproduzir o que o programa antigo gravava."""
    x = float(x)
    return format(Decimal(int(x) if x.is_integer() else repr(x)), 'f')


def arredonda(reais):
    """Decimal em centavos inteiros, ou None se passar do limite."""
    if abs(reais) > MAX_CENTAVOS / 100:
        return None
    return int((reais * 100).quantize(Decimal(1), ROUND_HALF_UP))


def original(desc, escrito):
    return f'{desc} (valor original: {escrito})'.strip()


# campos da primeira versão que têm lugar na OS atual
CAMPOS_V1 = {'num', 'entrada', 'nome', 'fone', 'senha', 'tecnico', 'tipo', 'marca', 'modelo', 'acessorios',
             'previsao', 'defeito', 'laudo', 'estado', 'desconto', 'itens'}


def converte(o, avisos):
    """OS gravada na primeira versão do programa, para o formato atual."""
    def campo(c):
        v = o.get(c)
        return repr(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else v or ''

    def junta(separador, *campos):
        return separador.join(str(campo(c)) for c in campos if campo(c))

    itens, soma_antiga = [], 0
    lista = o.get('itens') or []
    if not isinstance(lista, list) or not all(isinstance(i, dict) for i in lista):
        raise ErroHttp(400, 'itens em formato inválido')
    for n, i in enumerate(lista, 1):
        qtd, valor = numero_js(i.get('qtd')), numero_js(i.get('valor'))
        desc = i.get('desc') or ''
        cent = None if qtd is None or valor is None else arredonda(qtd * valor)
        if cent is None:
            escrito = f'{i.get("qtd")} x {i.get("valor")}'
            avisos.append(f'item {n}, escrito "{escrito}": não dá para calcular. Ficou 0,00 e o texto original '
                          'foi para a descrição.')
            desc, cent, antes = original(desc, escrito), 0, 0
        else:
            antes = centavos_antigo(texto_js(float(qtd) * float(valor)))
            if antes != cent:
                avisos.append(f'item {n} ({i.get("qtd")} x {i.get("valor")}): antes valia {formata(antes)}, '
                              f'agora vale {formata(cent)}.')
        soma_antiga += antes
        itens.append({'desc': desc, 'valor': formata(cent)})

    relato, autorizado = junta('\n', 'defeito', 'laudo'), ''
    desconto = numero_js(o.get('desconto'))
    if desconto:
        total = arredonda(max(Decimal(0), Decimal(sum(centavos(i['valor']) for i in itens)) / 100 - desconto))
        if total is None:
            desconto = None
        else:
            autorizado = formata(total)
            antes = centavos_antigo(texto_js(max(0.0, soma_antiga / 100 - float(desconto))))
            if antes != total:
                avisos.append(f'valor autorizado (soma menos o desconto): antes valia {formata(antes)}, '
                              f'agora vale {formata(total)}.')
    if desconto is None:
        avisos.append(f'desconto "{o["desconto"]}" não é um número: não foi descontado e foi anotado no relato.')
        relato = f'{relato}\nDesconto original: {o["desconto"]}'.strip()
    sobras = [f'{c}: {str(v)[:200]}' for c, v in o.items() if c not in CAMPOS_V1 and v not in (None, '', [], {})]
    if sobras:
        avisos.append('informações da primeira versão que não têm campo no programa novo: ' + '; '.join(sobras))
    return {
        'num': o.get('num'), 'data': campo('entrada'), 'cliente': campo('nome'), 'telefone': campo('fone'),
        'senha': campo('senha'), 'tecnico': campo('tecnico'),
        'equipamento': junta(' ', 'tipo', 'marca', 'modelo'), 'pecas': campo('acessorios'),
        'prazo': campo('previsao'), 'relato': relato, 'tampaSup': campo('estado'),
        'autorizado': autorizado, 'itens': itens,
    }


def valor_do_backup(t, nome, avisos):
    """(valor no formato único, True se era inválido). Nada muda sem um aviso."""
    novo, antes = centavos(t), centavos_antigo(t)
    if novo is None:
        antes = antes if abs(antes) <= MAX_CENTAVOS else 0
        return formata(antes), True
    if t and novo != antes:
        avisos.append(f'{nome}, escrito "{t}": antes valia {formata(antes)}, agora vale {formata(novo)}.')
    return formata(novo) if t else '', False


def le_os_do_backup(o):
    """Aceita tudo o que o programa antigo deixava gravar: dado estranho vira aviso, não erro.

    Sem os limites de tamanho da tela, que o programa antigo não tinha.
    """
    if not isinstance(o, dict):
        raise ErroHttp(400, 'O backup tem uma OS em formato inválido.')
    num = o.get('num')
    if not inteiro(num) or not 1 <= num <= MAX_NUM:
        raise ErroHttp(400, f'O backup tem uma OS com número inválido: {str(num)[:20]}')
    avisos = []

    def le(origem, c, nome, aparar=True):
        v = '' if origem.get(c) is None else origem[c]
        if isinstance(v, str) and re.search('[\ud800-\udfff]', v):
            v = re.sub('[\ud800-\udfff]', '\ufffd', v)
            avisos.append(f'{nome}: um caractere estragado foi trocado por \ufffd.')
        return texto(v, nome, aparar=aparar)

    try:
        if 'cliente' not in o:
            o = converte(o, avisos)
        r = {c: le(o, c, nome, c != 'senha') for c, (nome, _) in TEXTOS.items()}
        r['num'], r['avisos'], r['itens'] = num, avisos, []
        extras = []
        for c, nome, valida in (('data', 'Data', lambda v: not v or data_real(v)),
                                ('prazo', 'Prazo de entrega', prazo_valido)):
            r[c] = le(o, c, nome)
            if not valida(r[c]):
                avisos.append(f'{nome} "{r[c]}" não é uma data válida: ficou em branco e foi para o relato.')
                extras.append(f'{nome} original: {r[c]}')
                r[c] = ''
        escrito = le(o, 'autorizado', 'Valor autorizado')
        r['autorizado'], ruim = valor_do_backup(escrito, 'valor autorizado', avisos)
        if ruim:
            avisos.append(f'valor autorizado, escrito "{escrito}", não é um valor válido: ficou {r["autorizado"]} '
                          'e o texto original foi para o relato.')
            extras.append(f'Valor autorizado original: {escrito}')
        r['relato'] = '\n'.join(t for t in (r['relato'], *extras) if t)

        lista = o.get('itens') or []
        if not isinstance(lista, list) or not all(isinstance(i, dict) for i in lista):
            raise ErroHttp(400, 'itens em formato inválido')
        for n, i in enumerate(lista, 1):
            desc, escrito = le(i, 'desc', f'Descrição do item {n}'), le(i, 'valor', f'Valor do item {n}')
            valor, ruim = valor_do_backup(escrito, f'item {n}{f" ({desc})" if desc else ""}', avisos)
            if ruim:
                if not re.search('[0-9]', escrito):
                    valor = ''
                avisos.append(f'item {n}{f" ({desc})" if desc else ""}, escrito "{escrito}", não é um valor válido: '
                              f'ficou {valor or "sem valor"} e o texto original foi para a descrição.')
                desc = original(desc, escrito)
            if desc or valor:
                r['itens'].append({'desc': desc, 'valor': valor})

        for c in MAIUSCULAS:
            r[c] = r[c].upper()
        r['categoria'] = o.get('categoria') or ''
        if r['categoria'] not in CATEGORIAS:
            avisos.append(f'categoria "{str(r["categoria"])[:40]}" não existe neste programa: ficou em branco.')
            r['categoria'] = ''
        for c, nome in MARCAS.items():
            r[c] = o.get(c) is True
            if o.get(c) is not None and not isinstance(o[c], bool):
                avisos.append(f'{nome}: valor desconhecido, ficou desmarcado.')
        escrito = r['anterior'] if r['reentrada'] else ''
        r['anterior'] = le_anterior(escrito)
        if r['anterior'] is None:
            avisos.append(f'OS anterior "{escrito[:40]}" não é um número de OS: ficou em branco.')
            r['anterior'] = ''
        r['status'] = o.get('status') or 'andamento'
        if not isinstance(r['status'], str) or r['status'] not in STATUS:
            avisos.append(f'status "{str(r["status"])[:40]}" não existe neste programa: ficou Em andamento.')
            r['status'] = 'andamento'
        r['status_em'] = o.get('status_em') if momento_valido(o.get('status_em')) else ''
        if r['status'] == 'concluido' and not r['entregue'].strip():
            avisos.append('estava Concluído sem o nome de quem entregou a máquina: ficou Aguardando retirada.')
            r['status'] = 'retirada'
        if r['status'] in SEM_PRIORIDADE:
            r['prioridade'] = False
        if r['status'] != 'cancelado':
            r['motivo'] = ''
        r['pronta_em'] = (o['pronta_em'] if momento_valido(o.get('pronta_em'))
                          else r['status_em'] if r['status'] in ('retirada', 'concluido') else '')
        r['saida'] = ''
        if r['entregue'].strip():
            boa = isinstance(o.get('saida'), str) and prazo_valido(o['saida'])
            r['saida'] = o['saida'] if boa else r['status_em'][:10] if r['status'] == 'concluido' else ''
        if entregue(r):
            r['senha'] = ''
        r['avisado_em'] = (o['avisado_em'] if r['status'] in ('retirada', *FINAIS) and momento_valido(o.get('avisado_em'))
                           else '')

        fotos = o.get('fotos') or []
        if not isinstance(fotos, list) or not all(isinstance(f, str) and ID_FOTO.fullmatch(f) for f in fotos):
            raise ErroHttp(400, 'lista de fotos inválida')
        r['fotos'] = list(dict.fromkeys(fotos))
        return r
    except ErroHttp as e:
        raise ErroHttp(400, f'Backup inválido, OS nº {num}: {e.mensagem}') from None


def momento_valido(v):
    try:
        return (isinstance(v, str) and bool(re.fullmatch(r'[0-9-]{10}T[0-9:]{8}', v))
                and bool(datetime.fromisoformat(v)))
    except ValueError:
        return False


def le_funcionarios_do_backup(lista):
    """None quando o arquivo é de antes da lista de funcionários."""
    if lista is None:
        return None
    if not isinstance(lista, list) or not all(isinstance(f, dict) for f in lista):
        raise ErroHttp(400, 'Backup inválido: lista de funcionários em formato inválido.')
    unicos = {}
    for f in lista:
        try:
            nome = le_nome(f.get('nome'))
            marcas = le_marcas({c: f[c] for c in (*PAPEIS, 'ativo') if c in f},
                               {'atendente': False, 'tecnico': False, 'ativo': True})
        except ErroHttp as e:
            raise ErroHttp(400, f'Backup inválido, funcionários: {e.mensagem}') from None
        unicos.setdefault(simples(nome), {'nome': nome, **marcas})
    return unicos


def le_primeira_linha(linha):
    d = le_json(linha)
    if (not isinstance(d, dict) or not isinstance(d.get('os'), list)
            or not isinstance(d.get('loja'), dict) or not inteiro(d.get('proximo'))):
        raise ErroHttp(400, 'O arquivo não é um backup deste programa.')
    loja = {}
    for c, padrao in (('aviso', AVISO), ('atencao', ATENCAO)):
        v = d['loja'].get(c)
        loja[c] = padrao if v is None else texto(v, f'Backup inválido, {c}', aparar=False)
    lista = [le_os_do_backup(o) for o in d['os']]
    nums, donos = set(), {}
    for o in lista:
        if o['num'] in nums:
            raise ErroHttp(400, f'Backup inválido: a OS nº {o["num"]} aparece duas vezes.')
        nums.add(o['num'])
        for f in o['fotos']:
            if donos.setdefault(f, o['num']) != o['num']:
                raise ErroHttp(400, f'Backup inválido: a mesma foto está nas OS {donos[f]} e {o["num"]}.')
    maior, avisos = d.get('maior_usado'), []
    maior = max(maior if inteiro(maior) and 0 <= maior <= MAX_NUM else 0, max(nums, default=0))
    proximo = d['proximo']
    if proximo > MAX_NUM:
        avisos.append(f'O próximo número de OS do arquivo ({str(proximo)[:20]}) é grande demais: ficou {maior + 1}.')
        proximo = 1
    return {'loja': loja, 'proximo': max(proximo, maior + 1), 'maior_usado': maior,
            'os': lista, 'donos': donos, 'avisos': avisos,
            'funcionarios': le_funcionarios_do_backup(d.get('funcionarios'))}


def le_linha_de_foto(linha, n):
    """(id, bytes, tipo); bytes None quando o programa antigo gravou a foto sem imagem."""
    erro = ErroHttp(400, f'Backup inválido: a foto da linha {n} não pôde ser lida. Nada foi alterado.')
    try:
        f = le_json(linha)
    except ErroHttp:
        raise erro from None
    if not isinstance(f, dict) or not isinstance(f.get('id'), str) or not isinstance(f.get('data'), str):
        raise erro
    m = re.match(r'data:image/[a-z0-9.+-]+;base64,', f['data'])
    if ID_FOTO.fullmatch(f['id']) and (f['data'] in ('', 'data:,') or m and m.end() == len(f['data'])):
        return f['id'], None, None
    if not ID_FOTO.fullmatch(f['id']) or not m:
        raise erro
    try:
        dados = base64.b64decode(f['data'][m.end():], validate=True)
    except (binascii.Error, ValueError):
        raise erro from None
    tipo = tipo_da_imagem(dados)
    if not tipo:
        raise erro
    return f['id'], dados, tipo


def restaura(h, arquivo, pasta):
    """`arquivo` já está inteiro no disco; `pasta` é a pasta provisória, relativa a FOTOS."""
    def linha(f, limite):
        r = f.readline(limite + 1)
        if len(r) > limite:
            raise ErroHttp(400, 'Backup inválido: linha grande demais.')
        return r

    fotos, vistas = {}, set()
    with open(arquivo, 'rb') as f:
        d = le_primeira_linha(linha(f, MAX_LINHA_OS).removeprefix(b'\xef\xbb\xbf'))
        n = 1
        while bruto := linha(f, MAX_LINHA_FOTO):
            n += 1
            if not bruto.strip():
                continue
            foto, dados, tipo = le_linha_de_foto(bruto, n)
            if foto in vistas:
                raise ErroHttp(400, f'Backup inválido: a foto da linha {n} está repetida.')
            vistas.add(foto)
            if dados and foto in d['donos']:
                rel = os.path.join(pasta, f'{foto}.{tipo}')
                grava_arquivo(no_disco(rel), dados)
                fotos[foto] = (rel, tipo)

    with TRAVA:
        faz_backup()
        with escrita() as con:
            retira_fotos(con, '1')
            # versões sempre maiores que as anteriores: quem estava com uma OS aberta
            # antes da restauração recebe 409 em vez de gravar por cima
            base = max(int(config(con, 'versao_base')),
                       con.execute('SELECT COALESCE(MAX(versao),0) FROM os').fetchone()[0]) + 1
            con.execute('DELETE FROM fotos')
            con.execute('DELETE FROM os')
            for o in d['os']:
                tem_foto = any(i in fotos for i in o['fotos'])
                insere_os(con, o, num=o['num'], versao=base, data=o['data'],
                          status_em=o['status_em'], pronta_em=o['pronta_em'],
                          pasta=nome_pasta(o['num'], o['cliente']) if tem_foto else None)
                for i in o['fotos']:
                    if i in fotos:
                        con.execute('INSERT INTO fotos(id,os_num,arquivo,tipo) VALUES(?,?,?,?)',
                                    (i, o['num'], *fotos[i]))
            if d['funcionarios'] is None:  # arquivo antigo: mantém a lista e junta os nomes das OS
                cadastra_das_os(con)
            else:
                con.execute('DELETE FROM funcionarios')
                con.executemany('INSERT INTO funcionarios(nome,busca,atendente,tecnico,ativo) VALUES(?,?,?,?,?)',
                                [(f['nome'], b, f['atendente'], f['tecnico'], f['ativo'])
                                 for b, f in d['funcionarios'].items()])
            for chave, valor in (*d['loja'].items(), ('proximo', d['proximo']), ('maior_usado', d['maior_usado']),
                                 ('versao_base', base)):
                grava_config(con, chave, valor)
            anota(con, h, 'restauracao', detalhes=mudou('Conteúdo', '', f'{len(d["os"])} OS e {len(fotos)} foto(s)'))
            sobe_revisao(con)
        log.info('Backup restaurado: %d OS, %d fotos', len(d['os']), len(fotos))
        arruma_sem_falhar()

    avisos, faltando = list(d['avisos']), 0
    for o in sorted(d['os'], key=lambda o: o['num']):
        faltam = sum(i not in fotos for i in o['fotos'])
        faltando += faltam
        if faltam:
            o['avisos'].append(f'{faltam} foto(s) não estavam no arquivo de backup.')
        avisos += [f'OS nº {o["num"]}: {a}' for a in o['avisos']]
    return {'os': len(d['os']), 'fotos': len(fotos), 'fotos_faltando': faltando, 'avisos': avisos,
            'arquivo_avisos': grava_avisos(avisos)}


def grava_avisos(avisos):
    if not avisos:
        return ''
    try:
        quando = datetime.now()
        while True:
            caminho = DADOS / f'restauracao-{quando:%Y-%m-%d-%H%M%S}.txt'
            if not caminho.exists():
                break
            quando += timedelta(seconds=1)
        # com BOM, para qualquer editor do Windows mostrar os acentos
        caminho.write_text('Avisos da restauração do backup\n\n' + '\n'.join(avisos) + '\n', 'utf-8-sig')
        return str(caminho)
    except OSError:  # a restauração já valeu e a tela mostra os avisos de qualquer forma
        log.exception('Não foi possível gravar o arquivo de avisos')
        return ''


# ----------------------------------------------------------------------- acesso

REDES = [ipaddress.ip_network(r) for r in ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16', '169.254.0.0/16')]


def nomes_do_pc():
    nomes = {n.lower() for n in (socket.gethostname(), os.environ.get('COMPUTERNAME', '')) if n}
    return nomes | {n + '.local' for n in nomes}


NOMES = {'localhost', '127.0.0.1', '[::1]'} | nomes_do_pc()


def ip_da_rede(t):
    try:
        ip = ipaddress.IPv4Address(t)
    except ValueError:
        return False
    return any(ip in r for r in REDES)


def host_aceito(host):
    m = re.fullmatch(r'(\[[0-9a-fA-F:.]+\]|[^:\[\]/@\s]+)(:[0-9]{1,5})?', host or '')
    return bool(m) and (m[1].lower() in NOMES or ip_da_rede(m[1]))


def enderecos():
    ips = []
    with contextlib.suppress(OSError), socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.connect(('10.255.255.255', 1))  # UDP: não envia nada, só revela a placa principal
        ips.append(s.getsockname()[0])
    with contextlib.suppress(OSError):
        ips += [i[4][0] for i in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)]
    ips = [i for i in dict.fromkeys(ips) if ip_da_rede(i)]
    ips = [i for i in ips if not i.startswith('169.254.')] or ips
    return [f'http://{n}:{PORTA}' for n in (socket.gethostname(), *ips)]


class Tentativas:
    """5 códigos errados do mesmo IP = 60 s de espera."""
    ERROS, ESPERA = 5, 60

    def __init__(self):
        self.trava, self.ips = threading.Lock(), {}

    def confere(self, ip, digitado, certo):
        with self.trava:
            erros, ate = self.ips.get(ip, (0, 0))
            falta = ate - time.monotonic()
            if falta > 0:
                segundos = int(falta) + 1
                raise ErroHttp(429, f'Muitas tentativas. Espere {segundos} segundos.',
                               cabecalhos=[('Retry-After', str(segundos))])
            if hmac.compare_digest(digitado.encode(), certo.encode()):
                self.ips.pop(ip, None)
                return
            erros += 1
            self.ips[ip] = (0, time.monotonic() + self.ESPERA) if erros >= self.ERROS else (erros, 0)
        raise ErroHttp(401, 'Código de acesso incorreto.')


TENTATIVAS = Tentativas()


def hash_token(t):
    return hashlib.sha256(t.encode()).hexdigest()


# ------------------------------------------------------------------------- HTTP

TELA = {
    '/': ('index.html', 'text/html; charset=utf-8'),
    '/index.html': ('index.html', 'text/html; charset=utf-8'),
    '/app.js': ('app.js', 'text/javascript; charset=utf-8'),
    '/estilo.css': ('estilo.css', 'text/css; charset=utf-8'),
    '/logo.png': ('logo.png', 'image/png'),
}
SEGURANCA = [
    ('X-Content-Type-Options', 'nosniff'), ('X-Frame-Options', 'DENY'), ('Referrer-Policy', 'no-referrer'),
    ('Content-Security-Policy', "default-src 'self'; img-src 'self' data: blob:; "
                                "style-src 'self' 'unsafe-inline'; script-src 'self'"),
]
ROTAS = []


TELA_VISTA = (None, '')


def versao_da_tela():
    """Muda quando os arquivos da tela mudam: as páginas abertas avisam que é preciso atualizar."""
    global TELA_VISTA
    try:
        arquivos = [WEB / n for n in ('index.html', 'app.js', 'estilo.css')]
        marca = [(a.stat().st_mtime_ns, a.stat().st_size) for a in arquivos]
        if TELA_VISTA[0] != marca:
            TELA_VISTA = marca, hashlib.sha256(b''.join(a.read_bytes() for a in arquivos)).hexdigest()[:12]
    except OSError:  # no meio de uma troca de arquivos: fica a anterior
        pass
    return TELA_VISTA[1]


def rota(metodo, caminho, publica=False, so_servidor=False):
    def registra(funcao):
        ROTAS.append((metodo, re.compile(caminho), funcao, publica, so_servidor))
        return funcao
    return registra


class Atendente(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    timeout = TEMPO_OCIOSO
    disable_nagle_algorithm = True

    # ---- respostas

    def version_string(self):
        return 'Assistencia'

    def log_message(self, *_):
        pass  # o registro é feito em tratar(), sem dados de clientes

    def envia(self, dados):
        # em pedaços, para o tempo limite valer por pedaço e não pelo envio inteiro
        for i in range(0, len(dados), 64 * KB):
            self.wfile.write(dados[i:i + 64 * KB])

    def cabecalhos(self, codigo, tipo, cache, extras=()):
        self.respondeu = codigo
        self.send_response(codigo)
        self.send_header('Content-Type', tipo)
        self.send_header('Cache-Control', cache)
        for nome, valor in (*SEGURANCA, *extras):
            self.send_header(nome, valor)
        if self.close_connection or self.restante > 4 * MB:
            self.send_header('Connection', 'close')

    def responde(self, codigo, dados, tipo, cache, extras=()):
        self.cabecalhos(codigo, tipo, cache, extras)
        self.send_header('Content-Length', str(len(dados)))
        self.end_headers()
        if self.command != 'HEAD':
            self.envia(dados)

    def json(self, codigo, objeto, extras=()):
        self.responde(codigo, json.dumps(objeto, ensure_ascii=False).encode('utf-8'),
                      'application/json; charset=utf-8', 'no-store', extras)

    restante = 0
    respondeu = None

    def send_error(self, code, message=None, explain=None):
        """Erros de protocolo detectados pela biblioteca, no mesmo formato dos nossos."""
        self.restante = 0
        self.close_connection = True
        self.json(int(code), {'erro': 'Requisição inválida.'})
        self.fecha_com_calma()

    # ---- corpo da requisição

    def prepara_corpo(self):
        tamanhos = self.headers.get_all('Content-Length') or []
        if self.headers.get('Transfer-Encoding') is not None:
            self.close_connection = True
            raise ErroHttp(411, 'Envie a requisição com Content-Length.')
        if len(tamanhos) > 1 or not all(re.fullmatch(r'[0-9]{1,15}', t.strip()) for t in tamanhos):
            self.close_connection = True
            raise ErroHttp(400, 'Content-Length inválido.')
        self.tem_corpo = bool(tamanhos)
        self.restante = int(tamanhos[0]) if tamanhos else 0
        # quem manda a conta-gotas não segura a conexão para sempre (mínimo de 20 KB/s)
        self.limite = time.monotonic() + 60 + self.restante / (20 * KB)

    def pedacos(self):
        while self.restante:
            p = self.rfile.read1(min(self.restante, 256 * KB))
            if not p or time.monotonic() > self.limite:
                self.close_connection = True
                self.restante = 0
                raise ConnectionAbortedError('envio interrompido')
            self.restante -= len(p)
            yield p

    def corpo(self, maximo, mensagem):
        if self.restante > maximo:
            raise ErroHttp(413, mensagem)
        return b''.join(self.pedacos())

    def corpo_json(self):
        d = le_json(self.corpo(MAX_JSON, 'Dados grandes demais (máximo de 2 MB).'))
        if not isinstance(d, dict):
            raise ErroHttp(400, 'Os dados recebidos estão em formato inválido.')
        return d

    def descarta_corpo(self):
        """Uma requisição recusada não pode deixar o corpo dela misturado com a próxima."""
        if self.close_connection:
            self.fecha_com_calma()
        elif self.restante:
            self.limite = time.monotonic() + 15
            for _ in self.pedacos():
                pass

    def fecha_com_calma(self):
        # fechar com dados não lidos faz o Windows cortar a conexão antes de o
        # navegador ler a resposta; então consome o que ainda vier, por pouco tempo
        with contextlib.suppress(OSError):
            self.wfile.flush()
            self.connection.shutdown(socket.SHUT_WR)
            self.connection.settimeout(2)
            limite = time.monotonic() + 20
            while time.monotonic() < limite and self.connection.recv(256 * KB):
                pass

    # ---- entrada

    def tratar(self):
        self.respondeu, self.restante = None, 0
        if self.request_version == 'HTTP/0.9':
            self.close_connection = True
            return
        ip = self.client_address[0]
        self.ip = ip.removeprefix('::ffff:')
        self.local = self.ip in ('127.0.0.1', '::1')
        try:
            try:
                self.despacha()
            except ErroHttp as e:
                self.json(e.codigo, {'erro': e.mensagem, **e.extra}, e.cabecalhos)
            except (ConnectionError, TimeoutError):
                raise
            except Exception as e:
                log.exception('Erro em %s %s', self.command, self.path.split('?')[0][:200])
                if self.respondeu:
                    self.close_connection = True  # resposta pela metade: o cliente percebe o corte
                    return
                self.json(*self.erro_interno(e))
            self.descarta_corpo()
        except (ConnectionError, TimeoutError):
            self.close_connection = True
        finally:
            if self.command not in ('GET', 'HEAD') or (self.respondeu or 0) >= 500:
                log.info('%s %s %s %s', self.ip, self.command, self.path.split('?')[0][:200],
                         self.respondeu or 'interrompida')

    do_GET = do_HEAD = do_POST = do_PUT = do_DELETE = do_PATCH = do_OPTIONS = tratar

    @staticmethod
    def erro_interno(e):
        if (isinstance(e, OSError) and e.errno == errno.ENOSPC) or 'disk is full' in str(e):
            return 507, {'erro': 'O disco do servidor está cheio. Nada foi salvo.'}
        if isinstance(e, sqlite3.OperationalError) and 'locked' in str(e):
            return 503, {'erro': 'O servidor está ocupado. Tente de novo em alguns segundos.'}
        return 500, {'erro': 'Erro interno do servidor. Os detalhes estão em servidor.log.'}

    def despacha(self):
        self.prepara_corpo()
        hosts = self.headers.get_all('Host') or []
        if len(hosts) != 1 or not host_aceito(hosts[0].strip()):
            raise ErroHttp(403, 'Endereço não permitido.')
        metodo = 'GET' if self.command == 'HEAD' else self.command
        if metodo != 'GET' and self.headers.get('X-Assistencia') != '1':
            raise ErroHttp(403, 'Requisição não permitida.')
        if not self.path.startswith('/'):
            raise ErroHttp(400, 'Endereço inválido.')
        url = urlsplit(self.path)
        try:
            self.consulta = {k: v[-1] for k, v in
                             parse_qs(url.query, keep_blank_values=True, max_num_fields=50).items()}
        except ValueError:
            raise ErroHttp(400, 'Endereço inválido.') from None
        if metodo == 'GET' and url.path in TELA:
            return self.arquivo_da_tela(*TELA[url.path])

        self.autorizado = self.local or self.tem_acesso()
        achadas = [(r, m) for r in ROTAS if (m := r[1].fullmatch(url.path))]
        certa = next(((r, m) for r, m in achadas if r[0] == metodo), None)
        if not self.autorizado and not (certa and certa[0][3]):
            raise ErroHttp(401, 'Digite o código de acesso.')
        if not achadas:
            raise ErroHttp(404, 'Endereço não encontrado.')
        if not certa:
            raise ErroHttp(405, 'Método não permitido.',
                           cabecalhos=[('Allow', ', '.join(sorted({r[0] for r, _ in achadas})))])
        (_, _, funcao, _, so_servidor), m = certa
        if so_servidor and not self.local:
            raise ErroHttp(403, 'Isto só pode ser feito no computador que é o servidor.')
        funcao(self, *m.groups())

    def arquivo_da_tela(self, nome, tipo):
        try:
            dados = (WEB / nome).read_bytes()
        except OSError:
            raise ErroHttp(404, 'Arquivo da tela não encontrado.') from None
        self.responde(200, dados, tipo, 'no-cache')

    def token(self):
        for parte in '; '.join(self.headers.get_all('Cookie') or []).split(';'):
            nome, _, valor = parte.strip().partition('=')
            if nome == 'assistencia' and valor.isascii():
                return valor
        return None

    def tem_acesso(self):
        t = self.token()
        if not t:
            return False
        with conexao() as con:
            return con.execute('SELECT 1 FROM acessos WHERE hash=? AND criado>?',
                               (hash_token(t), int(time.time()) - UM_ANO)).fetchone() is not None


# ------------------------------------------------------------------------ rotas

NUM = r'([1-9][0-9]{0,8})'


@rota('GET', '/api/estado', publica=True)
def estado(h):
    r = {'local': h.local, 'autorizado': h.autorizado}
    if h.autorizado:
        with conexao() as con:
            r['revisao'] = int(config(con, 'revisao'))
        r['tela'] = versao_da_tela()
    h.json(200, r)


@rota('POST', '/api/entrar', publica=True)
def entrar(h):
    codigo = re.sub(r'\s', '', texto(h.corpo_json().get('codigo'), 'Código de acesso', 100))
    with conexao() as con:
        certo = config(con, 'codigo')
    TENTATIVAS.confere(h.ip, codigo, certo)
    token = secrets.token_urlsafe(32)
    with escrita() as con:
        # o código pode ter sido trocado entre a conferência e agora
        if config(con, 'codigo') != certo:
            raise ErroHttp(401, 'Código de acesso incorreto.')
        con.execute('DELETE FROM acessos WHERE hash=? OR criado<?',
                    (hash_token(h.token() or ''), int(time.time()) - UM_ANO))
        con.execute('INSERT INTO acessos VALUES(?,?,?)', (hash_token(token), int(time.time()), h.ip))
        if not h.local:
            # quem já tinha entrado continua sendo o mesmo aparelho, com o nome dado a ele
            con.execute('UPDATE aparelhos SET marca=? WHERE marca=?', (hash_token(token), marca_do_aparelho(h)))
            anota(con, h, 'aparelho_entrou', marca=hash_token(token))
    h.json(200, {'ok': True}, [('Set-Cookie', f'assistencia={token}; HttpOnly; SameSite=Strict; Path=/; '
                                              f'Max-Age={UM_ANO}')])


def maquina(categoria, equipamento):
    """Texto em que a busca procura o equipamento: com o nome da categoria, como aparece na lista."""
    return simples(f"{NOMES_CATEGORIA[categoria] if categoria and categoria != 'outro' else ''} {equipamento}")


@rota('GET', '/api/os')
def listar(h):
    try:
        limite = int(h.consulta.get('limite', '200'))
        if limite < 1:
            raise ValueError
    except ValueError:
        raise ErroHttp(400, 'Limite inválido.') from None
    situacao = h.consulta.get('situacao', '')
    if situacao and situacao not in SITUACOES:
        raise ErroHttp(400, 'Status inválido.')
    atencao, ordem = h.consulta.get('atencao', ''), h.consulta.get('ordem', '')
    categoria = h.consulta.get('categoria', '')
    if atencao and atencao not in ATENCOES or ordem not in ORDENS or categoria not in CATEGORIAS:
        raise ErroHttp(400, 'Filtro inválido.')
    q = simples(h.consulta.get('busca', ''))
    n = digitos(q)
    hoje = date.today()
    onde = 'excluida IS NULL'
    valores = {'hoje': hoje.isoformat(), 'limite': (hoje - timedelta(days=DIAS_ABANDONO)).isoformat(), 'n': n, 'q': q,
               'texto': 0, 'situacao': situacao, 'quantas': min(limite, 1000), 'mes': hoje.isoformat()[:7]}
    separa = h.consulta.get('meses', '') == '1'
    abertos = set(filter(None, h.consulta.get('abertos', '').split(',')))
    if not all(re.fullmatch(r'[0-9]{4}-[0-9]{2}', m) for m in abertos):
        raise ErroHttp(400, 'Mês inválido.')
    for c, sinal in (('de', '>='), ('ate', '<=')):
        if valor := h.consulta.get(c, ''):
            if not data_real(valor):
                raise ErroHttp(400, 'Data do filtro inválida.')
            onde += f" AND data<>'' AND data{sinal}:{c}"
            valores[c] = valor
    if categoria:
        onde += ' AND categoria=:categoria'
        valores['categoria'] = categoria
    for papel in PAPEIS:
        if nome := simples(h.consulta.get(papel, '')):
            onde += f' AND simples({papel})=:{papel}'
            valores[papel] = nome
    if q and n and re.fullmatch(r'[0-9\s()+.#-]+', q):
        onde += ' AND (substr(CAST(num AS TEXT),1,length(:n))=:n'
        if len(n) >= 4:
            onde += ' OR instr(busca_telefone,:n)>0'
        onde += ')'
    elif q:
        # o nome do cliente contém o texto, ou o equipamento (com a categoria) contém todas as palavras
        palavras = {f'p{i}': p for i, p in enumerate(q.split()[:20])}
        onde += (' AND (instr(busca_cliente,:q)>0 OR '
                 + ' AND '.join(f'instr(maquina(categoria,equipamento),:{p})>0' for p in palavras) + ')')
        valores |= palavras | {'texto': 1}
    with leitura() as con:
        con.create_function('simples', 1, simples, deterministic=True)
        con.create_function('maquina', 2, maquina, deterministic=True)
        # quantas há em cada botão, com a busca, as datas e as pessoas escolhidas
        avisos = {a: con.execute(f'SELECT COUNT(*) FROM os WHERE {onde} AND {condicao}', valores).fetchone()[0]
                  for a, condicao in ATENCOES.items()}
        if atencao:
            onde += ' AND ' + ATENCOES[atencao]
        contagens = dict.fromkeys(SITUACOES, 0)
        contagens |= {r[0]: r[1] for r in con.execute(
            f'SELECT {SITUACAO}, COUNT(*) FROM os WHERE {onde} GROUP BY 1', valores)}
        if situacao:
            onde += f' AND {SITUACAO}=:situacao'
        quantidade = contagens[situacao] if situacao else sum(contagens.values())

        def resumos(condicao, **mais):
            linhas = con.execute(f'SELECT {RESUMO} FROM os WHERE {condicao} ORDER BY CAST(num AS TEXT)=:n DESC, '
                                 f':texto AND instr(busca_cliente,:q)=0, {FINALIZADA}, {ORDENS[ordem]} LIMIT :quantas', {**valores, **mais})
            return [{**r, **{c: bool(r[c]) for c in MARCAS}} for r in map(dict, linhas)]
        meses = []
        if separa:
            for mes, n_mes in con.execute(f'SELECT {MES_FINAL}, COUNT(*) FROM os WHERE {onde} AND {MES_FECHADO} '
                                          'GROUP BY 1 ORDER BY 1 DESC', valores).fetchall():
                meses.append({'mes': mes, 'quantidade': n_mes})
                if mes in abertos:
                    meses[-1]['os'] = resumos(f'{onde} AND {MES_FECHADO} AND {MES_FINAL}=:aba', aba=mes, quantas=1000)
            quantidade -= sum(m['quantidade'] for m in meses)
            onde += f' AND NOT {MES_FECHADO}'
        lista = resumos(onde)
        revisao = int(config(con, 'revisao'))
    h.json(200, {'os': lista, 'quantidade': quantidade, 'contagens': contagens, 'atencao': avisos, 'revisao': revisao,
                 **({'meses': meses} if separa else {})})


@rota('GET', '/api/os/' + NUM)
def abrir(h, num):
    with leitura() as con:
        o = os_json(con, int(num))
    h.json(200, o)


@rota('POST', '/api/os')
def criar(h):
    corpo = h.corpo_json()
    chave = texto(corpo.get('chave', ''), 'Chave do formulário', 200)
    if not chave:
        raise ErroHttp(400, 'Falta a chave do formulário. Atualize a página (F5).')
    with escrita() as con:
        antes = con.execute('SELECT num, excluida FROM os WHERE chave=?', (chave,)).fetchone()
        if antes and antes['excluida']:
            raise ErroHttp(409, f'Esta OS já tinha sido salva com o nº {antes["num"]} e depois foi excluída.')
        if antes:
            codigo, num = 200, antes['num']
        else:
            o = le_os(corpo)
            codigo, num = 201, max(int(config(con, 'proximo')), maior_usado(con) + 1)
            if num > MAX_NUM:
                raise ErroHttp(409, 'O próximo número de OS passou do limite (999.999.999). Corrija em Configurações.')
            insere_os(con, o, num=num, versao=int(config(con, 'versao_base')),
                      data=date.today().isoformat(), chave=chave, **datas_do_status(o['status']))
            grava_config(con, 'proximo', num + 1)
            grava_config(con, 'maior_usado', num)
            volta = 'da OS nº ' + o['anterior'] if o['anterior'] else 'sim'
            anota(con, h, 'os_nova', num, o['cliente'], mudou('Equipamento', '', o['equipamento'])
                  + (mudou('Re-entrada', '', volta) if o['reentrada'] else []))
            sobe_revisao(con)
        resposta = os_json(con, num)
    h.json(codigo, resposta)


def confere_versao(con, num, versao):
    o = exige_os(con, num)
    if o['versao'] != versao:
        raise ErroHttp(409, f'A OS nº {num} foi alterada em outro computador.', {'atual': os_json(con, num)})
    return o


@rota('PUT', '/api/os/' + NUM)
def alterar(h, num):
    num, corpo = int(num), h.corpo_json()
    if not inteiro(corpo.get('versao')):
        raise ErroHttp(400, 'Falta a versão da OS. Atualize a página (F5).')
    with escrita() as con:
        atual = confere_versao(con, num, corpo['versao'])
        # página aberta desde antes das etapas novas: não conhece a etapa e a trocaria por "Em andamento"
        if ('cliente' in corpo and 'interno' not in corpo and atual['status'] in ('aprovacao', 'pecas', 'retirada')
                and corpo.get('status') == 'andamento'):
            raise ErroHttp(400, 'O programa foi atualizado. Anote o que digitou, aperte F5 e faça a alteração de novo.')
        novo = le_os(corpo, atual)
        c = colunas_os(novo)
        c |= datas_do_status(c['status'], atual)
        con.execute(f"UPDATE os SET versao=versao+1,{','.join(f'{k}=?' for k in c)} WHERE num=?",
                    [*c.values(), num])
        if diferente := mudancas_da_os(atual, novo):
            anota(con, h, 'os_alterada', num, novo['cliente'], diferente)
        sobe_revisao(con)
        resposta = os_json(con, num)
    h.json(200, resposta)


@rota('DELETE', '/api/os/' + NUM)
def excluir(h, num):
    num, versao = int(num), h.consulta.get('versao', '')
    if not re.fullmatch(r'[0-9]{1,15}', versao):
        raise ErroHttp(400, 'Falta a versão da OS. Atualize a página (F5).')
    with TRAVA:
        with escrita() as con:
            confere_versao(con, num, int(versao))
            resposta = os_json(con, num)
            retira_fotos(con, 'os_num=?', num)
            con.execute('UPDATE os SET excluida=? WHERE num=?', (agora(), num))
            anota(con, h, 'os_excluida', num, resposta['cliente'], mudou('Equipamento', resposta['equipamento'], ''))
            sobe_revisao(con)
        arruma_sem_falhar()
    h.json(200, resposta)


@rota('POST', f'/api/os/{NUM}/fotos')
def incluir_foto(h, num):
    foto = h.headers.get('X-Foto-Id', '')
    if not ID_FOTO.fullmatch(foto):
        raise ErroHttp(400, 'Identificador da foto inválido.')
    ident = h.headers.get('X-Os-Ident', '')
    if not ident:
        raise ErroHttp(400, 'Falta o identificador da OS. Atualize a página (F5).')
    dados = h.corpo(MAX_FOTO, 'Foto grande demais (máximo de 15 MB).')
    tipo = tipo_da_imagem(dados)
    if not tipo:
        raise ErroHttp(400, 'O arquivo não é uma imagem JPG, PNG ou WebP.')
    nova = guarda_foto(h, int(num), ident, foto, dados, tipo)
    h.json(201 if nova else 200, {'id': foto, 'url': '/api/fotos/' + foto})


@rota('GET', '/api/fotos/([a-z0-9]{8,64})')
def ver_foto(h, foto):
    achada = le_foto(foto)
    if not achada:
        raise ErroHttp(404, 'Foto não encontrada.')
    dados, tipo = achada
    h.responde(200, dados, MIME[tipo], 'private, max-age=31536000, immutable')


@rota('DELETE', '/api/fotos/([a-z0-9]{8,64})')
def excluir_foto(h, foto):
    with TRAVA:
        with escrita() as con:
            r = con.execute('SELECT os_num FROM fotos WHERE id=? AND excluida IS NULL', (foto,)).fetchone()
            if not r:
                raise ErroHttp(404, 'Foto não encontrada.')
            retira_fotos(con, 'id=?', foto)
            sobe_revisao(con)
            resposta = os_json(con, r['os_num'])
            anota(con, h, 'foto_excluida', r['os_num'], resposta['cliente'])
        arruma_sem_falhar()
    h.json(200, resposta)


@rota('GET', '/api/clientes')
def clientes(h):
    with conexao() as con:
        linhas = con.execute('SELECT cliente, telefone FROM os WHERE excluida IS NULL ORDER BY num DESC').fetchall()
    unicos = {}
    for r in linhas:
        if r['cliente']:
            unicos.setdefault(r['cliente'].upper(), {'cliente': r['cliente'], 'telefone': r['telefone']})
    h.json(200, {'clientes': sorted(unicos.values(), key=lambda c: simples(c['cliente']))})


@rota('GET', '/api/clientes/historico')
def historico(h):
    """Outras OS do mesmo cliente: mesmo nome ou mesmo telefone completo, a mais nova primeiro."""
    nome, tel, num = simples(h.consulta.get('cliente', '')), digitos(h.consulta.get('telefone', '')), h.consulta.get('num', '')
    if num and not re.fullmatch(NUM, num):
        raise ErroHttp(400, 'Número de OS inválido.')
    onde = ("excluida IS NULL AND num<>:num AND (:nome<>'' AND busca_cliente=:nome "
            "OR length(:tel)>=10 AND busca_telefone=:tel)")
    valores = {'nome': nome, 'tel': tel, 'num': int(num or 0)}
    with leitura() as con:
        quantidade = con.execute(f'SELECT COUNT(*) FROM os WHERE {onde}', valores).fetchone()[0]
        lista = [dict(r) for r in con.execute('SELECT num,data,cliente,telefone,categoria,equipamento,status,saida FROM os '
                                              f'WHERE {onde} ORDER BY num DESC LIMIT 5', valores)]
    h.json(200, {'os': lista, 'quantidade': quantidade})


@rota('GET', '/api/estados')
def estados(h):
    """Descrições do estado do equipamento já usadas, para a tela completar o que está sendo digitado."""
    with conexao() as con:
        linhas = con.execute("SELECT tampaSup, tampaInf, teclado, tela FROM os WHERE excluida IS NULL "
                             "AND tampaSup||tampaInf||teclado||tela<>'' ORDER BY num DESC LIMIT 500").fetchall()
    unicos = {}
    for texto in (' '.join(t.split()) for r in linhas for t in r):
        if 2 < len(texto) <= 300:
            unicos.setdefault(simples(texto), {'texto': texto, 'vezes': 0})['vezes'] += 1
    h.json(200, {'textos': list(unicos.values())})


def funcionario_json(r):
    return {'id': r['id'], 'nome': r['nome'], **{c: bool(r[c]) for c in (*PAPEIS, 'ativo')}}


def funcionarios_json(con):
    return [funcionario_json(r) for r in con.execute('SELECT * FROM funcionarios ORDER BY busca')]


@rota('GET', '/api/funcionarios')
def ver_funcionarios(h):
    with conexao() as con:
        r = funcionarios_json(con)
    h.json(200, {'funcionarios': r})


def grava_funcionario(con, ident, nome, marcas):
    con.execute('UPDATE funcionarios SET nome=?, busca=?, atendente=?, tecnico=?, ativo=? WHERE id=?',
                (nome, simples(nome), *(marcas[c] for c in (*PAPEIS, 'ativo')), ident))
    sobe_revisao(con)
    return funcionario_json(con.execute('SELECT * FROM funcionarios WHERE id=?', (ident,)).fetchone())


@rota('POST', '/api/funcionarios')
def criar_funcionario(h):
    corpo = h.corpo_json()
    nome = le_nome(corpo.get('nome', ''))
    marcas = le_marcas({c: corpo[c] for c in PAPEIS if c in corpo}, {'atendente': 0, 'tecnico': 0, 'ativo': 1})
    with escrita() as con:
        r = con.execute('SELECT * FROM funcionarios WHERE busca=?', (simples(nome),)).fetchone()
        if r:
            # a pessoa já está na lista: ganha a função que faltava, sem virar duas
            codigo, ident, nome = 200, r['id'], r['nome']
            marcas |= {c: marcas[c] or bool(r[c]) for c in PAPEIS}
            diferente = mudancas_do_funcionario(r, nome, marcas)
        else:
            codigo = 201
            ident = con.execute('INSERT INTO funcionarios(nome,busca) VALUES(?,?)', (nome, simples(nome))).lastrowid
            diferente = mudou('Nome', '', nome)
        if diferente:
            anota(con, h, 'funcionario_alterado' if r else 'funcionario_novo', cliente=nome, detalhes=diferente)
        resposta = grava_funcionario(con, ident, nome, marcas)
    h.json(codigo, resposta)


@rota('PUT', '/api/funcionarios/' + NUM)
def alterar_funcionario(h, ident):
    ident, corpo = int(ident), h.corpo_json()
    with escrita() as con:
        r = con.execute('SELECT * FROM funcionarios WHERE id=?', (ident,)).fetchone()
        if not r:
            raise ErroHttp(404, 'Este funcionário não está mais na lista.')
        nome, marcas = le_nome(corpo.get('nome', r['nome'])), le_marcas(corpo, r)
        if con.execute('SELECT 1 FROM funcionarios WHERE busca=? AND id<>?', (simples(nome), ident)).fetchone():
            raise ErroHttp(409, f'Já existe outro funcionário com o nome {nome}.')
        if nome != r['nome']:
            # a OS guarda o nome: corrige também nas OS, para a pessoa não virar duas nos relatórios
            for papel in PAPEIS:
                for o in con.execute(f"SELECT num, {papel} FROM os WHERE excluida IS NULL AND {papel}<>''").fetchall():
                    if simples(' '.join(o[1].split())) == r['busca'] and o[1] != nome:
                        con.execute(f'UPDATE os SET {papel}=?, versao=versao+1 WHERE num=?', (nome, o['num']))
        if diferente := mudancas_do_funcionario(r, nome, marcas):
            anota(con, h, 'funcionario_alterado', cliente=nome, detalhes=diferente)
        resposta = grava_funcionario(con, ident, nome, marcas)
    h.json(200, resposta)


@rota('DELETE', '/api/funcionarios/' + NUM)
def excluir_funcionario(h, ident):
    """Só tira da lista: as OS guardam o nome escrito e continuam iguais."""
    ident = int(ident)
    with escrita() as con:
        r = con.execute('SELECT * FROM funcionarios WHERE id=?', (ident,)).fetchone()
        if not r:
            raise ErroHttp(404, 'Este funcionário não está mais na lista.')
        con.execute('DELETE FROM funcionarios WHERE id=?', (ident,))
        anota(con, h, 'funcionario_excluido', cliente=r['nome'])
        sobe_revisao(con)
    h.json(200, {'ok': True})


def config_json(h, con):
    r = {'aviso': config(con, 'aviso'), 'atencao': config(con, 'atencao'), 'proximo': int(config(con, 'proximo'))}
    if h.local:
        r |= {'codigo': config(con, 'codigo'), 'enderecos': enderecos(), 'pasta': str(DADOS),
              'copia_extra': config(con, 'copia_extra'), 'ultimo_backup': ultimo_backup()}
    return r


@rota('GET', '/api/config')
def ver_config(h):
    with leitura() as con:
        r = config_json(h, con)
    h.json(200, r)


def confere_copia_extra(pasta):
    if not pasta:
        return ''
    if '\0' in pasta or not os.path.isabs(pasta) or not os.path.isdir(pasta):
        raise ErroHttp(400, 'Cópia extra: a pasta não existe. Digite o caminho completo, como D:\\Copia.')
    pasta = os.path.abspath(pasta)
    real, dados = (os.path.normcase(os.path.realpath(p)) for p in (pasta, DADOS))
    if real == dados or real.startswith(dados + os.sep):
        raise ErroHttp(400, 'Cópia extra: escolha uma pasta fora da pasta dos dados, de preferência em outro disco.')
    teste = os.path.join(pasta, f'assistencia-{secrets.token_hex(4)}.tmp')
    try:
        with open(teste, 'xb'):
            pass
        os.remove(teste)
    except OSError:
        raise ErroHttp(400, 'Cópia extra: não é possível gravar nesta pasta.') from None
    return pasta


CONFIGURACOES = {'copia_extra': 'Cópia extra', 'aviso': 'Aviso da impressão', 'atencao': 'Quadro de atenção',
                 'proximo': 'Próximo número de OS'}


@rota('PUT', '/api/config')
def alterar_config(h):
    corpo = h.corpo_json()
    novos = {}
    if 'copia_extra' in corpo:
        if not h.local:
            raise ErroHttp(403, 'A cópia extra só pode ser alterada no computador que é o servidor.')
        novos['copia_extra'] = confere_copia_extra(texto(corpo['copia_extra'], 'Cópia extra', 1000))
    for c, nome in (('aviso', 'Aviso'), ('atencao', 'Quadro de atenção')):
        if c in corpo:
            novos[c] = texto(corpo[c], nome, 5000)
    if 'proximo' in corpo:
        p = corpo['proximo']
        if not inteiro(p):
            raise ErroHttp(400, 'Próximo número de OS: digite um número inteiro.')
        novos['proximo'] = p
    with escrita() as con:
        if 'proximo' in novos:
            # o valor atual é sempre aceito: a tela reenvia o campo ao salvar os textos
            if not 1 <= p <= MAX_PROXIMO and p != int(config(con, 'proximo')):
                raise ErroHttp(400, 'Próximo número de OS: digite um número de 1 a 9.999.999.')
            novos['proximo'] = max(p, maior_usado(con) + 1)
        diferente = []
        for c, v in novos.items():
            diferente += mudou(CONFIGURACOES[c], config(con, c), str(v))
            grava_config(con, c, v)
        if diferente:
            anota(con, h, 'config', detalhes=diferente)
        if novos:
            sobe_revisao(con)
        r = config_json(h, con)
    if novos.get('copia_extra'):
        PEDIDO_BACKUP.set()
    h.json(200, r)


@rota('POST', '/api/codigo', so_servidor=True)
def trocar_codigo(h):
    with escrita() as con:
        novo = atual = config(con, 'codigo')
        while novo == atual:
            novo = novo_codigo()
        grava_config(con, 'codigo', novo)
        con.execute('DELETE FROM acessos')
        anota(con, h, 'codigo')
        sobe_revisao(con)
    h.json(200, {'codigo': novo})


@rota('GET', '/api/registros')
def ver_registros(h):
    """Alterações, das mais novas para as mais antigas. Não há como apagar nem mudar um registro."""
    c = h.consulta
    if not re.fullmatch(r'[1-9][0-9]{0,4}', c.get('limite', '100')) or c.get('tipo', '') not in ('', *ACOES) \
            or not re.fullmatch(r'[0-9]{0,15}', c.get('aparelho', '')):
        raise ErroHttp(400, 'Filtro inválido.')
    limite = min(int(c.get('limite', '100')), 5000)
    onde, valores = '1', {'quantas': limite + 1}
    if tipo := c.get('tipo'):
        onde += f" AND acao IN ({','.join(repr(a) for a in ACOES[tipo])})"
    if c.get('aparelho'):
        onde += ' AND aparelho=:aparelho'
        valores['aparelho'] = int(c['aparelho'])
    for lado, sinal in (('de', '>='), ('ate', '<=')):
        if valor := c.get(lado, ''):
            if not data_real(valor):
                raise ErroHttp(400, 'Data do filtro inválida.')
            onde += f' AND substr(quando,1,10){sinal}:{lado}'
            valores[lado] = valor
    if q := simples(c.get('busca', '')):
        if re.fullmatch(r'[0-9]{1,9}', q):
            onde += ' AND os_num=:q'
            valores['q'] = int(q)
        else:
            onde += ' AND instr(simples(cliente),:q)>0'
            valores['q'] = q
    marca = marca_do_aparelho(h)
    with conexao() as con:
        novo = not con.execute('SELECT 1 FROM aparelhos WHERE marca=?', (marca,)).fetchone()
    if novo:  # para a pessoa poder dar nome a este aparelho antes de ele alterar qualquer coisa
        with escrita() as con:
            quem(con, h)
    with leitura() as con:
        con.create_function('simples', 1, simples, deterministic=True)
        linhas = con.execute('SELECT id,quando,aparelho,ip,acao,os_num,cliente,detalhes FROM registros '
                             f'WHERE {onde} ORDER BY id DESC LIMIT :quantas', valores).fetchall()
        aparelhos = [aparelho_json(r, marca) for r in con.execute('SELECT * FROM aparelhos ORDER BY id')]
        existem = {r[0] for r in con.execute('SELECT num FROM os WHERE excluida IS NULL')}
    h.json(200, {'registros': [{**r, 'detalhes': json.loads(r['detalhes']), 'existe': r['os_num'] in existem}
                               for r in map(dict, linhas[:limite])],
                 'mais': len(linhas) > limite, 'aparelhos': aparelhos})


@rota('PUT', '/api/aparelhos/' + NUM)
def nomear_aparelho(h, ident):
    nome = ' '.join(texto(h.corpo_json().get('nome'), 'Nome do aparelho').split())
    if len(nome) > MAX_NOME:
        raise ErroHttp(400, f'Nome do aparelho: máximo de {MAX_NOME} letras.')
    with escrita() as con:
        def le():
            return con.execute('SELECT * FROM aparelhos WHERE id=?', (int(ident),)).fetchone()
        r = le()
        if not r:
            raise ErroHttp(404, 'Este aparelho não está na lista.')
        marca = marca_do_aparelho(h)
        antes = aparelho_json(r, marca)
        con.execute('UPDATE aparelhos SET nome=? WHERE id=?', (nome, int(ident)))
        depois = aparelho_json(le(), marca)
        if diferente := mudou('Nome', antes['nome'], depois['nome']):
            anota(con, h, 'aparelho_nome', detalhes=diferente)
            sobe_revisao(con)
    h.json(200, depois)


@rota('GET', '/api/backup/conferir')
def conferir_backup(h):
    with leitura() as con:
        total = con.execute('SELECT COUNT(*) FROM os WHERE excluida IS NULL').fetchone()[0]
        fotos = con.execute('SELECT os_num, id, arquivo FROM fotos WHERE excluida IS NULL ORDER BY os_num, seq').fetchall()
    ruins = [{'num': f['os_num'], 'id': f['id']} for f in fotos
             if not tipo_no_disco(f['arquivo']) and not le_foto(f['id'])]
    h.json(200, {'os': total, 'fotos': len(fotos), 'fotos_com_defeito': ruins})


@rota('GET', '/api/backup')
def baixar_backup(h):
    with leitura() as con:
        fotos = {}
        for r in con.execute('SELECT id, os_num FROM fotos WHERE excluida IS NULL ORDER BY seq'):
            fotos.setdefault(r['os_num'], []).append(r['id'])
        lista = []
        for r in con.execute('SELECT * FROM os WHERE excluida IS NULL ORDER BY num'):
            lista.append({'num': r['num'], 'data': r['data'], **{c: r[c] for c in CAMPOS},
                          **{c: bool(r[c]) for c in MARCAS}, 'status_em': r['status_em'],
                          'pronta_em': r['pronta_em'], 'saida': r['saida'], 'avisado_em': r['avisado_em'],
                          'itens': json.loads(r['itens']), 'fotos': fotos.get(r['num'], [])})
        primeira = {'loja': {'aviso': config(con, 'aviso'), 'atencao': config(con, 'atencao')},
                    'proximo': int(config(con, 'proximo')), 'maior_usado': maior_usado(con),
                    'funcionarios': [{c: f[c] for c in ('nome', *PAPEIS, 'ativo')} for f in funcionarios_json(con)],
                    'os': lista}
    # em "chunked" o navegador percebe se o arquivo chegou cortado
    em_pedacos = h.request_version != 'HTTP/1.0'
    if not em_pedacos:
        h.close_connection = True
    h.cabecalhos(200, 'application/json; charset=utf-8', 'no-store',
                 [('Content-Disposition', f'attachment; filename="backup-os-{date.today().isoformat()}.json"'),
                  *([('Transfer-Encoding', 'chunked')] if em_pedacos else [])])
    h.end_headers()
    if h.command == 'HEAD':
        return

    def manda(objeto):
        dados = json.dumps(objeto, ensure_ascii=False).encode('utf-8') + b'\n'
        h.envia(b'%x\r\n%b\r\n' % (len(dados), dados) if em_pedacos else dados)

    manda(primeira)
    for o in lista:
        for foto in o['fotos']:
            achada = le_foto(foto)
            if achada:
                dados, tipo = achada
                manda({'id': foto, 'data': f'data:{MIME[tipo]};base64,' + base64.b64encode(dados).decode()})
            else:
                log.warning('Backup baixado sem a foto %s da OS %s', foto, o['num'])
    if em_pedacos:
        h.envia(b'0\r\n\r\n')


@rota('POST', '/api/restaurar', so_servidor=True)
def restaurar(h):
    if not h.restante:
        raise ErroHttp(400, 'O arquivo de backup está vazio.')
    if shutil.disk_usage(DADOS).free < h.restante * 2:
        raise ErroHttp(507, 'Não há espaço em disco para restaurar este backup.')
    if not TRAVA_RESTAURAR.acquire(blocking=False):
        raise ErroHttp(409, 'Já há uma restauração em andamento.')
    pasta = os.path.join(RESTAURANDO, secrets.token_hex(8))
    try:
        os.makedirs(no_disco(pasta))
        arquivo = no_disco(os.path.join(pasta, 'envio.json'))
        with open(arquivo, 'wb') as f:
            for p in h.pedacos():
                f.write(p)
        resultado = restaura(h, arquivo, pasta)
    finally:
        limpa_restauracao(pasta)
        TRAVA_RESTAURAR.release()
    with conexao() as con:
        if config(con, 'copia_extra'):
            PEDIDO_BACKUP.set()
    h.json(200, resultado)


def limpa_restauracao(pasta):
    """Apaga só as cópias provisórias que nenhum registro usa."""
    with contextlib.suppress(OSError, sqlite3.Error), TRAVA:
        with conexao() as con:
            usados = {r[0] for r in con.execute('SELECT arquivo FROM fotos WHERE excluida IS NULL')}
        for nome in os.listdir(no_disco(pasta)):
            if os.path.join(pasta, nome) not in usados:
                os.remove(no_disco(os.path.join(pasta, nome)))
        os.rmdir(no_disco(pasta))


# ------------------------------------------------------- --recuperar (em console)

def examina(caminho):
    """(OS, maior número) de um arquivo de banco íntegro, sem alterar nada nele; senão, None."""
    p = caminho.replace('\\', '/')
    uri = ('file://' if p.startswith('//') else 'file:/') + quote(p) + '?mode=ro&immutable=1'
    try:
        with contextlib.closing(sqlite3.connect(uri, uri=True)) as con:
            versao = con.execute('PRAGMA user_version').fetchone()[0]
            if not 0 < versao <= len(MIGRACOES) or con.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
                return None
            total = con.execute('SELECT COUNT(*) FROM os WHERE excluida IS NULL').fetchone()[0]
            return total, int(config(con, 'maior_usado'))
    except (sqlite3.Error, TypeError, ValueError):
        return None


def examina_atual():
    """Olha uma cópia: abrir o banco atual já mexeria no -wal dele."""
    if not os.path.exists(BANCO):
        return None
    with tempfile.TemporaryDirectory(prefix='exame-', dir=DADOS) as pasta:
        copia = os.path.join(pasta, 'os.db')
        for fim in ('', '-wal'):
            if os.path.exists(BANCO + fim):
                shutil.copyfile(BANCO + fim, copia + fim)
        try:
            with contextlib.closing(sqlite3.connect(copia)) as con:
                con.execute('PRAGMA journal_mode=DELETE').fetchone()
        except sqlite3.Error:
            return None
        return examina(copia)


def fotos_no_disco():
    """[(número da OS, identificador)] das fotos nas pastas de OS."""
    achadas = []
    with contextlib.suppress(OSError):
        for pasta in os.listdir(FOTOS):
            m = PASTA_OS.match(pasta)
            if m and os.path.isdir(no_disco(pasta)):
                for nome in os.listdir(no_disco(pasta)):
                    i = re.search(r' - ([a-z0-9]{8,64})( \([0-9]+\))?\.(jpg|png|webp)$', nome)
                    if i:
                        achadas.append((int(m[1]), i[1]))
    return achadas


def prepara_copia(origem, novo):
    """Deixa em `novo` o banco pronto para uso; levanta erro se algo não conferir."""
    with contextlib.suppress(FileNotFoundError):
        os.remove(novo)
    shutil.copyfile(origem, novo)
    with contextlib.closing(sqlite3.connect(novo, isolation_level=None)) as con:
        with transacao(con):
            # O que foi gravado depois da cópia se perdeu, mas pode estar aberto em algum PC ou
            # impresso: as versões saltam (a tela aberta recebe 409) e os números não se repetem.
            base = max(int(config(con, 'versao_base')),
                       con.execute('SELECT COALESCE(MAX(versao),0) FROM os').fetchone()[0]) + 1_000_000
            con.execute('UPDATE os SET versao=?', (base,))
            grava_config(con, 'versao_base', base)
            grava_config(con, 'revisao', int(config(con, 'revisao')) + 1_000_000)
            maior = max([maior_usado(con), *(n for n, _ in fotos_no_disco() if n <= MAX_PROXIMO)])
            grava_config(con, 'maior_usado', maior)
            grava_config(con, 'proximo', max(int(config(con, 'proximo')), maior + 1))
        if con.execute('PRAGMA integrity_check').fetchone()[0] != 'ok' or con.execute('PRAGMA foreign_key_check').fetchone():
            raise sqlite3.DatabaseError('a cópia escolhida não passou na conferência')
    with open(novo, 'r+b') as f:
        os.fsync(f.fileno())


def guarda_danificado():
    """Tira o banco atual do lugar sem apagar nada; devolve a pasta, ou '' se não havia banco."""
    fins = [f for f in ('', '-wal', '-shm') if os.path.exists(BANCO + f)]
    if not fins:
        return ''
    quando = datetime.now()
    while (pasta := DADOS / f'danificado-{quando:%Y-%m-%d-%H%M%S}').exists():
        quando += timedelta(seconds=1)
    pasta.mkdir()
    movidos = []
    try:
        # os.db primeiro: se a luz cair no meio, falta o os.db e o servidor se recusa a abrir
        for fim in fins:
            os.rename(BANCO + fim, pasta / ('os.db' + fim))
            movidos.append(fim)
    except OSError:
        for fim in reversed(movidos):
            os.rename(pasta / ('os.db' + fim), BANCO + fim)
        pasta.rmdir()
        raise
    return str(pasta)


def pergunta(texto_da_pergunta):
    try:
        return input(texto_da_pergunta).strip()
    except (EOFError, OSError, RuntimeError):  # sem console para responder
        raise ErroFatal('\nSem resposta: nada foi alterado. Para usar a escolha padrão sem perguntas, '
                        'rode com --recuperar --sim.') from None


def escolhe_copia(sem_perguntar):
    copias = [(n, examina(os.path.join(BACKUPS, n))) for n in lista_backups()]
    boas = [n for n, e in copias if e]
    if not boas:
        raise ErroFatal(f'Não há nenhuma cópia de segurança íntegra em {BACKUPS}. Nada foi alterado.\n'
                        'Se existe a cópia extra (pendrive ou outra pasta), copie os arquivos os-*.db dela para essa '
                        'pasta e rode de novo.\nPara começar vazio e usar Restaurar com um arquivo de backup .json, '
                        f'mude antes o nome da pasta {DADOS}.')
    padrao = next((n for n, e in copias if e and e[0]), boas[0])

    mostra('Cópias de segurança (as mais novas no fim da lista):\n')
    for k, (nome, e) in reversed(list(enumerate(copias, 1))):
        ano, mes, dia = NOME_BACKUP.fullmatch(nome)[1].split('-')
        h, m = NOME_BACKUP.fullmatch(nome).group(2, 3)
        detalhe = f'{e[0]} OS, maior número {e[1]}' if e else 'com defeito, não pode ser usada'
        mostra(f'{k:4}) {dia}/{mes}/{ano} {h}:{m}  {detalhe}{"   <- sugerida" if nome == padrao else ""}')
    atual = examina_atual()
    if atual:
        mostra(f'\nATENÇÃO: o banco atual abre normalmente e tem {atual[0]} OS (maior número {atual[1]}).\n'
               'Recuperar troca esse banco por uma cópia mais antiga.')
    else:
        mostra('\nO banco atual está faltando, vazio ou com defeito.')
    if sem_perguntar:
        return padrao

    while True:
        r = pergunta('\nNúmero da cópia (Enter = a sugerida): ')
        if not r:
            nome = padrao
        elif re.fullmatch('[0-9]{1,4}', r) and 1 <= int(r) <= len(copias):
            nome = copias[int(r) - 1][0]
        else:
            mostra('Digite um dos números da lista.')
            continue
        if nome in boas:
            break
        mostra('Essa cópia está com defeito. Escolha outra.')
    if pergunta(f'Usar a cópia {nome}? Digite S para confirmar: ').lower() not in ('s', 'sim'):
        raise ErroFatal('Cancelado. Nada foi alterado.')
    return nome


def recuperar(sem_perguntar):
    if not DADOS.is_dir():
        mostra(f'A pasta {DADOS} não existe: não há o que recuperar.')
        return 1
    prepara_log()
    try:
        try:
            trava = trava_dados()
        except ErroFatal:
            raise ErroFatal('O programa de OS ainda está ligado neste computador. Nada foi alterado.\n'
                            'Encerre o servidor (ou reinicie o computador) e tente de novo.') from None
        with contextlib.closing(trava):
            nome = escolhe_copia(sem_perguntar)
            novo = BANCO + '.novo'
            prepara_copia(os.path.join(BACKUPS, nome), novo)
            danificado = guarda_danificado()
            os.rename(novo, BANCO)
            total, maior = examina(BANCO)
            with conexao() as con:
                ativas = {r[0] for r in con.execute('SELECT id FROM fotos WHERE excluida IS NULL')}
                proximo = config(con, 'proximo')
            soltas = sum(i not in ativas for _, i in fotos_no_disco())
    except (ErroFatal, OSError, sqlite3.Error) as e:
        mensagem = str(e) if isinstance(e, ErroFatal) else f'Não foi possível recuperar: {e}\nTente de novo.'
        log.warning('Recuperação não feita: %s', ' '.join(mensagem.split()))
        mostra(mensagem)
        return 1
    log.info('Banco recuperado da cópia %s: %d OS', nome, total)
    mostra(f'\nPronto: {total} OS voltaram, da cópia {nome}. O próximo número será {proximo}.')
    if danificado:
        mostra(f'O banco anterior foi guardado em {danificado}')
    if soltas:
        mostra(f'{soltas} foto(s) no disco não têm registro nesta cópia. Elas continuam em {DADOS / "fotos"}')
    mostra('Já pode abrir o programa.')
    return 0


# ----------------------------------------------------------------------- início

class Servidor(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False
    allow_reuse_port = False
    request_queue_size = socket.SOMAXCONN

    def __init__(self, endereco):
        if ':' in endereco[0]:
            self.address_family = socket.AF_INET6
        super().__init__(endereco, Atendente, bind_and_activate=False)

    def server_bind(self):
        if hasattr(socket, 'SO_EXCLUSIVEADDRUSE'):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        # sem HTTPServer.server_bind: ele consulta o DNS e pode demorar vários segundos
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]

    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError)):
            log.exception('Erro na conexão de %s', client_address[0])


def prepara_log():
    registro = logging.handlers.RotatingFileHandler(DADOS / 'servidor.log', maxBytes=MB, backupCount=5,
                                                    encoding='utf-8')
    registro.setFormatter(logging.Formatter('%(asctime)s %(levelname)s %(message)s'))
    log.addHandler(registro)
    log.setLevel(logging.INFO)
    logging.raiseExceptions = False
    threading.excepthook = lambda a: log.error('Erro em segundo plano', exc_info=(a.exc_type, a.exc_value, a.exc_traceback))


def mostra(mensagem):
    # com pythonw não há console: sys.stdout é None e o print não faz nada
    with contextlib.suppress(OSError, ValueError):
        print(mensagem, flush=True)


def trava_dados():
    """Duas instâncias em portas diferentes também não podem usar a mesma pasta."""
    f = open(DADOS / 'servidor.lock', 'a+b')
    if os.name == 'nt':
        try:
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            f.close()
            raise ErroFatal(f'Outro servidor já está usando a pasta {DADOS}.') from None
    return f


def abre_porta():
    if not re.fullmatch(r'[0-9]{1,5}', PORTA) or not 1 <= int(PORTA) <= 65535:
        raise ErroFatal(f'ASSISTENCIA_PORTA inválida: {PORTA}')
    servidor = Servidor((HOST, int(PORTA)))
    try:
        servidor.server_bind()
    except OSError as e:
        servidor.server_close()
        if e.errno in (errno.EADDRINUSE, errno.EACCES) or getattr(e, 'winerror', 0) in (10048, 10013):
            raise ErroFatal(f'A porta {PORTA} já está em uso. O programa de OS já deve estar aberto '
                            'neste computador.') from None
        raise ErroFatal(f'Não foi possível usar o endereço {HOST}:{PORTA} ({e}).') from None
    return servidor


def principal():
    for saida in (sys.stdout, sys.stderr):
        with contextlib.suppress(AttributeError, ValueError):
            saida.reconfigure(errors='replace')
    opcoes = sys.argv[1:]
    if opcoes in (['--recuperar'], ['--recuperar', '--sim']):
        return recuperar(len(opcoes) == 2)
    if opcoes:
        mostra('Uso: servidor.py [--recuperar [--sim]]')
        return 1
    try:
        os.makedirs(DADOS, exist_ok=True)
        prepara_log()
    except OSError as e:
        mostra(f'Não foi possível usar a pasta {DADOS}: {e}')
        return 1
    try:
        servidor = abre_porta()
        trava = trava_dados()
        for pasta in (BACKUPS, FOTOS, no_disco(EXCLUIDAS)):
            os.makedirs(pasta, exist_ok=True)
        abre_banco()
        arruma_fotos(completo=True)
        limpa_provisorios()
    except Exception as e:
        # iniciar.ps1 mostra ao usuário a última linha ERROR do log: o motivo em uma linha só
        if not isinstance(e, ErroFatal):
            log.warning('Falha ao iniciar', exc_info=True)
        motivo = ' '.join(str(e).split())
        log.error('%s', motivo)
        mostra(motivo)
        return 1

    threading.Thread(target=agendador, name='agendador', daemon=True).start()
    if hasattr(signal, 'SIGBREAK'):
        signal.signal(signal.SIGBREAK, signal.default_int_handler)
    try:
        servidor.server_activate()
        log.info('Servidor iniciado em %s:%s, dados em %s', HOST, PORTA, DADOS)
        mostra('Assistência OS aberto. Endereços:\n  http://127.0.0.1:' + PORTA + '\n  '
               + '\n  '.join(enderecos()) + '\nPara encerrar, aperte Ctrl+C.')
        servidor.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        servidor.server_close()
        TRAVA.acquire(timeout=10)  # deixa terminar a gravação em andamento
        log.info('Servidor encerrado')
        trava.close()
    mostra('Servidor encerrado.')
    return 0


if __name__ == '__main__':
    codigo_saida = principal()
    logging.shutdown()
    sys.stdout and sys.stdout.flush()
    os._exit(codigo_saida)  # sem esperar threads presas em conexões lentas
