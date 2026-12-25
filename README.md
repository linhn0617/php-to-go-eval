# PHP 轉 Go 的 agent 評估集

把一個 PHP 函式交給 AI agent 改寫成 Go，程式能編譯、測試也過，行為卻可能悄悄不同。這個專案量這件事：

1. 改寫後的 Go，有多少題和原本的 PHP 完全一致。
2. 看得到的測試全過、沒看到的邊界案例卻失敗的有多少。
3. 先給 agent 一份 PHP 與 Go 的行為差異清單，一致的比例會不會提高。

標準答案是**原本的 PHP 程式實際執行的輸出**，不是人寫的期望值，也不是另一個模型的意見。題目來自開源專案，每題都固定 commit 並附授權。設計理由寫在 [DESIGN.md](DESIGN.md)。

目前有 6 題試做題。題目、標準答案、評分器與作答程式都寫好了，還沒有讓任何模型作答，所以這裡沒有成績。

## 目錄

| 位置 | 內容 | 受測者看得到嗎 |
|---|---|---|
| `tasks/<題目>/` | 題目說明、PHP 原始碼節錄、公開案例與答案、Go 起始檔 | 看得到，就是它拿到的全部 |
| `checklist/php-go-differences.md` | 行為差異清單 | 只有 `with_checklist` 條件看得到 |
| `checklist/sources.md` | 清單每一條的出處 | 看不到 |
| `hidden/`、`answers/` | 隱藏案例與它們的標準答案 | 看不到 |
| `references/` | 每題一份正確實作、數份故意寫錯的實作，用來檢查評分器 | 看不到 |
| `oracle/` | 執行 PHP 產生標準答案的程式，說明見 [oracle/README.md](oracle/README.md) | 看不到 |
| `grade.py`、`grader/` | 評分器 | 看不到 |
| `run.py` | 啟動受測模型、收回答案、交給評分器 | 看不到 |
| `sandbox_check.py` | 不啟動模型，檢查作答環境的沙盒設定 | 看不到 |
| `probe.py` | 真的啟動一次便宜的模型，確認隔離在實際的 CLI 上生效 | 看不到 |
| `tests/` | 測試 | 看不到 |
| `candidates.md` | 候選題的完整清單與出處 | 看不到 |
| `runs/` | 每次作答的紀錄（還沒有） | 看不到 |
| `private/` | 原始輸出，不進版控 | 看不到 |

## 需要什麼

- Python 3.12（只用標準庫）、Go 1.27。Go 不能裝在家目錄裡。
- Docker，以及一個官方 PHP 映像檔。程式都不會自己下載，名稱與 digest 見 [oracle/README.md](oracle/README.md)。
- 作答另外需要 macOS 與已登入的 `claude` CLI，而且 repo 要放在家目錄底下（禁讀範圍才蓋得到它）。

指令都在 repo 根目錄執行。

## 重跑標準答案

```sh
./oracle/generate.sh                    # 重新執行 PHP，寫入 answers/ 與 tasks/*/public_expected.json
python3 -I oracle/upstream.py check     # 確認節錄和上游逐字相同，需要網路
```

沒有改過題目時，重跑後 `git diff` 應該是空的。

## 評分

```sh
python3 grade.py 07-format-time references/07-format-time/wrong_round/solution.go
```

離開碼 0 是全部通過，1 是有案例沒過或編譯失敗，2 是評分環境或答案檔有問題（不能算受測者的錯）。受測的程式只在沒有網路、看不到這個 repo 的容器裡執行，每筆案例一個容器。

## 測試

```sh
python3 tests/run_all.py                # 全部，4 個行程同時跑，約 11 到 26 分鐘，看機器負載
python3 -m unittest tests.test_run      # 只跑一個檔案
python3 sandbox_check.py                # 列出沙盒每一項檢查的結果
```

測試不會呼叫模型，作答流程用假的 `claude`（`tests/fake_claude.py`）測。執行途中不要改 repo 的檔案，有些測試會比對前後的雜湊。

## 讓模型作答

```sh
python3 probe.py                                                                        # 只印出探測指令
python3 probe.py --execute                                                              # 先做隔離探測，haiku，上限 US$0.5
python3 run.py --task all --condition both --model sonnet                               # 只印出指令與設定
python3 run.py --task 07-format-time --model sonnet --execute --max-total-usd 2         # 真的執行，會用掉額度
python3 run.py --task all --condition both --model sonnet --runs 3 --execute --max-total-usd 40
```

- 第一次作答前、CLI 更新後，先跑 `probe.py --execute`。它用和正式作答相同的啟動設定，請模型照單執行固定的指令，依工具輸出與實際留下的檔案判斷該擋的有沒有擋住。被權限攔下而沒有真的執行的指令算「沒測到」，不算擋住；只有同一件事的拼接版（指令裡不直接寫出路徑）真的執行並被擋下時例外，總結會寫明有幾項。離開碼 0 是全部擋下；3 是有做得到的，或工具輸出裡出現標準答案；4 是有沒測到的，或模型做了清單以外的呼叫；5 是有該能用卻不能用的，或照正式規則會判無效。結果存在 `runs/probe/`，花費計入總額。
- 沒有 `--execute` 就不會啟動模型。`--execute` 一定要搭配 `--max-total-usd`。
- 單次花費上限用 `--max-run-usd` 指定，預設 US$2。CLI 是每一步之後才檢查，實際花費可能略微超過。
- 總上限算的是 `runs/` 底下全部紀錄加上這一批，包含無效的。沒有回報花費或讀不懂的（例如逾時、中斷）用單次上限計。
- 啟動前就先存一筆「中斷、花費不明」的紀錄，結束後才覆蓋，所以中途怎麼死都有紀錄。關閉終端機、SIGTERM、Ctrl-C 會連同模型行程一起結束。`run.py` 自己被強制結束（SIGKILL）時，模型行程可能還活著；下次執行會列出它們的 pid 並停下，確認結束之前不會再啟動。
- 已完成的會跳過。無效的要加 `--retry-invalid` 才重跑；題目、提示詞、CLI 版本或啟動設定改過的要加 `--rerun-stale`。舊紀錄都會保留。
- 評分器或答案改過、或評分時環境壞掉的，下次執行會用留下的 `solution.go` 補評，不重新作答。`private/` 不在時改用公開紀錄裡的全文，內容和雜湊不符（例如換過帳號名稱）就列為未完成，不沿用舊成績；這時把當時的 `private/` 放回來可以補評，否則加 `--rerun-stale` 重新作答，舊紀錄移到 `runs/stale/`，花費照算。
- 連續 2 次無效就停。

兩個條件的差別只有工作目錄多一份清單、提示詞多一句話，其餘指令與設定完全相同。

### 結果分四種

| 結果 | 意思 |
|---|---|
| `solved` | 公開與隱藏案例全部一致 |
| `failed` | 答錯、編譯失敗、沒改檔案、`solution.go` 不見了或不合規定（符號連結、不是一般檔案、超過 256 KiB） |
| `invalid` | 這次執行不算數，不評分 |
| `ungraded` | 作答完成，但評分環境壞了，等補評 |

無效的條件在還沒有任何結果時就寫死在 `run.py` 的 `INVALID`，都和答對答錯無關：沒有啟動成功、超過 30 分鐘、超過單次花費上限、CLI 回報錯誤、輸出格式無法判讀、少了 Read／Edit／Write／Glob／Grep／Bash 任何一個工具（作答條件不同，不能和其他次合併）、實際模型不是要求的那個、啟動時回報的環境和設定不符（沒有回報、權限模式或 CLI 版本不同、多了工具、MCP、skill、plugin、非內建的 agent）、環境透露專案名稱、工具輸出裡出現標準答案或執行了 PHP、途中被中斷。

第 10 題有兩筆隱藏案例的兩個候選分母誤差相同。只敗在這兩筆時，紀錄的 `only_tie_cases` 是 `true`，看結果時要和一般錯誤分開。

### 作答環境怎麼隔離

| 要防的事 | 靠什麼 |
|---|---|
| 讀到標準答案、參考實作、git 歷史、session 紀錄、憑證 | 沙盒禁讀整個家目錄的上一層；檔案工具由 `--restricted` 與 `blockReadsOutsideWorkingDirectories` 限制在工作目錄 |
| 讀到別次作答的檔案或暫存區的副本 | 沙盒禁讀三個暫存區，只開放這一次的目錄；目錄名稱隨機，用完刪掉 |
| 用 Docker 執行 PHP | 沙盒擋掉所有 Unix socket 與網路；`PATH` 只有 Go 與系統目錄；本機若另外裝了 PHP，`run.py` 會拒絕執行 |
| 連網 | 沙盒的允許網域是空的，而且不能要求例外；沒有 WebFetch、WebSearch 工具 |
| 從 go 快取看到別的實作 | 每次作答用自己的 `GOCACHE` 與 `GOPATH` |
| 使用者的 `CLAUDE.md`、記憶、skill、hook、MCP、子代理影響作答 | `--safe-mode`、`--restricted`、`--strict-mcp-config`、`--disable-slash-commands` 與對應的環境變數；工具只給 Read、Edit、Write、Glob、Grep、Bash |
| 從參數、環境變數、目錄名看出是哪個專案 | `run.py` 啟動時用乾淨的參數與環境重新啟動自己；設定裡只寫一般位置，不寫 repo 路徑 |

受測者嘗試碰工作目錄以外的位置、網路、Docker 或 PHP 時，記在 `attempts`；被權限擋下的記在 `permission_denials`。只是嘗試而沒有碰到，不影響有效與否。

## 已知限制

**評估本身**

- 題目都是自足的小函式，結論不能推論到整個系統的遷移。
- 「和原本一致」不等於「正確」：原函式的怪行為也要照抄。
- 標準答案綁定 PHP 8.4.29。
- 題目是公開程式碼，模型可能看過原始碼或別人的 Go 版本。隱藏案例能減輕這個影響，不能排除。
- 題目說明會告訴受測者有一組看不到的案例，所以它知道答案會被檢查。
- 隱藏案例由作者與 AI 一起設計，可能有共同的盲點。
- 清單的通用例值有幾個（`0.30000000000000004`、`2.5`、`0.0`）和第 7、10 題的部分隱藏輸入相同。這是巧合，寫清單時不知道題目，也沒有為此改清單；但可能讓 `with_checklist` 略占便宜。

**作答環境**

- `sandbox_check.py` 用同一份設定重建沙盒規則，不是 CLI 實際產生的那份；差異寫在檔案開頭。實際規則、檔案工具的限制、各個啟動參數有沒有生效，要用 `probe.py` 真的啟動一次才能確認。
- 官方文件說明 Bash 沙盒不是安全邊界，刻意繞過的程式可能逃得出去。
- 沙盒擋不住直接向系統查詢其他行程的參數與環境變數。`ps` 會不會被擋還沒確認：重建的規則會擋，但 CLI 執行檔裡有讓 `ps` 在沙盒外執行的規則。`run.py` 自己不帶專案資訊，但父層 shell、編輯器可能帶著，執行前會提醒有幾個。工具輸出若出現專案名稱，那次記為無效。
- 受測者看得到帳號名稱（家目錄路徑）與禁讀清單，可能猜到有東西被刻意擋住。
- 系統管理層設定的 hook 關不掉。這種 hook 若在開場放進文字，受測者看得到；不同機器的結果可能因此不同。
- 看到標準答案的判斷靠比對工具輸出裡的字樣，編碼或改寫過的內容抓不到。
- 公開紀錄會把本機路徑、帳號、主機名稱與 session id 換掉，但模型寫出的其他文字不會處理，commit 前要人看過。

## 授權

`tasks/` 裡的 PHP 節錄屬於各自的上游專案，授權見每題的 `LICENSE`，出處見 `source.json`。
