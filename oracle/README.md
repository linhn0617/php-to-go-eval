# 標準答案怎麼產生

標準答案是原 PHP 函式實際執行的輸出，不是人寫的期望值。

## 重新產生

本機要先有這個官方映像檔（約 153 MB，arm64）。腳本帶 `--pull never`，不會自己下載：

```
php:8.4.29-cli-alpine@sha256:c9d55046ede7de592a7af08e95bad3d634c9872042ecc4dfc6c86309dc7a3f0e
```

在 repo 根目錄執行：

```sh
./oracle/generate.sh
```

它對每一題的公開與隱藏案例各執行兩次，兩次輸出逐位元相同才寫檔：

- `tasks/<題目>/public_expected.json`：公開案例的輸出，受測者看得到。
- `answers/<題目>.json`：隱藏案例的輸出，受測者看不到。

容器的執行方式固定寫在腳本裡：`--rm --pull never --network none --read-only --cap-drop ALL --security-opt no-new-privileges --user 65534:65534`，`oracle/`、`tasks/`、`hidden/` 都以唯讀掛載，結果走 stdout。`php -n` 表示不讀 php.ini。

案例或 `original.php` 改過之後要重跑；答案檔記了案例檔的 SHA-256，對不上時 `grade.py` 會拒絕評分。

## 執行的是什麼程式

`generate.php` 讀 `tasks/<題目>/original.php`（上游的逐字節錄，要改寫的方法和它用到的同類別成員；第 1 題是實例方法，會先建立物件再呼叫），補回原檔的命名空間、`strict_types`、`use` 與類別外殼後呼叫它。函式會呼叫到另一個類別時，那個類別用到的部分放在同目錄的 `dependency.php`，做法相同（目前是第 4 題與第 10 到 15 題；第 11、14、15 題節錄自好幾個檔案，中間用空行隔開）。上游的其他程式碼不會載入；第 11 與第 13 題還用到別的類別裡的幾個常數與簡單方法，直接在 `generate.php` 裡寫出來，值也寫在 `task.md`；第 15 題的例外類別實作一個空的介面，同樣寫在 `generate.php`。第 11 題在每一筆案例前先執行 `Inline::initialize(0, 0)`；第 12 題的函式沒有回傳值，記錄的是排序後的第一個參數。第 14、15 題多一小段自己寫的外殼函式（`generate.php` 裡的 `wrapper`，同一段也印在 `task.md`）：第 14 題把文字換成日期物件、再把結果換回文字；第 15 題先清空環境變數，結果才不會隨機器改變。

## 輸出格式

每個值都帶型別標記，整數與浮點數用字串存：

| 標記 | 例子 |
|---|---|
| null、bool | `{"t":"null"}`、`{"t":"bool","v":true}` |
| int、float | `{"t":"int","v":"5"}`、`{"t":"float","v":"1.5"}` |
| string | `{"t":"str","v":"abc"}`；不是合法 UTF-8 時用 `{"t":"str","b64":"..."}` |
| list | `{"t":"list","v":[值, ...]}` |
| 其他陣列 | `{"t":"map","v":[[鍵, 值], ...]}`，保留順序 |

每筆結果是 `{"return": 值}` 或 `{"throw": {"class": ..., "message": 值}}`。PHP 若發出 warning 或 deprecation，會另外記在 `diagnostics`，不影響評分。

`list` 只是「鍵剛好是 0..n-1」的陣列，評分時和同樣鍵值的 `map` 視為相同。

## 檢查節錄與上游逐字相同

```sh
python3 -I oracle/upstream.py check
```

這會從 `raw.githubusercontent.com` 下載固定 commit 的原始檔（只當文字讀，不執行），比對 `original.php`、`dependency.php`、`LICENSE`、公開案例與 `upstream_assertions.json`（原專案測試的期望值）。
