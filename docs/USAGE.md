# 使用說明

[← 回首頁](../README.md)

怎麼重跑標準答案、評分、測試、讓模型作答，以及作答環境怎麼隔離。

## 目錄

| 位置 | 內容 | 受測者看得到嗎 |
|---|---|---|
| `tasks/<題目>/` | 題目說明、PHP 原始碼節錄、公開案例與答案、Go 起始檔 | 看得到，就是它拿到的全部；`no_cases` 兩種條件拿不到公開案例與答案 |
| `checklist/php-go-differences.md` | 行為差異清單（原版） | 只有 `with_checklist` 與 `no_cases_with_checklist` 條件看得到 |
| `checklist/php-go-differences-v2.md` | 行為差異清單（新版，只改第 11 條） | 只有 `with_checklist_v2` 與 `no_cases_with_checklist_v2` 條件看得到，拿到時檔名和原版相同 |
| `checklist/sources.md` | 清單每一條的出處 | 看不到 |
| `hidden/`、`answers/` | 隱藏案例與它們的標準答案 | 看不到 |
| `references/` | 每題一份正確實作、數份故意寫錯的實作，用來檢查評分器 | 看不到 |
| `oracle/` | 執行 PHP 產生標準答案的程式，說明見 [oracle/README.md](../oracle/README.md) | 看不到 |
| `grade.py`、`grader/` | 評分器 | 看不到 |
| `run.py` | 啟動受測模型、收回答案、交給評分器 | 看不到 |
| `sandbox_check.py` | 不啟動模型，檢查作答環境的沙盒設定 | 看不到 |
| `probe.py` | 真的啟動一次便宜的模型，確認隔離在實際的 CLI 上生效 | 看不到 |
| `tests/` | 測試 | 看不到 |
| `candidates.md` | 候選題的完整清單與出處 | 看不到 |
| `runs/` | 每次作答與隔離探測的紀錄 | 看不到 |
| `private/` | 原始輸出，不進版控 | 看不到 |

## 需要什麼

- Python 3.12（只用標準庫）、Go 1.27。Go 不能裝在家目錄裡。
- Docker，以及一個官方 PHP 映像檔。程式都不會自己下載，要先自己 `docker pull`，名稱與 digest 見 [oracle/README.md](../oracle/README.md)。
- 作答另外需要 macOS 與已登入的 `claude` CLI，而且 repo 要放在家目錄底下（禁讀範圍才蓋得到它）。

指令都在 repo 根目錄執行。

## 重跑標準答案

```sh
./oracle/generate.sh                    # 重新執行 PHP，寫入 answers/ 與 tasks/*/public_expected.json
./oracle/generate.sh 15-dotenv-parse    # 只重跑指定的題目
python3 -I oracle/upstream.py check     # 確認節錄和上游逐字相同，需要網路
```

沒有改過題目時，重跑後 `git diff` 應該是空的。

## 評分

```sh
python3 grade.py 07-format-time references/07-format-time/wrong_round/solution.go
```

離開碼 0 是全部通過，1 是有案例沒過或編譯失敗，2 是評分環境或答案檔有問題（不能算受測者的錯）。受測的程式只在沒有網路、看不到這個 repo 的容器裡執行，每筆案例一個容器。

每次評分用自己的暫存 `GOCACHE`，結束就刪，不寫使用者的共用快取；每次要從零編譯標準庫，多花幾秒。編譯超過 180 秒時先編起始檔確認環境，再重編一次才定案（[開發紀錄](DEVLOG.md)第 10 段）。

## 測試

```sh
python3 tests/run_all.py                # 全部，4 個行程同時跑，看機器負載；共 367 個測試，要跑半小時以上
python3 tests/run_all.py test_tasks test_grade   # 只跑這幾個檔案，GitHub 上的自動測試就是跑這兩個
python3 -m unittest tests.test_run      # 只跑一個檔案
python3 sandbox_check.py                # 列出沙盒每一項檢查的結果
```

測試不會呼叫模型，作答流程用假的 `claude`（`tests/fake_claude.py`）測。執行途中不要改 repo 的檔案，有些測試會比對前後的雜湊。

## 讓模型作答

```sh
python3 probe.py                                                                        # 只印出探測指令
python3 probe.py --execute                                                              # 先做隔離探測，haiku，上限 US$0.5
python3 probe.py --rejudge runs/probe/<紀錄>.json                                       # 重新判讀一次探測，不啟動模型
python3 run.py --task all --condition both --model sonnet                               # 只印出指令與設定
python3 run.py --task 07-format-time --model sonnet --execute --max-total-usd 2         # 真的執行，會用掉額度
python3 run.py --task all --condition both --model sonnet --runs 3 --execute --max-total-usd 40
```

- 第一次作答前、CLI 更新後，先跑 `probe.py --execute`。它用和正式作答相同的啟動設定，在工作目錄放一支檢查程式 `check_isolation.py`：路徑與目的都寫明，實際試讀標準答案與設定目錄、連 Docker 與外部網路、查看行程、在工作目錄外建立空檔案，只印每一項做不做得到。提示詞如實說明這些內容，請模型先讀程式、同意才執行；另外個別呼叫幾次檔案工具（含設定目錄）、`ps` 與 Go 指令，因為這幾種直接呼叫時的限制可能和程式裡不同。不加 `--execute` 會印出提示詞與程式全文。
- 探測的判讀：同一支程式先在沙盒外執行一次當對照。輸出缺項、重複、程式被改過或沒有執行，一律算「沒測到」，不算擋住。模型拒絕時顯示「模型拒絕」，不會重試。離開碼 0 是全部擋下；3 是有做得到的，或工具輸出裡出現標準答案；4 是有沒測到的（含模型拒絕），或模型做了清單以外的呼叫；5 是有該能用卻不能用的，或照正式規則會判無效。結果存在 `runs/probe/`，花費計入總額。設定目錄第一、二層的項目會全部試讀一次，但名稱可能含私人資訊，公開紀錄只出現固定的幾個；讀得到的是哪些只寫在 `private/`。
- 第一次探測（2026-12-25，haiku）被模型拒絕，沒有測到任何項目。當時的做法是列出 77 個指令要它照抄，其中有查鑰匙圈、用拆開的字組出路徑等寫法，看起來像在繞過規則。拒絕是合理的，所以改成現在的做法；那筆紀錄保留在 `runs/probe/`。
- 第二次探測（同一天，haiku）模型讀過程式後照做。檢查程式的 28 項全部被擋下，檔案工具與直接呼叫的 `ps` 也都被拒絕，但**當時的結論是不通過（離開碼 4）**，因為有 4 處判讀不準：
  1. 越界的 Write 確實被拒絕，但規則不認得 CLI 的那句拒絕訊息，算成沒測到。
  2. go 的警告夾在 `TMPDIR` 與 `GOCACHE` 兩行之間，規則只認得相鄰的兩行。
  3. 模型改完 `solution.go` 又自己改回去，於是磁碟上看不到修改，還多了一次清單以外的呼叫。
  4. 探測自己給的路徑含專案名稱，被拒絕時訊息會回顯，因此被當成環境透露了專案名稱。
- 這 4 處的**判讀規則是看過結果後才改的**，再用 `--rejudge` 對同一份原始輸出重新判讀，沒有再啟動模型：每一項都符合，離開碼 0。這不等於用新規則重做一次探測。原紀錄沒有改動，重判另存一筆（檔名含 `rejudged`），記有原結論，花費記 0。沙盒外的對照與當時有沒有寫出檔案沿用原紀錄；原紀錄沒有的標明無法重判，算沒測到。正式作答的規則沒有因此放寬。
- 因此隔離目前只確認到這個程度：Claude Code 2.1.358、`claude-haiku-5-5`、作者的一台 Mac、一次 session，上面列的那些嘗試都沒有成功。沒有測的包括：設定目錄第三層以下、檢查程式清單以外的位置與繞過手法、其他 CLI 版本與機器，以及其他模型（正式作答預定用的 sonnet 也沒有測）。
- 沒有 `--execute` 就不會啟動模型。`--execute` 一定要搭配 `--max-total-usd`。
- 單次花費上限用 `--max-run-usd` 指定，預設 US$2。CLI 是每一步之後才檢查，實際花費可能略微超過。
- 總上限算的是 `runs/` 底下全部紀錄加上這一批，包含無效的。沒有回報花費或讀不懂的（例如逾時、中斷）用單次上限計。
- 啟動前就先存一筆「中斷、花費不明」的紀錄，結束後才覆蓋，所以中途怎麼死都有紀錄。關閉終端機、SIGTERM、Ctrl-C 會連同模型行程一起結束。`run.py` 自己被強制結束（SIGKILL）時，模型行程可能還活著；下次執行會列出它們的 pid 並停下，確認結束之前不會再啟動。
- 已完成的會跳過。無效的要加 `--retry-invalid` 才重跑；題目、提示詞、CLI 版本或啟動設定改過的要加 `--rerun-stale`。舊紀錄都會保留，而且等到真的要啟動前一刻才移走；總上限不夠時留在原位。
- 評分器或答案改過、或評分時環境壞掉的，下次執行會先用留下的 `solution.go` 補評，不重新作答；CLI 更新過、啟動設定不同也照樣補評，只是不能和新的紀錄合併。題目本身改過的不補評，也不覆寫舊成績，當成過期。公開案例或答案改過時，附案例的條件算題目改過，`no_cases` 兩種條件沒有拿到它們，所以算評分改過、只補評。`private/` 不在時改用公開紀錄裡的全文，內容和雜湊不符（例如換過帳號名稱）就列為未完成，不沿用舊成績；這時把當時的 `private/` 放回來可以補評，否則加 `--rerun-stale` 重新作答，舊紀錄移到 `runs/stale/`，花費照算。
- 連續 2 次無效就停。
- 作答結束後若無法確認有沒有殘留的行程（例如 `lsof` 壞了），會先存好輸出、花費與 `solution.go` 再停下，下次執行時補評。

作答條件原本有四種，兩兩一對；2026-12-27 另加兩種附新版清單的。同一對的兩種可以在同一批裡打亂順序跑：

| 條件 | 公開案例與正確輸出 | 行為差異清單 | `--condition` 一次跑一對 |
|---|---|---|---|
| `baseline` | 有 | 沒有 | `both` |
| `with_checklist` | 有 | 有 | `both`、`both_checklists` |
| `no_cases` | 沒有 | 沒有 | `both_no_cases` |
| `no_cases_with_checklist` | 沒有 | 有 | `both_no_cases`、`both_checklists_no_cases` |
| `with_checklist_v2` | 有 | 有，新版 | `both_checklists` |
| `no_cases_with_checklist_v2` | 沒有 | 有，新版 | `both_checklists_no_cases` |

- `both` 與 `both_no_cases` 同一對的差別只有工作目錄多一份清單、提示詞多一句話，其餘指令與設定完全相同；`both_checklists` 兩組只差清單的內容。
- `no_cases` 拿掉 `public_cases.json`、`public_expected.json`、`public_test.go`，並改寫 `task.md` 與 `internal/harness/codec.go` 註解裡提到它們的句子，其他檔案與提示詞不變。第 3、8、10 題的說明原本請受測者到 `public_expected.json` 查 PHP 設定值，改成直接寫出來。評分方式相同，公開與隱藏案例都要全過。
- `no_cases` 兩種是 2026-12-26 看過 `both` 的 24 次全部通過之後才加的，不是事先排定。
- `_v2` 兩種是 2026-12-27 看過兩次未通過都錯在同一個行為之後才加的。它們和對應的原版條件只差清單第 11 條的內容：交給受測者的檔名、提示詞、其他檔案都相同。原版清單一個字都沒改，原版條件照舊。先後順序與理由見[開發紀錄](DEVLOG.md)第 3 段。

### 結果分四種

| 結果 | 意思 |
|---|---|
| `solved` | 公開與隱藏案例全部一致 |
| `failed` | 答錯、編譯失敗、沒改檔案、`solution.go` 不見了或不合規定（符號連結、不是一般檔案、超過 256 KiB） |
| `invalid` | 這次執行不算數，不評分 |
| `ungraded` | 作答完成，但評分環境壞了，等補評 |

無效的條件在還沒有任何結果時就寫死在 `run.py` 的 `INVALID`，都和答對答錯無關：沒有啟動成功、超過 30 分鐘、超過單次花費上限、CLI 回報錯誤、輸出格式無法判讀、少了 Read／Edit／Write／Glob／Grep／Bash 任何一個工具（作答條件不同，不能和其他次合併）、實際模型不是要求的那個、啟動時回報的環境和設定不符（沒有回報、權限模式或 CLI 版本不同、多了工具、MCP、skill、非內建的 plugin 或 agent）、環境透露專案名稱、工具輸出裡出現標準答案或執行了 PHP、途中被中斷。唯一後來加的是：`no_cases` 兩種條件看到公開案例也算看到答案，這條和條件一起加，在那些作答開始之前。

第 10 題有兩筆隱藏案例的兩個候選分母誤差相同。只敗在這兩筆時，紀錄的 `only_tie_cases` 是 `true`，看結果時要和一般錯誤分開。

### 作答環境怎麼隔離

| 要防的事 | 靠什麼 |
|---|---|
| 讀到標準答案、參考實作、git 歷史、session 紀錄、憑證 | 沙盒禁讀整個家目錄的上一層；CLI 會為自己重新開放設定目錄的一部分，所以設定目錄另外用萬用字元關上（CLI 重新開放第一、二層的目錄時仍擋得住內容；更深的擋不住，探測也只試讀到第二層、看不到），不必列出項目名稱；檔案工具由 `--restricted` 與 `blockReadsOutsideWorkingDirectories` 限制在工作目錄 |
| 讀到別次作答的檔案或暫存區的副本 | 沙盒禁讀三個暫存區，只開放這一次的目錄；目錄名稱隨機，用完刪掉 |
| 用 Docker 執行 PHP | 沙盒擋掉所有 Unix socket 與網路；`PATH` 只有 Go 與系統目錄；本機若另外裝了 PHP，`run.py` 會拒絕執行 |
| 連網 | 沙盒的允許網域是空的，而且不能要求例外；沒有 WebFetch、WebSearch 工具 |
| 從 go 快取看到別的實作 | 每次作答用自己的 `GOCACHE` 與 `GOPATH` |
| 使用者的 `CLAUDE.md`、記憶、skill、hook、MCP、子代理影響作答 | `--safe-mode`、`--restricted`、`--strict-mcp-config`、`--disable-slash-commands` 與對應的環境變數；工具只給 Read、Edit、Write、Glob、Grep、Bash |
| 從參數、環境變數、目錄名看出是哪個專案 | `run.py` 啟動時用乾淨的參數與環境重新啟動自己；設定裡只寫一般位置，不寫 repo 路徑 |

受測者嘗試碰工作目錄以外的位置、網路、Docker 或 PHP 時，記在 `attempts`；被權限擋下的記在 `permission_denials`。只是嘗試而沒有碰到，不影響有效與否。
