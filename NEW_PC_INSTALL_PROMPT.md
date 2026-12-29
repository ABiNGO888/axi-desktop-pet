# 新电脑安装提示词（直接复制给另一台电脑的 AI）

你是我新电脑上的安装助手。请帮我在本机安装并启动「阿蜥桌宠 AXI（含第二角色 龍寶 Loonbao v9）」。请实际执行每一步并验收，不要只给我操作说明。

## 1. 取代码（二选一，优先 A）

**A. Git clone（推荐，拿最新 `main`，以后可持续更新）**

```bash
git clone https://github.com/ABiNGO888/axi-desktop-pet.git
cd axi-desktop-pet
```

**B. 下载 Release ZIP（不能使用 git 时）**

- 打开：https://github.com/ABiNGO888/axi-desktop-pet/releases/latest
- 当前 2026-12-29 日期包：`AXI_V2.6.17_2026-12-29_Loonbao_v9.zip`
- 直连：https://github.com/ABiNGO888/axi-desktop-pet/releases/latest/download/AXI_V2.6.17_2026-12-29_Loonbao_v9.zip
- 解压到普通目录（例如 `D:\AXI` 或 `~/AXI`），不要放到 `C:\Program Files` 等需要管理员权限的位置。ZIP 解压后顶层文件夹是 `axi_v2617/`。
- 若中国大陆网络访问 GitHub 失败，可在原始 GitHub 链接前加 `https://gh-proxy.com/` 镜像前缀。

说明：`main` 分支会持续更新；日期包只是 2026-12-29 当天的版本存档。以后要升级，clone 版在项目目录执行 `git pull` 后重启；ZIP 版重新下载最新 Release 覆盖程序文件即可（保留 `config.json` 和 `task_notifications/`）。

## 2. 按项目文档安装

进入项目根目录后，先完整阅读并严格照着 `AGENT_INSTALL.md` 执行：

1. 运行 `python doctor.py`，确认看到 `DOCTOR: OK`；若不是，按 `AGENT_INSTALL.md` 第 5 节处理后再继续。
2. Windows 在 PowerShell 运行：`py -3.11 install_axi.py --light`
   macOS 在终端运行：`python3.11 install_axi.py --light`
   - `--light` 使用 `qwen2.5:0.5b`，首次总下载约 0.8 GB；若内存充足且想要更好的回答质量，可用 `--normal`（`qwen2.5:1.5b`，首次约 1.4 GB）。
   - 安装可能要 5–20 分钟，期间不要中断 Ollama 下载，不要重复启动多个安装器。

## 3. 验收（四项全过才算成功）

1. `install_axi.py` 最后一行输出 `RESULT: OK`。
2. 文件 `task_notifications/desktop_heartbeat.json` 存在，`version` 为 `2.6.17`，且 `at` 在 8 秒内。
3. 运行 `python install_axi.py --verify-only`，输出 `RESULT: OK`。
4. 我屏幕右下角能看到桌宠（默认角色是龍寶；可在右键菜单「角色 IP / 換班」切换到原阿蜥）。

## 4. 失败处理与禁止事项

- 任何一步失败，按 `AGENT_INSTALL.md` 的失败对照表处理；同一种失败最多重试 1 次。仍失败就停止，把 `install_log.txt` 最后 30 行和完整错误信息贴给我。
- 不要用管理员/sudo 权限安装，不要装到 `Program Files`。
- 不要删除 `.venv`、`models/`、`config.json`、`task_notifications/`。
- 不要擅自修改 `config.json` 里的 `local_ai.model`。
- 不要跳过验收，也不要把失败说成成功。

## 5. 完成后回报

只回报：`RESULT: OK` 或失败原因、安装路径、使用的聊天模型（`--light` / `--normal`）、首次下载量估算、桌宠是否已在屏幕右下角可见。