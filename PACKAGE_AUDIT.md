# V2.6.7 源码包完整性复核（2026-12-04）

本包是 V2.6.7 的完整源码交接与在线首次安装包，不是含 Python、Ollama、语音模型的免安装离线二进制包。保留原应用版本号和全部运行代码、依赖版本、配置和美术；本次仅补充校验清单、诊断脚本、说明和修正一项不可移植的素材测试。旧版 ZIP 本身 CRC 校验正常，233 个归档条目；与 V2.6.6 对照，无运行模块或素材被移除，四个启动器按版本改名。

## 启动及 AI 开发者交接

- 先完整解压，勿直接在 ZIP 浏览器运行。进入包含 README.md、main.py、launch.py 的 axi_v267 文件夹。
- Windows: START_AXI_267_WINDOWS.bat；Mac: START_AXI_267_MAC.command。先安装 64 位 Python 3.11 和 Ollama（官方 https://ollama.com/download）。首次启动需要联网、磁盘空间和权限；启动器创建 .venv、安装 requirements.txt、安装模型，再启动 main.py。不要用任意系统 Python 直接运行 main.py。
- 文件校验：Python 3.11 或其他支持本脚本的 Python 3 运行 `python check_package.py --report`；无需第三方套件。或者运行 CHECK_PACKAGE_WINDOWS.bat / CHECK_PACKAGE_MAC.command（如已有 .venv，将同时诊断运行依赖）。
- 运行环境诊断：Windows `.venv\Scripts\python.exe check_package.py --runtime --report`；Mac `.venv/bin/python check_package.py --runtime --report`。会生成 PACKAGE_CHECK_RESULT.txt；可交给后续 AI。仅检查依赖元数据/模块定位、基本模型文件和本机 Ollama 列表，不验证模型推理、真实设备、网络搜索或所有传递依赖。需要进一步检查依赖冲突时在虚拟环境内运行 `python -m pip check`。
- PACKAGE_MANIFEST.json 列出本次发行文件的 SHA-256（不含清单自身）。config.json 正常运行时会改变，哈希不同只警告；其他列出文件缺失或变化将报错。额外的运行缓存或模型不是文件损坏。
- `assets/processed/` 和 `assets/color/` 为运行时自动生成目录，原包未包含不是缺失。旧美术 `_snap*.py`、`_overlay_check.py` 等是调试/生成工具，先生成再读取临时 PNG，不属于启动依赖；`_prep_arms.py` 需显式传入源图路径，不应作为自动启动脚本。开发测试 `_test_*.py` 与真实设备测试分开。
- 旧 `_test_v264.py` 的 `/mnt/data/work263/...` 绝对路径已替换为本地发布清单验证，避免素材检查在其他设备无声跳过。

## 未随包分发的模型和环境（预期）

| 类型 | 本地位置 / 安装方式 |
|---|---|
| Python 第三方套件 | `.venv/`；requirements.txt 自动安装 |
| KWS 唤醒模型 | `models/sherpa-onnx-kws-zipformer-wenetspeech-3.3M-2024-01-01/` |
| SenseVoice 识别模型 | `models/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17/` |
| MeloTTS 配音模型 | `models/vits-melo-tts-zh_en/` |
| 聊天模型 | Ollama 自行管理；默认 qwen2.5:1.5b，轻量 qwen2.5:0.5b |

官方语音模型下载地址（若启动器失败，完整 tar.bz2 放在 `models/downloads/` 再重新启动，不要手动重命名；损坏压缩包先删除）：

- https://github.com/k2-fsa/sherpa-onnx/releases/download/kws-models/sherpa-onnx-kws-zipformer-wenetspeech-3.3M-2024-01-01.tar.bz2
- https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17.tar.bz2
- https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/vits-melo-tts-zh_en.tar.bz2

模型路径与上游文档核对一致；本次未下载模型二进制、未制作离线安装包。旧模型仍按原安装器规则复用。若另一位 AI 提示缺文件，请提供它的具体文件名、报错和 PACKAGE_CHECK_RESULT.txt；目前无法确定它指的是哪一个缺失项。真实 Windows/macOS 3.11 环境、麦克风、GUI、联网仍未实测。
