"""Linha de comando do SSH (OpenSSH), embutido num xterm ou num terminal externo."""
import shlex


def ssh_argv(conn, ssh_path="ssh"):
    a = [ssh_path]
    if conn.real_port() != 22:
        a += ["-p", str(conn.real_port())]
    if conn.ssh_key:
        a += ["-i", conn.ssh_key]
    if conn.ssh_x11:
        a.append("-X")
    if conn.ssh_agent_forward:
        a.append("-A")
    if conn.ssh_jump.strip():
        a += ["-J", conn.ssh_jump.strip()]
    hk = {"accept-new": "accept-new", "yes": "yes", "no": "no"}.get(conn.ssh_hostkey)
    if hk:
        a += ["-o", f"StrictHostKeyChecking={hk}"]
        if hk == "no":
            a += ["-o", "UserKnownHostsFile=/dev/null"]
    if conn.ssh_key_only:
        a += ["-o", "PasswordAuthentication=no", "-o", "KbdInteractiveAuthentication=no"]
    a += ["-o", "ServerAliveInterval=30"]
    target = f"{conn.username}@{conn.host}" if conn.username else conn.host
    a.append(target)
    if conn.ssh_command.strip():
        a += ["-t", conn.ssh_command.strip()]
    return a


def wrapped(conn, ssh_path="ssh"):
    """Comando de shell que roda o ssh e, se ele falhar, mantém o terminal aberto para ler o erro."""
    cmd = " ".join(shlex.quote(x) for x in ssh_argv(conn, ssh_path))
    # 255 = a conexão caiu: sai direto para o app reconectar; outros erros esperam Enter para dar tempo de ler
    return ("%s; rc=$?; if [ $rc -eq 255 ]; then exit 255; fi; if [ $rc -ne 0 ] && [ $rc -ne 130 ]; then "
            "printf '\\n[RemoteScope] o ssh terminou com código %%s. Enter para fechar.' $rc; read _; fi" % cmd)


# cores do esquema Breeze do Konsole (o terminal do KDE): fundo grafite, texto claro e azul do Plasma no cursor
TERM_BG = "#1b1e20"
TERM_FG = "#fcfcfc"
TERM_PALETTE = ("#232627", "#ed1515", "#11d116", "#f67400", "#1d99f3", "#9b59b6", "#1abc9c", "#fcfcfc",
                "#7f8c8d", "#c0392b", "#1cdc9a", "#fdbc4b", "#3daee9", "#8e44ad", "#16a085", "#ffffff")
XTERM_STYLE = ["-bg", TERM_BG, "-fg", TERM_FG, "-cr", "#3daee9", "-fa", "Monospace", "-fs", "11",
               "-bc", "-sl", "10000", "+sb", "-b", "12", "-xrm", "XTerm*selectToClipboard: true",
               "-xrm", "XTerm*metaSendsEscape: true", "-xrm", "XTerm*backarrowKeyIsErase: true",
               "-xrm", "XTerm*termName: xterm-256color", "-xrm", "XTerm*locale: true",
               "-xrm", "XTerm*highlightColor: #2a6a94", "-xrm", "XTerm*highlightTextColor: #ffffff",
               "-xrm", "XTerm*highlightReverse: false", "-xrm", "XTerm*boldMode: false",
               "-xrm", "XTerm*cursorBlink: true", "-xrm", "XTerm*cursorOnTime: 600",
               "-xrm", "XTerm*cursorOffTime: 400", "-xrm", "XTerm*pointerColor: #fcfcfc",
               "-xrm", "XTerm*pointerColorBackground: #1b1e20"] + \
    [x for i, c in enumerate(TERM_PALETTE) for x in ("-xrm", f"XTerm*color{i}: {c}")]


def xterm_argv(xterm, conn, ssh_path, parent=None, title=""):
    a = [xterm] + XTERM_STYLE + ["-T", title or conn.title()]
    if parent:
        a += ["-into", str(int(parent))]
    a += ["-e", "sh", "-c", wrapped(conn, ssh_path)]
    return a


def external_argv(term_argv, conn, ssh_path):
    return list(term_argv) + ["sh", "-c", wrapped(conn, ssh_path)]
