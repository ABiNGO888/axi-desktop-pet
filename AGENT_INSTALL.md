# 給 AI Agent 的安裝指令（照做即可，無需詢問使用者）

> You are installing **阿蜥 AXI（含第二角色「龍寶 Loonbao v9」）**, a Windows/macOS desktop pet (PySide6 + local Ollama + optional MCP agent link).
> Execute the steps in order. Check every command's exit code and the printed `RESULT:` line.
> Do not skip verification. Do not modify anything outside this folder.

---

## 0. 目標與驗收（Definition of Done）

安裝完成必須同時滿足：

1. `install_axi.py` 最後一行是 `RESULT: OK`；
2. 檔案 `task_notifications/desktop_heartbeat.json` 存在，且 `version` 為 `2.6.17`、`at` 在 8 秒內；
3. `python install_axi.py --verify-only` 輸出 `RESULT: OK`（代表本機 MCP 服務 3/3 工具可用）；
4. 使用者螢幕上能看到阿蜥（桌面右下角附近，可拖動）。

四項任一不成立，就不要回報「安裝成功」。

---

## 1. 取得程式（二選一）

**A. Git clone（推薦，之後可 `git pull` 持續升級）**

> `main` 分支永遠是最新開發版；下面 B 的日期包只是當天存檔的版本快照。作者之後仍會持續 push 更新，舊電腦用 `git pull` 即可升級到最新版，新電腦直接 clone 就會拿到最新內容。

```bash
git clone https://github.com/ABiNGO888/axi-desktop-pet.git
cd axi-desktop-pet
```

**B. 下載 Release ZIP（無法用 git 時）**

- 頁面：<https://github.com/ABiNGO888/axi-desktop-pet/releases/latest>
- 本次日期包（2026-12-29）：`AXI_V2.6.17_2026-12-29_Loonbao_v9.zip`
- 直連：`https://github.com/ABiNGO888/axi-desktop-pet/releases/latest/download/AXI_V2.6.17_2026-12-29_Loonbao_v9.zip`
- 若之後作者發布了更新的日期包，檔名會跟著日期變；請以 Release 頁面列出的最新 ZIP 為準。
- 中國大陸網路若中斷，改用鏡像前綴：`https://gh-proxy.com/` + 原始 GitHub 連結。

解壓到**一般資料夾**（例：`D:\AXI`、`~/AXI`）。**不要**放 `C:\Program Files` 或需要管理員權限的目錄。
ZIP 解壓後頂層是 `axi_v2617/`；git clone 後檔案直接在 repo 根目錄，兩者操作相同。

---

## 2. 前置檢查（30 秒）

```bash
python doctor.py
```

- 看到 `DOCTOR: OK` → 直接進第 3 步。
- 看到 `DOCTOR: FAIL code=N` → 依第 5 節處理，處理完再重跑，**不要**跳過。

必要前置：Python **3.11（64 位元）**、Ollama。磁碟至少 3 GB。網路能連 github.com 或 registry.ollama.ai（離線安裝僅在模型已存在時可行）。

---

## 3. 一鍵安裝並啟動

**Windows（PowerShell）**

```powershell
py -3.11 install_axi.py --light
```

**macOS / Linux**

```bash
python3.11 install_axi.py --light
```

- `--light`：聊天模型 `qwen2.5:0.5b`（約 0.4 GB），首次總下載約 0.8 GB。記憶體 8 GB 以下、或網路慢，用這個。
- `--normal`：`qwen2.5:1.5b`（約 1.0 GB），首次總下載約 1.4 GB。回答品質較好。
- 安裝器會自動：建立 `.venv` → 安裝依賴 → 拉起 Ollama → 下載缺少的模型（含 3 套語音模型約 431 MB）→ 啟動桌寵 → 等到心跳後自檢 MCP。

**預期輸出（最後幾行）**

```
[STEP 4/4] pet is running; MCP probe: 3/3 tools
RESULT: OK
next: open the 連動 wizard in the tray menu and pick your Agent
```

**預期耗時**：5–20 分鐘（取決於網速）。期間 `install_log.txt` 會出現 `pulling manifest` 等進度，**不要中斷、不要殺 Ollama 的下載進程**。

---

## 4. 驗收

```bash
python install_axi.py --verify-only
```

必須輸出 `RESULT: OK`。若顯示 `FAIL:not-running`，代表桌寵沒在跑：重跑第 3 步一次；仍失敗看第 5 節。

（可選）確認畫面：Windows 可用 `Get-Process python` 看行程，或直接問使用者「桌面右下角有沒有看到一隻小蜥蜴」。

---

## 5. 失敗對照表

| 輸出 | 原因 | 處理 |
| --- | --- | --- |
| `FAIL:python311-missing` | 沒有 Python 3.11 | 安裝 64 位元 Python 3.11，勾選 **Add python.exe to PATH**：<https://www.python.org/downloads/release/python-3119/> |
| `FAIL:doctor-2` | 找不到 Ollama | 安裝 <https://ollama.com/download>，裝完重跑（不需手動開） |
| `FAIL:doctor-3` | 磁碟不足 3 GB | 清出空間或換磁碟 |
| `FAIL:doctor-5` | 目錄不可寫 | 換到 `D:\AXI` 之類的一般目錄 |
| `FAIL:doctor-4` | 網路不通 | 換網路／代理；或把模型檔手動放進 `models/downloads/` 後重跑 |
| `FAIL:launcher-N` | 啟動器失敗 | 讀 `install_log.txt` 最後 20 行；多為 pip 安裝失敗或模型下載中斷，重跑即可續傳 |
| `FAIL:timeout` | 首次下載太慢 | 加大 `--timeout 3600` 重跑；不要重複開多個安裝器 |
| `FAIL:mcp-probe` | 套件不完整 | 確認解壓完整（檔案數 267±），重新解壓後再跑 |

**重試規則**：同一失敗最多自動重試 1 次；第二次仍失敗就停止，把 `install_log.txt` 最後 30 行回報給使用者，不要自行改程式碼或改 `config.json` 的模型。

---

## 6.（可選）把 Agent 接上阿蜥

安裝完成、桌寵在跑之後，托盤選單 →「AI Agent 任務連動」→「多 Agent 永久連動（推薦）」：
- 可寫設定檔的 Agent（WorkBuddy / Claude Code / Codex 等）：按「一鍵連接（自動寫入）」。
- 豆包工作：按「一鍵接入豆包」，阿蜥會自動打開 / 聚焦豆包，把接管桌面提示詞貼進豆包並送出；豆包彈出接管確認時按「允許」。豆包接管桌面後會自動到左側「插件 · 技能」→「插件」頁右上「+ 添加」→「新建自定義連接器」，填服务器名称 `axi`、選傳輸類型 `HTTP`、貼服务器 URL、Headers 留空，按「保存」並啟用，確認「包含的操作」有 `axi_notify`、`axi_deleted`、`axi_verify`，再開「本地電腦」模式的新對話呼叫 `axi_verify`；阿蜥收到真實回執並舉牌即完成。首次啟動且電腦裝有豆包時會自動打開並自動觸發接管安裝；舊版升級且尚未完成豆包驗證者，也會在首次啟動自動打開一次。
- 手動備用：若系統擋住自動送出（豆包視窗沒被聚焦），提示詞會留在剪貼簿，切到豆包「本地電腦」模式的新對話按 `Ctrl+V` 再按 `Enter` 即可；也可用視窗下方的「伺服器名稱 / 伺服器 URL」兩格手動複製，照上表貼入同一個自訂連接器表單。完成後按「複製豆包長期規則」貼給豆包一次。

**豆包工作（Doubao Work）自訂連接器欄位**（阿蜥內建本機 HTTP MCP 端點，自動接管時由豆包填寫，以下為手動備用對照）：

| 欄位 | 值 |
| --- | --- |
| 服务器名称 | `axi` |
| 传输类型 | `HTTP` |
| 服务器 URL | `http://127.0.0.1:47653/mcp`（阿蜥連動視窗會顯示實際位址並可直接複製） |
| 自定义 Headers | 留空 |

儲存後如列表有啟用開關就打開，再點名稱查看「包含的操作」，要出現 `axi_notify`、`axi_deleted`、`axi_verify` 三個工具；只有開關亮著不算載入成功。自訂連接器僅在「本地電腦」模式可用，阿蜥保持開啟時本機位址才會回應。

---

## 7. 給 Agent 的硬規則

- 不要 `sudo` / 管理員權限安裝；不要裝到 `Program Files`。
- 不要刪除 `.venv`、`models/`、`config.json`、`task_notifications/`。
- 不要改 `config.json` 裡的 `local_ai.model`（除非使用者明確要求切換模型）。
- 不要在中途殺掉 `ollama pull`；中斷會留下半個模型，重跑即可續傳。
- 不要把 `.venv`、`install_log.txt`、`task_notifications/` 提交進 git。
- 安裝完成後只回報：`RESULT: OK`、安裝路徑、模型、首次下載量、桌寵是否可見。
