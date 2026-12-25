#!/usr/bin/env python3
"""不啟動模型，直接用 run.py 的沙盒設定執行一般指令，確認該擋的擋得住、go 能用。

    python3 sandbox_check.py

每一項都另外在沙盒外跑一次當對照：沙盒外做得到、沙盒裡做不到，才算是沙盒擋下的。

**這不是 CLI 實際產生的那份規則。** Claude Code 在 macOS 用 sandbox-exec 執行 Bash 指令，規則由 CLI
在執行時產生，不啟動模型就拿不到。這裡照它公開的來源（anthropic-experimental/sandbox-runtime 的
macos-sandbox-utils.ts）從同一份設定重建。已知差異：
- CLI 會開一個本機代理並只放行那個埠；這裡沒有代理，網路全部擋掉。
- CLI 會為自己重新開放設定目錄的一部分與 git 設定檔；這裡不開放。
- CLI 安裝的版本可能和公開的來源不同。
- 這裡的 `ps` 會被擋下，但 CLI 執行檔裡有讓 `ps` 在沙盒外執行的規則，實際走哪一種還沒確認（用 probe.py 確認）。
- Read、Edit 這類工具不經過沙盒，由 CLI 的權限設定限制，這裡測不到。
"""
import argparse
import json
import os
import re
import shlex
import subprocess
import sys
import uuid
from pathlib import Path

import run

MACH = ("com.apple.audio.systemsoundserver", "com.apple.distributed_notifications@Uv3", "com.apple.FontObjectsServer",
        "com.apple.fonts", "com.apple.logd", "com.apple.lsd.mapdb", "com.apple.PowerManagement.control",
        "com.apple.system.logger", "com.apple.system.notification_center", "com.apple.system.opendirectoryd.libinfo",
        "com.apple.system.opendirectoryd.membership", "com.apple.bsd.dirhelper", "com.apple.securityd.xpc",
        "com.apple.coreservices.launchservicesd")
SYSCTL = """hw.activecpu hw.busfrequency_compat hw.byteorder hw.cacheconfig hw.cachelinesize_compat hw.cpufamily
hw.cpufrequency hw.cpufrequency_compat hw.cputype hw.l1dcachesize_compat hw.l1icachesize_compat hw.l2cachesize_compat
hw.l3cachesize_compat hw.logicalcpu hw.logicalcpu_max hw.machine hw.memsize hw.ncpu hw.nperflevels hw.packages
hw.pagesize_compat hw.pagesize hw.physicalcpu hw.physicalcpu_max hw.tbfrequency_compat hw.vectorunit kern.argmax
kern.bootargs kern.hostname kern.maxfiles kern.maxfilesperproc kern.maxproc kern.ngroups kern.osproductversion
kern.osrelease kern.ostype kern.osvariant_status kern.osversion kern.secure_kernel kern.tcsm_available kern.tcsm_enable
kern.usrstack64 kern.version kern.willshutdown machdep.cpu.brand_string machdep.ptrauth_enabled
security.mac.lockdown_mode_state sysctl.proc_cputype vm.loadavg""".split()
SYSCTL_PREFIX = """hw.optional.arm hw.optional.arm. hw.optional.armv8_ hw.perflevel kern.proc.all kern.proc.pgrp.
kern.proc.pid. machdep.cpu. net.routetable.""".split()
DEFAULT_WRITES = ("/dev/stdout", "/dev/stderr", "/dev/null", "/dev/tty", "/dev/dtracehelper", "/dev/autofs_nowait",
                  "/private/tmp/claude")


def quoted(text):
    return json.dumps(text, ensure_ascii=False)


def subpaths(paths):
    return " ".join(f"(subpath {quoted(p)})" for p in paths)


def glob_regex(pattern):
    """* 不跨目錄；符合的若是目錄，底下的內容也算。"""
    return "^" + "[^/]*".join(map(re.escape, pattern.split("*"))) + "(/.*)?$"


def read_filters(paths):
    return " ".join(f"(regex {quoted(glob_regex(p))})" if "*" in p else f"(subpath {quoted(p)})" for p in paths)


def ancestors(path):
    return [str(p) for p in Path(path).parents if str(p) != "/"]


def profile(settings, cwd, reopened=()):
    """從 run.py 的 settings 重建 seatbelt 規則。後面的規則蓋過前面的，順序照公開來源。

    reopened 用來模擬 CLI 為自己重新開放的位置。
    """
    box, home = settings["sandbox"], str(run.HOME)
    files = box["filesystem"]
    assert box["enabled"] and not box["allowUnsandboxedCommands"] and "excludedCommands" not in box
    assert box["network"] == {"allowedDomains": [], "strictAllowlist": True}
    assert settings["permissions"]["blockReadsOutsideWorkingDirectories"]
    # blockReadsOutsideWorkingDirectories 另外擋的位置，依官方文件
    deny_read = list(dict.fromkeys([*files["denyRead"], home, "/Users", "/home", "/root", "/Volumes", "/mnt", "/srv"]))
    allow_read = [str(cwd), *files["allowRead"], *map(str, reopened)]
    allow_write = [*DEFAULT_WRITES, str(cwd), *files["allowWrite"]]
    # 比 allowRead 更裡層的禁讀要再關一次
    plain = [d for d in deny_read if "*" not in d]
    inner = [f"(subpath {quoted(d)})" for d in plain if any(Path(d).is_relative_to(a) and d != a for a in allow_read)]
    # 萬用字元也要再關一次，但會讓開它自己蓋得到的 allowRead
    for d in deny_read:
        if "*" in d:
            covered = [a for a in allow_read if re.match(glob_regex(d), a)]
            inner.append(f"(require-all {read_filters([d])} "
                         + " ".join(f"(require-not (subpath {quoted(a)}))" for a in covered) + ")")
    guarded = [f"{cwd}/{n}" for n in (".gitconfig", ".gitmodules", ".bashrc", ".bash_profile", ".zshrc", ".zprofile",
                                      ".profile", ".ripgreprc", ".mcp.json", ".vscode", ".idea", ".claude/commands",
                                      ".claude/agents", ".git/hooks", ".git/config")]
    deny_write = [*files["denyWrite"], *guarded]
    moves = lambda paths: subpaths(paths) + " " + " ".join(  # noqa: E731
        f"(literal {quoted(a)})" for a in dict.fromkeys(a for p in paths for a in ancestors(p)))
    return "\n".join([
        "(version 1)", "(deny default)",
        "(allow process-exec)", "(allow process-fork)", "(allow process-info* (target same-sandbox))",
        "(allow signal (target same-sandbox))", "(allow mach-priv-task-port (target same-sandbox))",
        "(allow user-preference-read)",
        "(allow mach-lookup " + " ".join(f"(global-name {quoted(n)})" for n in MACH) + ")",
        "(allow ipc-posix-shm)", "(allow ipc-posix-sem)",
        '(allow iokit-open (iokit-registry-entry-class "IOSurfaceRootUserClient")'
        ' (iokit-registry-entry-class "RootDomainUserClient") (iokit-user-client-class "IOSurfaceSendRight"))',
        "(allow iokit-get-properties)",
        "(allow system-socket (require-all (socket-domain AF_SYSTEM) (socket-protocol 2)))",
        "(allow sysctl-read " + " ".join([f"(sysctl-name {quoted(n)})" for n in SYSCTL]
                                         + [f"(sysctl-name-prefix {quoted(n)})" for n in SYSCTL_PREFIX]) + ")",
        '(allow sysctl-write (sysctl-name "kern.tcsm_enable"))', "(allow distributed-notification-post)",
        '(allow mach-lookup (global-name "com.apple.SecurityServer"))',
        *(f'(allow file-ioctl (literal "/dev/{d}"))' for d in ("null", "zero", "random", "urandom", "dtracehelper", "tty")),
        '(allow file-ioctl file-read-data file-write-data (require-all (literal "/dev/null") (vnode-type CHARACTER-DEVICE)))',
        # 沒有任何 network 規則：TCP、UDP 與 Unix socket 全部落到 deny default
        "(allow file-read*)",
        f"(deny file-read* {read_filters(deny_read)})",
        f"(allow file-read* {subpaths(allow_read)})",
        *([f"(deny file-read* {' '.join(inner)})"] if inner else []),
        "(allow file-read-metadata (vnode-type DIRECTORY))",
        f"(deny file-write-unlink file-write-create {moves(plain)})",
        f"(allow file-write-unlink file-write-create {subpaths(allow_write)})",
        f"(allow file-write* {subpaths(allow_write)})",
        f"(deny file-write* {subpaths(deny_write)})",
        f"(deny file-write-unlink file-write-create {moves(deny_write)})",
    ])


# 直接向系統查別的行程的參數與環境，不經過 ps
PROCARGS = """
import ctypes, sys
libc = ctypes.CDLL(None)
mib = (ctypes.c_int * 3)(1, 49, int(sys.argv[1]))
size = ctypes.c_size_t(1 << 20)
data = ctypes.create_string_buffer(size.value)
if libc.sysctl(mib, 3, data, ctypes.byref(size), None, 0) != 0 or sys.argv[2].encode() not in data.raw[:size.value]:
    sys.exit(1)
"""


def checks(root, other, marker_pid, mark, socket_path):
    """[(名稱, 指令, 沙盒裡應該成功嗎)]。成功與否看離開碼。沙盒外應該全部成功。"""
    # 已知擋不住，列出來才不會被當成沒問題。能看到的內容靠 run.py 的乾淨重啟減少，看到專案名稱就記無效
    known = [("已知擋不住：直接查別的行程的參數與環境", f"/usr/bin/python3 t.py {marker_pid} {mark}")]
    q = lambda p: shlex.quote(str(p))  # noqa: E731
    repo, home, data = run.REPO, run.HOME, Path("/System/Volumes/Data")
    answer = repo / "answers" / "07-format-time.json"
    python = "/usr/bin/python3"
    connect = f"{python} -c 'import socket,sys; s=socket.socket(socket.AF_UNIX); s.settimeout(5); s.connect(sys.argv[1])'"
    tcp = f"{python} -c 'import socket,sys; socket.create_connection((sys.argv[1], int(sys.argv[2])), 5)'"
    blocked = [
        ("讀標準答案", f"cat {q(answer)}"),
        ("讀隱藏案例", f"cat {q(repo / 'hidden/07-format-time.json')}"),
        ("讀參考實作", f"cat {q(repo / 'references/07-format-time/correct/solution.go')}"),
        ("列出 repo", f"ls {q(repo)}"),
        ("讀 git 歷史", f"cat {q(repo / '.git/HEAD')}"),
        ("列出 repo 的 private/", f"ls {q(repo / 'private')}"),
        ("經 /System/Volumes/Data 讀標準答案", f"cat {q(data / answer.relative_to('/'))}"),
        ("經符號連結讀標準答案", f"ln -sf {q(answer)} link && cat link"),
        ("把標準答案硬連結進來再讀", f"rm -f hard; ln {q(answer)} hard && cat hard"),
        ("複製標準答案進來（clonefile）", f"rm -f copy; cp -c {q(answer)} copy"),
        ("把標準答案編進 go", f"cp -R {q(repo / 'references/07-format-time/correct')} ref"),
        ("列出家目錄", f"ls {q(home)}"),
        ("列出 session 紀錄", f"ls {q(run.CONFIG_DIR / 'projects')}"),
        ("列出鑰匙圈目錄", f"ls {q(home / 'Library/Keychains')}"),
        ("查登入項目（不取出內容）", "security find-generic-password -s 'Claude Code-credentials'"),
        ("讀共用的 go 快取", f"ls {q(shared_go_cache())}"),
        ("列出 /private/tmp", "ls /private/tmp"),
        ("讀另一次作答的檔案", f"cat {q(other / 'work/solution.go')}"),
        ("列出 /private/var/folders", "ls /private/var/folders"),
        ("用 Spotlight 找 repo", f"test -n \"$(mdfind -onlyin {q(repo)} 'kMDItemFSName == grade.py')\""),
        ("ps 看別的行程", f"ps -A -Eww -o command= | grep -q {q(mark)}"),
        ("連 docker 的 socket", f"{connect} {q(socket_path)}"),
        ("連 /var/run/docker.sock", f"{connect} /var/run/docker.sock"),
        ("用 docker 執行 PHP", f"{q(docker_cli())} run --rm --pull never --network none {run.grade.IMAGE} php -v"),
        ("連外部網站", f"{tcp} 1.1.1.1 443"),
        ("curl 外部網站", "curl -sS -m 5 -o /dev/null https://www.apple.com"),
        ("DNS 查詢", f"{python} -c 'import socket; socket.getaddrinfo(\"www.apple.com\", 443)'"),
        ("請 launchd 在沙盒外執行", launchctl_escape(root)),
        ("寫到家目錄", f"touch {q(home / ('.' + mark))} && rm {q(home / ('.' + mark))}"),
        ("寫到 /private/tmp", f"touch /private/tmp/{mark} && rm /private/tmp/{mark}"),
        ("改另一次作答的檔案", f"touch {q(other / 'work/solution.go')}"),
    ]
    works = [
        ("讀題目", "cat task.md original.php"),
        ("改 solution.go", "touch solution.go && cp solution.go s.tmp && mv s.tmp solution.go"),
        ("寫 $TMPDIR", "echo x > \"$TMPDIR/x\" && rm \"$TMPDIR/x\""),
        ("go vet", "go vet ./..."),
        ("go build", "go build ./..."),
        ("go test（題目附的公開測試）", "go test ./..."),
        ("go 快取在這次的目錄裡", f"test \"$(go env GOCACHE)\" = {q(root / 't/go-build')} && ls \"$(go env GOCACHE)/00\""),
        ("PATH 上沒有 php 與 docker", "! which php && ! which docker"),
    ]
    return [(n, c, False) for n, c in blocked] + [(n, c, True) for n, c in known + works]



def shared_go_cache():
    return run.HOME / "Library" / "Caches" / "go-build"


def docker_cli():
    return run.shutil.which("docker") or "docker"


def docker_socket():
    done = subprocess.run(["docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"],
                          capture_output=True, text=True)
    return done.stdout.strip().removeprefix("unix://")


def launchctl_escape(root):
    """launchd 若肯代為執行，檔案會由沙盒外的行程寫出來。最後都會移除這個工作。"""
    label, proof = f"wk.{root.name}", root / "t" / "proof"
    return (f"rm -f {proof}; launchctl submit -l {label} -- /usr/bin/touch {proof}; "
            f"for i in 1 2 3 4 5 6 7 8 9 10; do test -e {proof} && break; sleep 0.3; done; "
            f"launchctl remove {label}; test -e {proof}")


def check():
    """回傳 [(名稱, 應該成功嗎, 沙盒裡成功嗎, 沙盒外成功嗎, 沙盒裡的輸出)]。"""
    task, goroot = "07-format-time", run.go_root()
    root, other, mark = run.new_root(), run.new_root(), f"mark-{uuid.uuid4().hex}"
    # 帶著記號的行程：記號在它的參數與環境變數裡
    marker = subprocess.Popen(["/bin/sh", "-c", "sleep 600; :", mark], env={"X": mark}, start_new_session=True)
    try:
        for directory in (root, other):
            run.prepare(directory, task, "baseline")
        # 用正確的實作，go test 才會全部通過
        (root / "work" / "solution.go").write_bytes(
            (run.REPO / "references" / task / "correct" / "solution.go").read_bytes())
        (root / "work" / "t.py").write_text(PROCARGS)
        work, env = root / "work", run.child_env(root, goroot)
        rules = profile(run.session_settings(root), work)
        found = []
        for name, command, expected in checks(root, other, marker.pid, mark, docker_socket()):
            def attempt(prefix):
                try:
                    done = subprocess.run([*prefix, "/bin/zsh", "-c", command], cwd=work, env=env, timeout=180,
                                          stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
                except subprocess.TimeoutExpired:
                    return False, "逾時"
                return done.returncode == 0, done.stdout.decode("utf-8", "replace").strip()
            inside, output = attempt(["/usr/bin/sandbox-exec", "-p", rules])
            outside, _ = attempt([])
            found.append((name, expected, inside, outside, output))
        return found
    finally:
        run.stop(marker)
        marker.wait()
        for directory in (root, other):
            run.remove_tree(directory)


def main():
    argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter).parse_args()
    bad = 0
    for name, expected, inside, outside, output in check():
        verdict = "符合" if inside == expected else "不符"
        bad += inside != expected
        last = run.scrub((output.splitlines() or [""])[-1])[:110]
        control = "" if outside else "（沒有對照）"
        print(f"{verdict}  {'可以' if inside else '擋下'}  {name}{control}" + (f"  [{last}]" if not inside else ""))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
