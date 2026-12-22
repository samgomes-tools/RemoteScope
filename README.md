<p align="center">
  <img src="docs/logo.png" width="96" alt="Ícone do RemoteScope">
</p>

<h1 align="center">RemoteScope</h1>

<p align="center">
  <b>Acesso remoto para Linux: RDP, VNC e SSH em abas, numa só janela.</b><br>
  Conexões salvas, status em tempo real, túnel SSH, arquivos por SFTP, Wake-on-LAN e senhas no chaveiro do sistema.
</p>

<p align="center">
  <img alt="Versão" src="https://img.shields.io/badge/vers%C3%A3o-2.8.8-47bfff">
  <img alt="Plataforma" src="https://img.shields.io/badge/plataforma-Linux-333">
  <img alt="Python" src="https://img.shields.io/badge/Python-3.10%2B-3776ab">
  <img alt="Qt" src="https://img.shields.io/badge/Qt-PySide6-41cd52">
  <a href="LICENSE"><img alt="Licença" src="https://img.shields.io/badge/licen%C3%A7a-GPL%20v3-blue"></a>
  <img alt="Pacote" src="https://img.shields.io/badge/pacote-AppImage%20%7C%20.deb%20%7C%20.rpm-a4d007">
</p>

<p align="center">
  <img src="docs/screenshots/conexoes.png" alt="Tela principal do RemoteScope com a lista de conexões" width="900">
</p>

---

## Sumário

- [Visão geral](#visão-geral)
- [Recursos](#recursos)
- [Capturas de tela](#capturas-de-tela)
- [Requisitos](#requisitos)
- [Como executar](#como-executar)
- [Uso](#uso)
- [Segurança](#segurança)
- [Onde ficam os dados](#onde-ficam-os-dados)
- [Arquitetura do código](#arquitetura-do-código)
- [Testes](#testes)
- [Gerar os pacotes (AppImage, .deb e .rpm)](#gerar-os-pacotes-appimage-deb-e-rpm)
- [Histórico de versões](#histórico-de-versões)
- [Créditos](#créditos)

---

## Visão geral

O **RemoteScope** é um cliente de acesso remoto para Linux, no estilo do KRDC/Remmina, que reúne os três
protocolos mais usados no dia a dia de suporte técnico numa interface única, com abas:

| Protocolo | Motor | Como aparece |
|-----------|-------|--------------|
| **RDP** | FreeRDP do sistema (`xfreerdp3` ou `xfreerdp`) | Embutido na aba com `/parent-window` |
| **VNC** | Cliente próprio, em Python puro (RFB 3.3/3.7/3.8) | Desenhado direto na aba |
| **SSH** | OpenSSH do sistema | Num `xterm` embutido na aba (ou no terminal da sessão) |

O app é distribuído como **AppImage** (um único arquivo, sem instalação) e como pacote **.deb** e **.rpm**, e se adapta à distribuição: procura os
FreeRDP instalados, usa o mais novo e ajusta a linha de comando às opções que aquela versão aceita
(FreeRDP 2 do Linux Mint/Ubuntu/Debian e FreeRDP 3). Quando falta alguma dependência, a página **Diagnóstico**
mostra o que falta e instala pelo gerenciador de pacotes da distro.

A interface é toda em **português do Brasil** e segue o tema do sistema (Breeze claro/escuro; no KDE Plasma lê o
esquema de cores, a cor de destaque, a fonte e o tema de ícones).

---

## Recursos

### Conexões
- Lista com **grupos**, **favoritas**, **recentes** e filtro por protocolo.
- Duas vistas: **lista detalhada** (colunas ordenáveis) e **cartões** com miniatura.
- Painel lateral com **prévia da última imagem** da sessão, status, detalhes e ações (conectar, editar, duplicar, favoritar, excluir).
- **Conexão rápida** na barra de cima: `192.168.0.10`, `usuario@servidor:2222`, `rdp://host`, `vnc://host:1`, `ssh://host`.
- **Importação** de perfis do Remmina (`.remmina`) e de arquivos `.rdp`.
- **Backup** das conexões num arquivo `.rsbackup` criptografado com senha (AES-256-GCM + scrypt).

### Status em tempo real
- Cada conexão é testada em segundo plano e aparece como **Online**, **Instável** ou **Offline** (verde, amarelo, vermelho), com o **tempo de resposta**.
- Instabilidade é detectada por falhas intermitentes, latência alta (> 300 ms) ou variação grande (jitter).
- Conexões que passam por túnel são testadas pelo servidor do túnel.

### Sessões
- **Abas** para várias sessões ao mesmo tempo, de protocolos diferentes.
- **Mosaico**: várias sessões lado a lado, com status e botões em cada bloco; *Conectar todas* pelo clique direito num grupo.
- **Tela cheia** com barra flutuante compacta (trocar de sessão, escala, resolução, teclado, Ctrl+Alt+Del, captura, monitor, fixar, minimizar, sair, desconectar). Clicar, segurar e arrastar a barra sai da tela cheia, como arrastar a barra de título de uma janela maximizada no Windows.
- **Resolução automática** que acompanha o tamanho da janela; se o servidor não muda de resolução, a imagem é escalada. Resoluções fixas e personalizadas.
- **Escalar** entre “ajustar à janela” e “tamanho real” sem reconectar.
- **Captura do teclado**: atalhos vão para o computador remoto e o foco volta sozinho à sessão; layout ABNT2 no Windows remoto.
- **Captura de tela** da sessão, **modo só visualizar** (VNC) e **reconexão automática**.

### Rede
- **Túnel SSH**: RDP e VNC passam por um servidor SSH, sem abrir as portas 3389/5900 na internet.
- **ProxyJump** (servidor intermediário) para SSH.
- **Wake-on-LAN**: botão *Ligar*, descoberta do MAC pela tabela ARP e opção de ligar sozinho ao conectar.

### Arquivos
- **Gerenciador de arquivos por SSH (SFTP), no estilo do WinSCP:** este computador à esquerda e o servidor à direita, cada lado com voltar/avançar/acima/pasta pessoal, caminho editável, ícones e tipos de arquivo, ordenação com as pastas em cima e rodapé com a seleção. Arraste entre os lados (ou do gerenciador de arquivos do sistema para o servidor).
- Teclas como no WinSCP: **F2** renomear, **F4** editar, **F5** copiar, **F6** mover, **F7** nova pasta, **F8**/Delete excluir, **F9** permissões (chmod), **Tab** troca de lado, **Backspace** sobe uma pasta, **Ctrl+H** mostra os ocultos, **Ctrl+R** atualiza, **Ctrl+F** filtra a pasta pelo nome.
- **Editar arquivo do servidor:** abre no programa padrão e, cada vez que você salva, o arquivo é enviado de volta sozinho.
- Fila de transferências com progresso, velocidade e cancelar; aviso quando o arquivo já existe no destino (substituir ou pular).
- Uma conexão SSH pode **abrir direto nos arquivos** (Editar conexão → SSH → *Ao conectar, abrir: Arquivos*); na conexão rápida, use `sftp://usuario@servidor`. O botão **Terminal SSH** abre o terminal da mesma conexão.
- No RDP, a sua pasta pessoal já aparece no Windows como **Home** (Este Computador). O botão **Arquivos** só aparece quando a conexão tem uma pasta compartilhada escolhida (aba RDP → Pasta) e abre essa pasta neste computador.
- **Cópia do Windows (Ctrl+C / Ctrl+V):** com o FreeRDP 3, enquanto arquivos copiados no Windows estão sendo colados no Linux, aparece à direita da barra da sessão um botão azul **ⓘ Copiando**. Ao clicar, abre o aviso para **não fechar a janela de origem no Windows** enquanto copia (os arquivos são lidos do Windows durante a colagem), com origem, destino e a lista de arquivos. Quando a cópia acaba, o botão some.

### Atualizações
- Ao abrir, o app consulta a **última versão publicada no GitHub** (no máximo uma vez por dia, em segundo plano).
- Se houver versão nova, aparece um aviso no topo com o botão **Atualizar…** e um link na barra de status.
- **Atualização automática (AppImage):** o botão **Atualizar agora** baixa o AppImage novo, confere o tamanho e o SHA-256 publicados no GitHub e troca o arquivo no mesmo lugar (atalhos continuam funcionando). Depois é só clicar em **Reiniciar agora**. Se a pasta do AppImage não puder ser gravada, o app indica a página do GitHub.
- O botão **Verificar agora** fica em **Configurações → Geral**, junto da opção que liga ou desliga a verificação automática (e também em **Configurações → Sobre**).

### Diagnóstico e configurações
- Página **Diagnóstico** com sistema, sessão gráfica, motores, dependências (instalação com um clique) e erros recentes.
- **Configurações** no estilo do KDE: geral, sessões, status e miniaturas, senhas e segurança, capturas e terminal, importar/exportar.

---

## Capturas de tela

> As capturas abaixo foram feitas com conexões de demonstração e servidores de teste locais (RDP, VNC e SSH)
> rodando na mesma máquina; nomes, endereços e arquivos são fictícios.

### Tela principal

| Lista detalhada | Cartões |
|:---:|:---:|
| ![Lista de conexões](docs/screenshots/conexoes.png) | ![Vista em cartões](docs/screenshots/conexoes-cartoes.png) |

Lista com grupos à esquerda, status e tempo de resposta de cada conexão no centro e o painel de detalhes à direita.
Depois da primeira conexão, o painel mostra a miniatura da última imagem da sessão:

![Painel com miniatura da sessão](docs/screenshots/painel-miniatura.png)

### Sessões em abas

**RDP** — FreeRDP embutido na aba, com a barra de ferramentas da sessão (tela cheia, escalar, resolução, teclado, captura, Ctrl+Alt+Del, arquivos):

![Sessão RDP](docs/screenshots/sessao-rdp.png)

**VNC** — cliente próprio, com escala, modo só visualizar e captura do teclado:

![Sessão VNC](docs/screenshots/sessao-vnc.png)

**SSH** — terminal embutido, com comando inicial opcional:

![Sessão SSH](docs/screenshots/sessao-ssh.png)

### Mosaico e tela cheia

| Mosaico | Tela cheia com barra flutuante |
|:---:|:---:|
| ![Mosaico com três sessões](docs/screenshots/mosaico.png) | ![Tela cheia](docs/screenshots/tela-cheia.png) |

### Arquivos (SFTP)

Este computador à esquerda, o servidor à direita, a fila de transferências e a barra de teclas (F2 a F9) embaixo:

![Transferência de arquivos por SFTP](docs/screenshots/arquivos-sftp.png)

### Editar conexão

| Básico | Tela | RDP | Segurança |
|:---:|:---:|:---:|:---:|
| ![Aba Básico](docs/screenshots/editar-basico.png) | ![Aba Tela](docs/screenshots/editar-tela.png) | ![Aba RDP](docs/screenshots/editar-rdp.png) | ![Aba Segurança](docs/screenshots/editar-seguranca.png) |

| Rede (túnel SSH e Wake-on-LAN) | SSH |
|:---:|:---:|
| ![Aba Rede](docs/screenshots/editar-rede-tunel.png) | ![Aba SSH](docs/screenshots/editar-ssh.png) |

### Diagnóstico e configurações

| Diagnóstico | Configurações |
|:---:|:---:|
| ![Diagnóstico](docs/screenshots/diagnostico.png) | ![Configurações](docs/screenshots/configuracoes.png) |

---

## Requisitos

**Para usar o AppImage ou os pacotes .deb/.rpm**

| Componente | Para quê | Obrigatório |
|------------|----------|:-----------:|
| Linux x86_64 com X11 ou Wayland (via XWayland) | Interface e sessões embutidas | ✅ |
| FreeRDP 2 ou 3 (`xfreerdp3`/`xfreerdp`) | Conexões RDP | Só para RDP |
| OpenSSH (`ssh`) | Conexões SSH | Só para SSH |
| `xterm` | Terminal SSH dentro da aba | Recomendado |
| `secret-tool` (libsecret) | Guardar senhas no chaveiro (KWallet / GNOME Keyring) | Opcional |
| `pkexec` (polkit) | Instalar dependências pela página Diagnóstico | Opcional |

O VNC não precisa de nada externo. A página **Diagnóstico** detecta o que falta e instala os pacotes em
Arch, Debian/Ubuntu/Mint, Fedora, openSUSE, Void, Alpine, Solus e Gentoo.

**Para rodar a partir do código-fonte**

- Python 3.10 ou mais novo
- Pacotes Python listados em [`requirements.txt`](requirements.txt): `PySide6-Essentials` e `paramiko`

---

## Como executar

**AppImage** (qualquer distro, sem instalar)

```bash
chmod +x RemoteScope-2.8.8-x86_64.AppImage
```

```bash
./RemoteScope-2.8.8-x86_64.AppImage
```

**.deb** (Debian, Ubuntu, Linux Mint, Pop!_OS…): instala o RemoteScope no menu e, se faltarem, sugere o FreeRDP, o OpenSSH e o xterm.

```bash
sudo apt install ./remotescope_2.8.8_amd64.deb
```

**.rpm** (Fedora, openSUSE, RHEL e derivados):

```bash
sudo dnf install ./remotescope-2.8.8-1.x86_64.rpm
```

Os pacotes instalam o programa em `/opt/remotescope` e o comando `remotescope`. Para atualizar, instale o pacote da versão nova do mesmo jeito (a atualização automática com um clique é só do AppImage). Requisito dos três formatos: glibc 2.38 ou mais nova (Ubuntu 24.04, Linux Mint 22, Debian 13, Fedora 39 ou mais novos).

**Código-fonte**

```bash
pip install -r requirements.txt
```

```bash
python3 run.py
```

---

## Uso

### Linha de comando

| Comando | O que faz |
|---------|-----------|
| `remotescope` | Abre a janela principal |
| `remotescope rdp://servidor` | Abre direto uma conexão RDP (também `vnc://` e `ssh://`) |
| `remotescope arquivo.rdp` | Abre um arquivo `.rdp` |
| `remotescope perfil.remmina` | Abre um perfil do Remmina |
| `remotescope --wayland` | Usa o Wayland nativo (sem XWayland; as sessões RDP/SSH abrem em janela separada) |
| `remotescope --selftest usuario@host:22 ~/.ssh/chave destino:5900` | Diagnóstico pelo terminal: versões, login SSH, SFTP e túnel |

O arquivo `.desktop` registra o app para os links `rdp://` e `vnc://` e para os arquivos `.rdp` e `.remmina`.

### Formatos de endereço

| Exemplo | Resultado |
|---------|-----------|
| `192.168.0.10` | Host com a porta padrão do protocolo escolhido |
| `usuario@servidor:2222` | Usuário e porta |
| `DOMINIO\usuario@servidor` | Usuário de domínio (RDP) |
| `vnc://servidor:1` | VNC no display 1 (porta 5901) |
| `[::1]:3389` | IPv6 |

### Atalhos de teclado

| Atalho | Ação |
|--------|------|
| `Ctrl+N` | Nova conexão |
| `Ctrl+L` | Ir para a conexão rápida |
| `Ctrl+Alt+Enter` | Entrar/sair da tela cheia |
| `F5` | Verificar o status de todas as conexões |
| `Esc` / `Alt+←` / botão “voltar” do mouse | Sair de Configurações ou Diagnóstico |
| `Ctrl+Q` | Fechar o app |

---

## Segurança

- **RDP:** protocolo de segurança (Automática, NLA, NLA estendida, TLS ou RDP), versão mínima do TLS, nível de
  segurança do OpenSSL, política de certificado (confiar no primeiro uso, recusar ou ignorar), impressão digital
  fixa (SHA-256), Kerberos opcional e *Restricted Admin*. Quando o certificado não é confiável, o app mostra a
  impressão digital e pergunta antes de continuar.
- **Senha do RDP** vai para o FreeRDP por *stdin*, nunca pela linha de comando (não aparece na lista de processos).
- **VNC:** criptografia TLS automática, obrigatória ou desligada; VeNCrypt (TLS/X509), versão do TLS e verificação
  do certificado com CA própria.
- **SSH:** política da chave do servidor (perguntar, aceitar novas, estrita), login só por chave, encaminhamento do
  agente e servidor intermediário (ProxyJump).
- **Senhas** ficam no chaveiro do sistema via `secret-tool` (KWallet ou GNOME Keyring). Nenhuma senha é gravada em
  arquivo do app; guardar senhas é opcional e vem desligado.
- **Arquivo de conexões** é gravado com permissão `600`.
- **Backup** `.rsbackup`: AES-256-GCM com chave derivada da senha por scrypt.

---

## Onde ficam os dados

| O quê | Caminho |
|-------|---------|
| Conexões | `~/.config/remotescope/connections.json` (permissão 600) |
| Configurações | `~/.config/remotescope/settings.json` |
| Miniaturas das sessões | `~/.local/share/remotescope/thumbs/` |
| Capturas de tela | `~/Imagens/RemoteScope/` (ou `~/Pictures/RemoteScope/`) |
| Última verificação de atualização | `update_last_check` em `settings.json` |
| Perfis do Remmina importados | `~/.local/share/remmina/*.remmina` (e o caminho do Flatpak) |

---

## Arquitetura do código

O código é dividido em duas camadas: `core` (sem interface: protocolos, perfis, dependências) e `ui` (janela,
páginas, sessões e diálogos em PySide6).

```
RemoteScope/
├── run.py                     # ponto de entrada
├── build.sh                   # gera o AppImage, o .deb e o .rpm
├── requirements.txt
├── remotescope/
│   ├── app.py                 # nome, versão e autor
│   ├── main.py                # inicialização, XWayland, argumentos e --selftest
│   ├── core/
│   │   ├── profiles.py        # modelo de conexão, armazenamento e importação (.remmina / .rdp)
│   │   ├── settings.py        # configurações gerais
│   │   ├── rdp.py             # linha de comando do FreeRDP e tradução dos erros
│   │   ├── vnc.py             # cliente VNC próprio (RFB, Tight/JPEG, ZRLE, Zlib, CopyRect, VeNCrypt)
│   │   ├── des.py             # DES em Python puro, só para a autenticação VNC
│   │   ├── keys.py            # teclas do Qt → keysyms X11 (VNC)
│   │   ├── ssh.py             # linha de comando do OpenSSH (xterm embutido ou terminal externo)
│   │   ├── sshlib.py          # SSH embutido (paramiko): túnel para RDP/VNC e SFTP
│   │   ├── monitor.py         # status Online/Instável/Offline com latência
│   │   ├── wol.py             # Wake-on-LAN e descoberta do MAC
│   │   ├── update.py          # verificação de versão nova nas releases do GitHub
│   │   ├── clipcopy.py        # acompanha a cópia de arquivos do Windows (área de transferência do RDP)
│   │   ├── secrets.py         # senhas no chaveiro do sistema (secret-tool)
│   │   ├── backup.py          # exportar/importar .rsbackup criptografado
│   │   ├── deps.py            # distro, sessão gráfica, motores externos e instalação de pacotes
│   │   ├── paths.py           # pastas XDG e ambiente limpo para programas do sistema
│   │   └── x11.py             # acesso mínimo à libX11 para acompanhar as janelas embutidas
│   ├── ui/
│   │   ├── window.py          # janela principal e atalhos
│   │   ├── page_connections.py# lista, painel, conexão rápida, abas, mosaico e tela cheia
│   │   ├── sessions.py        # sessões RDP, VNC e SSH nas abas
│   │   ├── sftp.py            # gerenciador de arquivos SFTP (estilo WinSCP)
│   │   ├── copyview.py        # aviso e janela de detalhes da cópia do Windows
│   │   ├── sshflow.py         # ponte entre threads e interface para senha e chave SSH
│   │   ├── dialogs.py         # editar conexão, senha, certificado, importar, Sobre
│   │   ├── page_diag.py       # página Diagnóstico
│   │   ├── page_settings.py   # página Configurações
│   │   ├── thumbs.py          # miniaturas das sessões
│   │   ├── theme.py / style.py# tema do sistema (Breeze/KDE) e estilo próprio
│   │   ├── icons.py / widgets.py / kit.py  # ícones, widgets e peças de interface
│   └── assets/icons/          # ícones Breeze (claro e escuro) usados pelo app
├── packaging/                 # AppRun, .desktop e gerador do ícone
├── tools/                     # scripts de build (prune, bundle_icons) e de capturas
├── tests/                     # testes automatizados (pytest)
└── docs/                      # logo e capturas de tela deste README
```

---

## Testes

```bash
python3 -m pytest tests
```

São 35 testes: `tests/test_core.py` cobre perfis, importação, endereços, linha de comando do FreeRDP/SSH,
cliente VNC (com servidores falsos, incluindo senha errada e TLS obrigatório), status, Wake-on-LAN, backup, verificação de atualizações e acompanhamento da cópia do Windows;
`tests/test_ui.py` abre a janela principal e os diálogos.

---

## Gerar os pacotes (AppImage, .deb e .rpm)

O `build.sh` compila o programa uma vez (PyInstaller, enxugado por `tools/prune.py`) e gera o formato pedido:

| Comando | Gera | Precisa de |
|---|---|---|
| `./build.sh` ou `./build.sh appimage` | `RemoteScope-<versão>-x86_64.AppImage` | `appimagetool` **ou** `squashfs-tools` |
| `./build.sh deb` | `remotescope_<versão>_amd64.deb` | `dpkg-deb` (já vem no Debian/Ubuntu) |
| `./build.sh rpm` | `remotescope-<versão>-1.x86_64.rpm` | `rpmbuild` (`rpm-build` no Fedora, `rpm` no Debian/Ubuntu) |
| `./build.sh all` | os três | tudo acima |

Dá para pedir mais de um de uma vez, por exemplo `./build.sh deb rpm`. Em todos os casos: `python3` e `pip` (PySide6-Essentials, PyInstaller e paramiko são instalados sozinhos se faltarem). O responsável que aparece nos pacotes pode ser trocado com a variável `MAINTAINER` (`MAINTAINER="Nome <email>" ./build.sh deb`).

---

## Histórico de versões

### 2.8.8
- **Pacotes .deb e .rpm:** além do AppImage, o RemoteScope agora sai como `.deb` (Debian, Ubuntu, Linux Mint…) e `.rpm` (Fedora, openSUSE…), que instalam o programa no menu e sugerem o FreeRDP, o OpenSSH e o xterm. Instalado por pacote, o app avisa as versões novas e indica o pacote para baixar (a troca automática fica para o AppImage). O `build.sh` ganhou as opções `appimage`, `deb`, `rpm` e `all`.
- **Desligar o Linux com uma sessão conectada:** o sinal de desligamento ainda fazia o app perguntar "Desconectar e sair?" quando havia sessão conectada, o que segurava o desligamento. Agora o app sai sem perguntar e, se algo travar o encerramento, força a saída em no máximo 6 s, levando junto o FreeRDP e as demais sessões.
- **Senha do RDP só depois de ver que o computador está online:** antes, o app pedia a senha e só então descobria que o computador estava desligado ou fora da rede. Agora ele confere primeiro se o computador responde (pelo túnel SSH, quando há um) e só pede a senha se responder. Desligado, a aba já mostra "não respondeu", sem pedir nada. Com Wake-on-LAN, a senha é pedida depois que o computador liga.
- **Filtro nos Arquivos (SFTP):** **Ctrl+F**, ou a lupa de cada lado, abre um campo que mostra só os arquivos e pastas da pasta aberta cujo nome contém o texto digitado (sem diferenciar maiúsculas). Aceita curingas: `*.conf`, `foto-??.jpg`. O rodapé mostra quantos itens combinam; **Esc** fecha o filtro e **↓** ou **Enter** vão para a lista. Ao trocar de pasta, o filtro é limpo.

### 2.8.7
- **Status da sessão ficava laranja com conexão boa:** uma única medição perdida já marcava a conexão como instável (laranja) por cerca de 24 s, mesmo com ping de poucos milissegundos. Agora uma perda isolada é ignorada; o aviso só aparece com perdas repetidas, ping alto ou picos de atraso frequentes. A sessão em foco também passou a ser medida a cada 2 s (antes, 4 s), então o número atualiza mais rápido.
- **Desligar ou sair do Linux com o app aberto:** o app não tratava o pedido de encerramento do sistema e o FreeRDP continuava rodando depois que ele fechava, o que podia segurar o desligamento. Agora o app encerra todas as sessões e sai em menos de um segundo. A pergunta "Desconectar e sair?" não aparece mais no logout ou desligamento (só ao fechar a janela normalmente), e os programas das sessões (FreeRDP etc.) fecham junto com o app mesmo se ele for encerrado à força.
- **Arquivos (SFTP): pastas vazias ao enviar:** ao enviar uma pasta, as subpastas vazias não iam para o servidor, e com **Mover** elas eram apagadas deste computador sem terem sido enviadas. Agora vão junto.
- **Busca na rede não interfere em outras conexões:** a busca pelos nomes dos computadores mudava, por alguns instantes, o tempo-limite de rede do app inteiro, o que podia derrubar uma conexão SSH aberta naquele momento. Agora a busca espera os nomes por no máximo 3 s e não mexe em mais nada.
- **Conexão aberta pela aba "Na rede":** depois de usada, ela vai para os recentes e passa a ter o status verificado (antes ficava sem o ping na barra da sessão). Excluir um item da aba Na rede também atualiza o número da aba.

### 2.8.6
- **Teclado depois de ajustar a resolução no Linux Mint (Cinnamon) e no GNOME:** com esses gerenciadores de janelas, o Qt cria uma janela auxiliar invisível dentro da aba da sessão. Depois de redimensionar, maximizar ou trocar a resolução (quando a sessão reconecta), o app confundia essa janela com a do FreeRDP e mandava o teclado para ela: a sessão parava de digitar. Agora o app só considera janelas de outro programa ao procurar a da sessão.
- **Arquivos (SFTP) não conectava:** sem chave SSH e sem senha guardada, a conexão falhava com "No authentication methods available" em vez de pedir a senha. Agora o app pede a senha (e oferece guardá-la no chaveiro).
- **Terminal SSH não acompanhava a janela no Linux Mint:** era a mesma janela auxiliar do Qt do item acima; o terminal agora muda de linhas e colunas junto com a aba.
- **Arquivos (SFTP) usa o `~/.ssh/config`:** apelidos de servidor (`Host`), `HostName`, `Port`, `User`, `IdentityFile` e `ProxyJump` do arquivo de configuração do SSH agora valem também para os arquivos, como já valiam no terminal. Antes, uma conexão que entrava pelo terminal podia não conectar nos arquivos.
- **Aba "Na rede" (descoberta de computadores):** a lista de conexões ganhou as abas **Salvas** (a que abre por padrão) e **Na rede**. Ao abrir o app, ele procura na rede local computadores que atendem SSH (22), RDP (3389) ou VNC (5900/5901) e mostra os encontrados só na aba Na rede, com nome (quando a rede informa), endereço, tempo de resposta e, no SSH, o sistema do servidor. Os que já estão salvos não se repetem lá. Dá para conectar direto, salvar na lista ou **Procurar de novo**. A busca testa só as redes deste computador (no máximo 254 endereços por placa, sem as redes do Docker/VMs/VPN). Em Configurações → Status e rede, a opção **Descoberta** liga ou desliga a busca (desligada, a aba some).
- **Configurações em tela cheia:** ao abrir as Configurações, a lateral de conexões some e fica só o menu das Configurações; o **Voltar** da barra volta para a lista.
- **SSH sem usuário pede o usuário antes de conectar:** numa conexão SSH sem usuário (por exemplo, um endereço digitado em "Conectar a" ou importado sem usuário), o terminal entrava com o nome do usuário deste computador e o servidor recusava toda senha ("senha errada" sem fim). Agora o app pergunta com qual usuário entrar e guarda na conexão. Se o `~/.ssh/config` já define o usuário (`User`) daquele servidor, ele é usado e o app não pergunta.
- **Senha do SSH pede o usuário:** com o usuário em branco na conexão, a janela de senha agora mostra o campo Usuário (antes só dava para digitar a senha e o app usava o usuário deste computador).
- **Aba de arquivos com cara própria:** ícone de pasta e título "*Nome* — Arquivos", para não confundir com a aba do terminal da mesma conexão.
- **Colunas da lista de conexões:** as colunas agora se encaixam sozinhas na largura da lista, sem a barra de rolagem lateral, e acompanham o tamanho da janela. Dá para ajustar qualquer coluna arrastando a divisória do cabeçalho: a borda segue o mouse e as colunas à direita cedem o espaço (antes a coluna Nome encolhia no lugar e as colunas pulavam). As larguras escolhidas ficam salvas e, ao mudar o tamanho da janela, mantêm a mesma proporção. Arrastar perto da divisória não troca mais as colunas de lugar; as divisórias aparecem no cabeçalho; dois cliques na divisória ajustam a coluna ao conteúdo; e o botão direito no cabeçalho tem **Larguras automáticas das colunas** para voltar ao padrão.
- **Visual:** os cartões da vista em ícones ocupam a largura toda da lista (sem sobra vazia à direita); a coluna Usuário ficou mais larga; a barra de status diz o que falta ("⚠ Falta xterm") em vez de "1 pendência" e mostra a versão junto dos motores.

### 2.8.3
- **Teclado ao sair e voltar para o app (KDE em Wayland):** ao voltar para o RemoteScope com o mouse fora da sessão (clicando na barra de tarefas, na barra de título ou na barra do app), o teclado ficava no app e a sessão "parava de digitar" até o mouse passar por cima dela. O aviso de janela ativada do Qt não chegava à sessão, e no XWayland o Qt nem percebia que o app estava ativo enquanto o teclado estava na sessão. Agora o app acompanha onde o teclado está pelo próprio X e devolve o teclado à sessão sempre que ele estava nela. Clicar num campo de texto do app continua levando o teclado para o campo.

### 2.8.2
- **Excluir usuário e senha salvos:** em Configurações → Senhas e segurança, a lista **Usuários e senhas salvos** mostra o usuário de cada conexão e quais senhas estão no chaveiro (conexão, SSH, túnel SSH), inclusive as que sobraram de conexões já excluídas. Dá para excluir só a senha, o usuário e a senha, ou todas as senhas de uma vez. No botão direito de uma conexão, **Esquecer usuário e senha…** faz o mesmo para ela. Agora esquecer (ou excluir a conexão) apaga também as senhas do SSH e do túnel, que antes ficavam no chaveiro.
- **Teclado depois de ajustar a tela (RDP):** o redesenho automático depois de redimensionar (e o "reajustar agora" da resolução) deixava o teclado parado: a janela da sessão era escondida por um instante com o teclado nela, o foco caía na raiz da tela e o KDE tirava o foco do app. Agora o foco fica dentro do app durante o redesenho e volta para a sessão logo em seguida.

### 2.8.1
- **Botão Arquivos só quando serve:** no SSH continua (transferir arquivos); no RDP só aparece se a conexão tem uma pasta compartilhada escolhida. Antes, ele aparecia em toda sessão Windows e criava uma pasta a mais, sendo que a pasta pessoal já está no Windows como "Home". As conexões que tinham a pasta criada automaticamente pelo botão antigo (`~/RemoteScope/Compartilhada`) deixam de compartilhá-la (a pasta e os arquivos continuam no disco).
- **Abrir arquivos .rdp com dois cliques:** em Configurações → Dados, o botão **Abrir .rdp e rdp:// com o RemoteScope** registra o app como padrão para arquivos .rdp e .remmina e links rdp://. Com o app já aberto, o arquivo vai para a janela aberta (sem abrir outra). Antes de conectar, o app mostra o servidor e o que o arquivo compartilha, para você confirmar; um arquivo de fora nunca compartilha a sua pasta pessoal.
- **Tela cheia em todos os monitores (RDP):** opção na aba RDP da conexão; a sessão abre na janela do próprio FreeRDP ocupando todos os monitores (Ctrl+Alt+Enter sai da tela cheia).
- **RemoteApp:** informe o programa do Windows (ex.: `||Excel` ou `C:\Sistema\erp.exe`) e só ele abre, numa janela própria, sem a área de trabalho. Arquivos .rdp de RemoteApp também abrem assim.
- **Mais aparelhos no Windows remoto:** pendrives e HDs externos (inclusive os conectados com a sessão aberta), leitor de cartão e token (certificado digital A3, e-CPF, e-CNPJ; precisa do serviço pcscd) e outros aparelhos USB.
- **Sem o botão Excluir no painel da direita:** excluir uma conexão fica no menu do botão direito e na tecla Delete.
- **Tela branca depois de redimensionar (RDP):** quando o Windows troca de resolução e não manda a imagem nova inteira, a sessão ficava branca até algo mudar na tela. Agora, depois de redimensionar, o app pede ao Windows a tela inteira de novo (sem reconectar). Também dá para pedir na mão: **Resolução → Redesenhar a tela**.
- **Aviso ao ligar a área de transferência (RDP):** ao marcar "Compartilhar a área de transferência" na conexão, uma janela explica que, ao colar aqui arquivos copiados no Windows, fechar a janela de origem no Windows faz a cópia falhar. A janela não abre mais sozinha a cada cópia (o botão "Copiando" na barra da sessão continua mostrando os detalhes).
- **Alterações valem na sessão aberta:** ao salvar mudanças numa conexão que está conectada (área de transferência, impressoras, pastas, som…), o app oferece reconectar para aplicar. Antes, desmarcar a área de transferência com a sessão aberta não tinha efeito até a próxima conexão.

### 2.8.0
- **Teclado ao sair e voltar para o app (RDP):** o Alt+Tab e a tecla Meta do KDE não mexem mais no Windows remoto. Antes, o Windows recebia um "Alt sozinho" e ativava o menu do programa (as letras digitadas na volta viravam atalhos), ou abria o Menu Iniciar. Com o FreeRDP 3.33 ou mais novo, o Alt só vai ao Windows junto de outra tecla; nos mais antigos, o app desfaz o toque que escapou. Ao voltar para o app, o teclado volta para a sessão se estava nela.
- **Teclado no VNC:** o mesmo cuidado com o Alt e a tecla Windows, e ao perder o foco todas as teclas apertadas são soltas no remoto (antes, só os modificadores), para nenhuma ficar presa.
- **Aviso de atualização redesenhado:** cartão abaixo da barra com a versão, tamanho, data e a primeira novidade, e o botão **Atualizar agora** que já começa o download; selo "Atualizar para…" na barra de status; janela com "versão atual → nova", novidades num cartão, andamento com porcentagem, velocidade e tempo restante, e tela de "instalado" com Reiniciar.
- **Impressoras e pasta pessoal compartilhadas por padrão** nas conexões RDP novas: as impressoras deste computador e a pasta do usuário (no Windows aparece como "Home") já vêm marcadas; dá para desmarcar na aba RDP da conexão.

### 2.7.0
- **Visual modernizado, no jeito do Plasma 6** (continua seguindo o tema do KDE, claro ou escuro): cantos arredondados, destaques suaves na seleção, lista mais arejada e sem listras, painel da direita com os detalhes num cartão e botões quadrados de ícone e texto (Excluir separado, no rodapé), abas das sessões arredondadas.
- **Barra da sessão reorganizada:** o botão **Conexões** (volta para a lista) fica na ponta esquerda, ao lado de Tela cheia, e as abas de baixo mostram só as sessões abertas. Ferramentas em grupos (tela · teclado e mouse · captura e arquivos) e **Desconectar** em vermelho, sozinho na ponta direita, depois do indicador da conexão. Corrigida a linha da barra que sumia em cima da aba selecionada.
- **Animações no jeito do Plasma 6:** o destaque da seleção desliza entre os itens da lateral e das Configurações, as páginas trocam com um esmaecer e um leve deslizar, o painel da direita esmaece ao trocar de conexão e os avisos aparecem numa caixinha flutuante no rodapé. Seguem a velocidade de animação do Plasma e podem ser desligadas em Configurações → Geral → Efeitos. Painel sem seleção com mensagem centralizada e ícones da lateral um pouco maiores.
- **Sem o campo Filtrar** em cima da lista: grupos, favoritas e protocolos na lateral já separam as conexões.
- **Abertura limpa:** os botões do painel da direita não piscam mais como janelinhas soltas por um instante ao abrir o app.
- **Reajustar a tela:** em **Resolução**, clicar de novo em "Ajustar à aba (automática)" quando ela já está escolhida força um novo ajuste da tela ao tamanho da aba (antes era preciso escolher outra resolução e voltar).
- **Gerenciador de arquivos por SSH no estilo do WinSCP:** dois lados com navegação própria, teclas F2–F9, editar arquivo do servidor com envio automático ao salvar, permissões (chmod), mover, ocultos e aviso de arquivo existente. Conexões SSH podem abrir direto nos arquivos, e `sftp://` funciona na conexão rápida.
- **Terminal SSH com o visual do KDE:** cores do esquema Breeze do Konsole, cursor azul do Plasma, margem interna e fundo da aba na mesma cor do terminal.
- **Barra da sessão enxuta:** mostra só os botões que servem para o tipo de sessão (no SSH, por exemplo, somem Escalar, Resolução e Ctrl+Alt+Del).
- **Indicador da conexão** muda de cor pelo tempo de resposta: verde até 100 ms, amarelo até 200 ms, vermelho acima.
- **Sobre:** agradecimento especial a Gustavo Freitas e Alexdenis Honorio.
- **Travada depois de copiar na sessão remota:** o app não lê mais a área de transferência na hora em que ela muda (a sessão VNC recebe o texto só quando você entra nela), e o aviso de cópia do Windows só procura leitores quando há arquivos copiados e relê a pasta do FreeRDP a cada 5 s em vez de 0,7 s.
- **Espaço livre na pasta compartilhada:** a pasta é passada ao FreeRDP com o caminho completo (sem `~`, sem link) e criada se não existir, para o Windows receber o espaço livre de verdade em vez de 0 bytes. O botão **Arquivos** e o aviso ao abrir a pasta mostram quanto há livre no disco dela.

### 2.6.4
- **Tela de conexão animada:** enquanto conecta, a aba mostra este computador e o remoto com os dados correndo entre eles, as etapas (procurando, conectando, entrando, abrindo a área de trabalho) e o tempo; fica verde ao conectar.
- **Indicador da conexão** no canto direito da barra da sessão: barras de sinal que acompanham o tempo de resposta e o ping colorido (verde, amarelo, vermelho), com detalhes ao passar o mouse.
- **Atualização automática:** o app baixa e instala a versão nova do GitHub e reinicia com um clique.
- **Mais leve:** com uma sessão aberta o app usa cerca de um terço da CPU de antes (o indicador só redesenha quando o sinal muda, o aviso de cópia lê menos o sistema e a barra de status junta várias atualizações numa só). Código sem uso removido.
- **Tela cheia:** corrigido o caso em que, ao sair da tela cheia, a barra de opções e as abas sumiam e ficava só a área de trabalho remota. Depois de **Minimizar**, a janela volta em tela cheia.

### 2.6.3
- **Tela de acesso repaginada:** cabeçalho com a conexão, campo **Domínio** no RDP (aceita também `DOMINIO\usuario` no usuário) e botão para mostrar a senha.
- **Criar/editar conexão:** visual novo em todas as abas, com seções, ícones nos campos e dicas em cartões.
- **Menus suspensos e campos numéricos** com setas finas, sem a caixa quadrada.
- **Modo da imagem no RDP** (Editar → RDP → Conexão): **Fluido** para rede local, com quadros inteiros (H.264 AVC444 se o FreeRDP tiver, senão RemoteFX), o que reduz a imagem rasgada; **Leve** para internet lenta.
- **Cópia do Windows:** aviso simplificado, só um botão de informação enquanto copia.
- **Tela cheia:** clicar, segurar e arrastar a barra sai da tela cheia, como no Windows. Botão **Verificar agora** em Configurações → Geral → Atualizações.

### 2.6.2
- **Atualizações:** o app avisa quando há versão nova publicada no GitHub (verificação automática diária e botão em Configurações → Sobre).
- **Tela cheia:** botão **Minimizar** na barra flutuante; a sessão continua conectada e volta em tela cheia.
- **Barra de status:** corrigido o texto “1 sessão aberta”.

### 2.4
- **Layout novo:** grupos, protocolos e favoritas à esquerda; lista com filtro no centro; painel com prévia, status e CONECTAR à direita; conexão rápida na barra de cima.
- **Qualquer distro:** procura todos os FreeRDP instalados, usa o mais novo e adapta os comandos às opções daquela versão (FreeRDP 2 e 3). Instala dependências em Arch, Debian/Ubuntu/Mint, Fedora, openSUSE, Void, Alpine, Solus e Gentoo.
- **Resolução:** a automática acompanha a janela (resolução dinâmica); se o servidor não muda de resolução, a imagem é escalada. Resolução fixa é mantida ao redimensionar. Lista com as principais e opção “Personalizada…”.
- **Tela cheia:** barra compacta só com ícones (troca de sessão, escala, resolução, teclado, Ctrl+Alt+Del, captura, monitor, fixar, sair, desconectar).
- **Teclado:** volta sozinho para a sessão depois de cliques na barra ou Alt+Tab, sem puxar o foco de outros programas. ABNT2 no Windows remoto.
- **Mais rápido para conectar:** a sessão inicia na hora; a biblioteca do SSH só carrega quando é usada.
- **Reconexão automática, VNC com acentos (UTF-8) e prévias que não ficam pretas.**

### 2.1
- **Status na lista:** Online, Instável ou Offline, com o tempo de resposta, testado em segundo plano.
- **Túnel SSH** para RDP e VNC (aba Rede).
- **Arquivos:** aba SFTP com duas colunas e arrastar e soltar; no RDP, o botão Arquivos abre a pasta compartilhada.
- **Wake-on-LAN:** botão Ligar, descoberta do MAC e opção de ligar sozinho ao conectar.
- **Miniaturas** da última imagem de cada sessão no painel e na dica da lista.
- **Mosaico** com várias sessões lado a lado e “Conectar todas” num grupo.
- **Tela cheia** com troca de sessão, escolha do monitor e tempo de resposta na barra.
- **Escalar** entre ajustar à janela e tamanho real, sem reconectar.
- **Conexão mais rápida:** sem Kerberos fora de domínio, servidores de resolução fixa já conectam escalados e as senhas são lidas do chaveiro em segundo plano.

---

## Créditos

- Ícones do tema **Breeze** (KDE), licença LGPL, incluídos em `remotescope/assets/icons`.
- Motores externos: [FreeRDP](https://www.freerdp.com/) e [OpenSSH](https://www.openssh.com/); SSH embutido com [Paramiko](https://www.paramiko.org/); interface em [Qt for Python (PySide6)](https://doc.qt.io/qtforpython/).

## Licença

RemoteScope é software livre, distribuído sob a [GNU General Public License v3.0](LICENSE).
