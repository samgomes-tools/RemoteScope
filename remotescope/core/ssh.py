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


XTERM_STYLE = ["-bg", "#0b0f14", "-fg", "#c7d5e0", "-cr", "#66c0f4", "-fa", "Monospace", "-fs", "11",
               "-bc", "-sl", "5000", "+sb", "-b", "6", "-xrm", "XTerm*selectToClipboard: true",
               "-xrm", "XTerm*metaSendsEscape: true", "-xrm", "XTerm*backarrowKeyIsErase: true",
               "-xrm", "XTerm*termName: xterm-256color", "-xrm", "XTerm*locale: true"]


def xterm_argv(xterm, conn, ssh_path, parent=None, title=""):
    a = [xterm] + XTERM_STYLE + ["-T", title or conn.title()]
    if parent:
        a += ["-into", str(int(parent))]
    a += ["-e", "sh", "-c", wrapped(conn, ssh_path)]
    return a


def external_argv(term_argv, conn, ssh_path):
    return list(term_argv) + ["sh", "-c", wrapped(conn, ssh_path)]
