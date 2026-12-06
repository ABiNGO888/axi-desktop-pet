# 角色 IP 擴充接口（V2.6.20）

V2.6.20 起，新角色不再需要改 Python：放一個資料夾、寫一份 `pack.json`，程式啟動時自動發現並註冊。

## 一、資料包結構

```
characters/
  meibao/
    pack.json
    assets/sprite.png
```

`pack.json` 欄位：

| 欄位 | 必填 | 說明 |
|---|---|---|
| `key` | 是 | 唯一代號，不可為 `axi`（`axi` 由程式保留） |
| `name` | 是 | 選單顯示名稱 |
| `height_cm` | 是 | 設定稿身高；90cm 對應基準 276px，其餘等比例縮放 |
| `sprite` | 是 | 透明底整身立繪，路徑相對 `pack.json` |
| `scale` | 否 | 額外微調倍率，預設 1.0 |
| `skin` | 否 | 手臂／手掌主色，取自設定稿 |
| `edge` | 否 | 手臂描邊色，取自主色壓暗 |

立繪要求：全身正面、雙腳完整、透明背景（半透明像素保留），構圖置中，不要自帶地面陰影或文字。

## 二、程式會做什麼

1. `characters.discover()` 掃 `characters/*/pack.json`，缺檔或 JSON 壞掉直接跳過，不會讓主程式起不來。
2. 注冊後由 `StaticRenderer` 接管整場繪製（`CharacterRegistry` 的合約：`renderer(pet, painter)` 畫完整角色場景）。
3. 身高換算：`display_size × height_cm / 90`，上限為視窗高度 94%，寬度超出時等比縮小，不會被切邊。
4. 待機：3.6 秒週期的 1.6px 呼吸浮動。
5. 控鼠：**不用舌頭**。游標移動超過 2px 就觸發，手臂由肩側（寬 62%、高 55%）以二次貝塞爾曲線伸向游標，長度上限 0.46×角色高，掌＋三指朝游標方向；游標停止 1 秒後收回。
6. 舉牌與任務牌：直接複用 `assets/props/claw_sign/`、`task_sign/` 的 37 幀，錨點按 `manifest.json` 的 `reference_body_height`、`pivot`、`canvas` 換算，新角色不需另畫一套牌子。

## 三、授權接入

- `license.status(root, key)` 回傳 `('owned'|'trial'|'available'|'expired', 剩餘天數)`。
- 新角色預設 `available`；`start_trial()` 會擋下「同時兩只在試用」。
- 啟動時 `license.resolve_start(root, cfg['character'])` 會把不可用的角色退回 `axi`，所以拔掉授權也不會白屏。
- 買斷／通行證由商店端呼叫 `license.grant(root, key)` 落地，屬於本機憑證，非強 DRM。

## 四、漫畫版分層（v2.6.20 已落地）

v2.6.20 已把三只角色改成漫畫版分層：`assets/head.png`、`assets/body.png`、`assets/sprite.png` 共用 886×1058 畫布、腳底 y=1040，`pack.json` 標 `"rig": "comic"` 後由 `ComicRenderer` 接管：身體 0.6% 呼吸縮放、頭部 1.2px 下沉浮動、手臂控鼠用 6px 墨線。

還沒做的 20 件：左右上臂、手掌、手指、口型、走路、專屬動作（史太龍噴火、龍寶吐舌打滾、美寶轉圈）。下一步把 head/body 再拆成手臂與五官圖層、補 `rig` 的骨骼時間軸即可，註冊與授權不用改。

## 五、審核要求

新 IP 上架前逐項驗：身高比例、拖動、邊界（多螢幕／不同縮放）、舉牌遮擋、任務牌文字換行、換班進出動畫、授權到期退回。不可把單張替代圖片當成完整角色發布。

