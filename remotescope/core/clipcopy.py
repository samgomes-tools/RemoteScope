"""Acompanha a cópia de arquivos do Windows (área de transferência do RDP) para este computador.

O FreeRDP 3 mostra os arquivos copiados no Windows numa pasta FUSE (ex.: /tmp/FreeRDP.<pid>.<…>). Nada é
transferido no Ctrl+C: cada pedaço é buscado no Windows quando o gerenciador de arquivos lê o arquivo ao colar.
Por isso dá para medir o progresso olhando, em /proc, quais processos estão com arquivos dessa pasta abertos e
em que posição está a leitura de cada um. O destino sai dos arquivos que esses processos estão gravando.

Sem interface: o Watcher é consultado de tempos em tempos (poll) e devolve um Transfer com o estado atual.
"""
import os
import re
import time

# FreeRDP 3: /tmp/FreeRDP.<pid>.<endereço>; versões mais novas podem usar com.freerdp.client.cliprdr.<pid>
_MOUNT_RE = re.compile(r"(?:^|/)(?:FreeRDP\.(\d+)\.[^/]*|com\.freerdp\.client\.cliprdr\.(\d+))$")
END_GRACE = 2.5            # segundos sem leitores para considerar a cópia encerrada
RELIST_EVERY = 5.0          # segundos entre releituras da pasta de cópia do FreeRDP

APPS = {"dolphin": "Dolphin", "kioworker": "Dolphin (KDE)", "kio_file": "Dolphin (KDE)", "file.so": "Dolphin (KDE)",
        "kioslave5": "Dolphin (KDE)", "nautilus": "Arquivos (Nautilus)", "nemo": "Nemo", "caja": "Caja",
        "thunar": "Thunar", "pcmanfm": "PCManFM", "pcmanfm-qt": "PCManFM-Qt", "spacefm": "SpaceFM",
        "cp": "cp", "rsync": "rsync", "mv": "mv", "gvfsd": "GVFS", "doublecmd": "Double Commander",
        "krusader": "Krusader", "remotescope": "RemoteScope"}


def _unescape(path):
    """Caminhos do mountinfo vêm com espaço etc. em octal (\\040)."""
    return re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), path)


def find_mounts(mountinfo=None):
    """{pid do FreeRDP: pasta montada} das pastas de área de transferência do FreeRDP."""
    if mountinfo is None:
        try:
            with open("/proc/self/mountinfo", encoding="utf-8", errors="replace") as f:
                mountinfo = f.read()
        except OSError:
            return {}
    out = {}
    for line in mountinfo.splitlines():
        left, sep, right = line.partition(" - ")
        if not sep:
            continue
        fields = left.split()
        if len(fields) < 5 or not right.split()[0].startswith("fuse"):
            continue
        mnt = _unescape(fields[4])
        m = _MOUNT_RE.search(mnt)
        if m:
            out[int(m.group(1) or m.group(2))] = mnt
    return out


def descendants(pid):
    """O pid e todos os processos filhos (o FreeRDP pode ser iniciado por um intermediário)."""
    kids = {}
    for d in os.listdir("/proc"):
        if not d.isdigit():
            continue
        try:
            with open(f"/proc/{d}/stat", encoding="utf-8", errors="replace") as f:
                ppid = int(f.read().rsplit(")", 1)[1].split()[1])
        except (OSError, ValueError, IndexError):
            continue
        kids.setdefault(ppid, []).append(int(d))
    out, todo = set(), [pid]
    while todo:
        p = todo.pop()
        if p in out:
            continue
        out.add(p)
        todo.extend(kids.get(p, []))
    return out


def list_files(root):
    """{caminho relativo: tamanho} dos arquivos da pasta (o FUSE responde sem buscar dados no Windows)."""
    files = {}
    for base, dirs, names in os.walk(root):
        for n in names:
            p = os.path.join(base, n)
            try:
                files[os.path.relpath(p, root)] = os.stat(p).st_size
            except OSError:
                pass
    return files


def _fdinfo(pid, fd):
    pos, flags = 0, 0
    try:
        with open(f"/proc/{pid}/fdinfo/{fd}", encoding="ascii", errors="replace") as f:
            for line in f:
                if line.startswith("pos:"):
                    pos = int(line.split()[1])
                elif line.startswith("flags:"):
                    flags = int(line.split()[1], 8)
    except (OSError, ValueError, IndexError):
        pass
    return pos, flags


def _comm(pid):
    try:
        with open(f"/proc/{pid}/comm", encoding="utf-8", errors="replace") as f:
            return f.read().strip()
    except OSError:
        return ""


def scan_open(root, skip=()):
    """Quem está com arquivos da pasta abertos.
    Devolve (leituras, gravações): leituras = {(pid, caminho relativo): posição};
    gravações = {pid: [caminhos abertos para escrita fora da pasta]}."""
    reads, writes = {}, {}
    prefix = root.rstrip("/") + "/"
    uid = os.getuid()
    for d in os.listdir("/proc"):
        if not d.isdigit() or int(d) in skip:
            continue
        pid = int(d)
        try:
            if os.stat(f"/proc/{d}").st_uid != uid:
                continue
            fds = os.listdir(f"/proc/{d}/fd")
        except OSError:
            continue
        mine, wr = [], []
        for fd in fds:
            try:
                target = os.readlink(f"/proc/{d}/fd/{fd}")
            except OSError:
                continue
            if target.startswith(prefix):
                mine.append((fd, target[len(prefix):]))
            elif target.startswith("/") and not target.startswith(("/dev/", "/proc/", "/sys/")):
                wr.append((fd, target))
        if not mine:
            continue
        for fd, rel in mine:
            pos, _ = _fdinfo(pid, fd)
            reads[(pid, rel)] = max(pos, reads.get((pid, rel), 0))
        for fd, target in wr:
            _, flags = _fdinfo(pid, fd)
            if flags & (os.O_WRONLY | os.O_RDWR) and os.path.isfile(target):
                writes.setdefault(pid, []).append(target)
    return reads, writes


def guess_destination(rel, written):
    """Pasta de destino: o arquivo gravado que termina com o mesmo caminho relativo do arquivo lido
    (aceita os temporários .part / .kio-part / ~ que os gerenciadores usam)."""
    rel_noext = rel
    for target in written:
        t = re.sub(r"(\.part|\.kio-part|\.tmp|~)$", "", target)
        t = re.sub(r"^(.*/)\.goutputstream-[^/]*$", r"\1", t)
        if t.endswith("/" + rel_noext):
            return t[: -len(rel_noext) - 1] or "/"
    for target in written:
        if os.path.basename(rel) in os.path.basename(target):
            return os.path.dirname(target)
    return os.path.dirname(written[0]) if written else ""


class Transfer:
    """Estado de uma cópia: arquivos, bytes, velocidade, destino e situação (copy, done, error)."""

    def __init__(self, files, session=""):
        self.files = dict(files)           # caminho relativo -> tamanho
        self.progress = {}                 # caminho relativo -> maior posição lida
        self.opened = set()
        self.closed = set()
        self.verified = set()              # conferidos inteiros na pasta de destino
        self.current = ""
        self.app = ""
        self.destination = ""
        self.session = session
        self.state = "copy"
        self.reason = ""
        self.started = time.time()
        self.finished = 0.0
        self.last_seen = time.time()
        self.active_polls = 0              # verificações seguidas com arquivo da área de transferência aberto
        self.shown = False                 # já virou aviso na tela (então o fim também é mostrado)

    @property
    def total(self):
        return sum(self.files.values())

    def _complete(self, rel):
        """Arquivo inteiro: conferido no destino ou lido até o fim. Se o destino é desconhecido (programa que não
        deixa ver onde grava), vale o critério antigo: fechado depois de aberto."""
        if rel in self.verified or self.progress.get(rel, 0) >= self.files.get(rel, 0) > 0:
            return True
        return not self.destination and rel in self.closed and (self.state != "error" or rel != self.current)

    def done_bytes(self):
        """Bytes copiados: o maior entre o que o programa leu da pasta do FreeRDP e o que já foi gravado no destino.
        Abrir um arquivo só para ver o tipo ou gerar miniatura não conta como copiado."""
        n = 0
        for rel, size in self.files.items():
            n += size if self._complete(rel) else min(size, self.progress.get(rel, 0))
        return n

    def percent(self):
        if self.state == "done":
            return 100
        t = self.total
        return min(99, int(self.done_bytes() * 100 / t)) if t else 0

    def file_state(self, rel):
        """(situação, %): done, copy, wait ou error."""
        size = self.files.get(rel, 0)
        got = self.progress.get(rel, 0)
        pct = int(min(got, size) * 100 / size) if size else 100
        if self._complete(rel):
            return "done", 100
        if self.state == "error":
            return "error", pct
        if self.state == "done":
            return "done", 100
        if rel in self.opened and rel not in self.closed or got > 0:
            return "copy", pct
        return "wait", 0

    def check_destination(self):
        """Mede pelo destino: tamanho do arquivo final ou do temporário (.part, .kio-part) que o gerenciador grava.
        Também pega os arquivos pequenos, lidos entre duas verificações e nunca vistos abertos. Só vale arquivo
        alterado durante esta cópia (ctime: não é preservado como a data de modificação)."""
        if not self.destination:
            return
        for rel, size in self.files.items():
            if rel in self.verified:
                continue
            base = os.path.join(self.destination, rel)
            for p, final in ((base, True), (base + ".part", False), (base + ".kio-part", False)):
                try:
                    st = os.stat(p)
                except OSError:
                    continue
                if st.st_ctime < self.started - 2:
                    continue  # arquivo antigo com o mesmo nome
                self.progress[rel] = max(self.progress.get(rel, 0), min(st.st_size, size))
                if final and st.st_size == size:
                    self.verified.add(rel)
                    self.opened.add(rel)
                    self.closed.add(rel)
                break

    def counts(self):
        done = sum(1 for r in self.files if self.file_state(r)[0] == "done")
        return done, len(self.files)


class Watcher:
    """Consultado de tempos em tempos (de uma thread). poll(pids) devolve o Transfer atual ou None."""

    FAMILY_TTL = 10.0  # segundos que a árvore de processos de uma sessão fica guardada

    def __init__(self):
        self.transfer = None
        self._mount = None
        self._families = {}  # pid da sessão -> (quando, pids da família)

    def _family(self, spid, now):
        """Processos da sessão, relidos de /proc só a cada FAMILY_TTL (ler /proc inteiro a cada 0,7 s pesa)."""
        hit = self._families.get(spid)
        if hit and now - hit[0] < self.FAMILY_TTL:
            return hit[1]
        fam = descendants(spid)
        self._families[spid] = (now, fam)
        return fam

    def poll(self, sessions):
        """sessions: {pid do processo do FreeRDP: nome da sessão}."""
        now = time.time()
        mounts = find_mounts()
        mount, name, fr_pids = None, "", set()
        for gone in set(self._families) - set(sessions or ()):
            del self._families[gone]
        if mounts and sessions:
            for spid, sname in sessions.items():
                if spid in mounts:  # caso comum: o próprio FreeRDP monta a pasta, sem precisar ler /proc
                    mount, name, fr_pids = mounts[spid], sname, self._family(spid, now)
                    break
                family = self._family(spid, now)
                for mpid, path in mounts.items():
                    if mpid in family:
                        mount, name, fr_pids = path, sname, family
                        break
                if mount:
                    break
        t = self.transfer
        if not mount:
            if t and t.state == "copy":
                self._end(t, now, vanished=True)
            return self.transfer
        if not (t and t.state == "copy"):
            # sem arquivos copiados no Windows a pasta do FreeRDP fica vazia: nada a procurar (ler todos os
            # processos do sistema a cada 0,7 s à toa pesa num desktop cheio de programas abertos)
            try:
                if not os.listdir(mount):
                    return self.transfer
            except OSError:
                return self.transfer
        reads, writes = scan_open(mount, skip=fr_pids | {os.getpid()})
        if reads:
            if t is None or t.state != "copy" or mount != self._mount:
                t = self.transfer = Transfer(list_files(mount), name)
                t.listed_at = now
                self._mount = mount
            elif now - getattr(t, "listed_at", 0) >= RELIST_EVERY:
                # arquivos novos que apareceram (pastas ainda sendo listadas). Cada listagem passa pelo FUSE do
                # FreeRDP e pode buscar dados no Windows: de tempos em tempos, não a cada verificação.
                t.listed_at = now
                for rel, size in list_files(mount).items():
                    t.files.setdefault(rel, size)
            t.last_seen = now
            t.active_polls += 1
            open_now = set()
            for (pid, rel), pos in reads.items():
                open_now.add(rel)
                t.files.setdefault(rel, pos)
                t.progress[rel] = max(pos, t.progress.get(rel, 0))
                t.current = rel
                t.app = APPS.get(_comm(pid), _comm(pid)) or t.app
                dest = guess_destination(rel, writes.get(pid, []))
                if dest:
                    t.destination = dest
            for rel in t.opened - open_now:
                t.closed.add(rel)
            t.closed -= open_now
            t.opened |= open_now
            t.check_destination()
            if not t.shown:
                t.shown = bool(t.destination or t.active_polls >= 3 or
                               max(t.progress.values(), default=0) >= 1 << 20)
        elif t and t.state == "copy":
            t.closed |= t.opened
            if now - t.last_seen >= END_GRACE:
                files = list_files(mount)
                self._end(t, now, vanished=not files or any(r not in files for r in t.files))
        return self.transfer

    def visible(self):
        """Avisa quando é uma colagem de verdade: algum programa grava os arquivos em outra pasta, ou continua
        lendo por mais de uma verificação, ou já leu 1 MB de um arquivo. Abrir um arquivo só para ver o tipo
        ou gerar miniatura (leitura curta) não mostra aviso. Depois de mostrado, o fim (concluída ou
        interrompida) também é mostrado."""
        t = self.transfer
        return bool(t and t.shown)

    @staticmethod
    def _end(t, now, vanished=False):
        t.finished = now
        t.closed |= t.opened
        t.check_destination()
        # concluída: todos inteiros no destino, ou o programa abriu e fechou todos sem os arquivos sumirem
        # (pega os casos em que não dá para conferir o destino, como nome trocado por "arquivo (1).pdf")
        if not vanished and all(t._complete(r) or r in t.closed or t.files[r] == 0 for r in t.files):
            t.state = "done"
            return
        t.state = "error"
        t.reason = ("Os arquivos deixaram de estar disponíveis no Windows: a janela ou o programa de origem foi "
                    "fechado, outra coisa foi copiada ou a sessão caiu." if vanished else
                    "A cópia parou antes do fim: foi cancelada ou o Windows deixou de responder.")
