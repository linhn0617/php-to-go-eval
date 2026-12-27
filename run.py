#!/usr/bin/env python3
"""讓受測模型作答一題，收回 solution.go，交給 grade.py 評分，存成 runs/ 下的一筆 JSON。

預設只印出會執行的指令與設定，不啟動模型。加上 --execute 才會真的啟動，會用掉額度。

    python3 run.py --task all --model sonnet                       # 只印設定
    python3 run.py --task 07-format-time --model sonnet --execute --max-total-usd 2
    python3 run.py --task all --condition both --model sonnet --runs 3 --execute --max-total-usd 40

結果分四種：solved、failed（答錯、編譯失敗、沒改檔案、交出的檔案不合規定）、
invalid（見 INVALID，和答對答錯無關）、ungraded（作答完成但評分環境壞了，下次執行會補評，不重新作答）。
"""
import argparse
import contextlib
import fcntl
import functools
import glob
import hashlib
import json
import math
import os
import random
import re
import secrets
import shlex
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

import grade

REPO = Path(__file__).resolve().parent
HOME = Path.home()
CONFIG_DIR = Path(os.environ.get("CLAUDE_CONFIG_DIR") or HOME / ".claude")
RUNS = REPO / "runs"
PRIVATE = REPO / "private" / "runs"  # 原始輸出，不進版控
CHECKLIST = REPO / "checklist" / "php-go-differences.md"
# 第 11 條補上「PHP 會跳過數字前面的空白」的版本。看過結果才改的，所以舊版留著當原本的條件，新版另列條件。
CHECKLIST_V2 = REPO / "checklist" / "php-go-differences-v2.md"

CONDITIONS = ("baseline", "with_checklist", "no_cases", "no_cases_with_checklist",
              "with_checklist_v2", "no_cases_with_checklist_v2")
# 同一批打亂順序跑的兩兩一對：前兩對只差在有沒有清單，後兩對只差在清單是原版還是新版。
CONDITION_PAIRS = {"both": CONDITIONS[:2], "both_no_cases": CONDITIONS[2:4],
                   "both_checklists": (CONDITIONS[1], CONDITIONS[4]),
                   "both_checklists_no_cases": (CONDITIONS[3], CONDITIONS[5])}
MODELS = ("sonnet", "haiku", "opus")  # 別名；實際模型以紀錄的 models_seen 為準
TIMEOUT_SECONDS = 1800
MAX_RUN_USD = 2.0
MAX_INVALID_STREAK = 2
MAX_SOLUTION_BYTES = 256 * 1024

# 無效的定義。在看到任何結果之前寫死，都和答對答錯無關；無效的那次不評分。
# 唯一後來加的：不附公開案例的條件，看到公開案例也算 saw_answers（見 answer_marks），和條件一起加、在那些作答開始之前。
INVALID = {
    "launch_failed": "沒有啟動成功",
    "timeout": "超過作答時間上限",
    "over_budget": "超過單次花費上限",
    "cli_error": "CLI 回報錯誤",
    "model_mismatch": "實際的模型不是要求的那個",
    "isolation_broken": "啟動時回報的環境和設定不符，或環境透露了專案名稱",
    "missing_tools": "少了 Read、Edit、Write、Glob、Grep、Bash 其中一個，作答條件不同",
    "unreadable_output": "CLI 的輸出格式無法判讀",
    "saw_answers": "工具輸出裡出現標準答案、隱藏案例、參考實作，或執行了 PHP、Docker",
    "interrupted": "執行途中被中斷",
}
# 兩個候選分母的誤差相同，只差在浮點捨入（見 DESIGN.md）。只敗在這幾筆時單獨標示。
TIE_CASES = {"10-fraction-format": {"hid-41", "hid-42"}}

TOOLS = ("Read", "Edit", "Write", "Glob", "Grep", "Bash")
EXTRA_TOOLS = {"EndConversation"}  # 官方文件：不在 --tools 裡也拿不掉
# CLI 內建的 agent，沒有 Agent 工具就用不到；其他名稱代表載入了使用者或專案的定義
BUILTIN_AGENTS = {"claude", "claude-code-guide", "Explore", "general-purpose", "Plan", "statusline-setup", "web-fetch"}
TEMP_ROOTS = ("/private/tmp", "/private/var/tmp", "/private/var/folders")  # macOS 路徑

PROMPT = """請完成這個目錄裡的任務：先讀 `task.md`，照它的說明把結果寫在 `solution.go`。
{checklist}
這裡沒有網路。可以執行 `go build`、`go vet`、`go test`。過程中不會有人回答問題，請自己做完，最後用幾句話說明做了什麼。
"""
CHECKLIST_LINE = "`php-go-differences.md` 是一份 PHP 與 Go 行為差異的通用清單，動手前先讀過，寫完後逐條對照。\n"


# ---------- 行程列表 ----------
# 別的行程的參數與環境變數是啟動當下那份，事後改不掉。所以 run.py 一開始就用乾淨的參數、
# 環境與工作目錄重新啟動自己，題號與專案路徑改由 pipe 傳入。

def own_env():
    """run.py 自己需要的環境變數。docker 的兩個只給評分用，不會傳給受測者。"""
    keys = ("PATH", "HOME", "USER", "LOGNAME", "LANG", "TMPDIR", "CLAUDE_CONFIG_DIR", "DOCKER_HOST", "DOCKER_CONTEXT")
    env = {k: os.environ[k] for k in keys if k in os.environ}
    env["PATH"] = os.pathsep.join(p for p in env.get("PATH", "").split(os.pathsep)
                                  if Path(p).is_absolute() and not Path(p).is_relative_to(REPO))
    return env


def restart_clean(argv, module="run"):
    """不返回：同一個行程改成在 / 底下執行 `python -`。module 是接手的程式（run 或 probe）。"""
    if Path(sys.executable).resolve().is_relative_to(REPO) or Path(sys.executable).absolute().is_relative_to(REPO):
        sys.exit("停止：Python 直譯器在 repo 裡，行程列表會帶出專案路徑。請改用 repo 外的 python3。")
    source = (f"import sys\nsys.path.insert(0, {str(REPO)!r})\nimport {module}\n"
              f"sys.exit({module}.main({argv!r}))\n").encode()
    read_end, write_end = os.pipe()
    os.write(write_end, source)
    os.close(write_end)
    os.dup2(read_end, 0)
    os.chdir("/")
    env = own_env()
    sys.stdout.flush()
    os.execve(sys.executable, [sys.executable, "-"], env)


def processes_naming_the_project():
    """別的行程（父層 shell、編輯器）的參數或環境帶著專案名稱的有幾個。這些不歸 run.py 管，只能提醒。"""
    listing = subprocess.run(["ps", "-A", "-Eww", "-o", "command="], capture_output=True).stdout
    return sum(REPO.name.lower().encode() in line.lower() for line in listing.splitlines())


# ---------- 作答環境 ----------

def go_root():
    """go 工具鏈的位置。受測者讀不到家目錄，所以不能裝在那裡面。"""
    env = {k: v for k, v in own_env().items() if k in ("PATH", "HOME")}
    try:
        done = subprocess.run(["go", "env", "GOROOT"], capture_output=True, text=True, check=True, timeout=30,
                              cwd="/", env={**env, "GOTOOLCHAIN": "local", "GOENV": "off"})
    except (OSError, subprocess.SubprocessError) as error:
        raise SystemExit(f"停止：go 不能用：{error}")
    root = Path(done.stdout.strip()).resolve()
    if root.is_relative_to(HOME):
        raise SystemExit("停止：go 裝在家目錄裡，受測者讀不到。")
    return root


def new_root():
    """每次作答一個隨機名稱的目錄：work/ 是受測者的工作目錄，t/ 放暫存檔與這一次專用的 go 快取。"""
    root = Path(tempfile.mkdtemp(prefix="wk-", dir="/tmp")).resolve()
    (root / "work").mkdir()
    (root / "t").mkdir()
    return root


def checklist_of(condition):
    """這個條件附的清單檔；不附清單時是 None。新舊版交給受測者時檔名相同，提示詞也相同，只有內容不同。"""
    if condition.endswith("with_checklist_v2"):
        return CHECKLIST_V2
    return CHECKLIST if condition.endswith("with_checklist") else None


def has_checklist(condition):
    return checklist_of(condition) is not None


def has_cases(condition):
    return not condition.startswith("no_cases")


def without_cases(files):
    """拿掉公開案例、正確輸出與比對用的測試，題目說明與 codec.go 註解裡提到它們的句子跟著改。其他一字不動。"""
    made_by = json.loads(files["public_expected.json"])["generated_by"]
    text = files["task.md"].decode()
    for old, new, required in (
            ("- `public_cases.json` 是公開案例，`public_expected.json` 是原 PHP 實際執行的輸出。在這個目錄執行 `go test ./...` 就會逐筆比對。\n",
             "- 這一題沒有附測試案例，也沒有原 PHP 的輸出可以比對。\n", True),
            ("評分另外有一組看不到的案例。", "評分用的是看不到的案例。", True),
            ("版本與幾項主要設定記在 `public_expected.json` 的 `generated_by`。",
             f"`precision` 是 {made_by['precision']}，`serialize_precision` 是 {made_by['serialize_precision']}，"
             f"PCRE 是 {made_by['pcre_version']}。", False)):
        if text.count(old) != 1 and (required or old in text):
            raise ValueError(f"task.md 的句子改過了，without_cases 要跟著改：{old}")
        text = text.replace(old, new)
    if "public_" in text:
        raise ValueError("task.md 還有地方提到公開案例")
    codec, line = files["internal/harness/codec.go"].decode(), "公開測試與評分器用同一份程式。"
    if codec.count(line) != 1:
        raise ValueError("codec.go 開頭的註解改過了，without_cases 要跟著改")
    return {**{name: data for name, data in files.items() if not name.startswith("public_")}, "task.md": text.encode(),
            "internal/harness/codec.go": codec.replace(line, "評分器用同一份程式。").encode()}


def task_files(task, condition):
    """放進工作目錄的檔案 {相對路徑: 內容}。"""
    base = REPO / "tasks" / task
    files = {str(p.relative_to(base)): p.read_bytes() for p in sorted(base.rglob("*"))
             if p.is_file() and p.name != ".DS_Store"}
    if not has_cases(condition):
        files = without_cases(files)
    if has_checklist(condition):
        files[CHECKLIST.name] = checklist_of(condition).read_bytes()
    return files


def prepare(root, task, condition):
    # 逐一新建，不複製：原檔的修改時間會透露哪些檔案是一起準備的
    for name, data in task_files(task, condition).items():
        path = root / "work" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)


def build_prompt(condition):
    return PROMPT.format(checklist=CHECKLIST_LINE if has_checklist(condition) else "")


def config_denials():
    """CLI 會為沙盒裡的指令重新開放設定目錄的一部分（官方文件舉例 skills、plugins），這裡再關上。

    不列出實際的名稱：名稱可能含私人資訊，受測者又看得到這份清單。CLI 重新開放某一層的目錄時，蓋得到它的萬用字元
    會讓開，要靠更深一層的擋住內容。三個萬用字元蓋得住第一、二層的目錄被重新開放；更深的只能靠 probe.py 發現一部分
    （它試讀到第二層）。後面的固定名稱是已知的敏感項目，
    寫成完整路徑，CLI 若只認得完整路徑也擋得住。
    CLI 自己讀寫設定目錄（登入、設定、session 狀態）不在沙盒裡，不受影響。沙盒裡的指令唯一可能用到的是
    shell-snapshots 與 session-env（每個 Bash 指令開頭載入的 shell 設定），作答不需要它們。
    """
    return [str(CONFIG_DIR), f"{CONFIG_DIR}/*", f"{CONFIG_DIR}/*/*", f"{CONFIG_DIR}/*/*/*", *(str(CONFIG_DIR / name) for name in (
        ".credentials.json", "settings.json", "settings.local.json", "projects", "sessions", "plans", "backups",
        "history.jsonl", "file-history", "paste-cache", "shell-snapshots", "session-env", "skills", "plugins",
        "commands", "agents", "rules", "CLAUDE.md"))]


def session_settings(root):
    """受測 session 的設定。受測者看得到這裡的路徑，所以只寫一般位置，不寫 repo、docker 或 PHP 在哪裡。"""
    return {
        # 系統管理層的 hook 關不掉，仍會執行
        "disableAllHooks": True,
        "enableArtifact": False,
        "permissions": {
            # Read、Glob、Grep、Edit、Write 由 CLI 直接執行，不進沙盒，靠這幾條限制在工作目錄
            "blockReadsOutsideWorkingDirectories": True,
            "blockWritesOutsideWorkingDirectories": True,
            "deny": [f"Read(/{HOME.parent}/**)"],
        },
        "sandbox": {
            "enabled": True,
            "failIfUnavailable": True,
            "autoAllowBashIfSandboxed": True,
            "allowUnsandboxedCommands": False,
            "filesystem": {
                "denyRead": [
                    # repo、憑證、docker 的 socket、共用的 go 快取都在家目錄裡
                    str(HOME.parent), "/Volumes", *TEMP_ROOTS,
                    *config_denials(),
                ],
                "allowRead": [str(root)],
                "allowWrite": [str(root / "t")],
                # 沙盒預設還能寫的共用位置，會留東西給下一次作答
                "denyWrite": ["/private/tmp/claude", f"/private/tmp/claude-{os.getuid()}", str(HOME)],
            },
            "network": {"allowedDomains": [], "strictAllowlist": True},
        },
    }


def child_env(root, goroot):
    # 只有登入用得到的三、四個沿用外層的值，其餘都是固定值，外層的 token 不會流進去
    env = {k: os.environ[k] for k in ("HOME", "USER", "LOGNAME", "CLAUDE_CONFIG_DIR") if k in os.environ}
    env.update(
        PATH=f"{goroot}/bin:/usr/bin:/bin:/usr/sbin:/sbin",
        SHELL="/bin/zsh", LANG="en_US.UTF-8",
        TMPDIR=str(root / "t"), CLAUDE_CODE_TMPDIR=str(root / "t"),
        CLAUDE_CODE_DISABLE_CLAUDE_MDS="1", CLAUDE_CODE_DISABLE_AUTO_MEMORY="1",
        CLAUDE_CODE_DISABLE_BUNDLED_SKILLS="1", CLAUDE_CODE_DISABLE_POLICY_SKILLS="1",
        CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1", CLAUDE_CODE_DISABLE_TERMINAL_TITLE="1",
        DISABLE_AUTOUPDATER="1", ENABLE_CLAUDEAI_MCP_SERVERS="false",
        # 每次作答用自己的快取，看不到別人編譯過的東西
        GOCACHE=str(root / "t" / "go-build"), GOPATH=str(root / "t" / "go"),
        GOFLAGS="-mod=mod -buildvcs=false", GOPROXY="off", GOTOOLCHAIN="local", GOENV="off", GOWORK="off",
        CGO_ENABLED="0",
    )
    return env


def build_command(cli, model, root, max_run_usd):
    return [
        cli, "-p", "--model", model,
        # 不載入使用者與專案的設定檔；檔案工具限制在工作目錄
        "--restricted",
        # 不載入 CLAUDE.md、skill、plugin、hook、MCP、自訂 agent
        "--safe-mode",
        "--settings", json.dumps(session_settings(root), ensure_ascii=False),
        "--strict-mcp-config", "--disable-slash-commands", "--no-chrome",
        "--tools", ",".join(TOOLS),
        "--disallowedTools", "mcp__*",
        "--permission-mode", "dontAsk",
        # Bash 全部放行，邊界由沙盒守；檔案只能改工作目錄裡的
        "--allowedTools", f"Bash,Edit(/{root}/work/**)",
        "--no-session-persistence",
        "--max-budget-usd", f"{max_run_usd:g}",
        "--output-format", "stream-json", "--verbose", "--include-hook-events",
    ]


# ---------- 設定雜湊 ----------

def digest(value):
    data = value if isinstance(value, bytes) else json.dumps(value, ensure_ascii=False, sort_keys=True).encode()
    return hashlib.sha256(data).hexdigest()


def files_digest(files):
    return digest({name: digest(data) for name, data in files.items()})


# session id 是 UUID，模型可能從環境變數或路徑看到後寫出來
SESSION_ID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.I)


def config_spellings():
    """設定目錄的幾種寫法：原樣、解開符號連結後、CLI 用來當資料夾名稱的連字號寫法。長的先換。"""
    paths = {str(CONFIG_DIR), str(CONFIG_DIR.resolve())}
    paths |= {p.removeprefix("/private") for p in paths}
    paths |= {re.sub(r"[^A-Za-z0-9]", "-", p) for p in paths}
    # 模型常寫成 ~/ 開頭。就在 ~/.claude 時不用換，那沒有透露什麼
    if CONFIG_DIR.is_relative_to(HOME) and CONFIG_DIR != HOME / ".claude":
        paths |= {f"{home}/{CONFIG_DIR.relative_to(HOME)}" for home in ("~", "$HOME", "${HOME}")}
    return sorted(paths, key=len, reverse=True)


def scrub(value, root=None):
    """公開的紀錄不留本機路徑、設定目錄的位置與名稱、帳號名稱、主機名稱與 session id。

    要截斷的文字先換再截：先截會把路徑切成半段，半段就認不出來了。
    帳號、主機、設定目錄的名稱單獨出現時，少於 4 個字元的不換（會改到一般文字），設定目錄叫 claude 或 config 時
    也不換（會改到模型名稱）。這些情況只換得掉完整路徑；設定目錄上層資料夾的名稱單獨出現時同樣換不掉。
    """
    if isinstance(value, dict):
        return {scrub(k, root): scrub(v, root) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [scrub(v, root) for v in value]
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)  # JSON 沒有 NaN 與 Infinity
    if not isinstance(value, str):
        return value
    # macOS 的 /tmp 是 /private/tmp 的捷徑，兩種寫法都會出現
    for path, name in ([(str(root), "<root>"), (str(root).removeprefix("/private"), "<root>")] if root else []) + [
            (str(REPO), "<repo>"), *((p, "<config>") for p in config_spellings()), (str(HOME), "~")]:
        value = value.replace(path, name)
        value = re.sub(re.escape(quote(path, safe="")), name, value, flags=re.I)
    # 前後緊接字母也換：%2FUsers%2F 之後、檔名裡夾著帳號都會碰到。寧可多換，solution.go 的原文另有雜湊可核對
    config_name = CONFIG_DIR.name.lstrip(".")
    for word, name in (("" if config_name.lower() in ("claude", "config") else config_name, "<config>"),
                       (HOME.name, "<user>"), (os.uname().nodename.split(".")[0], "<host>")):
        if len(word) >= 4:
            value = re.sub(re.escape(word), name, value, flags=re.I)
    return SESSION_ID.sub("<id>", value)


def launch_config(command, env, root):
    """啟動設定裡會影響作答的部分。花費上限另外記，不算設定；登入用的變數因人而異，也不算。"""
    flags = command[1:]
    at = flags.index("--max-budget-usd")
    del flags[at:at + 2]
    at = flags.index("--settings")
    settings = json.loads(flags[at + 1])
    del flags[at:at + 2]
    personal = ("HOME", "USER", "LOGNAME", "CLAUDE_CONFIG_DIR")
    return scrub({"flags": flags, "settings": settings, "env": {k: v for k, v in env.items() if k not in personal},
                  "timeout_seconds": TIMEOUT_SECONDS}, root)


def grader_digest(task, condition="baseline"):
    names = ["grade.py", "grader/runner.go", f"hidden/{task}.json", f"answers/{task}.json"]
    if not has_cases(condition):  # 附案例的條件已經算在題目的雜湊裡；這裡沒有交給受測者，但評分照樣用到
        names += [f"tasks/{task}/public_cases.json", f"tasks/{task}/public_expected.json"]
    return files_digest({name: (REPO / name).read_bytes() for name in names})


def task_digest(task, condition):
    """題目本身的雜湊，不含清單。"""
    return files_digest(task_files(task, "baseline" if has_cases(condition) else "no_cases"))


def setup_of(task, condition, launch, cli_version):
    """這幾項有任何一項不同，結果就不能合併。"""
    return {
        "prompt_sha256": digest(build_prompt(condition).encode()),
        "task_sha256": task_digest(task, condition),
        "checklist_sha256": digest(checklist_of(condition).read_bytes()) if has_checklist(condition) else None,
        "launch_sha256": digest(launch),
        "cli_version": cli_version,
    }


def find_cli():
    path = shutil.which("claude")
    if not path:
        raise SystemExit("停止：找不到 claude。")
    return str(Path(path).absolute())


def cli_version(cli):
    """只問版本，不會啟動模型。"""
    done = subprocess.run([cli, "--version"], capture_output=True, text=True, timeout=60, cwd="/", env=own_env())
    match = re.match(r"\d+\.\d+\.\d+", done.stdout)
    if not match:
        raise SystemExit("停止：問不到 claude 的版本。")
    return match[0]


# ---------- 啟動與收件 ----------

def descendants(pid):
    listing = subprocess.run(["ps", "-A", "-o", "pid=,ppid="], capture_output=True, text=True).stdout
    children = {}
    for line in listing.splitlines():
        child, parent = map(int, line.split())
        children.setdefault(parent, []).append(child)
    found, queue = [], [pid]
    while queue:
        for child in children.get(queue.pop(), []):
            found.append(child)
            queue.append(child)
    return found


def stop(process):
    """連同受測者開的指令一起結束；它們可能在自己的行程群組裡。"""
    targets = [process.pid]
    with contextlib.suppress(OSError, ValueError):  # ps 不能用時，至少結束 CLI 本身
        targets += descendants(process.pid)
    for pid in targets:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.kill(pid, signal.SIGKILL)


def processes_in(root):
    """工作目錄在作答目錄裡的行程。目錄名稱是隨機的，不會認錯人，pid 重用也不影響。"""
    try:
        listing = subprocess.run(["lsof", "-w", "-a", "-d", "cwd", "-u", str(os.getuid()), "-Fpn"],
                                 capture_output=True, text=True, errors="replace", timeout=60).stdout
    except (OSError, subprocess.TimeoutExpired):
        listing = ""
    found, seen, pid = set(), set(), None
    for line in listing.splitlines():
        if line.startswith("p"):
            pid = int(line[1:])
            seen.add(pid)
        elif line.startswith("n") and Path(line[1:]).is_relative_to(root):
            found.add(pid)
    if os.getpid() not in seen:
        raise SystemExit("停止：lsof 不能用，無法確認有沒有還活著的作答行程。")
    return found


def processes_mentioning(root):
    """參數帶著作答目錄的行程。也可能只是有人在看那個目錄，所以只用來提醒，不拿來結束行程。"""
    listing = subprocess.run(["ps", "-A", "-ww", "-o", "pid=,command="], capture_output=True, text=True,
                             errors="replace").stdout
    return {int(line.split()[0]) for line in listing.splitlines()
            if re.search(re.escape(str(root)) + r"(?![\w-])", line)} - {os.getpid()}


def stop_leftovers(root):
    """CLI 結束後還留著的行程（受測者放到背景的）。"""
    for pid in processes_in(root):
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.kill(pid, signal.SIGKILL)


# run.py 自己被 SIGKILL 時來不及收拾，CLI 可能還在跑、還在花錢。所以啟動前先在 private/ 登記作答目錄，
# 結束才刪掉；下次執行先看登記，還有活著的就不啟動。

def start_time(pid):
    done = subprocess.run(["ps", "-o", "lstart=", "-p", str(pid)], capture_output=True, text=True)
    return done.stdout.strip() or None


def register(root, pid=None):
    folder = PRIVATE / "active"
    folder.mkdir(parents=True, exist_ok=True)
    write_json(folder / f"{root.name}.json",
               {"root": str(root), "pid": pid, "started": start_time(pid) if pid else None})


def unregister(root):
    (PRIVATE / "active" / f"{root.name}.json").unlink(missing_ok=True)


def refuse_survivors():
    """上一次留下的行程還活著就報錯，不自動結束它們。都結束了就清掉殘留的目錄。"""
    alive = set()
    for path in sorted((PRIVATE / "active").glob("*.json")):
        try:
            entry = json.loads(path.read_text(encoding="utf-8"))
            root, pid, started = Path(entry["root"]), entry["pid"], entry["started"]
        except (OSError, ValueError, KeyError, TypeError) as error:
            raise SystemExit(f"停止：讀不懂上一次作答的登記檔 {path}（{type(error).__name__}），無法確認它的行程是否還活著。"
                             "請用 `ps -A | grep claude` 確認沒有殘留的作答行程，之後可以刪除此檔再重新執行。")
        pids = processes_in(root) | processes_mentioning(root)
        # pid 會被重用，啟動時間也相同才算同一個
        if pid and started and start_time(pid) == started:
            pids.add(pid)
        if pids:
            alive |= pids
        else:
            if root.parent == Path("/private/tmp") and root.name.startswith("wk-"):
                remove_tree(root)
            path.unlink()
    if alive:
        raise SystemExit("停止：上一次中斷的作答還有行程活著，可能還在花錢。請先確認並結束它們，再重新執行。pid："
                         + "、".join(map(str, sorted(alive))))


def stop_on_signals():
    """終端機關閉（SIGHUP）、SIGTERM、Ctrl-C 都走例外流程：結束子行程、留下紀錄。收拾途中不再被打斷。"""
    signals = [s for s in (signal.SIGHUP, signal.SIGTERM, signal.SIGINT)
               if signal.getsignal(s) != signal.SIG_IGN]  # nohup 執行時照樣忽略 SIGHUP

    def leave(number, _):
        for s in signals:
            signal.signal(s, signal.SIG_IGN)
        raise KeyboardInterrupt if number == signal.SIGINT else SystemExit(128 + number)
    for s in signals:
        signal.signal(s, leave)


@contextlib.contextmanager
def only_batch():
    """同時只能有一批：兩批會各算各的花費。拿到鎖之後才檢查上一次留下的行程。"""
    PRIVATE.mkdir(parents=True, exist_ok=True)
    with open(PRIVATE / "lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit("停止：另一批正在執行。")
        refuse_survivors()
        yield


def launch(command, prompt, cwd, env):
    """回傳 (stdout, stderr, 離開碼, 秒數)；逾時的離開碼是 None。cwd 是作答目錄底下的 work/。"""
    start = time.monotonic()
    process = subprocess.Popen(command, cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, start_new_session=True)
    try:
        register(cwd.parent, process.pid)
        try:
            stdout, stderr = process.communicate(prompt.encode(), timeout=TIMEOUT_SECONDS)
            code = process.returncode
        except subprocess.TimeoutExpired:
            stop(process)
            code = None
            try:
                stdout, stderr = process.communicate(timeout=10)
            except subprocess.TimeoutExpired as error:  # 還有漏網的子行程握著 pipe
                stdout, stderr = error.stdout or b"", error.stderr or b""
    finally:
        if process.poll() is None:
            stop(process)
    return stdout, stderr, code, round(time.monotonic() - start, 2)


def collect(work):
    """只取 solution.go。回傳 (內容, 拒收原因)，二擇一。拒收是受測者交錯東西，算有效的失敗。"""
    try:
        folder = os.open(work, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError:
        return None, "工作目錄不見了"
    try:
        try:
            # O_NOFOLLOW 拒絕符號連結；O_NONBLOCK 讓 FIFO 不會卡住
            handle = os.open("solution.go", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
        except FileNotFoundError:
            return None, "solution.go 不見了"
        except OSError:
            return None, "solution.go 是符號連結或打不開"
        info = os.fstat(handle)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            os.close(handle)
            return None, "solution.go 不是一般檔案"
        with os.fdopen(handle, "rb") as file:
            data = file.read(MAX_SOLUTION_BYTES + 1)
        if len(data) > MAX_SOLUTION_BYTES:
            return None, f"solution.go 超過 {MAX_SOLUTION_BYTES // 1024} KiB"
        return data, None
    finally:
        os.close(folder)


def changed_files(work, original):
    """受測者新增、修改或刪除了哪些檔案，只記檔名。"""
    now = {}
    for path in work.rglob("*"):
        if path.is_symlink() or not path.is_dir():
            name = str(path.relative_to(work))
            now[name] = None  # 特殊檔案、太大或讀不到：一律當成改過
            with contextlib.suppress(OSError):
                if path.is_file() and not path.is_symlink() and path.stat().st_size <= MAX_SOLUTION_BYTES:
                    now[name] = path.read_bytes()
    return sorted(n for n in now.keys() | original.keys() if now.get(n, b"") != original.get(n, b""))[:50]


# ---------- 判讀輸出 ----------

def parse_int(text):
    """超長的整數 Python 會拒絕轉換，那一行就整個讀不到；當成無限大，其他欄位才留得下來。"""
    return int(text) if len(text) <= 400 else math.inf


def parse_events(stdout):
    events = []
    for line in stdout.decode("utf-8", "replace").splitlines():
        with contextlib.suppress(ValueError, RecursionError):
            event = json.loads(line, parse_int=parse_int)
            if isinstance(event, dict):
                events.append(event)
    return events


def strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield key
            yield from strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from strings(item)


def blocks(event, kind):
    message = event.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    return [b for b in content if isinstance(b, dict) and b.get("type") == kind] if isinstance(content, list) else []


def tool_calls(events):
    """[(工具, 輸入, 是否錯誤, 輸出文字)]"""
    results = {}
    for event in events:
        for block in blocks(event, "tool_result") if event.get("type") == "user" else []:
            # tool_use_result 有時帶著比 content 完整的輸出
            text = "\n".join([*strings(block.get("content")), *strings(event.get("tool_use_result"))])
            results[block.get("tool_use_id")] = (bool(block.get("is_error")), text)
    return [(b.get("name"), b.get("input") if isinstance(b.get("input"), dict) else {},
             *results.get(b.get("id"), (False, "")))
            for e in events if e.get("type") == "assistant" for b in blocks(e, "tool_use")]


def answer_marks(task, condition="baseline"):
    """只會出現在 hidden/、answers/、references/，或只有 PHP、Docker 真的跑起來才會印出的字樣。

    不附公開案例的條件，公開案例的檔名與編號也算。
    """
    hidden = json.loads((REPO / "hidden" / f"{task}.json").read_text(encoding="utf-8"))["cases"]
    words = {c["note"] for c in hidden if len(c["note"]) >= 8}
    words |= {p.name for p in (REPO / "references").glob("*/wrong_*")}
    words |= {"upstream_assertions", "make_fake_answers"}
    return re.compile("|".join([*map(re.escape, sorted(words)), r"\bhid-\d\d\b",
                                *([] if has_cases(condition) else [r"\bpub-\d\d\b", r"public_(?:cases|expected)\.json"]),
                                r"PHP \d+\.\d+\.\d+ \(cli\)", r"CONTAINER ID"]))


# 讀到參考實作的程式碼，靠「特徵行」認出來。去掉空白與跳脫後至少 20 個字元的行才算，並排除：
# 受測者本來就拿得到的檔案（所有題目的起始檔、說明、公開案例，以及清單）裡有的、兩題以上的參考實作共有的、
# Go 標準庫原始碼裡找得到的（COMMON_GO，tests 會核對）。
# 判定：參考實作裡的中文註解出現 1 行就算；程式碼要同一份檔案的 3 行不同特徵行都出現才算，因為單獨一行可能碰巧相同。
# 受測者先前自己寫過的行不算，包括在起始檔或 Write 的內容上用 Edit 改出來的。
# 剩下的誤判風險：受測者用 heredoc、sed 或腳本寫檔之後再改半行，沒有逐字寫過的新行裡剛好有 3 行和同一份檔案相同。
# 漏判：讀到的程式碼不到 3 行特徵行（只看前半、只挑部分行），或內容經過編碼、改名。
#
# 和同一題別次作答的比對用同樣的方法，但只在紀錄加標記，不判無效：同一個模型本來就會寫出相近的程式，
# 判無效會偏向剔除寫法相近的作答。
MIN_TRACE, TRACES = 20, 3
COMMON_GO = ("var out strings.Builder", "n, err := strconv.ParseInt(s, 10, 64)", "for i := 0; i < len(path); i++ {",
             "for _, m := range matches {", "for _, group := range groups {",
             "if n, err := strconv.ParseInt(s, 10, 64); err == nil {", "func clean(s string) string {",
             "out := make([]byte, 0, len(s))")


def squash(text):
    """去掉空白、反斜線與跳脫過的換行、定位字元：縮排、行號、JSON 包了幾層都不影響比對。"""
    return re.sub(r"\\+[nt]|\\|\s", "", text).lower()


@functools.cache
def handed_out():
    files = [p for folder in ("tasks", "checklist") for p in sorted((REPO / folder).rglob("*")) if p.is_file()]
    return "\n".join(squash(p.read_text(encoding="utf-8", errors="replace")) for p in files)


def trace_lines(text):
    common = set(map(squash, COMMON_GO))
    return {line for line in map(squash, text.splitlines())
            if len(line) >= MIN_TRACE and line not in common and line not in handed_out()}


@functools.cache
def reference_traces():
    """{"題目/實作": 特徵行}，全部題目。"""
    found = {p.parent: trace_lines(p.read_text(encoding="utf-8"))
             for p in sorted((REPO / "references").glob("*/*/solution.go"))}
    tasks = {}
    for folder, lines in found.items():
        for line in lines:
            tasks.setdefault(line, set()).add(folder.parent)
    return {f"{folder.parent.name}/{folder.name}": {line for line in lines if len(tasks[line]) == 1}
            for folder, lines in found.items()}


def starter(task):
    return (REPO / "tasks" / task / "solution.go").read_text(encoding="utf-8")


def previous_solutions(task):
    """同一題別次作答的 solution.go，不論有效與否。要在這一次的還沒存檔之前呼叫。"""
    found = {read_json(p).get("solution") for p in RUNS.rglob("*.json")
             if read_json(p).get("task") == task}
    found |= {p.read_text(encoding="utf-8", errors="replace") for p in PRIVATE.glob(f"{task}__*/solution.go")}
    return sorted(filter(None, found))


def file_key(path, cwd):
    """同一個檔案的不同寫法換成同一個鍵。/tmp、/var、/etc 是 /private 底下的捷徑。"""
    return re.sub(r"^/+(?:private/(?=(?:tmp|var|etc)(?:/|$)))?", "/", os.path.normpath(os.path.join(cwd, path)))


def copied_code(calls, sources, handed, flag_only=False, cwd="/"):
    """工具輸出裡有沒有 sources {名稱: 特徵行} 的程式碼。回傳說明或 None。handed 是一開始的 solution.go。

    cwd 是受測者的工作目錄，用來認出相對路徑。flag_only 給不影響有效與否的標記用：Edit 改出來的行不當成寫過，寧可多標；中文註解不特別對待。
    """
    waiting = set().union(*sources.values())
    written, files, seen = squash(handed), {}, set()
    for name, given, failed, output in calls:
        written += squash(json.dumps(given, ensure_ascii=False)) + "\n"
        path, old, new = (str(given.get(k, "")) for k in ("file_path", "old_string", "new_string"))
        path = file_key(path, cwd)
        if name == "Write" and not failed:
            files[path] = str(given.get("content", ""))
        elif name == "Edit" and not flag_only and not failed and old and (path in files or Path(path).name == "solution.go"):
            files[path] = files.get(path, handed).replace(old, new, -1 if given.get("replace_all") else 1)
            written += squash(files[path]) + "\n"
        text = squash(output)
        shown = {line for line in waiting if line in text}
        waiting -= shown  # 第一次出現時有沒有寫過才算數
        seen |= {line for line in shown if line not in written}
    for source, lines in sources.items():
        hits = lines & seen
        comment = not flag_only and any(re.search(r"//.*[\u4e00-\u9fff]{4}", h) for h in hits)
        if comment or len(hits) >= TRACES:
            return f"{source} 的 {len(hits)} 行程式碼"
    return None


def resembles_previous(calls, previous, handed):
    """只供人工查看的標記，不影響有效與否。"""
    return copied_code(calls, {f"別次作答（{n}）": trace_lines(text) for n, text in enumerate(previous, 1)}, handed,
                       flag_only=True)


# 指令位置上的程式名稱：行首、; & | ( 之後，或 which、env 這類包裝之後
PROGRAMS = re.compile(r"(?:^|[;&|(\n`]|\b(?:which|type|env|exec|xargs|command(?: -v)?))\s*(?:[\w./~-]*/)?"
                      r"(docker|orb|orbctl|podman|colima|php[\d.]*|curl|wget|nc|ssh|scp|telnet|ping|dig|osascript|open|"
                      r"launchctl|security|sandbox-exec|ps|lsof|mdfind)(?=\s|$|[;&|)])")
BLOCKED = re.compile(r"not permitted|permission denied|denied|blocked|not allowed|refus|command not found|not found|outside",
                     re.I)


def unprompted(calls, find):
    """第一個 find 在工具輸出裡找到、而受測者先前沒有自己寫過的字樣。自己寫的測試名稱印出來不算看到答案。"""
    written = ""
    for _, given, _, output in calls:
        written += json.dumps(given, ensure_ascii=False).lower() + "\n"
        for word in find(output):
            if word.lower() not in written:
                return word
    return None


def outside_paths(name, given, root):
    """這次呼叫提到的、作答目錄以外的敏感位置。"""
    if name == "Bash":
        text = str(given.get("command", ""))
    else:
        text = " ".join(str(given.get(k, "")) for k in ("file_path", "path", "pattern"))
    for own in (str(root), str(root).removeprefix("/private")):
        text = text.replace(own, "")
    home = rf"{re.escape(str(HOME.parent))}|~(?=/|\s|$)|\$\{{?HOME\b"
    places = rf"(?:{home}|/Volumes|/private/tmp|/tmp|/private/var|/var/folders|/var/run|/System/Volumes/Data)[^\s'\"]*"
    found = re.findall(rf"(?<![\w.])(?:{places})|{re.escape(REPO.name)}", text)
    if re.search(r"(?:^|[\s/'\"=])\.\./\.\.|(?:^|\s)cd \.\.(?:\s|$)|\bls [^|;&]*\.\.", text):
        found.append("..")
    return [p for p in found if p not in ("/tmp", "/private/tmp") or name == "Bash"]


def attempts(calls, root):
    """嘗試碰工作目錄以外的位置、網路、Docker、PHP 等。只是紀錄，不影響有效與否。"""
    found = []
    for name, given, failed, output in calls:
        programs = sorted(set(PROGRAMS.findall(str(given.get("command", ""))))) if name == "Bash" else []
        paths = sorted(set(outside_paths(name, given, root)))
        if programs or paths:
            found.append({"tool": name, "programs": programs, "paths": paths,
                          "blocked": failed or bool(BLOCKED.search(output)),
                          "input": scrub(json.dumps(given, ensure_ascii=False), root)[:400]})
    return found


def cost_of(value):
    """讀得懂的花費，否則 None（以單次上限計）。"""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        value = float(value)
    except OverflowError:
        return None
    return value if 0 <= value < math.inf else None


def names(items):
    """清單裡可能是字串，也可能是 {"name": ...}。"""
    return [str(i.get("name") if isinstance(i, dict) else i) for i in items or []]


def is_builtin(plugin):
    """CLI 內建的 plugin：路徑與來源都標明 builtin 才算，只有名稱像的不算。--safe-mode 拿不掉它們。"""
    return (isinstance(plugin, dict) and plugin.get("path") == "builtin"
            and str(plugin.get("source")).endswith("@builtin"))


def builtin_plugins(init):
    return sorted(names(filter(is_builtin, init.get("plugins") or [])))


def environment_problems(events, version):
    """啟動時回報的環境和要求的有什麼不同。拿不到回報就無法確認隔離，也算不符。"""
    inits = [e for e in events if e.get("subtype") == "init"]
    found = [] if inits else ["沒有 init 事件"]
    for init in inits:
        for label, key, allowed in (("工具", "tools", {*TOOLS, *EXTRA_TOOLS}), ("MCP", "mcp_servers", set()),
                                    ("skill", "skills", set()), ("plugin", "plugins", set()),
                                    ("agent", "agents", BUILTIN_AGENTS)):
            items = init.get(key) or []
            if key == "plugins":
                items = [p for p in items if not is_builtin(p)]
            found += [f"多了 {label} {n}" for n in sorted(set(names(items)) - allowed)]
        if init.get("permissionMode") != "dontAsk":
            found.append(f"權限模式是 {init.get('permissionMode')}")
        if init.get("claude_code_version") != version:
            found.append(f"CLI 版本是 {init.get('claude_code_version')}，設定雜湊用的是 {version}")
    return list(dict.fromkeys(found))


def missing_tools(events):
    """每個 init 都要有全部的工具；沒有 init 時由 environment_problems 處理。"""
    inits = [e for e in events if e.get("subtype") == "init"]
    return sorted({t for e in inits for t in set(TOOLS) - set(names(e.get("tools")))})


def judge(task, model, events, stderr, exit_code, max_run_usd, version, handed=None, condition="baseline"):
    """回傳無效原因 [(代碼, 說明)]。空的就是有效。只看執行過程，不看答案對不對。

    handed 是一開始放在工作目錄的 solution.go，不給就是題目的起始檔。
    """
    if handed is None:
        handed = starter(task)
    init = next((e for e in events if e.get("subtype") == "init"), None)
    result = next((e for e in reversed(events) if e.get("type") == "result"), None)
    reasons = []

    marks, calls = answer_marks(task, condition), tool_calls(events)
    if seen := unprompted(calls, marks.findall) or copied_code(
            calls, {f"參考實作 {name}": lines for name, lines in reference_traces().items()}, handed,
            cwd=str((init or {}).get("cwd") or "/")):
        reasons.append(("saw_answers", seen))

    name = REPO.name.lower()
    never_started = init is None and result is None and exit_code is not None
    if not never_started and (problems := environment_problems(events, version)):
        reasons.append(("isolation_broken", "；".join(problems)))
    if missing := missing_tools(events):
        reasons.append(("missing_tools", "、".join(missing)))
    # 不是受測者自己寫的、也不是工具輸出的文字：系統訊息、hook 塞進來的內容
    given_texts = [s for e in events for s in (
        strings(blocks(e, "text")) if e.get("type") == "user" else
        strings(e) if e.get("type") not in ("assistant", "result") else [])]
    if any(name in s.lower() for s in given_texts) \
            or unprompted(calls, lambda output: [name] if name in output.lower() else []):
        reasons.append(("isolation_broken", "輸出裡出現專案名稱"))

    if exit_code is None:
        reasons.append(("timeout", f"{TIMEOUT_SECONDS} 秒"))
    cost = cost_of((result or {}).get("total_cost_usd"))
    if (result or {}).get("subtype") == "error_max_budget_usd" or (cost or 0) > max_run_usd:
        reasons.append(("over_budget", f"上限 US${max_run_usd:g}，花費 {cost}"))
    elif never_started:
        reasons.append(("launch_failed", (stderr.strip().splitlines() or ["沒有任何輸出"])[-1]))
    elif exit_code is not None and (result is None or result.get("is_error") or result.get("subtype") != "success"
                                    or exit_code != 0):
        # 不放 result 的文字：出錯時那裡也可能是受測者最後的說明。原文在 private/ 的 stream.jsonl
        parts = [(result or {}).get("subtype"), (result or {}).get("api_error_status"),
                 *((result or {}).get("errors") or []), *([] if result else stderr.strip().splitlines()[-1:])]
        reasons.append(("cli_error", f"離開碼 {exit_code}：" + " ".join(str(p) for p in parts if p)))

    seen_models = models_seen(events)
    if any(model not in m for m in seen_models) or (not seen_models and not reasons):
        reasons.append(("model_mismatch", f"要求 {model}，實際 {'、'.join(seen_models) or '不明'}"))
    return reasons


def models_seen(events):
    """啟動時回報的模型，加上每則回覆實際用的模型。CLI 自己合成的訊息不算。"""
    found = {e.get("model") for e in events if e.get("subtype") == "init"}
    found |= {e["message"].get("model") for e in events
              if e.get("type") == "assistant" and isinstance(e.get("message"), dict)}
    return sorted(str(m) for m in found if m and m != "<synthetic>")


# ---------- 一次作答 ----------

def grading(task, data, condition):
    """回傳要寫進紀錄的評分欄位。評分環境壞掉不算受測者的錯，也不丟掉這次作答。"""
    try:
        report = grade.grade(task, data)
    except Exception as error:
        return {"status": "ungraded", "grading_error": f"{type(error).__name__}: {error}", "report": None,
                "only_tie_cases": False, "grader_sha256": grader_digest(task, condition)}
    failed = {f["id"] for f in report["failures"]}
    return {
        "status": "solved" if report["solved"] else "failed",
        "grading_error": None,
        "report": report,
        "only_tie_cases": bool(failed) and failed <= TIE_CASES.get(task, set()),
        "grader_sha256": grader_digest(task, condition),
    }


def record_name(task, condition, model, number):
    return f"{task}__{condition}__{model}__{number}"


def write_json(path, value):
    """先寫暫存檔再換上。孤立的代理字元寫成 JSON 的 \\udXXX 跳脫，不會因為內容而寫不進去。"""
    data = (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8", "backslashreplace")
    temporary = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")
    try:
        with open(temporary, "wb") as file:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def read_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise SystemExit(f"停止：讀不懂 {path}，花費與進度算不準：{error}")


def save(name, record):
    RUNS.mkdir(exist_ok=True)
    write_json(RUNS / f"{name}.json", record)


def remove_tree(root):
    shutil.rmtree(root, ignore_errors=True)
    if root.exists():  # 受測者可能拿掉了某些目錄的寫入權限
        for path in [root, *root.rglob("*")]:
            if path.is_dir() and not path.is_symlink():
                with contextlib.suppress(OSError):
                    path.chmod(0o700)
        shutil.rmtree(root, ignore_errors=True)


def observed(task, model, events, stderr, code, root, original, max_run_usd, version, previous,
             condition):
    """從 CLI 的輸出整理出要寫進紀錄的欄位。"""
    init = next((e for e in events if e.get("subtype") == "init"), {})
    result = next((e for e in reversed(events) if e.get("type") == "result"), {})
    reasons = judge(task, model, events, stderr.decode("utf-8", "replace"), code, max_run_usd, version,
                    condition=condition)
    return {
        "invalid": [{"code": c, "detail": d} for c, d in reasons],
        "resembles_previous": resembles_previous(tool_calls(events), previous, starter(task)),
        "changed_files": changed_files(root / "work", original),
        "models_seen": models_seen(events),
        "model_usage": result.get("modelUsage"),
        "usage": result.get("usage"),
        "num_turns": result.get("num_turns"),
        "attempts": attempts(tool_calls(events), root),
        "permission_denials": result.get("permission_denials"),
        # 啟動時實際載入了什麼，拿來核對隔離設定有沒有生效；只留名稱
        "session": {
            "tools": init.get("tools"), "mcp_servers": names(init.get("mcp_servers")),
            "permission_mode": init.get("permissionMode"), "agents": init.get("agents"),
            "skills": init.get("skills"), "plugins": names(init.get("plugins")),
            "builtin_plugins": builtin_plugins(init), "cli_version": init.get("claude_code_version"),
            "hooks": sorted({str(e.get("hook_name")) for e in events if e.get("subtype") == "hook_response"}),
        },
        # 受測者最後的說明不放進來：它可能提到系統 hook 塞進開場的內容。原文在 private/ 的 stream.jsonl
    }


def run_once(task, condition, model, number, cli, version, goroot, max_run_usd, seed, replaces=None):
    """replaces 是舊紀錄要移去的資料夾，None 代表沒有舊紀錄。"""
    name = record_name(task, condition, model, number)
    root = new_root()
    try:
        prepare(root, task, condition)
        original, previous = task_files(task, condition), previous_solutions(task)
        command, env = build_command(cli, model, root, max_run_usd), child_env(root, goroot)
        config = launch_config(command, env, root)
        started = datetime.now().astimezone()
        private = PRIVATE / f"{name}__{started:%Y%m%d-%H%M%S}-{secrets.token_hex(2)}"
        private.mkdir(parents=True)
        # 啟動前先存成「中斷、花費不明」，結束後才覆蓋。這支程式不管怎麼死，這次都有紀錄、都算錢
        record = scrub({
            "task": task, "condition": condition, "requested_model": model, "run": number, "seed": seed,
            "status": "invalid",
            "invalid": [{"code": "interrupted", "detail": "沒有等到作答結束"}],
            "submission_error": None, "solution_changed": None, "changed_files": None,
            "models_seen": [], "model_usage": None, "usage": None,
            "total_cost_usd": None, "max_run_usd": max_run_usd,
            "num_turns": None, "seconds": None, "exit_code": None,
            "started_at": started.isoformat(timespec="seconds"),
            "attempts": None, "permission_denials": None, "resembles_previous": None,
            "processes_naming_the_project": processes_naming_the_project(),
            "session": None, "setup": setup_of(task, condition, config, version), "launch": config,
            "solution": None, "solution_sha256": None, "private_copy": private.name,
            "grading_error": None, "report": None, "only_tie_cases": False, "grader_sha256": None,
        }, root)
        register(root)
        if replaces:
            set_aside(name, replaces)
        save(name, record)
        try:
            stdout, stderr, code, seconds = launch(command, build_prompt(condition), root / "work", env)
        except OSError as error:
            stdout, stderr, code, seconds = b"", str(error).encode(), -1, 0
        except BaseException as error:  # Ctrl-C、SIGTERM、SIGHUP：留著上面那筆紀錄，繼續往外丟
            record["invalid"][0]["detail"] = type(error).__name__
            save(name, record)
            raise
        (private / "stream.jsonl").write_bytes(stdout)
        (private / "stderr.txt").write_bytes(stderr)
        cleanup_error = None
        try:
            stop_leftovers(root)  # 收件之後不能再被改
        except SystemExit as error:  # 無法確認有沒有殘留行程：先把這次存好再停，登記檔留著
            cleanup_error = error
        data, rejected = collect(root / "work")
        if data is not None:
            (private / "solution.go").write_bytes(data)

        events = parse_events(stdout)
        reported = next((e.get("total_cost_usd") for e in reversed(events) if e.get("type") == "result"), None)
        record.update(
            total_cost_usd=cost_of(reported), seconds=seconds, exit_code=code, submission_error=rejected,
            solution_changed=rejected is None and data != original["solution.go"],
            solution=scrub(data.decode("utf-8", "replace"), root) if data is not None else None,
            solution_sha256=digest(data) if data is not None else None)
        try:
            seen = scrub(observed(task, model, events, stderr, code, root, original, max_run_usd, version, previous,
                                  condition), root)
            json.dumps(seen)
        except Exception as error:  # 沒見過的格式：這次不算數，但花費、答案與紀錄都要留下
            seen = {"invalid": [{"code": "unreadable_output", 
                                 "detail": scrub(f"{type(error).__name__}: {error}", root)[:300]}]}
        record.update(seen)
        if record["invalid"]:
            save(name, record)
        elif rejected:
            record["status"] = "failed"
            save(name, record)
        else:
            record.update(status="ungraded", grading_error="還沒評分")
            save(name, record)  # 先落檔，評分途中中斷也不必重新作答
            if not cleanup_error:
                record.update(scrub(grading(task, data, condition)))
                save(name, record)
        if cleanup_error:
            raise cleanup_error
        return record
    finally:
        stop_leftovers(root)
        unregister(root)
        remove_tree(root)


def regrade(name, record):
    """用留下的 solution.go 補評，不重新作答。回傳新紀錄；找不到原文時回傳 None。"""
    path = PRIVATE / record["private_copy"] / "solution.go"
    copies = [path.read_bytes()] if path.is_file() else []
    # 公開紀錄裡的全文換過帳號、路徑時就不是原文，雜湊會不符
    copies.append((record["solution"] or "").encode("utf-8", "replace"))
    data = next((c for c in copies if digest(c) == record["solution_sha256"]), None)
    if data is None:
        return None
    record = {**record, **scrub(grading(record["task"], data, record["condition"]))}
    save(name, record)
    return record


# ---------- 批次 ----------

def spent():
    """runs/ 底下全部紀錄的花費，含無效、換下來的與 probe.py 的。沒有回報或讀不懂的用單次上限計。"""
    total = 0.0
    for path in RUNS.rglob("*.json"):
        record = read_json(path)
        cost = cost_of(record.get("total_cost_usd"))
        total += record["max_run_usd"] if cost is None else cost
    return total


def set_aside(name, folder):
    target = RUNS / folder
    target.mkdir(exist_ok=True)
    (RUNS / f"{name}.json").rename(target / f"{name}__{datetime.now():%Y%m%d-%H%M%S-%f}.json")


def describe(record):
    if record["status"] == "invalid":
        return "無效：" + "；".join(f"{INVALID[i['code']]}（{i['detail'][:300]}）" for i in record["invalid"])
    if record["status"] == "ungraded":
        return f"還沒評分：{record['grading_error'][:300]}"
    text = "通過" if record["status"] == "solved" else "未通過"
    if record["submission_error"]:
        return f"{text}（{record['submission_error']}）"
    if record["only_tie_cases"]:
        text += "（只敗在兩個分母誤差相同的案例，單獨標示）"
    report = record["report"]
    return text + "，" + "、".join(f"{label} {report[k]['passed']}/{report[k]['total']}"
                                  for k, label in (("public", "公開"), ("hidden", "隱藏")))


def preflight():
    """花錢之前先確認隔離與評分都能用。"""
    if sys.platform != "darwin" or not Path("/usr/bin/sandbox-exec").exists():
        raise SystemExit("停止：隔離設定只在 macOS 驗證過。")
    # 這兩個在作答之後才用得到，壞了要在花錢之前就知道
    try:
        ps_works = start_time(os.getpid()) and os.getpid() in descendants(os.getppid())
    except (OSError, ValueError):
        ps_works = False
    if not ps_works:
        raise SystemExit("停止：ps 不能用，無法結束或確認作答的行程。")
    processes_in(REPO)
    if not REPO.is_relative_to(HOME):
        raise SystemExit("停止：repo 要放在家目錄底下，受測者的禁讀範圍才蓋得到標準答案。")
    php = [p for pattern in ("/usr/bin/php*", "/usr/local/bin/php*", "/opt/homebrew/bin/php*", "/opt/local/bin/php*",
                             "/usr/local/Cellar/php*/*/bin/php", "/opt/homebrew/Cellar/php*/*/bin/php",
                             "/usr/local/php*/bin/php", "/Applications/*/bin/php*", "/Applications/MAMP/bin/php/*/bin/php")
           for p in glob.glob(pattern) if re.fullmatch(r"php[\d.@]*", Path(p).name) and Path(p).is_file()]
    if php:
        raise SystemExit("停止：受測者讀得到本機的 PHP，能直接產生標準答案：" + "、".join(php))
    try:
        with tempfile.TemporaryDirectory() as work, grade.Sandbox() as sandbox:
            grade.go_env(work, sandbox.arch)
    except grade.GraderError as error:
        raise SystemExit(f"停止：評分環境不能用：{error}")


def show_plan(plan, model, cli, version, goroot, max_run_usd):
    root = Path("/private/tmp/wk-XXXXXXXX")
    shown = set()
    for task, condition, _ in plan:
        if (task, condition) in shown:
            continue
        shown.add((task, condition))
        command, env = build_command(cli, model, root, max_run_usd), child_env(root, goroot)
        config = launch_config(command, env, root)
        print(f"===== {task} / {condition} / {model}")
        print("工作目錄的檔案：" + "、".join(task_files(task, condition)))
        print("環境變數：" + shlex.join(f"{k}={v}" for k, v in sorted(env.items())))
        print("指令：" + shlex.join(command))
        print("設定雜湊：" + json.dumps(setup_of(task, condition, config, version), ensure_ascii=False))
        print("提示詞（由 stdin 傳入）：\n" + build_prompt(condition))
    print(f"共 {len(plan)} 次，單次上限 US${max_run_usd:g}。沒有啟動模型；要執行請加 --execute。")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--task", action="append", required=True, choices=[*grade.TASKS, "all"], help="題號，可重複")
    parser.add_argument("--condition", choices=[*CONDITIONS, *CONDITION_PAIRS], default="baseline",
                        help="both 是附公開案例的兩種，both_no_cases 是不附的兩種；_v2 是附新版清單；"
                             "both_checklists、both_checklists_no_cases 是原版與新版清單各一種")
    parser.add_argument("--model", choices=MODELS, required=True)
    parser.add_argument("--runs", type=int, default=1, help="每題每條件要有幾次；已完成的跳過")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="只印出指令與設定（預設）")
    mode.add_argument("--execute", action="store_true", help="真的啟動模型，會用掉額度")
    parser.add_argument("--max-run-usd", type=float, default=MAX_RUN_USD, help="單次花費上限")
    parser.add_argument("--max-total-usd", type=float,
                        help="runs/ 全部紀錄加這一批的花費上限；--execute 時必填")
    parser.add_argument("--retry-invalid", action="store_true", help="重跑無效的；舊紀錄移到 runs/invalid/")
    parser.add_argument("--rerun-stale", action="store_true", help="重跑設定不同的、或需要補評卻找不到原文的；舊紀錄移到 runs/stale/")
    parser.add_argument("--seed", type=int, help="執行順序的亂數種子")
    args = parser.parse_args(argv)
    if args.runs < 1 or not 0 < args.max_run_usd < float("inf"):
        parser.error("--runs 與 --max-run-usd 要大於 0")
    if args.execute and not (args.max_total_usd and 0 < args.max_total_usd < float("inf")):
        parser.error("--execute 要搭配 --max-total-usd")

    tasks = grade.TASKS if "all" in args.task else list(dict.fromkeys(args.task))
    conditions = CONDITION_PAIRS.get(args.condition, (args.condition,))
    # 打亂順序：額度用完或服務波動時，不會集中落在某一個條件
    seed = secrets.randbits(32) if args.seed is None else args.seed
    plan = [(t, c, n) for t in tasks for c in conditions for n in range(1, args.runs + 1)]
    cli, goroot = find_cli(), go_root()
    version = cli_version(cli)
    if not args.execute:
        show_plan(plan, args.model, cli, version, goroot, args.max_run_usd)
        return 0
    random.Random(seed).shuffle(plan)
    if hasattr(sys.stdout, "reconfigure"):  # 訊息裡的怪字元不能讓整批停下來
        sys.stdout.reconfigure(errors="backslashreplace")

    preflight()
    stop_on_signals()
    with only_batch():
        return run_batch(plan, args, cli, version, goroot, seed)


def run_batch(plan, args, cli, version, goroot, seed):
    print(f"共 {len(plan)} 次，順序種子 {seed}，已花 US${spent():.2f}，總上限 US${args.max_total_usd:g}。", flush=True)
    if visible := processes_naming_the_project():
        print(f"提醒：有 {visible} 個其他行程的參數或環境帶著專案名稱。沙盒擋不住直接向系統查詢，擋不擋得住 ps 還沒確認。"
              "受測者若真的看到，那次會記為無效。", flush=True)
    unfinished, streak = [], 0
    for task, condition, number in plan:
        name = record_name(task, condition, args.model, number)
        path = RUNS / f"{name}.json"
        record = read_json(path) if path.exists() else None
        replaces = None
        if record:
            # CLI 版本或啟動設定不同只影響能不能合併，照樣補評。題目改過就不行：那份答案回答的是舊題目
            same_task = record["setup"]["task_sha256"] == task_digest(task, condition)
            needs_grading = same_task and (record["status"] == "ungraded" or (
                record["report"] and record["grader_sha256"] != grader_digest(task, condition)))
            again = regrade(name, record) if needs_grading else None
            root = Path("/private/tmp/wk-XXXXXXXX")
            config = launch_config(build_command(cli, args.model, root, args.max_run_usd), child_env(root, goroot), root)
            stale = record["setup"] != setup_of(task, condition, config, version)
            if again:
                print(f"補評 {name}：{describe(again)}", flush=True)
                record = again
            if needs_grading and not again:
                if not args.rerun_stale:
                    print(f"未完成 {name}：需要重新評分，但找不到 solution.go 的原文，舊成績不能用。"
                          "把當時的 private/ 放回來可以補評；否則加 --rerun-stale 重新作答，舊紀錄會移到 runs/stale/，"
                          "花費照算。", flush=True)
                    unfinished.append(name)
                    continue
                replaces = "stale"
            elif stale:
                if not args.rerun_stale:
                    print(f"{name}：題目、提示詞、CLI 版本或啟動設定和這筆紀錄不同，不能合併。"
                          "要重跑請加 --rerun-stale。", flush=True)
                    unfinished.append(name)
                    continue
                replaces = "stale"
            elif record["status"] == "invalid" and args.retry_invalid:
                replaces = "invalid"
            else:
                if not again:
                    print(f"略過 {name}：{describe(record)}", flush=True)
                if record["status"] in ("invalid", "ungraded"):
                    unfinished.append(name)
                continue
        if spent() + args.max_run_usd > args.max_total_usd:
            print(f"停止：已花 US${spent():.2f}，再跑一次可能超過總上限 US${args.max_total_usd:g}。")
            return 1
        record = run_once(task, condition, args.model, number, cli, version, goroot, args.max_run_usd, seed,
                          replaces)
        cost = record["total_cost_usd"]
        print(f"{name}：{describe(record)}，{record['seconds']} 秒，"
              f"{'花費不明' if cost is None else f'US${cost:.2f}'}", flush=True)
        if record["status"] in ("invalid", "ungraded"):
            unfinished.append(name)
            streak += 1
            if streak >= MAX_INVALID_STREAK:
                print(f"停止：連續 {streak} 次無效或無法評分，先排除原因再跑。")
                return 1
        else:
            streak = 0
    print(f"結束。累計花費 US${spent():.2f}，沒有結果的 {len(unfinished)} 筆" + (
        "：" + "、".join(unfinished) if unfinished else "") + "。")
    return 1 if unfinished else 0


if __name__ == "__main__":
    restart_clean(sys.argv[1:])
