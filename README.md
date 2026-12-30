# Assistência OS

Programa de ordens de serviço para assistência técnica de computadores. Roda em um PC com Windows (o servidor), e os outros computadores e celulares abrem pelo navegador, na mesma rede.

Só usa Python 3 (biblioteca padrão) e SQLite no servidor, e HTML, CSS e JavaScript puros na tela. Não precisa de internet.

![Lista de ordens de serviço](telas/lista.png)

## O que faz
- Ordens de serviço com cliente, equipamento, itens, valor somado sozinho, fotos e estado do aparelho.
- Etapas: em andamento, aguardando aprovação, aguardando peças, aguardando retirada, concluído e cancelado. O status muda direto na lista. Concluir pede quem entregou, e cancelar pede o motivo.
- WhatsApp: um ícone ao lado do telefone abre a conversa no aplicativo instalado, sem o WhatsApp Web.
- Marcas de prioridade, de serviço feito na hora (balcão expresso), de garantia e de re-entrada, quando o aparelho volta com problema.
- As OS finalizadas de cada mês ficam em uma aba fechada; a do mês atual vem aberta.
- Busca por número, nome, telefone ou equipamento, e filtros por etapa, período e técnico.
- Aviso ao cliente: marca quando ele foi avisado de que o aparelho está pronto, e a lista mostra há quantos dias.
- Mostra há quantos dias a OS está parada na mesma etapa e, depois da entrega, até quando vão os 90 dias.
- A ficha mostra as outras OS do mesmo cliente, pelo nome ou pelo telefone.
- A senha do aparelho do cliente é apagada quando ele é entregue.
- Impressão em uma folha A4, com espaço para assinatura.
- Completa nomes de clientes e descrições com o que já foi escrito em outras OS.
- Registro de alterações, com data, hora e aparelho.
- Cópia de segurança automática do banco, com pasta extra opcional.

| Ficha | Impressão | Celular |
|---|---|---|
| ![Ficha](telas/ficha.png) | ![Impressão](telas/impressao.png) | ![Celular](telas/celular.png) |

Os clientes e os telefones das imagens são inventados.

## Instalar
1. Instale o Python 3 no PC que vai guardar os dados, com a opção de adicionar ao PATH.
2. Nele, dê dois cliques em `Instalar no PC servidor.bat` e aceite a permissão do Windows.
3. Em **Configurações**, veja o endereço e o código de acesso para os outros aparelhos.

Para só experimentar, sem instalar nada além do Python: `python servidor.py` e abra `http://127.0.0.1:8088`.

Os dados ficam em `%USERPROFILE%\AssistenciaOS`, fora desta pasta. Porta, pasta e endereço podem ser trocados com as variáveis `ASSISTENCIA_PORTA`, `ASSISTENCIA_DADOS` e `ASSISTENCIA_HOST`.

Foi feito para a rede interna da loja, sem HTTPS. Não abra a porta do programa para a internet.

## Deixar com a cara da sua loja
- **Logo da impressão:** troque `web/logo.png`.
- **Logo do topo da tela:** variável `--logo-topo`, em `web/estilo.css`.
- **DDD:** `DDD_LOJA`, em `web/app.js`.
- **Textos da impressão e funcionários:** em **Configurações**, no próprio programa.

## Arquivos
- `servidor.py`: servidor, banco de dados e cópias de segurança.
- `web/`: a tela.
- `*.bat` e `*.ps1`: abrir, instalar, atualizar e recuperar o banco.
