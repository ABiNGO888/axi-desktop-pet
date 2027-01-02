# 阿蜥桌寵 V2.6.18 · 龍寶統一骨骼圓曲度手臂（打字／滑鼠／抱頭共用肩錨點）＋吹口哨3字嘴／共享核心

> **2026-12-30 最新更新（龍寶統一骨骼圓曲度骨骼模板，跨 IP 共用核心 `animation_rig.py`）：**
> - **所有手臂動作共用同一套固定肩錨點**：全部讀 `meta.skeleton`（`rig.skeleton_arm` 左右肩 `[591,946]`／`[948,946]`），休息、打字、摸滑鼠、頭暈抱頭的肩膀在任何動作下都不漂移、不脫離身體。
> - **打字／摸滑鼠手臂（第 8 輪：直臂＋外鍵手指微朝外＋根部無破面）**：固定肩 S → 袖端 `W_sleeve` **一條直線**（`solve_straight_centerline`，κ=0；`TYPE_ARM_STYLE`／`MOUSE_ARM_STYLE` 開 `arc_straight=True`），掌部旋轉角由 `aligned_finger_deg` 二分反解使袖端切向＝掌腕帶軸＝弦線（中央帶內腕部 0° 折角）；**中央區域以外**（`finger_out_deg`：以鍵盤中心 `finger_out_center_x≈899.5` 為準 ±`finger_out_band_src=85` 帶內不偏，帶外沿 `finger_out_ramp_src=110` smoothstep 到 `finger_out_max_deg`，打字 15°／滑鼠 8°，方向＝遠離中心）手指往外微微撇開；靠近休息指尖時外撇權重自動淡出（`finger_out_rest_x`），點按縮回不跳指。手掌剛體不變形（打字 `hand_scale=0.88`／滑鼠 0.80），指尖落點誤差 <0.05px。袖寬＝掌腕帶半寬（無台階）、描線 `ink_boost_src=1.7` 適中加粗、肩點 `meta.skeleton` 固定；抱頭維持單弧 `HUG_ARM_STYLE`。
> - **肩部不出身體、肩點固定、根部無破面（第 8 輪）**：打字／摸滑鼠袖根改走共享 `animation_rig.reveal_straight_arm_root(out, rect, sil, belly, …, pad_px=_STRAIGHT_ROOT_PAD_PX=36, fade_px=24)`（`sil=loonbao_ip._body_silhouette()` σ1.0、`belly=loonbao_ip._body_belly_mask()` 白肚皮 whiteish σ1.6）：**黃胸／描線區域**在中心線尚未冒出前完全隱藏（連同 S 處平切端蓋，不畫黑線橫過胸口、肩角不出身體輪廓）；**身體輪廓外**自 pad 之後可見（袖管沿身體輪廓軟邊從軀幹後面長出，無台階）；**白肚皮**上可見（手臂在肚皮前）；在中心線首次碰到肚皮／離開輪廓（弧長 `t_vis`）前的 `fade_px=24` 短帶內把黃色遮罩淡出，之後全程在最前（可跨過肚皮下到腿/鍵盤）；若中心線全程不離開黃胸也不碰肚皮（如 Space 貼肚皮右側直下）則 `t_vis = pad + 2*fade = 84` 於肩下短距離柔和淡入。**移除原本 `clip_root_outside_silhouette` 硬裁**（那是肩根白色階梯缺口／破面的來源），身體輪廓線保持連續、肩點 S 不動。抱頭維持 `merge_root_behind_torso` 深度融合。
> - **肩部破面跟隨身體傾斜修正＋手掌描邊加粗（第 9 輪）**：查明「變形時肩部破面」根因——肩點 S 本身無位移、無轉向（`meta.skeleton` 固定、手臂 painter 繞腰 `_apply_waist_rigid` 剛轉），但身體經 `_warp_body_image` 非剛性變形（y<1000 剛轉、1000~1190 漸變、hips 1190 固定），摸鼠激活時 `lean_deg=lean_dir*mouse_w*12°` 令身體側傾，第 8 輪靜態 `_body_silhouette()`/`_body_belly_mask()` 未跟隨 → 遮罩邊界與實繪身體錯位 20+ 源像素，肩根被切平、頸側露袖根黑線頭。修正：`reveal_straight_arm_root` 新增 `mask_warp=(ang_deg, waist_x, waist_y, y_rigid, y_fixed)`（`loonbao_ip._reveal_mask_warp(st, ang_body)`，|ang|>0.04° 時回傳）：ROI 像素先由手臂局部 s 剛性旋轉 q=R(ang)s、再 2 次逆變形迭代回源座標取 sil/belly → 遮罩與傾斜後身體對齊；並改 front/behind 雙模式：front（中心線碰肚皮或終點在軀幹內：中央鍵／縮回休息位等）根部以 `front_pad_px=10`＋`front_fade_px=30` smoothstep `sh` 由胸口黃羽化長出，`keep=sh*clip(sil+(1−sil)*out_ramp)`（胸口不再被直線切平）；behind（摸鼠／外側鍵橫向離開）沿用第 8 輪分層；兩模式輪廓外統一 `out_ramp=smoothstep((proj−(t_out−exit_lead_px=46))/fade_px)` 消除頸側線頭短樁。手掌描邊加粗：`BONE_ARM_STYLE['ink_boost_src']` 1.7→2.2，新增 `hand_ink_extra_src=1.0` 於 `BoneArmTemplate.__init__` 對腕行以下手掌再 `thicken_ink_stroke` 一次（不動腕帶量測與袖條寬匹配）。
> - **手臂永遠最上層＋肩根羽化（第 10 輪，取代第 8/9 輪身體遮罩分層）**：用户反馈「图层关系都没搞好，手应该在最上面那一层，它经常会破面，然后到下面那个图层」。渲染顺序本就是 back（身體/臉）→ props（鍵盤/滑鼠）→ front（手臂/便簽），但第 8/9 輪 `reveal_straight_arm_root` 用身體輪廓/黃胸/肚皮遮罩做 alpha 遮蔽（behind 模式黃胸上隱藏、front/out_ramp 輪廓外收邊、mask_warp 跟隨傾斜），手臂跨過軀幹/輪廓時被挖空 → 看起來像穿到下一層並出現切口破面。第 10 輪起 `reveal_straight_arm_root(out, rect, shoulder, center_pts, pad_px=10.0, fade_px=30.0)` 移除全部身體遮罩（sil/belly/dx/dy/kx/mask_warp/front_pad/front_fade/exit_lead 全刪）：只保留固定肩 S 處袖根方形端蓋的羽化 `keep=smoothstep((proj−pad_px)/fade_px)`（`proj`＝沿手臂中線距 S 的源像素距離），超過 pad+fade=40px 後整條袖/掌 100% 不透明，任何時刻都畫在身體、臉、鍵盤滑鼠之上，不破面、不掉層。常數 `_ARM_ROOT_PAD_PX=10.0`、`_ARM_ROOT_FADE_PX=30.0`；手掌描邊維持第 9 輪 `ink_boost_src=2.2`＋`hand_ink_extra_src=1.0`。
> - **肩部接上＋手腕无折角（第 11 輪，修「手一直沒有連接上、交界處破面」）**：用户反馈「手一直都是沒有連接上，然後有破面，交界處有問題」。1) 腕部：`BoneArmTemplate.solve` 對齊後不再加 `finger_out_deg` 外撇（kink=0°，手指朝外由爪自身腕軸偏移 +12.75°/−1.25° 提供），手掌頂部 10 行 alpha 淡出移除（完整不透明蓋在袖管上），`hand_ink_extra_src` 改由 `_thicken_ink_stroke_rows` 在 wrist_row+0..12 行 smoothstep 漸入 → 腕部 V 形缺口/台階/鬼影消失。2) 肩部：新增 `_shoulder_socket`/`_draw_shoulder_socket`——從原始休息手臂 `arm_left.png`/`arm_right.png` 裁肩窩墊片（x∈[S.x−78,S.x+78]、y∈[925,1018]，y 978→1016 羽化）畫在管狀袖之下，肩角永遠被黃色肩根蓋住、墨線從下巴陰影下開始。3) 管狀袖本體 `_ARM_ROOT_PAD_PX=0.0`/`_ARM_ROOT_FADE_PX=12.0` 極短羽化後全不透明壓在最上層；新增 `_clip_arm_root`（呼叫 `clip_root_outside_silhouette`，`_ARM_ROOT_CLIP_LEN_SRC=26.0`、`_ARM_ROOT_CLIP_FADE_PX=22.0`）只在距肩 S 前 26 源px 把探出身體輪廓的袖根角修回輪廓內，之後不再遮罩。8 套單測全 PASS。
> - **頭暈抱頭：手全程在最上層＋肩部連接無痕＋手臂略加長（第 12 輪）**：用户反馈「这个动作手图层在上，连接处注意，手可以稍微长些」。1) `_draw_dizzy_arms` 移除 `merge_root_behind_torso`（它把袖管藏在軀幹/臉頰黃色後面，肩根被切斷、螢幕上手臂像從臉頰旁憑空冒出），改與打字／摸鼠相同的頂層管線：`reveal_straight_arm_root(pad 0 / fade 12)` 後直接 `drawImage` 壓在最上層，整條 C 弧袖管雙墨線完整可見；不呼叫 `_clip_arm_root`（其 22px 淡出會在袖外線與軀幹輪廓交會處留下發虛缺口），也不加 `_draw_shoulder_socket`（抱頭角度抬起的袖根自帶肩角，墊片反會在胸前留一條孤立短墨線）→ 袖外線順接軀幹輪廓、無破面。2) 手臂略加長：`HUG_ARM_STYLE` 新增 `hug_reach_out_src=6.0`、`hug_reach_up_src=42.0`，`hug_bone_params` 的 hold 目標 `hold_K = head_sides + (side_sign*out, -up)`（沿 u 連續），手掌從臉頰升到太陽穴/眼睛高度（左 `[476,552]`／右 `[1060,552]`，半徑 +11%）；`_DIZZY_TIP_SRC` 同步。手掌 0.80 不放大、單弧 C1、肩點 `meta.skeleton` 固定不動。8 套單測全 PASS。
> - **頭暈搖頭晃腦：兩端分開的骨骼——肩/腋窩釘在軀干、手掌釘在頭（第 13 輪）**：用户反馈「他在摇头晃脑的时候，他的胳肢窝，肩部连接处，要保持着跟身体连接，手掌跟头连接，两个是分开开的，你现在是手掌抱着脑袋一起转，然后整个手手臂是断掉的」。根因：`_warp_body_image` 的頭部點動（`nod_px`，暈眩時 `(cos phase−1)*4px ∈ [−8,0]` 窗口px）只作用於 src y≤780 的剛性頭部（涵蓋 `head_sides` 掌心目標），肩部（y946，低於 `_DOZE_NOD_FIXED_SRC_Y=900`）完全不吃 nod；但舊 `_draw_dizzy_arms` 用 `_apply_waist_rigid(p, st, ang, nod)` 把整層手臂（含袖根）一起上下平移 → 手掌隨頭走、袖根卻從肩/腋窩滑開，交會處斷開。修正（重做骨骼端點）：1) 手臂圖層只在「軀干座標系」畫（`_apply_waist_rigid(p, st, ang, 0.0)`，不套 nod），肩端＝固定 `meta.skeleton` 肩點永遠焊在軀干上；2) 新增 `_dizzy_hold_offset_src(st, ang, nod)`：把頭部骨骼的 nod 位移以軀干座標系表達 `R(−ang)·(0,nod)/scale`（源px），只加在掌心目標上；3) 共享核心 `animation_rig.hug_bone_params(..., hold_offset=(ox,oy))` 僅移動 hold（掌心）端點、S 不動、u=0 休息位不變（設 0 回退），單弧 rig 每幀依 S→移動後 K 重新解算長度/肘擺/曲率；4) 頭暈時手掌全程跟著頭點動、手臂伸縮補位、肩根釘死。8 套單測全 PASS。
> - **打字/摸鼠腋窩十字線＋頭暈抱頭連接處下移（第 14 輪）**：用户反馈「他的胳肢窝还是不对，你把胳肢窝的线条收一些，不要有这种交叉的奇怪的十字线」「手臂与身体连接处位置下移些，固定锚点，不要裂开」。Part A 根因：r11 起在袖子下画的「休息臂根补丁」（`_draw_shoulder_socket`）自带休息臂原画墨线，旋转后的袖子墨线从旁穿过 → 腋窝叉/十字与墨结，另 root fade 22px 留淡色楔形缝；修正：`_draw_mouse_arm`/`_draw_rig_arm` 移除 `_draw_shoulder_socket` 调用，`_ARM_ROOT_FADE_PX` 12→8、`_ARM_ROOT_CLIP_LEN_SRC` 12→8、`_ARM_ROOT_CLIP_FADE_PX`→0（硬裁），切缝藏在身体轮廓内、袖子越出轮廓处已 100% 不透明。Part B：`HUG_ARM_STYLE` 新增 `hug_anchor_drop_src=50`（抱头专用锚点 `hug_shoulder(meta, side, style)` = 标准肩 +(0,50)，y 946→996，仍在躯干刚体区 y<1000 随躯干 1:1 转，标准肩不动）；新增 `hide_hug_inner_root(out, rect, sil, shoulder, target, side, zone_src)`：在根区（`hug_inner_hide_zone_src` 左 76~96px / 右 58~76px）把「靠躯干一侧且落在身体剪影内」的袖子像素渐隐融化 → 内墨线融进胸口、外墨线连续顺接躯干轮廓，无缺口/台阶/光晕；袖子仍全程最上层、不加遮罩/补丁。8 套单测全 PASS。
> - **手臂第 15 輪：手掌朝下摸鼠＋按鍵可達上限＋肩錨下移＋抱胸去雙下巴線＋描邊加粗（第 15 輪）**：用户反馈「手每次变形后黑边太细」「手的长度要有限制，按不到的就不按了」「伸长时肩部太靠上快切到脸，往下一些」「抱胸没叠好图，把脸和身体截进去变两个脸的线」「按鼠标的手翘小指、方向朝左，转手掌角度让手掌朝下、两指按鼠标键」。① 肩锚下移：`assets/ips/loonbao/meta.json` 标准肩 `skeleton/arms/anchors` 六處 y 946→986（x 不變 591/948，仍在躯干刚体区 y<1000），`HUG_ARM_STYLE['hug_anchor_drop_src']` 50→10（抱头锚点仍=996）；② 可達上限：`TYPE_ARM_STYLE['max_reach_src']=540`（rest 臂長 285 的 1.9×，與滑鼠臂 461–533 同量級），`loonbao_ip._draw_rig_arm` 在解析 mode 後量 `hypot(K_src−S_src)`，超過就清空 mode/target（手不回縮、維持 rest 或收回先前一戳）；③ 滑鼠手掌朝下：`MOUSE_ARM_STYLE` 增 `force_finger_deg`/`wrist_ball_joint`/`cuff_overlap_src=0`，`_MOUSE_HAND_OUT_DEG` 14→20，`BoneArmTemplate.solve` 在 force_finger_deg 時保留傳入的 finger_deg；新增 `_apply_wrist_ball`：以腕帶半寬 R 為半徑在腕列上方拼半圓球節（黃底＋墨邊），袖口止於腕心、兩側袖線與球相切，任意掌角下腕部輪廓連續無 V 缺口；④ 抱胸去雙線：`_build_loonbao_idle_assets._strip_crossed_chin_arc` 把參考圖殘留的下巴墨弧（圖層頂邊）改繪成柔和陰影漸層（顏色取墨線下方手臂陰影、alpha 沿平滑後的頂部輪廓 0→1 羽化，左右兩端以 x_out 漸變保留與手臂外輪廓相接的墨角），builder 重新生成 `arms_crossed.png`；⑤ 描邊加粗：`BONE_ARM_STYLE['ink_boost_src']` 2.2→2.9、`hand_ink_extra_src` 1.0→0.0，`MOUSE_ARM_STYLE['ink_boost_src']=3.6`、`HUG_ARM_STYLE['ink_boost_src']=4.4`，渲染袖/爪墨寬 11.5–13.5 src px 對齊休息臂原畫。測試：`_test_animation_rig`（球節/force_finger_deg/墨量/上限樣式值）、`_test_loonbao_idle`（肩 y=986、抱頭 996、`arms_crossed.png` 頂部無墨線、遠鍵 skip）、`_test_loonbao_ip`、`_test_loonbao_type_poses` 同步；8 套單測全 PASS。
> - **手臂第 16 輪：專用 Q 版握鼠爪＋肩錨上移＋打字可達上限 548（第 16 輪）**：用户反馈「肩膀又掉太下来了，再上去一点」「手掌不会有那条线在掌上：手往左撇，会看到一点大拇指，三根指头往下去握住滑鼠，手指短、Q 版、细致画出来」。① 专用握鼠爪原画：`_build_loonbao_idle_assets.build_mouse_rig_arms()` 在绑在腕带的局部 (u,v) 坐标程序化绘制握鼠爪（三根短指沿掌心侧下垂、内侧露一点拇指、无掌上横线、黄底＋墨边），精确仿射逆映射贴回腕带下方，袖口与袖同轴；生成 `arm_left_mouse_rig.png`/`arm_right_mouse_rig.png`，写入 meta `arms.*.variants.mouse_rig`（含 `tip_src` 接触点）；② 模板：`BoneArmTemplate(..., tip_xy=)` 支持显式指尖；`_mouse_arm_templates` 改用 `mouse_rig` 变体并传 tip；`MOUSE_ARM_STYLE` 关闭 `force_finger_deg`/`wrist_ball_joint`、`cuff_overlap_src=6.0`，握鼠臂回到「弦轴＝腕带轴」零折角直臂，不再需要球节半圆帽；③ 肩锚：meta 六处肩 y 986→970（x 不变 591/948），`HUG_ARM_STYLE['hug_anchor_drop_src']` 10→26（抱头锚点仍 996）；④ 可达上限：`TYPE_ARM_STYLE['max_reach_src']` 540→548（肩位上移后右 Q 距肩 541.1 仍需按得到，远键 Digit1 566 仍跳过）。測試：`_test_animation_rig`（握鼠爪对齐/无球节/对齐角）、`_test_loonbao_idle`（肩 y=970、mouse_rig 资产与 tip 镜像、Q 可按）、`_test_loonbao_ip`（肩落差 35）同步；8 套單測全 PASS。
> - **手臂第 17 輪：摸鼠爪手指改朝外（不再往內凹）**：用户看第 16 輪實機截圖後反饋「你讓他摸滑鼠的手指朝外，不要往內凹，感覺很奇怪，你手指的部分重新處理」。① `_build_loonbao_idle_assets.MR_PAW['fingers']` 重畫：第 16 輪三指指尖全部往 +u（拇指／身體內側）偏（+3.8°/+25.6°/+43.3°），看起來往內勾；本輪改成三根短指筆直朝 −u（外側）扇開：小指 (−27,40)→(−45,82) 偏 −23°、中指 (−2,43)→(−16,93) 偏 −15.6°、食指 (23,41)→(14,86) 偏 −11.3°，拇指 stub 不變仍在 +u 側露出一點；② 重跑 `build_mouse_rig_arms()`：`arm_left_mouse_rig.png`/`arm_right_mouse_rig.png` 與 meta `variants.mouse_rig`（`tip_src` 接觸點改到新的中指尖，bbox 739→725 寬）自動重算；③ 腕帶軸仍與袖弦對齊（零折角直臂），`wrist_axis_off_deg` 由 −15.84°（指向內側）變成 +10.79°（偏外側，與打字爪 +14.73° 同向），指頭在畫面裡比手臂線再往外偏約 10°；④ 測試同步：`_test_animation_rig._assert_mouse_grip_arm` 新增「握鼠爪 offset 必須朝外（off×out_sign<0）」，ms 段斷言由 `off*out_sign>10` 改為 `off*out_sign<-10`，註解更新。8 套單測全 PASS；真實管線 684/315 窗、源分辨率驗收均確認三指扇形朝外、拇指仍露出、接腕無破面。
> - **手臂第 18 輪：大拇指重畫＋手指壓到滑鼠按鍵＋龍寶滑鼠縮小**：用户看第 17 輪實機截圖後反饋「這個大拇指好像中間有一截斷掉，你大拇指畫清楚一點，然後我要他的手指頭是摸到滑鼠的按鍵上，你再往前一點，然後滑鼠可以做的小一些」。① 根因：第 18 輪把拇指畫進掌心同一張 mask 後，拇指仍被 `build_mouse_rig_arms()` 的 warp 畫布右邊界（w0 = 打字臂 bbox 寬）裁平，尖端缺一截像斷掉；已把 warp 畫布右側加寬 36 px（`w_new = w0 + 36`），拇指改成更圓潤飽滿的拇指葉（`th_tip_u/v = 60/54`、`th_r0/r1 = 13.4/12.6`），與掌心同一條連續墨線、無橫線切斷；② `loonbao_ip._MOUSE_TOUCH_UV` 由 (0.23,0.29)（滑鼠左上邊緣）移到 (0.30,0.34)（左鍵按鍵面上），三指指尖落在按鍵上、手整體再往前一點；③ `main.py::_draw_props` 滑鼠段新增龍寶專用縮放：`_shift.current == 'loonbao'` 時 `scale_h` 再乘 `props.mouse.loonbao_scale`（預設 0.85，可在 config 覆蓋），阿蜥維持原尺寸不變（684 窗：阿蜥 73×68、龍寶 62×58；315 窗龍寶 29×27）；④ 重跑 `build_mouse_rig_arms()`：左 bbox [539,935,736,1329]／右 [805,935,1002,1329]（寬 197），`tip_src` 不變；8 套單測全 PASS。
> - **龍寶第 30 輪：按鍵肩部圖層修復＋吐舌重畫＋打瞌睡 4 次點頭深睡呼吸＋甦醒動畫（v2.6.40）**：① 龙宝按键时肩膀外轮廓缺口／内侧墨线悬空修复——打字袖改回「整条最上层正常模式贴图」，取消 allow-mask 肩部裁切与淡出带，新增 `_arm_melt_inner_root` 只在身体剪影内把袖根内半边墨线沿 S→掌 方向在源坐标 15→75px 带内柔和渐隐（外侧与 d>75 完全不动），外轮廓贴回原画、腋下内线从胸口自然长出（18 键逐键断言）；② 吐舌头表情 `mouth_wink_tongue.png` 重画：舌头加宽约 2 倍、加长约 1.6 倍，带圆润舌尖与中缝（wink 与 curious 共用）；③ 打瞌睡重做：`_DOZE_NOD_COUNTS=(4,)` 固定点 4 次头——第 1 次点头时眼已閉 80%、第 2 次点头全閉（程序化 `_draw_eyes` 眼瞼＋睫毛弧），第 3、4 次点头後進入深睡：頭再垂下（`_SLEEP_DROOP_FRAC=0.042`）微微歪一邊（`_SLEEP_TILT_DEG=4.2°`）＋緩慢呼吸起伏（週期 3.8s，±0.015*char_h 點頭位移＋±1.1° 微傾），深睡時頭圖層同樣壓在靜止手臂之上；④ 睡著後隨機睡 1–5 分鐘（`idle_actions.loonbao.sleep_seconds=[60,300]`，舊存檔 12–22 秒由 `ensure_shared_actions` 自動遷移）；任何電腦操作（打字／滑鼠／點擊／拖拽）或自然到點都會醒，醒來先播兩幀甦醒動畫（每幀 0.62s：微微張眼往左看→往右看，頭頂「?」，`scene='wake'`，`procedural_eyes`＋`eye_lid` 由 0.86 張開到 0.10）然後才恢復正常表情動作。測試：`_test_loonbao_ip.py` 17 OK（新增 round30 用例）、`_test_loonbao_expression.py` 16 OK、`_test_loonbao_idle.py` 21 OK、`acceptance_loonbao_expr.py` 40 PASS／0 FAIL、`_test_ip_action_parity.py` 全 PASS。
> - **龍寶第 31 輪：吐舌改張口＋暈頭右臂腋下縫隙修復（v2.6.41）**：① 吐舌頭表情 `mouth_wink_tongue.png` 改為「張開的嘴裡吐出大舌頭」——以 `mouth_laugh.png` 的大張口碗狀口腔為底重新合成，不再是閉唇微笑透鏡＋舌頭掛在下面；舌頭沿用第 30 輪 4× 超採樣大舌（粉紅內寬 68px、內長 140px、圓潤舌尖＋中縫），舌根藏在張口暗腔、穿過下唇中央垂下（opaque bbox x 645–866、y 807–1051，嘴部行寬 222px，舊版 149px）；wink 與 curious 共用；② 暈頭雙手抱頭時畫面右邊手臂腋下露背景縫修復：右臂原畫掌腕軸與左臂不對稱，同一目標下右臂解出外弓 85px（左臂 53px），袖內墨線懸在軀幹剪影外 24–32px；`animation_rig.solve_single_arc_centerline` 新增 style 鍵 `arc_bow_max_src`（單弧外弓矢高上限，預設 0 停用；pool 依 best→good→smooth→valid 逐級放寬取第一個有候選者），`HUG_ARM_STYLE['arc_bow_max_src']=56.0` 封頂後右臂外弓 51–56px、全程內墨線壓在身體剪影內 ≥4px（實測 8–17px），左右對稱貼緊臉頰、腋下不再露背景。新增 `_test_loonbao_ip.py::test_round31_tongue_open_mouth_and_dizzy_right_arm_no_gap`（18 tests OK）。
> - **龍寶第 32 輪：吐舌嘴型回調為「閉嘴微笑＋大舌頭」（v2.6.42）**：用戶確認「閉嘴微笑吐出舌頭比較可愛」——`assets/ips/loonbao/expr/mouth_wink_tongue.png` 還原為第 30 輪版本（閉唇微笑透鏡嘴型＋4× 超採樣大舌頭，opaque bbox x 681–829、y 819–1019，嘴部行寬 149px），撤回第 31 輪的張口大笑嘴版本；第 31 輪的暈頭右臂腋下縫修復（`HUG_ARM_STYLE['arc_bow_max_src']=56.0`）維持不變。`_test_loonbao_ip.py::test_round31_tongue_closed_smile_and_dizzy_right_arm_no_gap` 改為斷言閉嘴嘴型（嘴部行寬 120–165px、暗腔行寬 ≤165、粉紅舌頭 >8500、舌尖 y 1012–1030）＋右臂封弓（bow≤56.5、右袖內緣剪影內≥4px、左右弓差≤8px），18 tests OK。
> - **龍寶第 33 輪：吐舌嘴型改「閉嘴微笑弧線＋大舌頭」（v2.6.43）**：用戶指出暗色透鏡版仍像張嘴（「嘴吧是微笑，你這樣還是張嘴了」）——`assets/ips/loonbao/expr/mouth_wink_tongue.png` 重新合成：底用 `mouth_neutral.png` 的閉嘴微笑弧線（178px 寬、13px 粗，bbox x 667–844 y 844–868，畫在最上層讓微笑線完整），大舌頭（4× 超採樣、圓潤舌尖＋中縫，舌根藏弧線後、舌尖 y 1023）從微笑線中央下方吐出；完全沒有暗色口腔／透鏡（暗色像素 6386，張口版 18512、透鏡版 10217）；wink 與 curious 共用。第 32 輪的「還原透鏡版」作廢；第 31 輪暈頭右臂封弓修復維持。`_test_loonbao_ip.py` 18 OK（`test_round33_tongue_closed_smile_and_dizzy_right_arm_no_gap`：bbox 頂 838–850 為微笑弧、弧行寬 155–192、弧下 876–920 只准舌頭 ≤115px、暗色總量 ≤8000、暗色 800–875 ≤3500、粉紅 >8500；右臂封弓斷言不變）。
> - **龍寶第 34 輪：新增「好吃」表情（瞇眼＋嘴巴右下角吐舌頭）（v2.6.44）**：用戶「舌頭從微笑的嘴下伸出來往下，遇到好吃的也可以從嘴巴右下角伸出舌頭+瞇眼」——①主吐舌維持第 33 輪定稿（`mouth_neutral` 微笑弧線下方向下垂舌）。②新嘴型 `assets/ips/loonbao/expr/mouth_yummy_tongue.png`：上層仍蓋整張閉嘴微笑弧線（弧線像素與 `mouth_neutral` 原樣一致），下層 4× 超採樣舌頭（L=118、W_NECK=24／W_BULB=42／R_TIP=42／THICK=11，軸向右下傾 26°，舌根樞紐在嘴角 (832,850)）從「嘴巴右下角」伸出往下，bbox x 667–906 y 844–959、粉紅 4350 全在 x≥826（中線 755.5 右側、原弧線右端 844 之外）。③新 mood／preset `yummy`：`TEXT_MOODS['yummy']=('eyes_happy','mouth_yummy_tongue','sparkle',0.6)`、`EXPR_PRESETS['yummy']`（`loonbao_ip._EXPR_PRESETS['yummy']` 同步）；瞇眼用 `eyes_happy`（⌒⌒ 彎彎笑眼）。關鍵詞：好吃／好好吃／超好吃／真好吃／好吃極了／美味／人間美味／佳餚／可口／好香／真香／香甜／流口水／嘴饞／解饞／開胃／食指大動／色香味／想吃／好想吃；yummy／delicious／tasty／mouthwatering／mouth-watering／scrumptious／delectable／savory／savoury／finger-licking；おいしい／美味しい／おいしそう／美味しそう／うまい／美味い／絶品；맛있／맛집／냠냠／꿀맛／먹고 싶／군침；emoji 😋🤤；否定詞（不好吃／不美味／難吃／not delicious／まずい／맛없…）不觸發。`MOOD_PRIORITY` 把 `yummy` 排在 `star` 前（「好美味」原本被 star 的「好美」誤判，現正確變 yummy）。`_test_loonbao_expression.py` 17 OK（新增 `test_round34_yummy_corner_tongue_and_squint_eyes`）、`_test_loonbao_ip.py` 18 OK、`_test_loonbao_idle.py` 21 OK、`_test_ip_action_parity.py` ALL PASS、`acceptance_loonbao_expr.py` 40 PASS／0 FAIL。
> - **龍寶第 34 輪修訂：好吃小舌頭縮小成「半圓多一點」的圓舌球（v2.6.45）**：用戶「舌頭小一點，只要露出半圓多一些的部分，舌根不要變小，跟半圓半徑一樣大」——`assets/ips/loonbao/expr/mouth_yummy_tongue.png` 重建：舌頭改成**半徑 R=36 的圓**（直徑 72、半寬 36＝R，舌根不變窄），圓心 (814,868.5)，以微笑弧線下緣裁切，只露出半圓多一點（粉紅 bbox x 789–838 y 859–892、1131 px；舌頭整體 x 778–849 y 855–903、高 49＝R+13；最寬列 72＝2R）；弧線右端 (x>844) 不裁切，讓舌球圓肩自然收在嘴角旁；整張 `mouth_neutral` 閉嘴微笑弧線仍蓋在最上層。表情編排（`yummy`＝`eyes_happy`＋`mouth_yummy_tongue`）不變。`_test_loonbao_expression.py` 17 OK（`test_round34_yummy_corner_tongue_and_squint_eyes` 幾何斷言更新：xs.max 846–860、ys.max 895–912、粉紅 900–2500、中線左側 0、最寬列 46–54（＝粉紅直徑 50）、露出高度 30–44）、`_test_loonbao_ip.py` 18 OK、`_test_loonbao_idle.py` 21 OK、`_test_ip_action_parity.py` ALL PASS、`acceptance_loonbao_expr.py` 40 PASS／0 FAIL。
> - **龍寶第 42 輪：開放式肩根＋手袖一體（v2.6.51）**：用戶連三次回饋（附 227×251 與 220×256 實機截圖，v2.6.50 封閉圓帽肩＋封閉圓頂掌）「肩部銜接處不是封閉線條，手掌也不是封閉線條都是錯的!」「手臂粗細不用調了，注意肩膀部位不要出身體外」「手與手臂是連起來的，不是封閉線條，肩部也不是封閉線條」——原話是規格要求，r40/r41 做反了方向。① 封閉肩帽退休：`TYPE_ARM_STYLE`／`MOUSE_ARM_STYLE` 的 `root_cap=False`（膠囊圓帽不再畫）；打字袖根回到 r28 開放式管口＝`reveal_straight_arm_root(pad0/fade8)` 羽化＋`_clip_arm_root`（`_ARM_ROOT_CLIP_LEN_SRC=8` src 以身體剪影軟裁，肩膀不出身體外）＋`_clip_arm_shoulder`→`_arm_melt_inner_root(15→75)` 內側墨線融進胸口黃色；S 後方（proj<0）零像素、肩部沒有任何封閉弧線。② 封閉圓頂掌退休、手袖一體：`wrist_ball_joint=False`（不呼叫 `_apply_wrist_ball`，無 `ball_radius_src`／`wrist_closed_cap`），打字爪回到原畫開口爪（`paw_pivot=（84.67,14.0）`／左 `104.39,14.0`），`force_finger_deg=True`（手指平的往下）、`cuff_overlap_src=0`、`sleeve_taper=1.16` 保留（用戶說粗細不用再調）。新增 `wrist_join_open`：`solve()` 在 `arc_straight` 時取弦 `d=unit(W−S)`（精確穿過腕樞紐 W），`cos=|d·wd|`、`sin`（wd＝腕軸＝finger_deg+wrist_axis_off_deg 方向），`b_half=wrist_band_half_src×hand_scale`、`h0=paw_pivot[1]×hand_scale`，`need=b_half·sin−h0·cos+wrist_join_pad_src(1.0)`，`ov=max(cuff_overlap_src, min(need, wrist_join_max_src 26.0))`，`W_sleeve=W+d·ov`：袖管沿同一條弦越過 W 伸到掌下（爪畫在上面 alpha-over）補滿手腕外彎的 V 楔口 → 袖外墨線直接交到爪自身墨線，手腕沒有橫線/環/圓頂，輪廓是一張連續的手＋袖。實測 60 鍵 ov：θ=0→0、KeyQ→約 11、Shift→約 15.6、ControlLeft→26（封頂）。③ 測試：`_test_animation_rig.py` `_assert_straight_arm` 改 r42 合約（paw_pivot[1]==14、無 ball 屬性、弦過 W、ov==公式重算值、taper>1.05、half_root==half_width×taper、TYPE/MOUSE root_cap False、wrist_join_open True）全 PASS；`_test_loonbao_ip.py` 24 OK（`test_round42_open_shoulder_and_wrist_join`：root_cap False、`_ARM_ROOT_CLIP_LEN_SRC==8`、5 鍵實渲染＋管線後——S 後零像素、根部羽化、剪影外零像素、內墨 melt 公式逐像素吻合、袖＋開放掌單一連通域；`test_round39_typing_vertical_paw_and_long_reach_on_top` 改無球節＋60 鍵 runtime finger_deg 0／kappa 0／指尖誤差<0.6／層級順序；`test_round40_42_tapered_sleeve_open_paw_wrist_join`：直臂無帽頂、直臂寬 104→92 單調、60 鍵弦過 W、ov==b_half·sin−h0·cos+pad、最大 ov≥15）；`_test_loonbao_idle.py` 21 OK、`_test_loonbao_expression.py` 17 OK、`_test_loonbao_type_poses.py` 5 OK、`_test_typing_single_hand.py` 8 OK、`_test_ip_action_parity.py`／`_test_rest_pose.py`／`_test_elbow_zzz.py`／`_test_user_arms.py`／`_test_desktop_typing.py`／`_test_v2617.py`／`_test_sign_animation.py`／`_test_tongue_contacts.py`／`_test_pet_interaction.py` 全 PASS、`acceptance_loonbao_expr.py` 40 PASS／0 FAIL。對照圖 `r42f_sheet.png`（6 鍵：Space／KeyQ／Shift／ControlLeft／KeyN／Enter，肩部 4× 放大＋227 尺度全身）。
> - **龍寶第 40/41 輪：錐形袖管（上臂略粗）＋封閉圓頂手掌＋肩帽下移不埋進下巴線（v2.6.50）**：用戶附 220×256 實機截圖（v2.6.49 右臂斜伸按鍵）三點回饋「肩部銜接處不是封閉線條，手掌也不是封閉線條，手臂要有些些粗細分別（越上臂越粗一些些，不是生硬的柱狀体）」。① 錐形袖管：`BONE_ARM_STYLE` 新增 `sleeve_taper`（預設 1.0），`TYPE_ARM_STYLE['sleeve_taper']=1.16`；`BoneArmTemplate.render` 的袖管半寬沿臂由腕端 `half_wrist`（＝手腕帶半寬×hand_scale，不變）線性收到肩端 `half_root = half_wrist×1.16`（=`_hw_at(s)`，逐像素 strip u 縮放同步用 `hw_s`）→ 肩 52.6／腕 45.35 src 半寬（實測直臂寬 104→92 src px 單調收窄），不再等寬柱狀；b 新增 `sleeve_half_root_src`／`sleeve_taper`。② 封閉圓頂手掌（r40）：`_apply_wrist_ball` 重寫——量掌腕列自身剪影半寬/中心得 `R=mean+0.4`，以 3× 超採樣畫一顆完整圓頂（黃填色＋`ink_w` 墨邊環，軸心＝腕 pivot），再把 type 爪原畫像素疊在圓頂下半 → 舊 r39 半圓球節的弦線（袖口橫弧）與球節↔腕列台階消失，掌輪廓是單一封閉圓頂（`wrist_closed_cap=True`、`ball_radius_src=R`）。③ 肩部封閉線條（r41）：量測 body.png 肩部下巴墨線帶（左肩 x591 底 ~920、右肩 x948 底 ~914；墨線帶 905–924）後發現 r38/r39 的 `root_cap_ext_src=22`（帽頂高出 S (22+R)≈67–75 src）與 r40 錐形後 R=52.6 會讓帽頂 y≈895–903 直接埋進/穿過下巴墨線帶 → 帽弧與下巴墨線同色相融＝「不是封閉線條」。對策：`root_cap_ext_src` 改為**有號**（`_paint_root_cap` 不再 `max(0,…)`；C = S − dir·ext）：TYPE／MOUSE 設 `-14.0` → 帽心落在 S 下方 14 src，帽頂只高出 S (52.6−14)=38.6 src（y≈931）；S..帽心之間袖管半寬改成與圓帽同截面 `sqrt(R²−(s_eq−s)²)`（`s_eq=−ext`）再開始收窄，圓帽與袖線相切無台階。驗證：60 鍵（含近乎垂直的 Space／Enter／KeyY，θ∈[−1.3°,+36.8°]）帽頂＝最上不透明列全部停在下巴墨線帶下緣之下（最小 5 src、r41 前為 −25~−19 src 即埋在墨帶內）→ 肩部讀起來是封閉圓帽；手指維持 r39 平直往下（finger_deg 0）、指尖誤差 <0.05、kappa==0、長伸手仍最上層。④ 測試：`_test_animation_rig.py` `_assert_straight_arm` 改為 r40/41 合約（dome 半徑貼合 wrist_band、`wrist_closed_cap`、`sleeve_taper>1.05`、`half_root==half_width×taper`、`root_cap_ext_src<0`）全 PASS；`_test_loonbao_ip.py` 24 OK（round38 測試改為有號 ext＋R=half_root 取樣；round39 改為 dome 貼合手腕帶＋`sleeve_taper==1.16`；新增 `test_round40_41_tapered_sleeve_closed_paw_and_shoulder_cap_under_chin`：錐形單調收窄、帽頂座標＝S−dir·(R+ext)、帽頂墨邊/黃心、60 鍵帽頂與下巴墨線帶間距 ≥4 src）；`_test_loonbao_idle.py` 21 OK、`_test_loonbao_expression.py` 17 OK、`_test_loonbao_type_poses.py` 5 OK、`_test_typing_single_hand.py` 8 OK、`_test_ip_action_parity.py`／`_test_rest_pose.py`／`_test_elbow_zzz.py`／`_test_user_arms.py`／`_test_desktop_typing.py`／`_test_v2617.py`／`_test_sign_animation.py`／`_test_tongue_contacts.py`／`_test_pet_interaction.py` 全 PASS、`acceptance_loonbao_expr.py` 40 PASS／0 FAIL。對照圖 `r41_right_KeyQ_shoulder.png`／`r41_right_Space_shoulder.png`／`r41_left_KeyN_shoulder.png`／`r41_right_KeyQ_paw.png`／`r41m_left_mouse.png`。
> - **龍寶第 39 輪：打字爪「手指平的往下」＋球節手腕＋長伸手永遠最上層（v2.6.49）**：用戶附 122×120 實機截圖（右臂按 KeyS）「龍寶的手指是平的往下方向，現在方向不對，然後手變長時請保持圖層在上面，不然會破面」。① 原 r11 合約是「爪袖同弦」：打字爪整個跟著手臂弦線旋轉（`aligned_finger_deg`，實測 KeyS +20.7°、KeyQ +28.8°、right ControlRight −52.7°、left KeyC +47.2°），指尖雖準但手指歪斜。r39 改為 `TYPE_ARM_STYLE` 新增 `force_finger_deg=True`、`wrist_ball_joint=True`、`cuff_overlap_src=0.0`（`BONE_ARM_STYLE` 維持 False／6.0，`MOUSE_ARM_STYLE` 不變）：`loonbao_ip._bone_arm_templates` 建模板時傳入 `style=rig.TYPE_ARM_STYLE`（`__init__` 才會套用 r15 `_apply_wrist_ball` 半圓球節），`_draw_rig_arm` 打字渲染顯式傳 `finger_deg=0.0` → 剛體爪維持 rest 原畫方向（三指平直往下、拇指在右），袖管仍是一條直線 S→W（手都不要彎曲，kappa==0）只負責對準按鍵；袖管結束在手腕樞紐（cuff_overlap 0），彎折的手腕由半徑＝手腕帶半寬的半圓球節（同寬墨邊）收口，任何伸長／角度袖線都與球節相切、指尖仍精準落在鍵心。② 長伸手圖層：`_draw_rig_arm` 的 mode 解析抽成 `_arm_mode_resolve`（畫手與排序共用）；新增 `_arm_draw_priority`（rest 0 ＜ mouse 1 ＜ 正在伸長的打字手 2，回縮中的 poke `tp` 仍算 2），`_render_front` 以 `arm_order` 依優先序畫手臂 → 左手伸 KeyC/V/Space 等長伸手跨過身體時，不再被後畫的靜止右手臂蓋住（修前 `r39_full_left_KeyC.png` 左手袖被右手壓斷，修後 `r39a_left_KeyC.png` 長伸手完整在最上層）；r38 的封閉圓頭肩帽仍最上層直繪（不 clip／不 melt）。③ 驗證：`_test_loonbao_ip.py` 23 OK（新增 `test_round39_typing_vertical_paw_ball_wrist_and_long_reach_on_top`：style 旗標、模板帶 ball_radius_src==wrist_band_half_src、源碼契約、60 鍵全按 runtime 渲染 finger_deg==0／kappa==0／指尖誤差<0.6 src、`_arm_draw_priority` 與 `_render_front` 實際繪製順序：左長伸手→['right','left']、右滑鼠＋左長伸手→['right','left']、回縮 tp 維持 priority 2）；`_test_animation_rig.py` 改寫 r7/r11 打字合約為 r39（tpl_type 帶 TYPE style、paw 垂直、袖管止於 W、球節半徑==手腕帶半寬），全 PASS；`_test_loonbao_idle.py` 21 OK、`_test_loonbao_expression.py` 17 OK、`_test_loonbao_type_poses.py` 5 OK、`_test_typing_single_hand.py` 8 OK、`_test_ip_action_parity.py`、`_test_rest_pose.py`、`_test_elbow_zzz.py`、`_test_user_arms.py`、`_test_desktop_typing.py`、`_test_v2617.py`、`_test_sign_animation.py`、`_test_tongue_contacts.py`、`_test_pet_interaction.py` 全 PASS、`acceptance_loonbao_expr.py` 40 PASS／0 FAIL。對比圖 `r39_fix_vs_user.png`（用戶截圖／修前／修後；長伸手修前／修後）、放大 `r39a_right_KeyS_w10.png`。
> - **龍寶第 38 輪：打字／摸鼠手臂「封閉圓頭肩帽」，袖根明確壓在最上層（v2.6.48）**：用戶附 93×111 實機截圖（右臂斜伸按 KeyS、左手鎖滑鼠）「龍寶的手還是沒在圖層上面」——離屏逐像素復現（KeyS mse 8886 最低、`r38_cmp3.png` 同姿）：渲染順序本就 back→props→front（手臂在 body 之後），但 `BoneArmTemplate.render` 的袖管從固定肩 S=(948,970) 正方端起畫，斜伸手時方端被下巴深色弧線（y≈254–264 窗px）斜切，r28 的 `reveal_straight_arm_root(pad0,fade8)`＋`_clip_arm_root(8)`＋`_clip_arm_shoulder`/`_arm_melt_inner_root(15→75)` 又把袖根內側墨線熔掉（墨線到 y≈272 才出現），袖面與下巴陰影融合 → 看起來像藏在下巴/身體圖層下面。① `animation_rig.BoneArmTemplate` 新增 style 鍵 `root_cap`／`root_cap_ext_src`／`root_cap_ink_src`（`BONE_ARM_STYLE` 預設 False/0；`TYPE_ARM_STYLE` 與 `MOUSE_ARM_STYLE` 均 `root_cap=True, root_cap_ext_src=22.0`）：`__init__` 量測 `_measure_root_cap_palette()`（strip 實測墨線寬 12 src px、墨色 (38,32,25)、填色 (253,204,70)）；`render()` 的 ROI 往 S 後方擴到覆蓋 C=S−dir*ext ±(half_out+4)，掌部合成後 `_paint_root_cap()` 以 source-over 墊在袖/腕/爪之下畫膠囊尾：沿 −dir 直線段 ext + 半徑＝袖外墨線半寬（≈45.4 src）半圓，墨邊同寬、填色同袖 → 手臂是一張封閉輪廓貼圖（袖/掌像素逐位不動）。ext 掃參 0/20/35/45/60/80（`r38_cap_sweep.png`、`r38_eval_*.png`）：ext=0 仍像被下巴壓、ext=22 明顯壓過下巴線且斜臂/直臂/跨肚皮自然、ext=32+ 直臂爬上嘴部，定 22.0。② `loonbao_ip._draw_rig_arm` 打字分支與 `_draw_mouse_arm` 在 `out_style.get('root_cap')` 時跳過 `reveal_straight_arm_root`／`_clip_arm_root`／`_clip_arm_shoulder`（不羽化、不剪輪廓、不熔內側墨線；舊 fade/clip/melt 鏈留在 else 分支、函式保留供舊工具/舊測試呼叫），手臂整張以正常 alpha-over 最上層畫出；`state['last_bone_rig']['rgba_premult']` 即模板渲染結果。③ 驗證：`_test_loonbao_ip.py` 22 OK（新增 `test_round38_typing_arm_closed_shoulder_cap_on_top`：TYPE/MOUSE root_cap/ext 旗標、兩個 draw 函式源碼 root_cap 分支早於 reveal、5 鍵（right KeyS/KeyE/KeyQ、left KeyJ/Backspace）模板渲染——帽心黃色填色、後極 12px 墨邊閉合、ext+R+4 外为空、袖根內墨線在身體剪影內 alpha≥220 未被熔、帽↔袖↔掌單一連通域）、`_test_loonbao_idle.py` 21 OK、`_test_loonbao_expression.py` 17 OK、`_test_loonbao_type_poses.py` 5 OK、`_test_typing_single_hand.py` 8 OK、`_test_animation_rig.py` 全 PASS、`_test_ip_action_parity.py` 全 PASS、`_test_rest_pose.py` PASS、`_test_elbow_zzz.py` PASS、`_test_user_arms.py`／`_test_desktop_typing.py`／`_test_v2617.py`／`_test_sign_animation.py`／`_test_tongue_contacts.py`／`_test_pet_interaction.py` 全 PASS、`acceptance_loonbao_expr.py` 40 PASS／0 FAIL。對比圖 `r38_fix_vs_user.png`（用戶原圖 vs 修後 KeyS 幀）、過程 `r38_poke_transition.png`、`r38_mouse_root_zoom.png`。
> - **龍寶第 37 輪：抱頭改用專用 hug_rig 手繪爪（拇指線條理順）＋畫面右肩抬高貼臉（v2.6.47）**：用戶附暈頭截圖「他抱頭的這個動作，面對畫面的右手肩膀不要有縫，就是他肩膀的那個位置上稍微調高一點，剛好可以遮住一點點臉，跟左邊的手是一樣的道理。然後這個動作的兩隻手掌的拇指的地方好像變形了，你把它順一下線條。」① 新 `hug_rig` 抱頭手臂：`_build_loonbao_idle_assets.py` 新增 `HUG_PAW`／`HUG_INK_R=8.2`／`_hug_build_paw_local`／`_canvas_tip`／`build_hug_rig_arms()`，在左臂參考袖上重畫手掌——圓胖掌＋三根短指（指尖略朝臉側）＋朝臉頰的圓潤拇指葉，單一連續墨線（沒有舊 `type` 爪內卷拇指鉤線、也沒有被壓扁的深色楔形與袖口台階），腕帶照袖口裁切列原樣接續；右手以 `mirror_rgba` 鏡像（`tip_src` 657／883 對稱 1540、bbox 左[539,935,713,1322] 右[828,935,1002,1322]、wc 104.11／68.89）；產出 `assets/ips/loonbao/arm_left_hug_rig.png`、`arm_right_hug_rig.png` 與 meta `arms.*.variants.hug_rig`，`loonbao_ip._hug_arm_templates` 改讀 `hug_rig`（舊 meta 回退 `type`）並顯式傳 `tip_xy`。② 右肩貼臉（per-side style）：`animation_rig.hug_side_style(style, side)`＋`HUG_ARM_STYLE['hug_style_by_side'] = {'right': {'hug_reach_out_src': -12.0, 'hug_anchor_drop_src': 18.0}}`——身體不是左右對稱（左肩離中線比右肩近 ~23 源px、腮紅中心 758 vs 骨架中心 769.5），同參數下右袖貼臉重疊量比左袖少 20–30 源px（頰列 640–760 僅 2–24px）。修正後左臂不動（S y=996），右臂肩錨 996→988（抬高 8 源px）＋掌尖往內 18 源px（+6→−12），直立抱頭右袖重疊量 580–880 列 26–58 源px（與左臂差 ≤11），大傾斜 17.5°＋點頭時右臉頰列無任何背景夾縫；r31 `arc_bow_max_src=56`、r13 肩根固定、r12 手臂最上層、hide zone 均不變。③ 測試：`_test_loonbao_ip.py` 21 OK（新增 `test_round37_hug_rig_paw_and_right_shoulder_cheek_overlap`：hug_rig variant／鏡像對稱／paw_tip／per-side style／右袖頰列重疊 ≥22 且 ≥左臂−14）；`_test_loonbao_idle.py` 21 OK（右肩 988、per-side drop/reach 期望）、`_test_animation_rig.py` PASS（hug 模板改讀 hug_rig、右臂 reach 往內）、`_test_loonbao_type_poses.py` 5 OK、`_test_loonbao_expression.py` 17 OK。
> - **龍寶第 35–36 輪：主吐舌縮短＋舌根同舌頭寬；暈頭抱頭右臂與臉頰不再露縫（v2.6.46）**：① 主吐舌（wink／curious 共用 `assets/ips/loonbao/expr/mouth_wink_tongue.png`）重畫：用戶「右邊的吐舌，舌頭收回去些，長度少一半」＋「這個表情舌根要寬一些，和舌頭一樣寬」——以第 33 輪舌形做垂直壓縮（樞軸 y866、SQUASH 0.5）：舌尖底由 y1024 收到 y944（可見舌長約 76px＝原本一半）；舌根 W_NECK 40→52＝W_BULB，舌根列與舌身列同寬 103px（直邊不呈梯形、x 704–806，粉紅 5078、暗墨 4330；opaque bbox x 667–844 y 844–944）；閉嘴微笑弧線照舊蓋在最上層，沒有暗腔／透鏡。② 暈頭抱頭畫面右臂與臉頰之間的背景細縫修復：用戶附實機截圖（螺旋眼、鍵盤在場＝暈頭疊在摸鼠／打字狀態）「這個動作裡畫面的右手與臉的中間還是有空隙（不要有空隙）」「肩部還是要進來些」——根因：`_dizzy_hold_offset_src` 舊公式 `R(−ang)·(0,nod)/scale` 把頭部 nod 位移在軀干座標系又轉了一次；頭部經 `_warp_body_image` 的實際位移是軀干垂直 `(0,nod/scale)`（螢幕上再由 painter 的腰旋轉變成 `R(ang)·(0,nod)`），摸鼠傾 12°＋暈眩 5.5°＝−17.5° 時右掌相對頭偏右最多 ~14 源px，右臂內緣離開臉頰露出一條背景縫（左臂反而往臉裡壓）。修正：`_dizzy_hold_offset_src` 改回純軀干位移 `(0, nod/scale)`（`ang` 參數保留），掌心、袖根、頭／臉圖層在任何傾斜＋點頭組合下都跟著同一個剛體頭走；r31 的 `arc_bow_max_src=56` 封弓、r13 肩根固定於軀干、r12 手臂最上層全部不變。③ 測試：`_test_loonbao_ip.py` 20 OK（round33 吐舌斷言按第 35 輪新幾何更新；新增 `test_round35_wink_tongue_short_and_root_as_wide_as_tongue`、`test_round36_dizzy_right_arm_hugs_cheek_when_leaning`：684×836 窗、bob 依 scale 換算成 315 默認窗相同源px 振幅、傾角 −17.5°／−6° × phase −π/2、π/2、π，逐列掃描源 y572–760 右臉頰列必須單一連續前景、沒有任何背景夾縫；舊公式必掛）；`_test_loonbao_idle.py` 21 OK（`test_dizzy_shoulder_stays_on_torso_and_paw_follows_head_nod` 期望改為 (0,nod/scale) 並補 −17.5° 斷言）；`_test_loonbao_expression.py` 17 OK、`_test_animation_rig.py` PASS、`_test_ip_action_parity.py` ALL PASS、`acceptance_loonbao_expr.py` 40 PASS／0 FAIL。
> - **IP 能力與動作全面對齊（所有 IP 共用同一套待機動作袋＋聽音樂規則，v2.6.39）**：① 龙宝补齐「听音乐」全套动作——与阿蜥共用 `animation_rig.music_sway_degrees`（按显示身高换算的左右摇摆，龙宝以脚底为支点约 ±3.2°）、`music_nod_wave`（拍点驱动整颗头点头，走打瞌睡同一整头带 1016→1060）、`eye_blink_until` 陶醉闭眼节律（eyes_open ↔ eyes_sleep）、`music_note_until` 手绘音符（与阿蜥同规则：3.5–7s 开一次、停 2.4s、上浮淡入淡出），表情场景 `sway=0` 不再叠加；② 龙宝补齐阿蜥的「发呆张望 curious」（6.4s：吐舌嘴型＋同一条左右扫视 gaze），旧 config 的 `idle_actions.loonbao.actions` 在加载时由 `loonbao_idle.ensure_shared_actions` 自动补上 `curious`；③ 阿蜥补齐龙宝的 `hug` 抱胸（原画可弯手臂跨到对侧胸口）、`whistle` 吹口哨（无嘴头图＋共用 `whistle_three_points` 的「3」字嘴＋手绘音符＋全程闭眼）、`think` 思考（困惑 gaze＋向量「?」→ 同一颗灯泡素材弹入 → 真键盘单手假打＋Enter、focus 眼、回折手），直接读 `idle_actions.loonbao` 同一份共享参数与 `loonbao_idle.state_for` 同一条时间轴；④ 听音乐时两个 IP 都暂停待机小动作（`music_busy`），只跳舞不打架。新增 `_test_ip_action_parity.py`；`_test_loonbao_idle.py`／`_test_loonbao_expression.py`／`acceptance_loonbao_expr.py` 更新到新规则。
> - **語音語義點歌（所有 IP 共用核心，v2.6.38）**：对着阿蜥、龙宝或任何 IP 说「放点早晨的音乐」「能不能播放点爵士乐」「放首周杰伦的歌」——桌宠先从自然语言解析出场景／曲风／歌手（早上→清晨、爵士、周杰伦…），自动打开网易云音乐，搜到对应频道歌单（如「爵士小情歌」「早安，世界☀️洗漱必备清晨小调」），再用官方 orpheus:// webcmd 直接切到该歌单播放，并回报「正在播放「爵士小情歌」」。① 新增共享模块 `music_channels.py`：场景 22 类／曲风 33 类词表＋繁体兜底、歌单打分挑选（标题命中／官方歌单／播放量／曲目数／垃圾词降权）、`channel_uri` 生成 orpheus:// 协议串、dual 搜索端点备份。② `voice_actions.py`：`_interpret_core` 在 `_sound_music_command` 之前解析 `channel`（「放点轻音乐」不再被同音兜底误判成暂停）；`_play_channel_music`／`_channel_routine`／`_send_channel_uri` 等主窗口标题稳定再发指令、校验标题变化＋音频峰值，失败退回播放键、搜不到歌单退回普通放音乐；`_player_main_title`＋`_is_aux_window_title` 辅助窗口改整词匹配（歌名含 Faime 不再被 ime 误杀，顺带修好 `_focus_player`）。③ 点名 QQ 音乐的语义点歌仍走普通播放（QQ 音乐没有可用的频道协议）。实测：已运行切歌单与冷启动两条路径均成功（网易云 historyPlaylists 记录 2829895462 爵士小情歌／3183148310 早安世界）；`_test_music_channel.py` 29 OK，关联 5 套测试全 PASS。
> - **手臂第 27 輪：打字手臂整條連通（不再破面）＋肩根收回身體輪廓（按鍵時肩不出框）**：用户反馈「按键时动作会破面，怀疑是蒙版或是用了不正确的图层混合模式」→「肩部還是要進來些，出了」「按鍵時」。① 破面根因：第 24／25 輪在 `_draw_rig_arm` 打字分支對**整條袖子**乘 `_arm_allow_mask`（= 身體填色 ∪ 深層內部 ∪ 鍵盤 alpha）；這張遮罩在「軀幹右側腰身與鍵盤右半之間」的背景上是 0，於是 60 鍵中有 12 個右手鍵（KeyZ／ShiftLeft／ControlLeft／Tab／Backquote／CapsLock／KeyQ／KeyA／KeyW／Digit1／Digit2／MetaLeft）袖子整條被剪光、只剩手掌浮在鍵上，另有 ~15 鍵缺一條袖帶。② 第 27 輪第一版把整袖裁切拿掉（手臂整條以最上層正常模式畫出，60 鍵全連通），但使用者隨即回報「肩部出了」：袖根是方端，一旋轉就從下巴下的肩線頂出去（用戶截圖 72×44 與未裁的 KeyD 逐像素吻合 diff 1.06）。③ 最終修正（`loonbao_ip.py`）：新增 `_clip_arm_shoulder(arr, rect, S_src, pts, allow)`——**只裁袖根／肩部**：沿 S→末端中心線行程 proj ≤ `_ARM_SHOULDER_CLIP_SRC=72` src px 權重 1（照 `allow` 裁，肩部輪廓＝身體自己的墨線，與第 24 輪相同），之後 `_ARM_SHOULDER_CLIP_FADE_SRC=32` px smoothstep 淡出到 0（proj ≥ 104 完全不遮罩）；`_draw_rig_arm` 打字分支在 `_clip_arm_root` 之後改呼叫它（不再呼叫 `_clip_arm_sleeve`），手臂其餘部分仍是整條最上層正常模式貼圖。④ 驗證：`_test_loonbao_ip.py` 的 `test_round27_typing_arm_stays_whole_for_every_key` 改寫（16 OK）——18 鍵生產管線（render → `reveal_straight_arm_root` → `_clip_arm_root` → `_clip_arm_shoulder`）：肩區 proj ≤ 72 且 allow<0.02 的像素 alpha ≤ 6（肩不出框）、proj ≤ 72 且 allow=1 逐位元不動、proj ≥ 105 逐位元等於模板渲染、每鍵 alpha>40 連通域 肩↔掌 同一塊、保留像素 > 30000；60 鍵 max_reach 校核仍 ≤ 610；關聯 11 套全 PASS。離屏 `r27c_verify.py`：ControlLeft／Tab／Backquote／KeyZ／KeyA／KeyS／KeyD／KeyH 2× 對比整臂連續、肩線貼回輪廓（6× 肩部放大比對 r26）；實機 main.py 已重啟載入新碼。
> - **瞌睡第 26 輪：打瞌睡點頭時頭在最上層（不再被靜止手臂遮住）**：用户反馈「龙包打瞌睡的时候头的图层在上面，现在他头点下去的时候被手遮住了，这个不对，请调整」。① 根因：第 23 輪 `_warp_body_image` 把整顆頭（下巴、臉頰）往下點 64–67 src px 後，下巴正好落進 `arm_left` / `arm_right` 靜止手臂（src y≈935 起）的區域，而手臂在 `_render_front` 晚於身體繪製 → 袖子的兩條墨線直接壓在臉頰與下巴上（量到重疊隨 nod 成長：nod 2→62、30→3010、67→8552 src px；深睡 nod=0 只傾 4.2° 不重疊）。② 修正（`loonbao_ip.py`，B 案：不動 `_render_back` 臉部繪製塊、不動 `_render_back`/`_render_front` 層序）：`_body_head_mask()`＝body.png 取臉內 (758,560) 與角內 (758,300) 兩個填色連通域（lum≥110）並聯 → 以橢圓核半徑 `_BODY_HEAD_MASK_DILATE_SRC=18`（> 17px 墨線）膨脹並 `& solid` → 含角、整圈頭部墨線＋下巴下方約 9px 餘量的頭部遮罩；`_body_warp_map()` 把 `_warp_body_image` 的逆映射抽出共用，新增 `_warped_head_mask()` 用同一映射 remap 縮放+σ0.8 的軟遮罩；`_doze_head_over_arms(P)` 只在 `dozing` 且 `|nod_px|>0.05`（與 `_render_back` warp 門檻一致）成立；`_rest_arm_under_doze_head(st, side, P)` 把靜止手臂 sprite 乘 `(1 − warped head mask)`，`_draw_rig_arm` rest 分支在 doze 點頭時改畫這張圖（仍在 `_apply_waist_rigid` 內）。身體底層已是完整的頭，所以手臂只要在頭部足跡處淡出，下巴下方手臂照常出現。③ 保留既有行為：第 23 輪整頭剛性下移波形（nods 隨機 3/4 次）、第 24 輪不出框／肩部修整、第 25 輪打字手臂最上層正常模式（只影響 rest 分支且只在 doze 點頭時）、口水 `_draw_drool`（x≈812..830 src 與雙臂 x 512..663／874..1040 不重疊）皆不變。④ 驗證：`r26_cmp.py` r25↔r26 對比 t=1.30/1.47/1.53/1.70——修後下巴墨線連續、袖子只從下巴下方出現，8×／18× 放大左右臂接縫自然；`_test_loonbao_ip.py` 新增 `test_round26_doze_nod_head_stays_above_resting_arms`（17 OK：頭部核心區新舊差異 0 px、r25 同區被手臂覆蓋 164 px、下巴下方仍有手臂 138 px、遮罩底 < chin+1035 src），關聯 11 套全 PASS。
> - **手臂第 25 輪：打字手臂全程最上層、正常模式（不再被身體內墨線挖穿）**：用户发来实机裁图（手臂斜跨肚皮／腿根去按右半邊鍵）只说一句「手在最上层图层，不可用其他模式叠加，正常模式」。① 根因：第 24 輪 `_arm_allow_mask` 用 `_body_fill_mask()`（body alpha 去掉所有 lum<110 墨線）∪ 鍵盤 alpha 當遮罩，把身體**內部**墨線（白肚皮底邊 Y 形墨線、腿根折線、腿縫線，距輪廓 100–165 src px 深）也當成不許畫 → 打字手臂斜跨肚皮／腿根時沿這些內部墨線被整條挖穿（身體墨線透到手臂上面、手臂像疊加/穿透模式畫的；`r25_scan60` 量到 r24 有 59/60 鍵受影響、合計 47,132 src px 會被切）。② 修正（`loonbao_ip.py`）：新增 `_body_interior_mask()`＝對 body alpha（>127）做 `cv2.distanceTransform` 得距輪廓深度，`clip((dist−_BODY_CONTOUR_DEEP_SRC=20)/_BODY_CONTOUR_DEEP_SOFT_SRC=3, 0, 1)`——比外輪廓墨線帶更深（實測墨線厚度 ≤17 src px）的身體內部全部 = 1（含內部墨線像素）；`_arm_allow_mask(st)` 改為 max(`_body_fill_mask()`, `_body_interior_mask()`, keyboard alpha)。手臂在身體內部＝完全不遮罩、與未裁切渲染逐位元相同（正常上層 alpha-over，不改任何混合模式），只有外輪廓墨線帶（深度 <20）與輪廓外才照第 24 輪收邊 → 「不出框＋肩線＝身體墨線」完全保留。③ 驗證：`r25_scan60.py` 60 鍵全掃——輪廓外殘留 0（軟邊 alpha ≤53，與 r24 相同）、60/60 袖口+手掌逐位不變、深層內部切割 0（r24 被挖的 47,132 px 全數還原）、最低手臂像素 17280；`_test_loonbao_ip.py` 新增 `test_round25_typing_arm_stays_topmost_over_inner_body_lines`（16 OK），關聯 11 套全 PASS；KeyU/KeyI/KeyO/KeyP/KeyJ/KeyK/KeyL/KeyM/KeyH/KeyN/KeyT/KeyY 12 個右半邊鍵離屏實測手臂跨肚皮→腿根→鍵盤一路連續不透明，左半邊鍵（Backquote/ControlLeft/Tab）渲染與第 24 輪一致（肩線／不出框不變）。
> - **手臂第 24 輪：打字手臂不出框＋肩部修整（袖子全程裁到「身體填色 ∪ 鍵盤」）**：用户发来实机裁图（右臂伸向右上键、袖越出身体右轮廓、肩贴脸颊有台阶）只说两句「肩部请修整」「按钮时出框」。① 根因：右肩錨點 (948,970) 距軀幹右緣僅 ~41 src px、打字直臂袖子半寬 ~45 src px，右側 31 鍵（ControlLeft 出框 137／ShiftLeft 131／MetaLeft 127／CapsLock 125／KeyA 118／KeyZ 116／Tab 110／Backquote 109／KeyQ 106／Digit1 105／KeyW 101／KeyS 87／KeyX 76／KeyE 59／Digit3 53…src px）一伸袖管就越出身體輪廓懸在透明桌面上；第 11b 輪的 `_clip_arm_root` 只裁肩根前 8 src px；肩部台階來自身體側輪廓與袖外線錯位（袖根方端蓋比輪廓寬，下巴→頸線→袖外線之間出現缺口/台階）。② 修正（`loonbao_ip.py`，只在 `_draw_rig_arm` 打字分支、`_clip_arm_root` 之後）：`_body_fill_mask()`＝body.png alpha 去掉自身墨線（lum<110，σ1.0）——袖子的外邊界停在軀幹墨線內側，**外輪廓＝身體自己的墨線**（與休息姿同一條下巴→肩線，台階消失）；`_keyboard_alpha_src(st)`＝照 `main._draw_props(compensate_scale=False)` 同一矩形（kw=round(content_w×scale_w)=143、kh=round(h×scale_h)=39、left/top=round(x·w−kw/2)/round(y·h−kh/2)=56/333）讀 `assets/props/keyboard_km.png` 的 alpha 反採樣回源畫布；`_arm_allow_mask(st)` = max(兩者) 存 st 快取；`_clip_arm_sleeve(arr, rect, S_src, pts, allow)` 把袖段（中線行程 proj < |S→W_sleeve| − 6 src px，6px 軟坡）乘 allow → 袖在軀幹墨線外被裁掉、在鍵盤 alpha 上重新出現並連到掌（手指不會懸空/被切斷）；袖口＋剛體手掌（proj ≥ L−6）完全不動；滑鼠臂／抱頭臂不走此裁切（手掌本來就要出體側）。③ 效能：`cv2.multiply` uint8 SIMD 取代 float32 逐通道乘法（3.4ms→0.12ms/次，逐通道差 ≤1 code value），近/中鍵 allow 全覆蓋時走快速路徑原樣回傳；每次 ~1–2ms。④ 驗證：`r24_scan60.py` 60 鍵全掃（真實 BoneArmTemplate 渲染）——出框像素最多 27042（Tab）→ 0（僅軟邊 1–11 px、alpha≤53）；40 鍵有出框全部裁掉、20 鍵原本無出框；60/60 袖口+手掌逐位不變、手臂像素最少 17280；`_test_loonbao_ip.py` 新增 `test_round24_typing_sleeve_stays_inside_body_and_keyboard`（allow=fill∪kb、kb-only 像素、ControlLeft 出框清 0、袖口+手掌逐位不變、allow>0.999 區域不變、全覆蓋快速路徑原樣回傳）；`_test_loonbao_ip` 15 OK，關聯 11 套全 PASS；60 鍵仍全部可按（`TYPE_ARM_STYLE['max_reach_src']` 610 未動、未加任何跳鍵）。
> - **瞌睡第 23 輪：整顆頭一起往下點（慢沉→猛點→回彈）× 隨機 3 或 4 次**：用户反馈「打瞌睡的动画是整颗头往下移动，你现在脸颊下面没有移动，只有上面移动，请你做成整颗头往下移动，然后他移动的时候瞌睡是慢慢慢慢往下，然后突然用力的往下点一下，然后再恢复正正常，然后重复两三次，随机的 3 次或 4 次」。① 根因：`_warp_body_image` 的剛性下移區（`nod` 權重帶）寫死 `_DOZE_NOD_RIGID_SRC_Y=780 → _DOZE_NOD_FIXED_SRC_Y=900`，而 `body.png` 的臉從 y235 到下巴墨線最低行 946（頸縮 915、肩/袖頂 935–970）——780–900 的漸變帶正好落在臉頰中下部，只有上半臉下移、臉頰下巴原地被壓扁；臉部分層（eyes/cheek/mouth/drool）走 `_apply_waist_rigid` 全額平移，所以眼睛下去了、下巴沒動。② 修正：`_warp_body_image(st, ang, nod=0.0, nod_band=None)` 加 band 參數；`P['nod_band']` 瞌睡時取 `(_DOZE_NOD_RIGID_SRC_Y=1016, _DOZE_NOD_FIXED_SRC_Y=1060)`——1016 = 下巴墨線 946 + 最大點頭源像素 67.4（0.055×char_h×1.06），整顆頭（角/眼/頰弧/嘴/口水/下巴墨線）剛性下移 = `nod_px`，只有下巴下方 1016–1060 的領口/肚皮頂帶被壓扁吸收位移（下巴壓進胸口）；③ 頭暈不動：`nod_px` 同時被頭暈 bob 使用（`(cos phase−1)*4px`），`_dizzy_hold_offset_src`／抱頭 hug 錨（y≈1020）等第 13/14 輪已驗收效果需要舊帶，故頭暈時 `nod_band` 仍取 `(_DIZZY_NOD_RIGID_SRC_Y=780, _DIZZY_NOD_FIXED_SRC_Y=900)`，與 r22 逐位一致。④ 新波形（`_DOZE_NOD_PERIOD=2.6s`，`_doze_cycle_w`/`_doze_nod`）：慢沉 1.30s（u^2.6 到 0.42 幅）→ 猛點 0.16s（u^2.3 到 1.06 幅，約 5 幀@30fps）→ 定 0.07s 到 1.0 → 緩出抬回 0.48s（sin 緩出）→ 小回彈 −0.035 幅 0.11s → 回 0 0.12s → 直立停 0.36s；`amp = max(4, char_h×_DOZE_NOD_FRAC 0.055)`（315 窗 10.93px，源 63.6px，峰值 67.4px）。⑤ 隨機次數：`_sleep_state` 開場 `state['nods']=random.choice((3,4))`，`_doze_nod(st, t, deep, nods)` 在 t≥nods×2.6s 後歸零；`t_deep=nods×2.6`，之後 `deep` 淡入 0.55s 才進深睡（閉眼 `eyes_sleep`＋歪頭 4.2°＋Zzz＋口水），瞌睡期間維持半睜 `eyes_sleepy`。⑥ 驗證：`r23_probe`／`r23_probe2`（315×386 窗）峰值幀比靜止幀——cx 列暗墨 run 全部 +11px（角/角底/頰弧/眼線/下巴墨線），肚皮/爪線不動；`_test_loonbao_ip` 新增 `test_doze_nod_translates_whole_head_rigidly`（整頭剛性 + 腳底不動 + 手臂區域 0 變化 + 跨窗振幅 ≤68 源px），改寫 `test_sleep_timeline_and_mouse_keyframes`（深睡延後到 nods×2.6s、3/4 都會擲到）、`test_v8_face_states_drool_tail_and_button_touch`（新波形取樣）、`test_doze_nods_head_only...`（峰值幀 vs 直立停頓幀）；`_test_loonbao_ip` 14 OK，關聯 11 套全 PASS。
> - **手臂第 22 輪：鍵盤 60 鍵全部可按（撤掉第 21 輪「出框跳鍵」，長度上限 548→610）**：用户看第 21 輪交付圖後反饋「我希望他键盘负责左半边的按钮都要按得到。你不能因为超过身体就不让他按了。现在键盘一分为二，左手是左手，右手是右手」——鍵盤鏡像（right=屏幕右側、是龍寶自己的左手）按 uv 0.5 一分為二：屏幕右半（uv≥0.5）是 Q/W/E/R/A/S/D/Z/X/C、1–4、CapsLock、Shift/Alt/Meta/ControlLeft 等左半邊字母鍵（31 鍵），屏幕左半（uv<0.5）是 Backspace/P/O/I/L/K/J、7–0 等（29 鍵）。① 回滾 `loonbao_ip.py`、`_test_loonbao_idle.py` 到 690c97c（第 20 輪）：刪除 `_body_frame_silhouette()`／`_type_target_out_of_frame()`／`_FRAME_*` 常量與 type 檢查塊裡的出框 `or` 判定，`_draw_rig_arm` 恢復只按 `max_reach_src` 判定——不再有鍵因為袖子越出身體輪廓被跳過；② 但只回滾還剩 8 鍵因第 15 輪的長度上限 548 按不到（用實機 config.json 的 60 個 key_centers 在 315×386 窗實測）：左半邊 Digit2 555.6／Digit1 578.2／Tab 566.2／Backquote 603.3，右半邊 Digit9 550.1／KeyU 563.3／Digit8 571.1／Digit7 597.4；跨 256×320／360×450／500×600／684×836／800×1000 窗最大也只到 603.3（Backquote），因此把 `animation_rig.TYPE_ARM_STYLE['max_reach_src']` 由 548 → **610**（只跳真正夠不到的越界目標，如跨身 PrintScreen 660／離盤目標 772）；③ 驗證（`r22_verify.py`，315 窗真實管線）：60 個標定鍵全部 `mode=='type'`、SKIPPED=0（右手 31/31、左手 29/29）；`_test_loonbao_idle.py` 的 `test_far_key_beyond_reach_cap_is_not_pressed` 上限斷言改 `≥610 且 <640`，新增 `test_all_calibrated_keys_within_reach_cap`（逐鍵量 60 鍵 shoulder→key 距離 ≤ cap、左右半區各 >20 鍵）；`_test_loonbao_idle` 21 OK，10 套測試全 PASS；④ 取捨說明：用戶明確寧可手臂伸出身體輪廓也要按得到所有鍵，所以接受袖子在邊緣鍵時越過輪廓（第 21 輪的「不出框」不再執行）。
> - **手臂第 21 輪（已回滾：第 22 輪撤掉出框跳鍵）：打字手臂不出框（袖子只在身體輪廓內，越界的鍵不按）**：用户发来一张 315×386 实机裁图（黄色袖子从肩垂到键盘上缘、右侧露出橙色桌面）只说「手臂出框」；排查确认不是出窗口（离屏全键 ROI 全在窗内、底边 alpha=0），而是**打字伸出的袖子越出龍寶身體輪廓**：右肩錨點 (948,970) 距身體右緣只有 ~41 src px，袖子半寬 53 src px，键盘右侧的键一伸就悬在透明桌面上。① `loonbao_ip.py` 新增 `_FRAME_TOL_SRC = 8.0`、`_FRAME_SLEEVE_HALF_SRC = 53.0`、`_FRAME_YMAX_SRC = 1336.0`（键盘顶行，以下被键盘道具遮住不算出框）、`_body_frame_silhouette()`（讀 `body.png` 的 alpha>40，逐行記左右緣，`QImage.Format_Alpha8` + numpy，緩存）與 `_type_target_out_of_frame(side, s0, kx, ky)`（src 空間由 y=sy+50 到 min(ky,1336) 每 6 行取弦上 xc，右側 excess = xc+53−R(y)、左側 = L(y)−(xc−53)，>8 判出框）；② `_draw_rig_arm` 的 mode=='type' 檢查塊把出框判定與原有 max_reach 上限合併成一個 `or`：命中就 `mode=None; target=None; type_code=None; idle_tinfo=None; press=0.0`，手臂留在休息位（沿用第 15 輪「按不到的就不按」規則）；③ 量測外溢（src px，17 鍵 > 8 閾值，與下一檔 21 有乾淨間隙）：ControlLeft 211、ShiftLeft 178、CapsLock 169、MetaLeft 155、KeyQ 141、KeyA 120、KeyZ 108、KeyW 105、AltLeft 103、KeyS 79、KeyX 64、KeyE 64、Digit3 57、KeyD 39、KeyR 23.8、KeyC 21.3、Digit4 21；邊緣內 KeyF/T/Digit5 0~3.3 放行；④ 結果：右手保留 10 鍵照常按（Digit5、Digit6、KeyB、KeyF、KeyG、KeyH、KeyT、KeyV、KeyY、Space），左手全部 31 個可達鍵不受影響（含 PrintScreen→Backspace）；DRAWN 幀無越輪廓像素；跨窗口 315×386／684×836／500×600／256×320 的 SKIP 集一致（256 窗多 Digit2 因取整）；⑤ 測試：`_test_loonbao_idle.py` 右臂用例 KeyQ→Digit5、兩處右臂目標 180→140，新增 `test_typing_arm_never_leaves_body_frame`；`_test_loonbao_idle` 21 OK，10 套測試全 PASS。
> - **手臂第 20 輪：摸鼠手回滾第 18 輪＋爪墨邊加粗到與袖等粗（按行漸變半徑）**：用户看第 19 輪交付圖後指出「你握滑鼠的手恢復成上一個版本的，我叫你改的不是握滑鼠的手，我講的是另外一隻手，按鍵盤的手」，看回滾後的 r18 摸鼠爪截圖說「我覺得這個已經差不多了，黑描邊休整下就可以用」「手與手臂出現不均勻」。① 全部改動只關係摸鼠臂（`arm_left/right_mouse_rig.png`）：`_build_loonbao_idle_assets.py`、`_test_animation_rig.py`、`meta.json` 先整份 checkout 回 a4852fc（第 18 輪，取消第 19 輪的 `hand_rot_deg` 彎折與 `_mr_hand_shift`／凸包橋接等全部 r19 改動）；② 墨邊：原 r18 爪墨邊半徑 5.2 src px（經共用模板 `ink_boost_src=3.6` 後量得中位 12px），袖本身 8.1 px（boost 後 15px）。新增 `MR_BAND_INK = 5.2`（`_mr_collar_poly` 的 ±u 加寬用它）、`MR_INK_R = 9.0`（掌心/手指墨邊）、`MR_RIM_V0, MR_RIM_V1 = 14.0, 30.0`；`_mr_cell_rgba()` 新增可選 `ink_r_rows`（每行 hi-res 墨邊半徑，`cv2.distanceTransform` 算 `rim = clip(rad + 0.5 − dist, 0, 1)`），並以 r18 的 dilation（半徑 `MR_BAND_INK`）為下限 `ink_a = max(base, rim, m)`；`_mr_build_paw_local()` 依 v 網格（`v = g.v0 + (row+0.5)/ss`）由 5.2 以 smoothstep 漸變到 9.0（v 14→30）；③ 目的與結果：腕帶量測行（bbox 行 269..282，v < 14）保持 r18 原樣輪廓，`wrist_band_deg` 仍 17.90°、`wrist_center` 104.11、`wrist_band_half` 51.86 不變（r20a 用全均勻 8.1 曾把 band 撐寬到 23.20°、wrist_center 105.67）；爪墨邊 boost 後中位 15.0px＝袖 15.0px（p25 13、p75 19.5），r18 原為爪 12.0 vs 袖 15.0；④ 量測：`wrist_axis_off_deg` 10.96°（r18 10.79°）、`tip_src` 左 [657.00,1332.07]／右 [883.00,1332.07]（墨邊加厚使 bbox 底緣 +3.8px）、bbox 左 [539,935,739,1333]／右 [802,935,1002,1333]；真實管線 684 窗 finger −52.5（r18 −52.4）、315 窗 −50.7、keyJ/keyQ 的 type 臂完全不變（−17.7 / 19.4）；⑤ 測試：8 套全 PASS（`_test_animation_rig` 恢復 r18 版本的 `10 ≤ |wrist_axis_off_deg| ≤ 25` 斷言）。
> - **手臂第 19 輪：摸鼠爪手指改為垂直朝下（烘焙手腕彎折）**：用户看第 18 輪實機截圖後反饋「這個手指按按鍵的方向就不對，手指其實是垂直朝下的，你現在是往外撇的，你再好好的重新繪製一下」。① 根因：控鼠臂是整張烘焙精靈（袖＋爪一體），`animation_rig` 的 MouseArmTemplate 會把腕帶軸轉到 shoulder→tip 弦上（force_finger_deg=False），所以第 17/18 輪三指沿弦方向往左外撇（finger_deg ≈ −52°、中指軸約 −58°）；② 改法：在 `_build_loonbao_idle_assets.py` 的 `MR_PAW` 新增 `hand_rot_deg = 70.0`，`_mr_build_paw_local()` 先原樣畫掌心＋拇指＋三指，再繞掌心 (`palm_u, palm_v`) 朝 +u 旋轉 70°（`_mr_rot_uv()`／`cv2.warpAffine`），並由 `_mr_hand_shift()` 沿 +v 下移（約 45.6 src px）讓旋轉後甩到上方的拇指完全避開 rig 量測腕帶斜率的行 hy0..wr（`_MR_BAND_K = 0.323`，條件 v ≥ k·u＋墨邊＋2），腕帶本身仍由 collar 四邊形獨佔、斜率和 wrist_center 與第 18 輪一致（band_deg 17.9→18.8°，wrist_center 104.28）；③ 腕帶底（v ≥ 0 的邊）到旋轉後掌心橢圓做凸包橋接（`cv2.convexHull` + `fillPoly`），袖口到掌心連成一片、無台階；`_mr_tip_bbox()` 跟著 `_mr_rot_uv()` 重算中指指尖（左 `tip_src` [737.55, 1325.86]／右鏡像 [802.45, 1325.86]）；④ 實測（r17_src_zoom / r18_accept，K=(267,1275) 與真實管線 684 窗）：`wrist_axis_off_deg` 由 +10.65° 變 −22.34°，中指軸最終角度 −59.7° → +0.3°（垂直），三指 −7.3° / +0.3° / +4.6° 自然直落；684 窗 finger −27.0、315 窗 −25.3、K 點不變仍落在滑鼠左鍵面；⑤ `_test_animation_rig.py` 握鼠契約同步更新：wrist_axis_off_deg 改為向內（朝拇指側）彎折、|off| 10..30°（原 10..25 outward 斷言），其餘 7 套測試不變全 PASS；重跑 `build_mouse_rig_arms()`：左 bbox [539,935,739,1359]／右 [802,935,1002,1359]。
> - **外鍵手指微朝外（第 8 輪）**：打字／摸鼠直臂在鍵盤中央帶（鍵心 x 距中心 ±85 源像素內）手指順臂不偏；中央帶以外（如左側 KeyP／KeyL／KeyK／KeyO、右側 KeyV／KeyT／KeyF／KeyC／KeyR／KeyQ…）掌部往外再多轉一點（smoothstep，最多 15°；摸鼠 8°），方向遠離鍵盤中心，腕部是一個輕微折角而不是整根直棍；指尖落點仍精確貼鍵帽中心（<0.05px）。
> - **鍵盤「點一下就伸一次手」（第 7 輪）**：龍寶單次點按只探到鍵帽輕按一下就縮回（`main.LOONBAO_TAP_HOLD_S=0.16s`，外部按鍵浮層仍在；按住不放的鍵仍跟手停在該鍵上）。`loonbao_ip._draw_rig_arm` 以 `state['tp']` 在未傾身局部座標緩動：探出用 `_TYPE_POKE_IN_K=26` 逼近，放開後 `_TYPE_POKE_OUT_K=19` 縮回 `rest_local`，距離 ≤0.8px 交還休息原畫；全程直臂 κ=0（`_TYPE_POKE_PRESS_K=30` 控制按壓）。
> - **單鍵單手、滑鼠鎖手分工**：一鍵只出一隻手（PrintScreen／F5 等未映射鍵也回退到單一可見鍵）；滑鼠移動或按住滑鼠鍵時左手穩定控鼠、右手單手跨全鍵盤，不會雙手搶鍵；`think` 假打字在真打字／滑鼠時自動抑制。肩根經優化後的 `hide_limb_root_in_mask` 融入身體（整幀打字＋滑鼠約 54 FPS）。
> - **滑鼠手精準按左鍵、朝下微微朝外**：觸點 `_MOUSE_TOUCH_UV=(0.29, 0.30)` 落在滑鼠左鍵按鍵面中心（避開 v≥0.48 的滾輪），並完全對齊 `main.py` 繪製矩形（整數 `//2` 原點與按下時 +2px 下沉同步跟手）；`_MOUSE_HAND_OUT_DEG=24` 補償身體左傾後窗口手指方向約 -14.5°（向下微微朝外）。實測指尖骨點與左鍵觸點偏差 0.00–0.05px。手掌固定 0.80 不放大、袖子等寬不變粗、肩根無黑線。
> - **頭暈抱頭曲度外繞＋肩根深度融合**：改用同一個 `BoneArmTemplate`＋共享 `hug_bone_params`（`HUG_ARM_STYLE`），手臂帶曲度從身體外側繞到太陽穴兩側 `head_sides`（`[482,594]`／`[1054,594]`），手掌朝內不外展；肩根用共享 `merge_root_behind_torso` 融進身體（逐像素 bit 級等價並已加速），不再脫肩、不橫跨臉／胸黑線。手掌 0.80 不放大。
> - **吹口哨維持「3」字嘴**（共享 `WHISTLE_MOUTH_STYLE`＋`whistle_three_points`），不變。
> - **回歸**：全部相關單測通過（基礎 13、待機 18、單鍵單手 7、打字姿態 5、表情 16、V2.6.17 19、自動更新 13 等），另以真實 `main._poll_state` 綁定跑 12 組打字／PrintScreen／滑鼠＋跨區場景全 PASS；`check_package.py` Failures: 0。

> **以下 v15／v14／v12 段落為歷史更新記錄（打字與抱頭實作已被上方統一圓曲度 `BoneArmTemplate` 取代；統一 `meta.skeleton` 肩錨點、抱胸調色與吹口哨 3 字嘴沿用至今）：**

> **2026-12-30 更新（龍寶 v15 補充 · 吹口哨 3 字嘴，跨 IP 共用）：**
> - **吹口哨嘴巴統一用「3」字嘴**：`mouth_whistle.png` 由舊嘟嘴圓圈 `o` 改為乾淨圓角手寫「3」墨線（原墨色 `(35,29,23)`、描邊寬 12 源像素，與 `mouth_neutral` 線粗一致），置於自然嘴心 `(756,858)`，保留吹氣微脈動 `mouth_scale` 與音符飄浮；兩個弧腹內部鏤空透出臉部黃色，不再塗橘色圓塊。
> - **跨 IP 共用幾何與樣式**：路徑與描邊規格寫在共享核心 `animation_rig.py`（`WHISTLE_MOUTH_STYLE`＋`whistle_three_points(cx, cy, scale)`，Catmull-Rom C1 平滑曲線）；阿蜥、龍寶與未來新 IP 畫吹口哨嘴都直接調用同一函數，不用各自重畫。
> - **回歸**：`_test_loonbao_idle.py` 新增 `test_whistle_mouth_digit_three_shared_style`（曲線平滑無折角、雙弧腹＋腰凹、素材嘴心居中且弧腹鏤空），現有 whistle 待機測試全部保留並通過。

> **2026-12-30 更新（龍寶 v15 · 共享核心）：**
> - **打字手臂重做為「圓曲度整臂預烘焙關鍵幀節點」（跨 IP 共用引擎 `arm_keyframe_poses.py`）**：放棄即時蒙皮拉伸與目標點逐幀平滑追趕（那是實機「扭曲、甩動」的來源）。改為離線一次把每隻手的每個鍵（`ha.KEYS` 全部 60 鍵 × 左右手 = 120 個整臂節點，`assets/ips/loonbao/poses_type/`）畫成完整原畫 PNG，運行時只按 `(side, code)` 選節點切幀。
> - **關節可以有曲度、沒有明顯角度折點**：每條手臂中心線是單條 C² 連續三次 Bézier 圓弧（無折線肘點），肘彎曲率自動選在最小曲率甜點（全 120 節點最大曲率 ≤0.0102、最小曲率半徑 >99 源像素），**手腕切線與小手掌方向嚴格平行（手腕折角 = 0°）**；橫截面沿曲線法線取原袖管重採樣，全 120 節點袖寬中位 84.5–85.0px、鄰近截面寬度步階 ≤1px、中心偏移 ≤1px，沒有鼓包、沒有扭轉、內側不摺疊。
> - **肩膀固定在統一休息骨架、手掌不放大**：肩根全部讀 `meta.skeleton.arms.*.shoulder`（左 `[591,946]`／右 `[948,946]`），根部用胸口黃色遮罩平滑隱藏無切面；小手掌固定 0.80 原尺寸剛性疊在袖端（無內部變形），指尖精確落在真實鍵帽中心（身體因摸鼠傾斜時僅做繞固定肩的整體相似補償：旋轉＋0.86–1.14 內等比縮放，零剪切、肩膀不動）。
> - **單鍵單手、滑鼠同行**：一個按鍵只出一隻手；滑鼠移動時滑鼠手持續控鼠，另一手用整套 60 鍵節點庫單手覆蓋全鍵盤（含跨半區遠鍵）；換鍵直接切換對應節點（無 crossfade 重影、無追趕殘影）。
> - **跨 IP 共用**：節點烘焙 `bake_pose`、曲線求解 `solve_smooth_curve` 與運行時節點播放器 `KeyframePoseLibrary` 全部在共享核心模組，任何 IP（阿蜥、龍寶或未來新 IP）只要提供自己的 `meta.skeleton` 肩點與手臂原畫即可使用。
> - **回歸**：新增 `_test_loonbao_type_poses.py`（4 項：120 節點覆蓋與骨架一致、橫截面平滑、運行時零即時蒙皮且即時切節點、手比例與零腕折角）；`_test_loonbao_idle.py` 打字測試改為驗證預烘焙節點路徑。全量测试（基础 13、待机 17、新节点 4、单键单手 7、表情 16、举牌复述 7、启动 2、V2.6.17 19、自动更新 13）全数通过，`acceptance_loonbao_expr.py` PASS 40/0，`acceptance_auto_update.py` PASS 12/0。

> **2026-12-30 更新（龍寶 v14 · 共享核心）：**
> - **全部動作改用同一套休息姿勢骨骼（`meta.skeleton`，`meta.json` version 11）**：唯一權威是平常不做動作時的原始手臂——左右肩關節固定在休息手臂頂端中心 `[591,946]`／`[948,946]`，`anchors.arm_*_pivot`、`arms.*.shoulder`、`arms.*.rest_tip`、舉牌手腕樞軸、打字、滑鼠、抱頭全部由 `rig.skeleton_arm()` 讀同一組肩點；頭部兩側抱頭目標 `[482,594]`／`[1054,594]` 由 `rig.skeleton_head_sides()` 提供，腰線／上身剛體線／臀部固定線由 `rig.skeleton_spine()` 提供（1125／1000／1190）。任何動作肩膀都不再另設錨點或漂移，未來新 IP 只要填自己的 `meta.skeleton` 就自動共用整套路座標契約。
> - **打字、滑鼠、頭暈抱頭统一用共享直骨（`rig.keyframe_bone_limb`）**：只有「固定肩 → 手腕」一條筆直手臂骨，沒有中間肘／肩關節節點，手臂只伸長不變粗（打字袖寬固定 0.82、滑鼠袖寬 1.0）；手掌維持 0.80 原尺寸不放大、不扭曲。頭暈抱頭改為繞固定肩極座標外掃（手臂只變長不縮短、不會在中途縮成短 stub），手掌朝內固定貼在頭部兩側，身體連同剛體頭部晃兩圈恢復正常。
> - **肩根無縫融入胸口**：新增共享 `rig.hide_limb_root_in_mask`（已修正超取樣座標），手臂根部壓在胸口黃／橙底色時直接融入身體，不再露出切面或黑色殘點；白色肚皮與背景上的手臂仍完整不透明，不會看起來破掉或透明。
> - **滑鼠手沿用同一套直骨，手指落在按鍵上**：原本四指手掌作為剛性第二段骨骼（0.80 原尺寸不放大）、原袖管只在肩膀到手腕間伸長；指尖目標移到滑鼠左上按鍵區（`_MOUSE_TOUCH_UV=(0.38,0.46)`），手指朝下微微朝外約 18°（補償身體左傾 12° 後）。
> - **抱胸手臂黃色校正**：參考圖手臂原本偏橙（中位 RGB 253/193/56，身體是 252/203/79）；重建 `arms_crossed.png` 時只把黃色亮部 G+11／B+25（依黃色權重遮罩，保留墨線與陰影），完成後中位 253/204/81 與身體一致。
> - **單鍵只出一隻手**：所有按鍵（含 PrintScreen、功能鍵、方向鍵等未映射鍵）都會落到一個可見鍵位，由單手按下、另一手休息；滑鼠按鈕脈衝不再誤觸打字；滑鼠移動同時打字時滑鼠手持續控鼠、另一手單手可按全鍵盤；think 待機打字也改為一次只有一隻手在鍵盤、另一手休息。
> - **保留 v13 全部能力**：語音復述上次舉牌（所有 IP 共用）、Windows `pythonw` 無黑框啟動。
> - 回歸：龙宝相关测试（基础 13、待机 17、单键单手 7、表情 16、举牌复述 7、启动 2）全数通过，`acceptance_loonbao_expr.py` PASS 40/0，`check_package.py` 0 failures；`_test_loonbao_idle.py` 新增统一骨架肩点与头晕直骨断言，`_test_loonbao_ip.py` 新增休息姿势骨骼单一来源与抱胸黄色一致断言。

> **2026-12-30 更新（龍寶 v12 · 共享核心）：**
> - **打字手臂改成阿蜥同款連續蒙皮**：整條手臂一張連續紋理（`rig.skin_user_limb`），肩根像素鎖定不漂移、按鍵時手臂平滑無明顯肘關節、手掌保持原形不放大（0.86）並逐指彎曲；左右手依真實鍵盤半區分鍵（KeyJ/KeyF/KeyK/KeyG/KeyH/KeyD/Enter）。
> - **頭暈雙手抱頭重做（手掌朝內）**：同一套連續蒙皮手臂，腕部沿外側弧線抬起到頭部兩側，手掌鏡像朝內貼住腦袋兩側抱頭；不再用分段拼貼，抬手/收手都不會撕裂或出現雙重殘影，頭部隨身體輕微左右晃。
> - **語音復述上一次舉牌（所有 IP 共用）**：對著阿蜥、龍寶或未來新增 IP 說「剛才舉牌是什麼」「剛才提醒我什麼」「再舉一次牌子」，桌寵會重新把上一次提醒/任務牌舉起約 6 秒，並說出牌面內容；只重播牌面，不會重複確認或刪除原本的通知/鬧鐘。
> - **Windows 啟動黑框修正**：`launch.py` 完成安裝後改用 `pythonw.exe` 脫離終端啟動桌寵，不再留下 `python.exe` 黑框；套用後雙擊啟動器，桌寵出現後終端視窗即可關閉。
> - 回歸：龙宝手臂/头晕/共享复述测试通过，`acceptance_loonbao_expr.py` PASS 40/40，`check_package.py` 0 failures。

> **2026-12-29 更新（阿蜥 v11 · GitHub 自動更新）：** 新增 `auto_update.py`：阿蜥背景檢查 GitHub 最新 Release，發現新版本就自動下載 ZIP、解壓到 `updates/staged/<tag>/` 預載完成；**套用前一定跳窗問你**「立即更新並重啟／稍後再說」，選稍後只保留預載、不會先套用。你按立即更新才會替換程式與素材（含龍寶表情／口型更新），**`config.json`、人物設定、記憶、模型（`models/`）、`.venv`、`.git`、通知收件匣與 log 永不覆蓋**；套用前先備份差異檔案、失敗自動回滾，完成後由看門狗重新啟動。設定位置：右鍵選單 →「設定」→「GitHub 自動更新」：可開關自動跟隨、調檢查間隔（1–168 小時）、查看狀態、立即檢查更新；更新前詢問一律強制開啟。預設每 6 小時檢查、啟動後 20 秒先查一次。回歸：`python -m unittest _test_auto_update -v`（13 項）。

> **2026-12-29 更新（龍寶 Loonbao v10 表情導演）：** 新增 `loonbao_expression.py`，依「語音產生的文字」與工作情景自動適配表情：使用者 ASR 話語即時反應（中／英／日／韓）、阿蜥回覆逐句情緒、**說話時依 TTS 逐字文字選 a/b/c 口型並疊加音量包絡（停頓標點閉嘴）**；工作情景涵蓋聆聽（聲波）、思考（點點）、回答、打字、控鼠、音樂、任務牌（完成／驗證／失敗／待確認）、鬧鐘、語音操作成功／失敗（找不到輸入框→困惑問號、被拒→生氣蒸氣、失敗→難過眼淚）、待確認送出（問號持續 10 秒）、刪除、通知氣泡。特效只畫在頭部外側，不遮眼框、不覆蓋獨立臉頰弧線，頭部剛體不變形、臀部固定只做小幅軀幹擺動。驗收：`python acceptance_loonbao_expr.py --report 報告路徑`（33 項 PASS／0 FAIL，含 20 場景總表）；單元測試新增 `_test_loonbao_expression.py`（15 項），完整回歸 130 項全通過。

> **語音接管打字（2026-12-29 優化版）：** 喚醒後可說「在記事本輸入：你好世界，然後回車」「在微信輸入：我馬上到，然後發送」「幫我把…打到記事本」「在微信跟小王說：…」；支援口述標點／換行，超過 5000 字明確拒收。流程：前景優先且目標不唯一就停手（可用標題／聯絡人限定）→ UIA 找可編輯控件並聚焦（瀏覽器只認已聚焦的頁面輸入框，不碰網址列）→ 貼上後讀回比對成功才送出。聊天 app 依白名單採 Enter／Ctrl+Enter／按鈕發送，首次每個 app 先確認「要送出請說送出，取消請說取消」，之後記住信任；編輯器一律新分頁／新檔，聊天／瀏覽器／通用 app 沒開不會自動開。管理員視窗、密碼欄、只讀框、失去焦點、讀不到控件都會明確拒絕或停止；富剪貼簿自動改用 Unicode 直打，且確認貼上成功才還原剪貼簿；日誌只記 app／字數／狀態，設定可勾「語音打字：對話框隱藏輸入內容」。Windows 後端完整；macOS／Linux 已有能力抽象與後端但未實測。驗收請跑 `python acceptance_typing.py --report 報告路徑`（單元測試＋安全 WinForms 端到端＋真機人工清單）；可在 `config.json` 的 `voice_actions.allow_typing` 關閉。

> **本包為重建版（內容等同 V2.6.16，另含可見性修正）：** 原始 `AXI_V2.6.16_英文完整排版_刪除動畫修正_Windows_Mac.zip` 下載後中央目錄損毀（`End of Central Directory record could not be found`），只能從位元流救回 204 個項目中的 203 個，缺少 `main.py`、`launch.py`、`agent_mcp.py`、`delete_visual.py`、`PACKAGE_MANIFEST.json` 等關鍵檔案。本包以 V2.6.14 完整包為基底，疊上可正常救回的 2.6.16 原始檔案（`sign_text.py`、`task_notify.py`、`agent_guide.py`、`config.json`、`README.md`、`PACKAGE_AUDIT.md` 等），補齊 6 個被截斷的素材檔，並依 2.6.16 規格重寫缺失的程式與啟動器。功能與上方 V2.6.16 變更清單一致，另外修好「桌寵被其他置頂視窗蓋住、看起來像消失」的問題（見下一節）。


## 快速安裝（拿到連結的人只看這一節）

**給 AI 代裝（最快）：** 把這個資料夾或 GitHub 連結交給對方的 Agent，請它讀 `AGENT_INSTALL.md` 照做；或直接執行 `python install_axi.py --light`。安裝器會自己建 venv、裝依賴、拉模型、啟動桌寵，最後印出 `RESULT: OK` 或 `RESULT: FAIL:<原因>`。事前可用 `python doctor.py` 檢查環境。

**下載（直連最新版，永遠指向最新 Release）：**

<https://github.com/ABiNGO888/axi-desktop-pet/releases/latest>

單檔直下：`https://github.com/ABiNGO888/axi-desktop-pet/releases/latest/download/AXI_V2.6.18_2026-12-31_Loonbao_arm_smooth.zip`

> 2026-12-31 龍寶手臂第 8 輪（去破面＋外鍵手指朝外）：肩根不再用 `clip_root_outside_silhouette` 硬裁，改共享 `reveal_straight_arm_root(sil, belly, pad_px=36, fade_px=24)`——黃胸／描線在冒出前完全隱藏（含 S 端蓋，肩角不出身體），身體輪廓外與白肚皮上可見（從軀幹後面／肚皮前長出），越過 t_vis 後全程在最前，無白色階梯缺口、無硬切線、無大片透明鬼影；直臂維持 κ=0；新增 `rig.finger_out_deg`：鍵盤中央帶（±85 源像素）內手指順臂，帶外依 |鍵心x−中心| smoothstep 往外撇（打字最多 15°、摸鼠 8°，方向遠離中心），靠近休息指尖外撇淡出；抱頭維持單弧。
> 2026-12-31 龍寶手臂第 9 輪（肩部破面跟隨身體傾斜＋手掌描邊加粗）：肩點 S 無位移無轉向，破面來自身體傾斜非剛性變形 vs 靜態遮罩錯位；`reveal_straight_arm_root` 新增 `mask_warp` 跟隨身體變形場（`_reveal_mask_warp`）＋ front/behind 雙模式（front 由胸口黃羽化長出無平切、behind 沿第 8 輪分層、輪廓外統一 `out_ramp` 去線頭）；手掌描邊 `ink_boost_src` 1.7→2.2＋`hand_ink_extra_src=1.0` 再增粗腕行以下手掌。
> 2026-12-31 龍寶手臂第 10 輪（手臂永遠最上層）：刪除 reveal 的身體/肚皮/輪廓遮罩與 mask_warp，只羽化固定肩 S 的袖根端蓋（pad 10 + fade 30）；羽化後所有手臂像素全不透明、永遠畫在身體/臉/鍵盤滑鼠之上，不再掉層或破面；手掌描邊維持第 9 輪加粗。
> 2026-12-31 龍寶手臂第 11 輪（肩部接上＋手腕無折角）：取消對齊後外撇（kink=0°）、手掌頂部取消淡出、手掌墨線按行漸入加粗；新增靜態休息臂肩窩墊片墊在管狀袖下（_shoulder_socket/_draw_shoulder_socket）；袖根只做 26 源px 輪廓內輕裁（_clip_arm_root）避免肩角探出身體，其後仍 100% 最上層不透明。
> 2026-12-31 龍寶手臂第 12 輪（頭暈抱頭）：抱頭手臂改為全程最上層（移除 merge_root_behind_torso、無 _clip_arm_root、無肩窩墊片，僅 reveal_straight_arm_root pad0/fade12），袖外線順接軀幹輪廓；HUG_ARM_STYLE 新增 hug_reach_out_src=6/hug_reach_up_src=42，手掌抵太陽穴高度（比原 head_sides 略長）。
> 2026-12-31 龍寶手臂第 13 輪（頭暈兩段骨骼）：`_draw_dizzy_arms` 改在軀干座標系畫（`_apply_waist_rigid(ang, 0.0)`，不再整層套 nod），肩根永遠釘在軀干；新增 `_dizzy_hold_offset_src` + `hug_bone_params(hold_offset=)` 只把掌心目標按頭部 nod 在軀干座標系裡位移 `R(−ang)(0,nod)/scale`，單弧每幀重新解算 → 手掌跟頭、肩不脫。
> 2026-12-31 龍寶手臂第 14 輪（腋窩十字線＋抱頭連接處下移）：移除 `_draw_shoulder_socket`（袖子下不再叠休息臂根补丁）；`_ARM_ROOT_FADE_PX=8`、`_ARM_ROOT_CLIP_LEN_SRC=8`、`_ARM_ROOT_CLIP_FADE_PX=0`；`HUG_ARM_STYLE['hug_anchor_drop_src']=50`、`hug_shoulder()`、`hide_hug_inner_root()`、`hug_inner_hide_zone_src={'left':(76,96),'right':(58,76)}`。
> 2026-12-31 龍寶手臂第 15 輪（手掌朝下摸鼠＋可達上限＋肩錨下移＋抱胸去雙下巴線＋描邊加粗）：肩 y 946→986；`TYPE_ARM_STYLE['max_reach_src']=540`；`MOUSE_ARM_STYLE{'force_finger_deg':True,'wrist_ball_joint':True,'cuff_overlap_src':0.0,'ink_boost_src':3.6}`、`_MOUSE_HAND_OUT_DEG=20`、`BoneArmTemplate._apply_wrist_ball()`；`HUG_ARM_STYLE['hug_anchor_drop_src']=10`、`ink_boost_src=4.4`；`BONE_ARM_STYLE['ink_boost_src']=2.9`、`hand_ink_extra_src=0.0`；`_build_loonbao_idle_assets._strip_crossed_chin_arc()` 重生成 `arms_crossed.png`。
> 2026-12-31 龍寶手臂第 16 輪（專用握鼠爪＋肩錨上移＋可達上限 548）：肩 y 986→970；`variants.mouse_rig`（arm_left/right_mouse_rig.png＋tip_src）；`MOUSE_ARM_STYLE{'force_finger_deg':False,'wrist_ball_joint':False,'cuff_overlap_src':6.0}`；`HUG_ARM_STYLE['hug_anchor_drop_src']=26`（抱頭 996）；`TYPE_ARM_STYLE['max_reach_src']=548`；`build_mouse_rig_arms()`；`BoneArmTemplate(tip_xy=)`。
> 2026-12-31 龍寶手臂第 17 輪（摸鼠手指朝外）：`MR_PAW['fingers']` 三指改朝 −u 扇開（−23°／−15.6°／−11.3°），`variants.mouse_rig` 兩張資產＋`tip_src` 重算（−15.84°→+10.79°），`_test_animation_rig` 握鼠爪 offset 改斷言朝外。
> 2026-12-31 龍寶手臂第 18 輪（拇指重畫＋按鍵觸點＋滑鼠縮小）：warp 畫布右側 +36 px 修掉拇指被裁平；拇指 th_r1 12.6 圓潤拇指葉；`_MOUSE_TOUCH_UV` → (0.30,0.34)；`main.py::_draw_props` 龍寶滑鼠 ×`loonbao_scale`（預設 0.85）。
> 2027-01-02 龍寶第30輪（v2.6.40）：`loonbao_ip.py` 新增常數 `_SLEEP_LID_KEYS=((0,0),(1.46,0.80),(3.30,0.80),(4.06,1.0))`、`_SLEEP_DROOP_FRAC=0.042`、`_SLEEP_BREATH_FRAC=0.015`、`_SLEEP_BREATH_DEG=1.1`、`_SLEEP_BREATH_PERIOD=3.8`、`_WAKE_FRAME_S=0.62`、`_WAKE_FRAMES=2`、`_WAKE_TOTAL_S=1.24`；`_DOZE_NOD_COUNTS=(4,)`；`_lid_cover` dozing 分支改 `_keyed(_SLEEP_LID_KEYS, sleep_t)`；新增 `_wake_state(pet, now, dozing)`（dozing True→False 那刻開始計時，跑完兩幀自動結束；期間再入睡立即清掉）；`_scene_params` 深睡疊加垂頭＋呼吸（`nod_px += char_h*(DROOP+BREATH*sin)*deep`、`sway_deg += BREATH_DEG*deep*sin`），甦醒期間覆寫 gaze（frame0 −0.85 左看、frame1 +0.85 右看）並把 `wake_t` 傳入 `_expression_state`；`_render_back` 在 `expr['procedural_eyes']` 時改呼叫 `_draw_eyes(pet,p,st,gaze,eye_lid)`（支援任意 0..1 眼瞼）；`_clip_arm_shoulder` 改呼 `_arm_melt_inner_root`（zone 15→75 src、soft 1.2、body ref (768,1100)、乘 `_body_silhouette` 權重把內半邊 smoothstep 漸隱；allow 參數保留不使用）。`loonbao_expression.py` `resolve_expression` 新增 `wake_t=-1.0`：dizzy > wake（`scene='wake'`、`label='wake:0/1'`、eyes_sleepy＋mouth_sleepy＋fx question 0.92、`procedural_eyes`、`eye_lid` 0.86→0.10、`eye_gaze` ±0.85；signing 時跳過）> doze（回傳 `procedural_eyes`＋`eye_lid=lid`，eyes 名稱仍 eyes_sleepy/eyes_sleep）。`loonbao_idle.py` `DEFAULT_CONFIG['sleep_seconds']=(60,300)`、`ensure_shared_actions` 加舊值 ≤30s 遷移到 [60,300]；`assets/ips/loonbao/expr/mouth_wink_tongue.png` 重畫（舌頭粉紅内寬 26→68px、内長 56→140px，整條含墨線 bbox 約 x 703–807 y 846–1020）。
> 2027-01-02 龍寶第31輪（v2.6.41）：`animation_rig.py` `BONE_ARM_STYLE` 新增 `'arc_bow_max_src': 0.0`；`solve_single_arc_centerline` 在 `pool` 選定後若 `bow_cap>0` 依 `(pool, good, smooth, k_valid, all)` 逐級找 `bow <= bow_cap` 的子集，找到即用（只在既有候選格點中挑，不新增曲線；S、W_sleeve、掌角度不變）；`HUG_ARM_STYLE['arc_bow_max_src']=56.0`（左臂原弓 52.7、右臂原 85.0 → 封頂後右 51–56）。`assets/ips/loonbao/expr/mouth_wink_tongue.png` 改以 `mouth_laugh.png` 整張為底再疊第 30 輪大舌（bbox x 645–866 y 807–1051；新增測試斷言嘴部行寬 ≥200、暗腔行寬 ≥190、粉紅 >11500、舌尖 y≥1040）。
> 2027-01-02 龍寶第32輪（v2.6.42）：`assets/ips/loonbao/expr/mouth_wink_tongue.png` 還原成 v2.6.40 版（sha256 06fe8e7e…，閉嘴微笑透鏡＋大舌頭）；v2.6.41 的張口版作廢。吐舌＝閉嘴微笑，不要張口碗狀口腔。
> 2027-01-02 龍寶第33輪（v2.6.43）：`assets/ips/loonbao/expr/mouth_wink_tongue.png` = `mouth_neutral.png` 閉嘴微笑弧線（上層）＋大舌（下層，Y_TOP=856／Y_CAP=970／Y_BOT=1024、W_NECK=40／W_BULB=52／R_TIP=54／THICK=12）；bbox x 667–844 y 844–1023，暗色 6386、粉紅 9024。吐舌風格定稿：閉嘴微笑弧線＋舌頭，禁止任何暗色口腔。
> 2027-01-02 龍寶第34輪（v2.6.44）：新增好吃表情 `yummy`＝`eyes_happy` 瞇眼＋`mouth_yummy_tongue.png`（閉嘴微笑弧線上層＋嘴角右下 26° 斜吐舌頭，bbox x 667–906 y 844–959，粉紅 4350）。主吐舌 `mouth_wink_tongue.png` 不變。
> 2027-01-02 龍寶第34輪修訂（v2.6.45）：`mouth_yummy_tongue.png` 小舌頭＝R36 圓球被微笑弧下緣裁切，只露半圓多一點（bbox x 778–849 y 855–903、粉紅 1131、最寬 72＝直徑）；`%TEMP%\r34_yummy_tongue.py` 已改為圓形穹頂版（R/CX/CY/THICK/THETA/G_T*）。
> 2027-01-02 龍寶第42輪（v2.6.51）：`TYPE_ARM_STYLE`／`MOUSE_ARM_STYLE` `root_cap=False`、`wrist_ball_joint=False`、`wrist_join_open=True`＋`wrist_join_pad_src=1.0`／`wrist_join_max_src=26.0`（保留 `force_finger_deg=True`、`cuff_overlap_src=0.0`、`sleeve_taper=1.16`）；`solve()` 直線袖弦過 W 後沿弦多伸 `ov=clamp(b_half·sin|θ|−h0·cosθ+pad, 0, 26)` 到 `W_sleeve`（補手腕外彎楔口、袖線交爪墨線）；`loonbao_ip._ARM_ROOT_CLIP_LEN_SRC=8.0`，肩根走 reveal(fade 8)→`_clip_arm_root`→`_clip_arm_shoulder`（內墨 melt）開放式管口。
> 2027-01-02 龍寶第40/41輪（v2.6.50）：`TYPE_ARM_STYLE['sleeve_taper']=1.16` 錐形袖（肩 52.6→腕 45.35 半寬）；`_apply_wrist_ball` 改封閉圓頂掌貼圖（黃心＋整圈墨邊，`wrist_closed_cap`）；`root_cap_ext_src` 改有號、TYPE/MOUSE 設 −14（帽心落 S 下 14，帽頂僅高 38.6 src→60 鍵全部停在下巴墨線帶下緣之下 ≥5 src），袖根 s<|ext| 用圓帽同截面 `sqrt(R²−(s_eq−s)²)` 相切。
> 2027-01-02 龍寶第39輪（v2.6.49）：打字爪改「手指平的往下」——`TYPE_ARM_STYLE` 開啟 `force_finger_deg`／`wrist_ball_joint`、`cuff_overlap_src=0`，`_bone_arm_templates` 帶 TYPE style、`_draw_rig_arm` 傳 `finger_deg=0.0`，袖管仍直線對準按鍵、手腕以半圓球節收口；`_render_front` 依 `_arm_draw_priority`（rest＜mouse＜伸長打字手）排序，長伸手永遠在最上層不被另一隻手蓋住。
> 2027-01-02 龍寶第38輪（v2.6.48）：`BoneArmTemplate` 新增 `root_cap`（`TYPE/MOUSE` 開啟、`root_cap_ext_src=22`）——袖管沿臂軸往 S 後方延伸並以半圓收口（同寬 12 src 墨邊＋同袖黃色填色），手臂成一張封閉輪廓貼圖；`_draw_rig_arm` 打字分支與 `_draw_mouse_arm` 在 root_cap 時跳過舊的 reveal／`_clip_arm_root`／`_clip_arm_shoulder` 熔線鏈，袖根以正常 alpha-over 明確壓在下巴線與身體外輪廓之上。
> 2027-01-02 龍寶第37輪（v2.6.47）：抱頭手掌改專用 `hug_rig` 手繪爪（三指＋圓潤拇指、單一墨線、左右鏡像）；右臂 per-side style（`hug_style_by_side`：drop 18→肩錨 y988、reach_out −12）讓右袖貼住臉頰遮一點臉、不再露縫。
> 2027-01-02 龍寶第35輪（v2.6.46）：主吐舌 `mouth_wink_tongue.png` 垂直壓縮一半（舌尖 y944、可見長 ~76px）＋舌根加寬到與舌頭同寬（W_NECK=W_BULB=52、直邊 103px）；第36輪：`_dizzy_hold_offset_src` 改回純軀干垂直 `(0, nod/scale)`（舊 `R(−ang)` 多轉一次），修好暈頭＋大傾斜時右臂與臉頰之間的背景縫。
> 2027-01-02 IP 能力與動作對齊（阿蜥／龍寶共用，v2.6.39）：`animation_rig.py` 新增 `AXI_REF_CHAR_H=182.4`、`AXI_REF_BODY_H=304.0`、`music_sway_degrees(sway_px,char_h,radius_px,phase)`、`music_nod_wave(mono, music_t=…, beat_sync=…, beat_tracker=…, nod_hit_at=…, nod_beat_interval=…, nod_phase=…, nod_px, nod_up_ratio, px_scale)`、`idea_bulb_anim(age,life)`；`main.py` `_draw_head` 改呼 `rig.music_nod_wave`（輸出與原公式逐值一致）；`__init__` 建 `IdleCycle(extra=ax_extra, durations=…)`、`_axi_idle_params=dict(ic["loonbao"])`、`ensure_shared_actions(lc)`；`_tick_idle_actions` 加 `music_busy` 暫停待機、Axi 待機 `hug/whistle/think` 用 `lidle.state_for(action, elapsed, self._axi_idle_params)`；`_update_hand_targets` think-type 注入共用 `typing_pose`、hug 雙手交叉目標 `hug_uv`/`hug_arm_angle_deg`（config 可調）；`_draw_head` whistle 換 `head_nomouth.pm`＋`_draw_whistle_mouth`（`rig.whistle_three_points`）；新增 `_draw_whistle_note`（重用 `loonbao_ip._draw_note_glyph`）、`_draw_think_question`（向量「?」）、`_draw_idea_bulb`（`assets/ips/loonbao/expr/idea_bulb.png` 裁 bbox 916,256,240,238）；`_body_delta` whistle 輕晃；`_curious_amount`/`_draw_eyes`/頭部 yaw 擴到 hug/whistle/think。`loonbao_ip.py`：`_scene_params` 音樂改用共享 sway/nod（半徑=`ground_y-eye_mid[1]`、`nod_amp = nod_px*char_h/304`、`music_nod>0.01` 時 `nod_band=(1016,1060)`），`_draw_notes` 音樂音符改用 `pet.music_note_until`（`_draw_note_glyph(double=True)`，s=`char_h*0.16`）。`loonbao_idle.py`：`DEFAULT_CONFIG['actions']`/`IDLE_ACTIONS`/`KNOWN_ACTIONS` 加 `curious`（`curious_seconds 6.4`、`_CURIOUS_GAZE` 與 Axi 同一組 keys）、新增 `ensure_shared_actions(cfg)`；`idle_animation.IdleCycle` 新增 `extra`/`durations` 參數（預設空，舊行為不變）；`loonbao_expression.py`：`TEXT_MOODS['curious']=('eyes_open','mouth_wink_tongue',None,0.4)`、`_pick_scene` 音樂場景 `mood='happy'`/`sway=0`、`idle` 分支加 `curious`，`resolve_expression` 音樂場景按 `pet.eye_blink_until`（time.time 紀元）切 `eyes_open`/`eyes_sleep`。殘留美術差異（非能力缺失）：龍寶深睡口水/歪頭、dizzy 抱頭（無生產入口）、阿蜥睡著只有半閉眼＋呼吸＋Zzz 無口水。
> 2027-01-02 語音語義點歌（所有 IP 共用）：新增 `music_channels.py`（`SUPPORTED_APPS=('网易云音乐',)`、`SCENE_RULES`、`GENRE_RULES`、`parse_play_command`、`find_playlist`／`pick_best_playlist`／`_playlist_score`、`_netease_search_playlists`（api/search/get/web＋api/cloudsearch/pc 双端点）、`channel_uri`（orpheus://＋base64 紧凑 JSON）、`short_title`）；`voice_actions.py` 新增 `_CHANNEL_CAPABLE_PLAYERS`、`_channel_capable_app`、`_player_main_title`、`_is_aux_window_title`、`_send_channel_uri`、`_channel_routine`、`_play_channel_music`；`_interpret_core` 在 `_sound_music_command` 前解析 `channel` 并把 `bool(channel)` 纳入 `is_play`；`execute` 的 music 分支按 `plan.get('channel')` 分流；`command_i18n.MESSAGES` 新增 `m_channel_playing`／`m_channel_dry`。语义点歌一律用支持频道协议的网易云音乐（即使常用播放器是 QQ 音乐）；点名 QQ 音乐则退回普通放音乐。
> 2027-01-01 龍寶手臂第 27 輪（打字手臂整條連通＋肩根收進輪廓）：`loonbao_ip.py` 新增 `_ARM_SHOULDER_CLIP_SRC=72.0`、`_ARM_SHOULDER_CLIP_FADE_SRC=32.0`、`_clip_arm_shoulder(arr_u8, rect, S_src, pts, allow)`（proj ≤ 72 乘 allow、72→104 smoothstep 淡出、cv2.multiply，全覆蓋快速路徑）；`_draw_rig_arm` 打字分支在 `_clip_arm_root` 後改呼叫 `_clip_arm_shoulder`（`_clip_arm_sleeve`／`_arm_allow_mask` 的整袖裁切退場，僅留作 tooling）；袖根以外的手臂以最上層正常模式整條畫出。
> 2027-01-01 龍寶瞌睡第 26 輪（打瞌睡點頭時頭在最上層）：`loonbao_ip.py` 新增 `_BODY_HEAD_MASK_CACHE`、`_BODY_HEAD_MASK_SCALED`、`_BODY_HEAD_MASK_DILATE_SRC=18`、`_body_head_mask()`（body.png 臉/角填色連通域並聯 → 膨脹 18 → `& solid`）、`_body_head_mask_scaled(size)`（resize + GaussianBlur σ=0.8）、`_body_warp_map(st, ang, nod, nod_band, w, h)`（自 `_warp_body_image` 抽出的共用逆映射）、`_warped_head_mask(st, ang, nod, nod_band)`（同映射 remap 遮罩）、`_doze_head_over_arms(P)`（dozing 且 |nod_px|>0.05）、`_rest_arm_under_doze_head(st, side, P)`（手臂 sprite × (1−頭部遮罩)）；`_draw_rig_arm` rest 分支在 doze 點頭時改 `p.drawImage(QPointF(dx, dy), arm_img)`，其餘時間與第 25 輪同。
> 2027-01-01 龍寶手臂第 25 輪（手在最上層圖層、正常模式）：`loonbao_ip.py` 新增 `_BODY_CONTOUR_DEEP_SRC=20.0`、`_BODY_CONTOUR_DEEP_SOFT_SRC=3.0`、`_BODY_INTERIOR_CACHE`；`_body_interior_mask()`＝`cv2.distanceTransform(body alpha>127)` 後 `clip((dist−20)/3, 0, 1)`（外輪廓墨線帶內 0、深層內部 1）；`_arm_allow_mask(st)` = max(`_body_fill_mask()`, `_body_interior_mask()`, `_keyboard_alpha_src(st)`)。手臂在身體深層內部逐位元不被遮罩（正常上層貼圖），外輪廓帶／輪廓外照第 24 輪裁切（不出框、肩線＝身體墨線）。
> 2027-01-01 龍寶手臂第 24 輪（打字手臂不出框＋肩部修整）：`loonbao_ip.py` 新增 `_ARM_SLEEVE_CLIP_SOFT_SRC=6.0`、`_KB_PROP_DEFAULTS`、`_BODY_FILL_CACHE`；`_body_fill_mask()`（body alpha×(1−ink lum<110) σ1.0）、`_keyboard_prop_cfg()`（config.json props.keyboard，mtime 快取）、`_keyboard_alpha_src(st)`（同 main._draw_props 矩形 kw/kh/left/top）、`_arm_allow_mask(st)`（max(fill,kb) 存 st['arm_allow_src']）、`_clip_arm_sleeve(arr, rect, S_src, pts, allow)`（proj<L−6 乘 allow，6px 軟坡，其餘不動；cv2.multiply，全覆蓋快速路徑）；`_draw_rig_arm` 打字分支在 `_clip_arm_root` 後呼叫。
> 2026-12-31 龍寶瞌睡第 23 輪（整顆頭往下點＋隨機 3/4 次）：`loonbao_ip.py` 新增 `_DOZE_NOD_PERIOD=2.6/_SLOW_S=1.30/_SLOW_LVL=0.42/_SNAP_S=0.16/_SNAP_OVER=1.06/_SETTLE_S=0.07/_RECOVER_S=0.48/_REBOUND=−0.035/_REBOUND_S=0.11/_SETTLE_BACK_S=0.12/_COUNTS=(3,4)/_DEEP_FADE_S=0.55/_FRAC=0.055/_RIGID_SRC_Y=1016/_FIXED_SRC_Y=1060`、`_DIZZY_NOD_RIGID_SRC_Y=780/_FIXED_SRC_Y=900`；`_warp_body_image(..., nod_band=None)`、`P['nod_band']` 瞌睡 1016/1060、頭暈 780/900；`_sleep_state` 開場擲 `nods∈{3,4}`、`t_deep=nods×2.6`；新 `_doze_cycle_w`/`_doze_nod`/`_sleep_nods`。
> 2026-12-31 龍寶手臂第 22 輪（鍵盤 60 鍵全部可按）：撤銷第 21 輪的出框跳鍵（`loonbao_ip.py`／`_test_loonbao_idle.py` 回滾到 690c97c），`animation_rig.TYPE_ARM_STYLE['max_reach_src']` 548→610——60 個標定鍵最遠 Backquote 603.3 全部夠得到（左半邊 1/2/Tab/` 與右半邊 7/8/9/U 也恢復可按），315 窗實測 SKIPPED=0（右 31/31、左 29/29）。
> 2026-12-31 龍寶手臂第 21 輪（已回滾：打字手臂不出框）：用戶只說「手臂出框」——不是出窗口，是打字伸出的袖子越出身體輪廓懸在透明桌面上（右肩距右緣 41 src px、袖半寬 53）。`loonbao_ip.py` 新增 `_body_frame_silhouette()`／`_type_target_out_of_frame(side, s0, kx, ky)` 與 `_FRAME_TOL_SRC=8.0`，type 檢查塊命中出框即不出手、留休息位；17 個右鍵不再按（KeyQ/W/E/A/S/D/Z/X/C/R、Digit3/4、CapsLock、ShiftLeft、AltLeft、ControlLeft、MetaLeft），右手其餘 10 鍵與左手 31 鍵照常，DRAWN 幀無越輪廓像素。版本 2.6.31。
> 2026-12-31 龍寶手臂第 20 輪（摸鼠手回滾 r18＋爪墨邊等粗）：回滾第 19 輪 `hand_rot_deg` 彎折（用戶要改的是打字手，摸鼠手恢復第 18 輪幾何）；`MR_BAND_INK=5.2` 保持腕帶行、`MR_INK_R=9.0`＋`ink_r_rows` 按行漸變（v 14→30）把爪墨邊加粗到與袖等粗（boost 後 15.0 vs 15.0）；band_deg 17.90、off 10.96、finger −52.5 與 r18 一致。
> 2026-12-31 龍寶手臂第 19 輪（摸鼠手指垂直朝下）：`MR_PAW['hand_rot_deg']=70` 烘焙手腕彎折（繞掌心朝 +u 旋轉）＋`_mr_hand_shift()` 下移避開腕帶量測行；off 由 +10.65° → −22.34°，中指軸落回 0°（垂直）；tip_src 左 [737.55,1325.86]。

**Windows（三步）**

1. 先裝兩個前置程式，只需一次：
   - Python 3.11（64 位元，安裝時務必勾選 **Add python.exe to PATH**）<https://www.python.org/downloads/release/python-3119/>
   - Ollama <https://ollama.com/download>（安裝後不用手動開，啟動器會自己拉起）
2. 把 ZIP 解壓到一般資料夾（例如 `D:\AXI`），**不要**放在 `C:\Program Files` 這類要管理員權限的位置。
3. 雙擊 `START_AXI_2617_WINDOWS.bat`（預設 `qwen2.5:1.5b`，首次下載約 1.0GB）；想更省資源或網速不快，就雙擊 `START_AXI_2617_LIGHT_WINDOWS.bat`（`qwen2.5:0.5b`，約 0.4GB）。

首次啟動會自動完成：建立獨立 `.venv` → 安裝依賴 → 拉起 Ollama 並 pull 聊天模型 → 下載 3 套 sherpa 語音模型（約 431MB）→ 開啟桌寵。首次總下載約 1.4GB（輕量版約 0.8GB），這一步需要網路，完成後可完全離線；之後每次只要雙擊同一個 `.bat`。下載期間會看到一個終端機視窗顯示 pull 進度，別關它；**桌寵出現後視窗會自動關閉，之後不會再留 python.exe 黑框**。若啟動失敗，視窗會停在錯誤訊息與 `launch_main.log` 路徑方便排查。

**macOS**

裝好 Python 3.11 與 Ollama 後，雙擊 `START_AXI_2617_MAC.command`。若系統攔截，在終端機執行 `chmod +x START_AXI_2617_MAC.command` 後再雙擊，或直接 `bash START_AXI_2617_MAC.command`。

**下載卡住 / 連不上 GitHub 時**

sherpa 模型預設從 `github.com/k2-fsa/sherpa-onnx/releases` 抓。若卡住，用鏡像下載同一檔案，放進 `models/downloads/<模型名>.tar.bz2` 後重跑啟動器，程式會直接用本機檔案解壓，不再重複下載。安裝失敗時啟動器會把官方下載網址印出來，照著抓即可。

**English (quick start)**

Hand this folder to any AI agent and tell it to follow `AGENT_INSTALL.md`, or run `python install_axi.py --light` (prints `RESULT: OK` when the pet is up). Manual path: download the ZIP, install Python 3.11 (64-bit) and Ollama, unzip → double-click `START_AXI_2617_WINDOWS.bat`. The launcher creates a private `.venv`, installs dependencies, pulls `qwen2.5:0.5b` and fetches the three sherpa speech models (~431MB) on first run, then works fully offline.

## 阿蜥 v11：GitHub 自動跟隨更新（背景下載預載、更新前一律詢問）

- **自動跟隨 GitHub 版本：** 啟動後 20 秒先檢查一次，之後每 6 小時檢查 `ABiNGO888/axi-desktop-pet` 的最新 Release；比對本機 `version.json` 的 `release_tag`。
- **背景下載與預載：** 發現新版本就在背景把 Release ZIP 下載到 `updates/cache/`，驗證大小／SHA256／ZIP 完整性後解壓到 `updates/staged/<tag>/`；進度只顯示在桌面提示與托盤 tooltip，不會打擾你。
- **更新前先問你：** 預載完成（或啟動時已有預載）會跳窗「發現新版本」：按「立即更新並重啟」才會套用；按「稍後再說」保留預載、不套用，下次啟動或下次檢查再問。若正在語音對話／AI 面板中會延後再問，不打斷對話。`ask_before_update` 強制為 `true`，無法關閉。
- **套用流程：** 關閉主程式 → 寫 `.axi_stop` 讓看門狗先停下 → 只覆蓋有變更的程式與素材（先備份到 `updates/backup/`）→ 清掉已用的預載 ZIP／目錄 → 移除 `.axi_stop` → 重新啟動看門狗與最新版阿蜥。任何檔案覆蓋失敗會自動回滾並重開舊版。
- **永不覆蓋：** `config.json`、`config.json.*`、`axi_persona.txt`、`alarms.json`、`characters/`、`wake_keywords/`、`models/`、`.venv/`、`.git/`、`task_notifications/`、`updates/`、所有 `*.log` 與執行狀態檔；人物設定、記憶、模型與各項設定都保留。
- **設定選單：** 右鍵「設定」→「GitHub 自動更新」：開關「自動跟隨 GitHub 更新（預載，更新前詢問）」、開「更新設定（檢查間隔／狀態）…」（可調 1–168 小時）、「立即檢查更新（預載後詢問）」。
- **檔案：** `auto_update.py`（檢查／下載預載／套用回滾／重啟）、`version.json`（本機版本標記）、`_test_auto_update.py`（13 項單元測試）、`acceptance_auto_update.py`（驗收報告）。
- **指令列：** `python auto_update.py --check` 只看版本；`python auto_update.py --stage` 下載預載但不套用；`--apply <staged_dir> --base <資料夾>` 由程式在確認後自動呼叫。

## V2.6.17：只選 Agent 的傻瓜式連動（紅綠燈）＋ 豆包工作接入

- **你只做兩件事：** 在連動視窗選一個 Agent，按「開始連動」。之後不必回報「我看到綠燈了」或「我開了新會話」。
- **四盞燈全由程式判定：**
  1. **本機 MCP 自檢**：程式真的啟動本機服務，讀回工具清單，要 3/3 才綠（豆包工作實際檢查 `http://127.0.0.1:47653/mcp` 本機端點）。
  2. **配置**：能寫的客戶端（Claude Code / Codex / Cursor / WorkBuddy Code CLI）由程式寫入既有設定；豆包沒有本機設定檔，改成由「一鍵接管桌面自動安裝」讓豆包自動建立本機 HTTP 連接器（服务器名称 `axi`、傳輸類型 `HTTP`、服务器 URL、Headers 留空），手動兩格貼上保留為系統擋住自動送出時的備用；WorkBuddy 桌面版只產生文字並複製，不會偷改未知設定檔。
  3. **Agent 真實回執**：貼上驗證指令送出後，程式監聽郵箱等真的 `axi_verify` 呼叫；180 秒沒收到就亮紅燈。
  4. **阿蜥舉牌**：牌面真的畫出來才算完成。
- **紅燈都帶修法：** 自檢失敗→「重試」；寫入失敗→「重試寫入」；沒回執→三條排查（訊息真的送出／MCP 已啟用且 3/3／關舊對話開新對話）＋「重新產生驗證碼」。
- **豆包工作一键接入（自動接管桌面安裝）：** 阿蜥啟動時自動在 `127.0.0.1` 開本機 MCP 服務（預設 `http://127.0.0.1:47653/mcp`）。在阿蜥身上右鍵 →「AI Agent 任務聯動」→「多 Agent 永久聯動（推薦）」→ 按「一鍵接入豆包」（第一次啟動或升級後自動打開視窗，並自動觸發接管安裝）。阿蜥會先確認豆包視窗真的置前，再自動貼上並送出「接管桌面安裝」提示詞；豆包彈出接管確認時按「允許」，豆包便會自動到左側「插件 · 技能」→「插件」頁右上「+ 添加」→「新建自定義連接器」，填服务器名称 `axi`、選 `HTTP`、貼服务器 URL、Headers 留空，按「保存」並啟用，確認 `axi_notify`、`axi_deleted`、`axi_verify` 三個工具，再開「本地電腦」模式新對話實際呼叫 `axi_verify`；阿蜥收到真實回執並舉牌即完成，最後按「複製豆包長期規則」貼給豆包一次。若系統擋住自動貼上或送出，提示詞仍在剪貼簿：切到豆包「本地電腦」模式的新對話按 `Ctrl+V` 再按 `Enter` 即可；下方「伺服器名稱 / 伺服器 URL」兩格與「複製驗證指令」等手動流程仍保留為備用。之後阿蜥開著就自動連線，不必再設定。
- **回歸測試：** `python -m unittest _test_v2617 -v`（豆包註冊、HTTP 兩格表單、本機 HTTP 三工具自檢、驗證狀態機、接管提示詞、前景守衛、離屏渲染）。

## V2.6.16：英文單字完整排版與刪除動畫觸發修正

- **Agent 驗證牌面三行固定排版：** 第一行「與」、第二行為完整 Agent 名稱（例如 `WorkBuddy`、`Claude Code`、`Gemini CLI`）、第三行「連動成功！」。英文單字以完整 token 換行，不會在字母中間拆開；中文仍可逐字換行。若單一英文名稱超出牌面寬度，整行水平縮放以保留完整單字，不切字、不溢出安全區。
- **一般舉牌文字也採用混合語言排版：** 空格分隔的英文單字保留為整體，連字號/撇號等英文組合（如 `GPT-4`、`Claude's`）維持完整；CJK 文字按字元換行；過長內容只在完整換行單位後省略。
- **垃圾桶動畫不再監測 OS 垃圾桶/回收站：** 移除 `TrashMonitor` 及所有背景輪詢，避免暫存檔清理、應用程式背景刪除或系統垃圾桶變化造成看似待機時亂丟紙團。執行期唯一觸發點是專用 `axi_deleted` MCP 郵箱事件，而且必須同時提供 `target_type="file"`、`success=true`、`user_authorized=true`。
- **不會由鍵盤或待機觸發：** Backspace/Delete、刪除文字、取消打字、刪聊天/訊息、一般 `axi_notify`、隨機待機動作均不觸發。此動畫只播放紙團投擲，不執行刪除，也不接收檔名、路徑或內容。若使用者在 Explorer/Finder 手動刪除檔案，只有支援的 Agent/整合在使用者授權且刪除成功後明確回報，才會播放；阿蜥不監聽全系統檔案事件。
- **回歸測試：** `python -m unittest _test_v2616 -v` 覆蓋 WorkBuddy/Claude Code/Gemini CLI 三行牌面、英文單字不拆行、超長英文整行縮放、CJK 換行、刪除授權與待機/鍵盤觸發隔離。測試紀錄見 `TEST_RESULTS_V2616.txt`。


## 本包額外修正：桌寵被置頂視窗蓋住（看起來像「軟體不見了」）

- **症狀：** 程序仍在（工作管理員或 `Get-CimInstance Win32_Process` 可見 `python.exe`），但桌面上看不到阿蜥，滑鼠移過去也沒有反應；重新啟動後又正常，過一陣子再次「消失」。
- **原因：** Qt 只在建立視窗時設定一次 `WindowStaysOnTopHint`，之後不會主動搶回層級。當聊天工具、播放器、投屏或全螢幕程式把自己提到「置頂帶」最上層時，阿蜥會被整塊蓋住。此時它其實仍在正常繪製、呼吸、眨眼（`PrintWindow` 可完整抓出畫面），所以不是崩潰、不是透明、也不是跑到螢幕外。
- **修正：** `main.py` 新增 `_assert_topmost()`，每 1.5 秒檢查一次 Z 序：如果自己的視窗矩形上方壓著「別的程序」的可見視窗（同進程的氣泡與牌子會跳過），才呼叫 `SetWindowPos(HWND_TOPMOST, SWP_NOMOVE|SWP_NOSIZE|SWP_NOACTIVATE)` 把自己提回置頂帶最上層。不改位置、不改大小、不搶焦點；沒被遮住時完全不動作。
- **副作用控制：** 只在真正被遮住時才提層，避免長期壓在別人的浮窗上；macOS 走 `raise_()`。
- **驗證：** `_test_v2616.WindowVisibilityTests` 檢查看門狗是否接上、是否忽略自家視窗；實機上被遮住後 1.5 秒內自動回到最上層。



## V2.6.15：連動與刪除授權強化（V2.6.17 已改為紅綠燈流程）

- **五步驟連動更明確：** 視窗頂部顯示 0/5 進度。第 2 步按鈕明確要求使用者確認 MCP 管理頁的 axi 綠色開關及 3/3 工具；第 3 步要求關閉舊對話並建立新會話；第 4 步只在前三步完成後產生一次性驗證碼。
- **本機工具清單先檢查：** 寫入/產生配置後，阿蜥會以所選 Agent key 啟動本機 stdio MCP，確認 `axi_notify`、`axi_deleted`、`axi_verify` 三個工具均可列出。這只證明本機服務包可正常啟動，不代表 WorkBuddy/其他 Agent 已載入；外部連線仍必須由第 4 步真實呼叫 `axi_verify` 證明。
- **找不到 `axi_verify` 的修復指引：** 第 4 步新增「找不到 axi_verify？複製修復步驟」，依次檢查 MCP 管理頁綠燈與 3/3、舊會話/新會話、`agent_mcp.py` 動態路徑及 `--agent` 參數。只修正 `axi`，不覆蓋其他 MCP；重新載入後再建立新會話，並重新產生有效期 15 分鐘的新驗證碼。
- **文件刪除限定：** `axi_deleted` 現在必須同時收到 `target_type="file"`、`success=true`、`user_authorized=true`。只在使用者授權的文件/檔案刪除確實成功後呼叫；移動、改名、取消、失敗、刪除文字、Backspace/Delete、刪除聊天/訊息、清空欄位、移除清單項目都不可呼叫。動畫不執行刪除、不接收檔名/路徑/內容。
- **鍵盤與文件事件完全分流：** 全域鍵盤 Backspace/Delete 仍只顯示原本字符氣泡；一般 `axi_notify` 任務通知不會觸發垃圾桶。使用者選單不提供手動觸發垃圾桶動畫的入口；動畫只由已授權且成功的文件刪除事件觸發。阿蜥不監聽所有應用程式的 OS 級刪除事件，手動在檔案管理器刪除需由支援的 Agent/整合回報。
- **相容性：** 更新 MCP 工具 schema 後，請在 Agent MCP 管理頁重新載入 axi，並新建會話；舊會話可能仍保留舊工具 schema。
- 測試見 `TEST_RESULTS_V2615.txt`。Windows/macOS 原生視窗、WorkBuddy 客戶端實際載入與真實檔案刪除事件仍需實機驗收。


## V2.6.14：五步驟 Agent 連動精靈

1. **準備並加入 MCP 配置。** Claude Code、Codex、WorkBuddy Code CLI、Cursor 等有已知配置格式的客戶端，阿蜥会先征得同意、备份并合并 `axi` 配置；WorkBuddy 桌面版及其他未知客户端不会猜测或修改私有配置，阿蜥会按当前安装路径生成 JSON，复制给用户，用户在 MCP 服务管理中添加/更新 `axi` 后按「我已加入并储存配置」。配置里的 Python 可执行文件和 `agent_mcp.py` 路径均由当前安装位置动态生成。
2. **信任并启用 `axi`。** 用户在 Agent 的 MCP 管理页找到 `axi`，确认信任并开启。WorkBuddy 示例：MCP 服务管理 → axi → 右侧开关开启，工具列表显示 3/3 已启用。此步骤由用户点击确认；阿蜥不假装能读取外部客户端的信任状态。
3. **重新开启全新会话。** MCP 工具通常在会话启动时加载。旧会话可能仍显示找不到 `axi_verify`，即使 MCP 管理页显示已启用也一样；关闭旧会话并新建会话后再继续。此步骤由用户确认。
4. **实际调用专属 `axi_verify`。** 只有第 1–3 步完成后才生成 15 分钟有效、一次性、按 Agent 独立的验证码，并复制精确指令到新会话。Agent 必须真正调用 `axi_verify` 工具；仅回复文字、调用 `axi_notify`、运行本机脚本或普通 MCP 自检均不算通过。回执自动更新第 4 步。逾时可重新生成。
5. **实际举牌确认。** 收到有效回执后关闭向导窗口，让阿蜥回到桌面实际显示「与 WorkBuddy / 连动成功！」等实名牌面；完整牌面绘制后才记录第 5 步成功。由于向导是模态窗口，保持打开时会阻挡桌宠显示通知，因此第 4 步回执到达后应关闭窗口。再次打开连动中心会读取本机验证状态并显示勾选结果。

每个 Agent 独立保存步骤状态，需逐个完成。切换 Agent 不会共用验证码。重写/修复 MCP 配置会重置该 Agent 的信任、新会话与验证进度，防止旧路径被误判为成功。若 WorkBuddy 新会话仍找不到 `axi_verify`，回到第 1 步检查 `command` 是否指向本机 Python、`args` 是否指向当前安装目录的 `agent_mcp.py --agent workbuddy`，重新载入 MCP，再建立新会话。

**安全边界：** WorkBuddy 桌面版没有已确认的公开配置文件路径时，只提供动态生成的配置并由用户贴入客户端；不猜测私有路径、不绕过授权、不关闭其他服务。修改 Claude/Codex/Code CLI 等本机配置前会先征得同意并备份。第 2、3 步的勾选是用户确认，不是操作系统自动检测；真正连通由第 4 步工具回执证明，第 5 步由桌宠渲染回执证明。

## V2.6.13：自动键鼠 / 本地 AI / Agent 通知

> **文件包完整性复核补充：** 本包含完整源码与素材，但不含 Python、Ollama 或语音/聊天模型二进制。首次需联网运行对应 START 启动器。请先阅读 `PACKAGE_AUDIT.md`，可用 `check_package.py` 和 `PACKAGE_MANIFEST.json` 检查实际缺失文件；不要把生成缓存、临时调试图片或首次安装模型误认作漏打包。

> **本文件是产品规格、使用手册与下一位 AI 开发者的交接依据。** 角色显示名为「阿蜥」，用户称呼「阿西」，英文 AXI。后续版本优先保持现有功能和用户确认的视觉素材，不能为了修一项功能删掉其它功能。

## V2.6.13：逐 Agent 真实接口验收与实名举牌

- 一键连动/修复配置后自动创建各 Agent 独立的 15 分钟一次性验证码，自动复制第一个 Agent 的测试指令（WorkBuddy 桌面版附配置协助）。用户须在对应客户端粘贴并实际调用 `axi_verify`，必要时重载 MCP/授权；其他已选 Agent 在下拉框逐一选择「測試所選 Agent / 複製專屬驗證指令」。不要使用本机自检、脚本或 `axi_notify` 代替。其他 Agent 可自行输入名称，一次验证一个自定义 Agent。
- 新 MCP 参数 `--agent <key>` 绑定本机配置来源；旧版无参数的 MCP 仍可发送普通任务通知，但不能进行正式验证。安装目录移动或升级后须重新配置和重载。错误来源、过期/重复验证码、错误安装目录不产生成功牌。验证码不构成对客户端进程身份的密码学认证；请只在对应 Agent 客户端执行，不要把验证码给其他 Agent 或手动模拟。
- 状态分为「尚未驗證」「等待 Agent 實際呼叫」「已收到回執，等待舉牌」「已驗證：阿蜥已舉牌」或逾时。只有当前验证码匹配的 MCP 回执及实际完整牌面绘制（hold 阶段）才能写入已验证状态。牌面/语音使用绑定 Agent 名称（如「與 WorkBuddy\n連動成功！」、「與 Claude Code\n連動成功！」），自定义其他 Agent 使用用户填写的名称。牌面沿用原安全区自动换行缩字。验证牌保持至点击确认；多 Agent 排队，关闭设置窗口即可点阿蜥收牌并继续下一张。对话或已有任务牌会延迟显示，不会丢弃。验证测试独立于日常通知过滤；不代表真实任务 Hooks 已验证。
- 正常任务仍需持久规则或受支持的 Hook 主动触发，并传入实际任务名称；完成正式连接验证后再开新任务验证自动通知。WorkBuddy 自己的弹窗不等于阿蜥通知。当前未提供自动操控外部 Agent 窗口、绕过授权或系统弹窗监听。
- 回执仅保存本地安装目录 `task_notifications/verification`；无需网络服务。普通本机自检不标记连接成功。详细测试结果见 `TEST_RESULTS_V2613.txt`。

## V2.6.12：首次引导、一键连动、纸团删除动画、IP 换班接口

- 首次启动完成基本安装后约 0.9 秒弹出引导，选择 Agent 后确认写入；跳过/关闭后本安装目录不重复弹出。右键「AI Agent 任務連動 → 一鍵連動 / 修復配置」随时重开。自动检测仅依据本机常见路径、CLI 与配置文件，不等同于已安装或已连通；可手选。配置根据当前程序实际路径和 `sys.executable` 生成，不写死发布者路径。
- Claude Code、WorkBuddy Code CLI、Cursor 使用各自公开的用户级 MCP 配置格式；Codex 新增调用官方 CLI，旧的标准 axi TOML 段可安全更新。先备份已有文件，仅合并 axi；不覆盖同名非阿蜥服务，不自动改写非标准/含注释的 JSONC。Claude/CodeBuddy/Codex 追加或更新带标记的长期规则；Cursor 需自己保存项目规则。CodeBuddy 优先使用已存在的配置文件，支持 `CODEBUDDY_CONFIG_DIR`。已有配置的其他条目、原指令保留。必要时从相邻 `.axi-backup-*` 文件人工恢复。配置写入需要用户确认；请先退出或重载对应 Agent，避免客户端同时写入。相关文档：https://www.codebuddy.ai/docs/cli/mcp 、https://code.claude.com/docs/en/mcp 、https://developers.openai.com/learn/docs-mcp 、https://cursor.com/guides/coding-agent-mcp 。
- **WorkBuddy 桌面版**不猜测内部配置或绕过客户端授权。一键按钮复制完整本机协助指令；用户将其贴给 WorkBuddy，完成客户端连接器和项目规则确认。CLI TaskCompleted Hook 保留进阶教學（自愿启用，未自动写入 Hook，防止重复通知）。本地 MCP 自检只验证本机接口；写入成功不代表真实任务通知成功。必须重载 Agent 并完成实际任务，看到阿蜥举牌和真实任务名称才算验收。诊断可检查最新收件及牌面。移动目录后重新执行配置修复。
- **文件刪除動畫（僅限真正刪除文件）**：只有使用者授權的文件/文件刪除操作已成功後，Agent 才可呼叫 MCP `axi_deleted`，並明確傳入 `target_type="file"`、`success=true`；V2.6.15 再要求 `user_authorized=true`。阿蜥才播放約 1.35 秒的認真表情、右手拿紙團、弧線投進黑色網狀垃圾桶、垃圾桶淡出。按 Backspace、Delete 刪除文字、取消打字、編輯文字、刪除聊天內容、移除清單項目、刪除失敗或取消操作，全部不觸發；鍵盤字符氣泡仍照常顯示。事件只記錄成功的文件刪除類型及時間，不記錄檔名、路徑或內容；`axi_deleted` 只播放動畫，不執行刪除。阿蜥不監聽任意應用程式的 OS 級文件系統/垃圾桶事件，因此手動在 Explorer/Finder 刪除文件，除非由支援的 Agent/整合明確回報成功，否則不會觸發。一般使用者介面不提供手動播放入口，避免非文件刪除操作也出現垃圾桶動畫。
- **IP 扩展**：右键「角色 IP / 換班」。`pet_actions.CharacterRegistry` 与 `ShiftChange` 提供可信渲染器注册及 1.1 秒左出右入换班时间轴；`PetWindow.register_character(key,name,renderer)` 是开发接口，不执行下载包内任意脚本。当前已注册原阿蜥与第二 IP「龍寶」(`loonbao`)：素材在 `assets/ips/loonbao/`（原图身体/完整尾巴/独立脸颊线/原画袖管+四指手/多表情眼嘴分层；滑鼠随真实光标在可达区跟随），渲染器 `loonbao_ip.py` 绘制待机呼吸、手臂轻摆、打字/音乐/睡觉/举牌，并支持删除纸团动画；切换结果写入 `config.json` 的 `character_ip`，下次启动沿用上次选择。新增 IP 需由开发者提供经审核的透明美术、动作渲染器和口型/举牌等适配，详见 `IP_EXTENSION.md`。角色不应重建监听器、清除任务或重置 AI 会话。
- 本包只做纯逻辑与本机接口测试，Windows/Mac 图形界面、真实 Agent 配置/授权、纸团视觉接触和后续 IP 美术尚需实机验收。原始美术不改动。

## V2.6.11：任务名称、通知收件诊断与 WorkBuddy 自动通知配置

- 安装路径不是发布者电脑的固定路径。MCP 教学和设置统一由 `agent_guide.configuration` 根据运行时 `sys.executable` 和 `Path(__file__).resolve().parent` 生成；移动目录或升级后需替换 Agent 中旧 axi 配置并重载，不要保留旧版连接。当前每个安装目录有独立 `task_notifications/` 邮箱。
- **任务完成必须携带真实任务名称**：Agent 的 `title` 为实际任务名，`text` 可提供简短补充。牌面默认显示状态及标题，过长省略并按原安全区域换行缩字；语音读出来源、任务名称与真实状态。无标题的旧事件仍兼容，但不会捏造名称。任务详情保留原始标题和摘要。
- 右键 → AI Agent 任務連動 → 通知收件診斷 / 複製紀錄：可检查当前运行目录、Python、邮箱、最近收件/开始举牌/收牌记录、待处理/被过滤数量与当前牌面。MCP 回执含通知 ID、邮箱、任务名称和此目录的 desktop 执行信号（每 2 秒更新，8 秒无信号则显示 not observed；不等于已举牌）。请核对邮箱与当前运行实例完全一致。收件不是已显示证明；对话及旧牌仍可能使新牌等待。最近记录保存在本机邮箱，不上传；仅保留各阶段最新记录，包含任务标题，分享前请检查敏感信息。
- WorkBuddy 桌面版：先确认执行位置为「这台电脑」而非云电脑；在项目配置「指令」追加内置长期规则，并确认项目连接器允许 axi；保存后在该项目中新建真实任务。规则作用范围依平台，不代表所有会话或所有定时任务。参考 https://www.codebuddy.cn/docs/workbuddy/From-Beginner-to-Expert-Guide/Function-Description/Project 。工具调用应在最终答复前执行并确认回执，失败须说明。普通聊天不发送。WorkBuddy 自己的弹窗不等同于调用 axi。
- 进阶：WorkBuddy Code CLI v1.16+ 的 TaskCompleted Hook（Beta），教学提供自动生成的 JSON；合并到实际 settings.json（默认 ~/.codebuddy/settings.json），进入 /hooks 审核启用。见 https://www.workbuddy.cn/docs/cli/hooks 。`agent_hook.py` 仅接受明确 TaskCompleted 事件及真实任务名称（task_subject / task_title / task_name 或嵌套 task 字段）；未知载荷不发通知，不读取转录、系统弹窗或其他应用数据。只支持确认拥有该事件的客户端，事件可能是子任务而非整项工作；不要同时启用同一事件的 MCP 规则与 Hook。真实 CLI 事件字段、桌面 WorkBuddy 客户端及权限未实机验证，不能保证桌面弹窗自动转发。一般桌面版优先使用项目指令 + MCP；如不支持真实事件接口，需要 Agent 主动调用。没有直接监听 OS 通知。
- 保留 V2.6.10 打字直接切换及全部角色/语音/键鼠功能。回归见 `TEST_RESULTS_V2611.txt`。

## 初次下载：从 GitHub 到日常使用（V2.6.17）

1. 下载完整 Release ZIP 或完整源码 ZIP，解压到固定目录。Windows 双击 `START_AXI_2617_WINDOWS.bat`；Mac 运行 `START_AXI_2617_MAC.command`。首次需 Python 3.11 与网络下载依赖/模型，按提示授权麦克风与键鼠监听。
2. 阿蜥启动后自动跟随键鼠，可拖动、Ctrl+滚轮或右键缩放。连续呼叫「阿西阿西」开启语音对话。
3. 首次启动自动弹出五步连动精灵：①准备/加入配置；②在 Agent MCP 管理页信任并启用 axi；③新建会话；④将专属 `axi_verify` 指令贴到新会话并由 Agent 真正调用；⑤关闭向导，等阿蜥实际举出实名成功牌。只有第 ⑤ 步完成才算连接验证成功。如跳过，可右键 → AI Agent 任務連動 → 一鍵連動 / 修復配置重新打开。WorkBuddy 桌面版由用户将阿蜥动态生成的 JSON 加入 MCP 管理页；不要在旧会话测试，因为旧会话不会热加载新工具。日常任务通知仍需另行保存长期规则或配置真实 Hook。
4. **让 Agent 日后自动通知：** 教学第四步提供长效规则及复制按钮。WorkBuddy 使用项目配置「指令」或客户端支持的用户级长期规则（依版本）；Claude Code 可使用 `~/.claude/CLAUDE.md` 或项目 `CLAUDE.md`；Codex 可使用 `~/.codex/AGENTS.md` 或项目 `AGENTS.md`；其他 Agent 使用其长期/项目规则。追加规则而不是覆盖已有内容。只有项目范围时需逐项目配置。
5. 不懂如何设置？在阿蜥教学点击「複製請自己的 Agent 協助設定」，将完整指令贴给自己的 Agent，内含本机路径、配置、长效规则及测试方式。外部 Agent 修改设置前须获得用户同意。
6. 保存规则后开启新工作阶段，让 Agent 完成一个无风险小任务，验证是否主动通知。仅在实际任务完成、需要确认或失败时通知；普通回复结束不算完成。规则并非可靠的系统级自动 Hook；支持真实任务事件的客户端可另行配置。若客户端无本机工具桥接，无法直接接入。

### V2.6.10 动画硬性规格

- 打字进入/结束休息姿态时不播放手腕伸缩过场、不做待机手部素材淡入淡出；活动手首次按键直接定位，后续按键移动、手指按压仍保持原动画。原有 700ms 最近键入判定保留，不额外增加收手过渡时间；进入非打字状态清除未完成的视觉按键队列。待机随机动作、舌头和举牌不改。
- 教学必须内置完整日常通知配置、保存长效规则、新会话验收，以及请自己的 Agent 协助配置的可复制指令，不依赖发布者口头说明。

## V2.6.9 用户确认规格（历史，若有冲突以 V2.6.11 为准）：内置本地 Agent 连动教學

右键 → **AI Agent 任務連動 → 連動教學 / 複製配置**，或在「連動設定 / 自訂牌面文字」中点击教學按钮。用户不必阅读源代码，也不必手工寻找 Python 安装路径。

1. 选择 WorkBuddy、Claude Code、Codex 或其他本地 Agent。WorkBuddy 在连接器/MCP 管理中添加本地 stdio 服务，复制 JSON 并合并 `axi` 项，不覆盖已有服务。Claude Code / Codex 则复制生成的 CLI 注册命令，在 Windows PowerShell 或 Mac 终端执行；已存在 axi 时先确认或更新旧配置。其他 Agent 可按通用 MCP JSON 或本地通知脚本接入。
2. 在阿蜥连动设置中启用对应来源及完成状态并保存。点击「本機 MCP 自檢」可验证实际 stdio 进程握手及 `axi_notify` 工具发现；「本機測試舉牌」向本地通知队列加入明确标记为测试的事件。两者均不是外部 Agent 连接测试。
3. 回到 Agent，复制教學中的测试指令，让 Agent 真正调用 `axi_notify`。阿蜥收到测试牌才确认端到端接通；需要工具授权时在 Agent 客户端确认。复制「任務通知規則」至 Agent 自订指令或工作流程。平台真实任务状态 Hook 需另外配置，本版不自动安装 Hook，不保证 Agent 每次主动调用。

教學根据实际运行的 Python 和安装目录生成绝对路径，支持有空格或中文的路径。升级或移动目录后需更新 Agent 的旧路径；不自动修改外部配置，不开放网络端口。仅具备云端执行环境且无本地桥接的 Agent 无法直接接入。来源勾选只是过滤器，不表示已连接。阿蜥正在对话或有旧通知待收牌时，新通知排队等待。实际客户端界面因版本而异。

参考：WorkBuddy 官方 MCP 指南 https://www.codebuddy.ai/docs/zh/workbuddy/From-Beginner-to-Expert-Guide/Function-Description/MCP-Guide ；Claude Code https://code.claude.com/docs/en/mcp ；Codex https://learn.chatgpt.com/docs/extend/mcp?surface=cli 。本版在旧版功能上只增加教學、配置生成、本机接口自检、测试指令与版本标识，保留原有角色、舌头、牌面、语音及键鼠逻辑。测试见 `TEST_RESULTS_V269.txt`。

## V2.6.8 用户确认规格（优先于以下旧版记录，若有冲突以 V2.6.11 为准）

- 姿态自动根据真实键鼠活动决定，不提供待机、打字、控鼠手动选择或跟随开关；按键字符气泡固定开启，始终置顶。右键保留放大/缩小，并标注 Ctrl＋滚轮；两者同一尺寸逻辑，保存位置和大小。Mac 需用户授权辅助功能及输入监控。文字 AI 设置窗口暂时停止全局输入监听；系统级密码框未必可检测，使用者应注意旁观风险；键鼠信息不发给 AI 或网络。
- 右键保留随机待机举牌、自动语音唤醒、立即语音对话、放大/缩小、AI Agent 任務連動、設定、退出；语音诊断、联网来源等移入设置。原有语音、联网上网、语言确认、原声线处理及键鼠独立逻辑保留。
- Agent 通知支持 completed / needs_confirmation / failed；默认按收到顺序逐条排队。每个状态的牌面默认文字可在连动设置中自订，单条事件的 text 可覆盖状态默认文字。最多接收120字符，自动换行、缩字，过长省略；文字限制在每帧牌面安全区域。保留原素材，随机二维码牌不变。默认点头收牌，可设置10/30秒自动收牌、声音开关及来源/状态过滤。任务需要确认时收牌仅表示读到通知，不代表批准 Agent 操作。语音对话可暂时中断举牌，未确认任务文件保留。
- 舌头修正：原网格将双键接触点仿射斜切扩散到舌身前段，造成扭曲。新网格按原画中心线校正，舌身横截面垂直于嘴到鼠标的轴线，仅分叉区域平滑扇开；保留左右按钮接触点。原 PNG 不变。见 `_test_tongue_contacts.py`，实际桌面动画仍待验收。

### Agent 接入方法（WorkBuddy / Claude Code / Codex / 其他）

本地事件文件目录 `task_notifications/`，原子写入、按顺序读取；不开放网络端口、不截取其他应用通知。右键菜单中的来源勾选是过滤开关，不表示已经建立连接。需要 Agent 主动调用工具或在其真实任务状态 Hook 中配置脚本；各平台的自动 Hook 能力依实际客户端版本，尚未逐一实机验证。

在解压目录用 Python 3 执行（不依赖第三方套件）：

```sh
python task_notify.py completed --source WorkBuddy --title "报告" --text "报告完成！"
python task_notify.py needs_confirmation --source Codex --text "请确认方案"
python task_notify.py failed --source "Claude Code" --text "任务失败，请检查"
```

MCP：在支持 stdio MCP 的 Agent 客户端添加 `axi` 服务，command 为本机 Python 绝对路径，args 为 `agent_mcp.py` 的绝对路径（Agent 设置窗口生成可复制 JSON）。工具 `axi_notify` 参数 `status` 必填，`source`、`title`、`text`、`summary` 可选。工具返回 queued 仅说明本地通知已写入；Agent 必须依据真实任务状态发送，不应将一次回复结束等同于任务完成。跨设备或云端 Agent 无法直接写入本机文件，需要另外支持本机 MCP/桥接；本版没有实现远程 webhook。

验收：按键始终显示字符泡，打字/控鼠自动切换；语音中继续键鼠动画；Ctrl 滚轮及菜单缩放一致；分别测试三种状态、自订文字、超长文字、连续通知和对话打断；观察舌身不扭曲及双叉接触。见 `TEST_RESULTS_V268.txt`。

## V2.6.7 本次用户确认的新增硬性规格（优先于旧版历史说明）

1. **键鼠跟随与语音是独立系统。** 对话、思考、联网、说话、听话不能关闭全局键鼠监听或每帧重置手和舌头。用户可同时打字、移动/点击鼠标及与阿蜥交谈。嘴型与伸舌共享脸部素材，鼠标活动时伸舌优先，语音与字幕继续；收舌后恢复嘴型。V2.6.8 已移除手动跟随开关，Mac 仍需系统辅助功能/输入监控授权。文字设置窗口仍暂时停用键鼠钩子，避免敏感输入显示；这不影响语音会话。
2. **语言不乱跳。** 默认跟随系统界面区域 `QLocale.system()`，简体/繁体中文及英文可在本地 AI 设置中固定。非中英文的系统区域暂回退中文。每次新会话从默认语种开始；识别标签只是线索，不直接改变语言。只有明确要求或强外语线索，才用当前语言询问是否切换；用户确认后才能改语种，取消则维持。ASR 支持中英日韩粤识别，但现有本地 MeloTTS 仅中英，因此日、韩、粤等不能完成端到端语音切换，会明确说明。AI 错误输出日文假名、韩文或非当前语言时拒绝播放并用当前语言请用户重问。单个 OK/英文品牌名不应自动切换。OpenCC 负责中文简繁显示，TTS 输入规范化为简体。
3. **问题回答与联网查询分流。** 一般常识、闲聊和推理仍用本机 Ollama；明确「帮我上网查」「搜索一下」或识别到实时查询（如现任人物、股价、最新资料等）先走真实搜索，不交给离线模型猜。若本地模型错误地回答无法上网，对相关问题再尝试搜索。网页搜索由 `web_lookup.py` 使用 DuckDuckGo HTML、Bing RSS 依次尝试；天气 Open-Meteo、新闻 Google News RSS、非时效百科后备 Wikipedia。搜索结果以实际标题/摘要和来源域名回复，不伪造实时数字；没有相应语种摘要时提示查看来源。右键/托盘「最近網路搜尋來源」显示最近一般网页搜索的标题、摘要与可打开链接。不是完整网页阅读、不是付费联网 AI、没有保证每个问题都自动被判为实时，也不保证摘要正确或最新；用户可说「帮我上网查…」强制查。网络服务限流、验证、地区屏蔽或超时可能导致失败；实时问题失败时不使用过时百科冒充答案。默认允许查询，可在设置关闭，关闭后不会访问这些搜索服务。仅发送当前查询关键词/城市，不发送录音、键鼠数据或完整聊天历史。
4. **有精神的小男孩风格。** 保留现有离线 MeloTTS 模型，不新增收费服务。`voice_style.brighten()` 将默认声音提高约 2 个半音、适度提亮高频、控制峰值并提高过轻音量；TTS 速度 1.06 加上音高重采样，合计约原速 1.19。招呼、短句、长句统一处理，播放采样时钟重新计算字幕和嘴型，不做带延迟的叠音。此为音色风格调整，不是真实训练的小男孩音色；主观听感需实际扬声器验证，仍不满意可调整该函数或经确认换用其他离线模型。
5. **验收新增项。** 连续喊阿西阿西后，一边听阿蜥回答、一边按键和移动/点击鼠标：双手跟随，舌头碰鼠标，声音不断，漫画框跟随实际配音。连续中文问答不得自行切日/韩文；说「我们用英文聊天」应先询问，回答取消不切换，回答确认才切换，再试切回中文。问「帮我上网查最新科技消息」「现在美国总统是谁」「芝加哥今天天气」「你能上网吗」「给我讲个故事」，核对检索、来源入口、离线问答以及联网关闭时的反馈；比较新旧音色。若搜不到，先在浏览器检查网络及对应搜索服务；可在新版目录执行 `.venv\Scripts\python.exe test_web_connection.py`（Windows）或 `.venv/bin/python test_web_connection.py`（Mac）检测两个公共搜索端点及错误；不能把模拟测试视为实机联网成功。测试结果见 `TEST_RESULTS_V267.txt`。

---

## 1. 产品定位与不可丢失的核心功能

阿蜥是常驻桌面、可拖动的互动宠物，不是只有聊天框的 AI 工具。首要功能是把用户的键盘和鼠标操作转换成同步的角色动作，第二是有生命感的随机待机表现，第三是无需点击的本地语音陪伴。支持 Windows 与 macOS 的源码启动方式。

| 功能 | 必须实现与保留的行为 |
| --- | --- |
| 键盘同步 | 左右手随对应键位动作、独立按键和抬手，支持短按及双手同时输入；按键字符气泡固定开启。 |
| 鼠标同步 | 舌头与鼠标道具配合，随鼠标活动产生对应动作；不能因新增 AI 功能而移除键鼠动画。 |
| 桌面互动 | 拖动、缩放、置顶、托盘/右键菜单、头部互动；尽量保持角色原比例、轮廓、颜色、关节及道具位置。 |
| 随机待机 | 默认双手休息；空闲约 12–25 秒后可随机睡觉/Zzz、左右观察、好奇伸舌等；用户重新操作时退出待机。 |
| 举牌 | 保留原钳爪、尾巴、举牌/收牌帧与小游戏 QR；可在菜单开启随机扫二维码举牌（沿用前版默认关闭），点击键盘道具也可触发。普通牌停留约 7 秒。 |
| 任务完成 | 支持完成、待确认、失败和自订文字；默认点击收牌，任务逐条排队，语音可临时中断但不得删除未确认任务。WorkBuddy 等需配置接口。 |
| 同音双唤醒 | 第一声「阿西」显示问号，3 秒内第二声或连喊「阿西阿西」直接开启对话；不要求点击头、不要求文字固定为「蜥」。普通话 xi 同音字及 ASR 转写的 C、xi、see 等均尽量识别。 |
| 本地 AI 语音 | 启动时主动说招呼，同时展示漫画气泡；之后多轮语音问答，每句 TTS 对应字幕和嘴型，结束后恢复唤醒监听；整个语音会话中键鼠跟随持续工作。保留头部双击、右键立即对话和文字聊天作为备用入口。 |
| 日常查询 | 系统时间日期、本地规则快速回复、可选联网网页搜索/天气/新闻/百科，其他问题走本机 Ollama；不回退到收费云端 AI。 |
| 隐私 | 麦克风和键鼠数据在本机用于唤醒/动画，不记录录音文件、不向云端 AI 发送音频或键入文本；显式网络查询可关闭。 |

## 2. V2.6.6 唤醒故障分析与修复

用户反馈：第一声有问号，第二声没有进入对话，点击头部却可以。源码审查发现识别线程和 GUI 同时计算双次时间窗；GUI 可能丢弃或重算已经判定的双唤醒，举牌时还存在直接忽略语音事件的路径。麦克风释放慢也可能让启动请求落空。本版修复上述代码路径；没有用户真实录音或硬件日志，因此不能断言只有这些原因。

- `local_wake.py` + `wake_phonetics.py`：以麦克风采集时间作为唯一双唤醒判定；单词 KWS、双词 KWS 与 SenseVoice 同音后备汇入同一状态机。双词命中直接发出 `double`，两次单词命中间隔不超过 3 秒也发出 `double`。同一段语音的单词 KWS/ASR 命中尽量去重。根据模型词表添加可用声调变体，后备拼音不区分声调；KWS 默认阈值 0.16，待机能量阈值 0.0025。语音环境/口音仍影响识别率，不能承诺任意同音写法或录音均被正确识别。
- `main.py`：GUI 收到 `double` 即进入语音会话，不再次要求点击或重复计算 3 秒。若录音线程尚未退出，则保留请求并显示「我在！」，持续尝试无阻塞交接，避免两个线程抢占默认麦克风。会话启动即显示招呼气泡，实际配音由离线 TTS 播放；模型首次加载时文字可能早于语音。
- 双唤醒优先于举牌、睡眠等待机动作；暂停举牌但不确认任务文件，语音会话结束后恢复尚未确认的任务。V2.6.7 已改为交谈中保持原键鼠跟随状态，打字、鼠标舌头、语音回复和字幕各自运行；仅举牌占用手部动作时暂时让位。文字聊天/设置窗口打开时不另起麦克风会话。
- 语音轮流进行，避免扬声器输出被当作新唤醒，默认 20 秒无语音退出、会话目标上限 180 秒。不是可随时打断的全双工系统。
- 右键「语音唤醒状态 / 麦克风检查」新增识别来源、同音后备状态、识别诊断、交接状态。对话能量阈值默认降到 0.004，可在本地 AI 设置调整；唤醒阈值在 `config.json` 的 `local_wake` 下，退出应用后修改再启动。

## 3. 交接地图与后续验收

| 文件/目录 | 职责 |
| --- | --- |
| `main.py`, `monitor.py`, `config.json` | Qt 桌面界面、键鼠事件、状态协调及可调参数 |
| `animation_rig.py`, `hand_animation.py`, `idle_animation.py`, `sign_animation.py` | 身体/手指/舌头/尾巴与待机、举牌动作 |
| `local_wake.py`, `wake_phonetics.py`, `wake_keywords/` | 待机音频、关键词与同音双唤醒；运行时关键词从模型词表生成 |
| `local_ai.py`, `local_dialog.py`, `quick_reply.py`, `daily_lookup.py`, `web_lookup.py`, `language_policy.py`, `voice_style.py` | 本地 ASR、TTS、Ollama、设置、快速回复和查询 |
| `caption_window.py`, `caption_animation.py`, `playback_sync.py`, `speech_mouth.py` | 漫画字幕、音频播放同步、嘴型 |
| `task_notify.py`, `NOTIFY_TASK_COMPLETED.*` | 任务完成通知队列与外部脚本入口 |
| `launch.py`, `local_setup.py`, `requirements.txt` | 启动、依赖安装、模型下载与旧模型复用 |
| `assets/`, `reference/` | 原角色素材、确认原图和动画帧，修改前必须备份并获得视觉确认 |
| `_test_*.py`, `test_wake_microphone.py` | 离线回归测试及实际麦克风诊断 |

后续 AI 开发原则：先读 README 和 `TEST_RESULTS_V269.txt`（旧版记录也保留），对照真实运行目录与配置，修复时尽量限定改动范围，新增回归测试，再发布独立版本 ZIP。不得将模拟测试等同于真实设备测试，不要替换已确认的角色素材、添加付费 API 或擅自取消键鼠同步。保留 Windows/Mac 两套启动脚本以及本地模型复用。

**实际电脑验收顺序（建议）：** 启动新版，右键确认版本 V2.6.9 和「监听中」；单喊一次只显示问号，等 4 秒应返回待机；连喊两次应无点击进入语音并出现漫画框、配音；分开两声（间隔 1–2 秒）同样成功；尝试不同口音/速度。再问「现在几点」「你叫什么名字」「给我讲个小故事」，核对多轮回答、字幕、嘴型、对话中键鼠持续跟随。随机待机和任务举牌期间重复双唤醒，确认任务牌交谈后恢复且点击才确认。若失败，先退出桌宠，在 `.venv` 中运行 `test_wake_microphone.py`，记录最大音量、来源、后备状态和具体报错。Windows 可在项目目录运行 `.venv\Scripts\python.exe test_wake_microphone.py`；Mac 运行 `.venv/bin/python test_wake_microphone.py`。实际麦克风、TTS 声音、Windows/macOS 图形界面及模型推理速度仍待实机验收。

---

## 4. 安装及既有功能说明

前版依据用户提供的 Windows 实测反馈，将 PySide6 固定为 6.12.0、sherpa-onnx 固定为 2.0.3，避免依赖自动升级造成不可复现的环境。保留完整模型下载修复（超时、重试、进度及手动下载备用入口）。建议解压到新目录，不覆盖已可运行的旧目录；新目录会建立独立的 .venv，并下载缺少的语音模型。Ollama 已下载的聊天模型由 Ollama 管理，无需重复下载。截图中的实测结果来自用户的本地环境，并非本包在 Windows/macOS 上的独立验证。

不需要 MOSS、任何 API Key、账号、订阅或按量付费。首次安装下载软件与模型后，阿蜥的语音唤醒、语音识别、文字生成和语音合成均在本机完成。自由对话仅向本机 127.0.0.1:11434 发送文字，不使用云端 AI 备用接口；麦克风音频不保存到文件。V2.6.7 的显式及部分自动网页搜索、天气、新闻和百科查询会发送城市/关键词到相应第三方服务，可在本地 AI 设置关闭。Ollama 为独立第三方运行时，若要严格验证断网，请在安装完成后断开网络测试。

## 从旧版升级（出现 MOSS 402 时尤其重要）

先从旧版右键菜单退出全部阿蜥；如旧版仍存在，请在任务管理器或活动监视器中确认并关闭对应阿蜥进程，不要结束无关 Python 程序。将本版解压到独立新目录 `axi_v269`，不要覆盖旧版，也不要沿用旧快捷方式。右键菜单第一组语音选项上方必须显示“阿蜥 V2.6.9 · 本地 AI”。语音状态窗口会显示实际运行目录。若仍有 MOSS 402 提示，说明需要检查实际运行的是哪个版本。

## 首次安装（Windows / macOS）

1. 将压缩包完整解压到自己有写入权限的文件夹。不要直接在压缩包内运行。退出旧版阿蜥。
2. 安装 64 位 Python 3.11：<https://www.python.org/downloads/>。Windows 安装时可勾选 Add Python to PATH；Mac 选择与处理器匹配的 Python，若 HTTPS 证书出错，运行 Python 文件夹中的 Install Certificates.command。
3. 免费安装并打开 Ollama：<https://ollama.com/download>。不必注册或登录。若有云端功能开关，可关闭云端功能。Windows 若 Ollama 没有启动，请在开始菜单打开；Mac 请先打开 Applications 中的 Ollama。
4. Windows 双击 `START_AXI_2617_WINDOWS.bat`；Mac 双击 `START_AXI_2617_MAC.command`。首次运行会建立独立 `.venv`、安装依赖、从上游下载本地模型并启动桌宠。须联网且有足够磁盘空间。安装期间请不要关闭启动终端；Windows 桌宠出现后控制台会自动关闭（由 pythonw 无黑框运行）。
5. Mac 若 Finder 无法执行 `.command`，打开终端，输入 `chmod +x `（末尾空格），将 `START_AXI_2617_MAC.command` 拖入终端，按回车；再双击，或直接在终端输入 `bash ` 后拖入该文件并回车。没有签名/公证的 .app 安装包，本版不会要求你禁用 Gatekeeper。
6. 允许麦克风权限。Windows：设置 → 隐私和安全性 → 麦克风 → 允许桌面应用访问麦克风。Mac：系统设置 → 隐私与安全性 → 麦克风，为终端/Python（按系统实际显示）授权后重新启动。Mac 外接麦克风/蓝牙耳机可在系统声音中设为默认输入输出。

以后只需启动 Ollama（如果没有自动运行）和对应的启动脚本；已安装的依赖和模型不会重复下载。若初始化失败，终端会显示具体错误，新版不会假装已经就绪。修复后重启启动脚本。

## 使用

- 默认启动离线麦克风监听。第一次叫“阿西”，只显示“？”。3 秒内再叫一次，或直接连续叫“阿西阿西”，进入本地语音对话。等待阿蜥的招呼后再说话。停顿后自动判断一句话结束。语音采用轮流说话，播放期间停止录音，避免自我唤醒；不能像 MOSS 一样随时语音插话。
- 右键 → 立即语音对话，不需唤醒词。双击头部也可开始。对话中点击头部停止，或说“结束对话”“再见”。模型正在推理时可能需要等当前调用返回，停止后不会播放新回复。
- 默认 20 秒无语音结束，单次会话约 3 分钟上限（当前推理/语音可能延长），随后恢复唤醒。右键可关闭自动麦克风监听；关闭时也会请求停止当前语音会话。手动语音按钮仍可明确启动麦克风。
- 右键 → 语音唤醒状态 / 麦克风检查，可见模型、输入设备、音量和最近识别结果。右键 → 本地 AI 对话 / 设置，可文字聊天、选择模型、调节录音灵敏度。若背景噪声大，可适度调高录音阈值；声音太轻可调低。模型选择需重启启动脚本下载。

**语音辨识不清楚怎么办（V2.6.17 增强）：**
- 右键 → 设置 → 语音辨识精度 → 勾选「高精度」使用非量化 SenseVoice（约 900MB，中文错字率明显低于 int8）；取消勾选则用快速 int8（省约 700MB 内存）。下次对话生效，子选单「目前使用哪个模型？」可确认。
- 首次启用高精度时，下次启动会自动下载该模型（约 900MB）；若下载失败会自动退回既有 int8，不影响使用。想跳过下载可在启动器加 `--no-fp32-asr`。
- 本版同时改善录音前处理：80Hz 高通去除直流/空调低频噪声、峰值归一化（小声说话也能辨识）、首尾静音裁剪、以噪声中位数过滤单次键盘/咳嗽声。若仍不清楚，请靠近麦克风、降低环境噪音，并在「语音唤醒状态」查看本次最大音量是否偏低（低于 5% 建议调低阈值或提高系统麦克风音量）。
- Windows 默认恢复全局键鼠跟随（舌头控鼠、双手打字）；右键可以关闭。按键字符气泡默认关闭，可在右键菜单独立开启；输入仅用于本地动画，不传给 AI 或网络，也不记录键入文本。Mac 默认关闭键鼠跟随，授权后可开启。Mac 若要使用全局键鼠跟随，请按系统提示在“辅助功能/输入监控”授权终端或 Python。没有键鼠权限仍可待机、拖动和聊天；不需要为了语音开启这项权限。全局键盘动画可能显示输入字符，在输入密码时建议关闭。
- 桌宠素材、人设、眨眼、闲置、手臂动画、字幕和嘴型沿用原版；声线改为离线 MeloTTS 中英双语模型，尚未复刻 MOSS 原声。较慢电脑可能需要等待数秒甚至更久才能回答。1.5B 模型仍可能犯错，不保证专业知识准确。

## 兼容性目标（未实机验收）

| 项目 | 目标 |
| --- | --- |
| Windows | 64 位 Windows 10 22H2 或 Windows 11（x64） |
| Mac | macOS 14 Sonoma 或更新；Apple M 系列 / Intel x86_64 |
| 显卡 | CPU 推理，无需独显；集显也可尝试 |
| 内存 | 建议至少 8 GB；4 GB 不保证流畅，未测量实际峰值 |
| 磁盘 | 建议预留 10 GB，含 Ollama、Python 依赖、下载解压临时空间 |
| 默认模型 | Qwen2.5 1.5B 量化，Ollama 下载约 986 MB |
| 轻量模型 | Qwen2.5 0.5B 量化，约 398 MB，可在设置选择 |

语音模型另行下载，不包含在本 ZIP。总下载量依赖系统与已安装组件；不是 398 MB 就能安装全部软件。默认限制上下文 1024、回复 64 token、CPU 线程最多 4，图形动画每秒约 20 帧目标。语音模型会在会话之间保留缓存以减少重复加载（相应增加待机内存）；Ollama 模型闲置约 2 分钟后卸载。实际内存、速度和续航需要 Windows 与 Mac 的实机测量。

## 来源与发布注意事项

- Ollama：https://ollama.com/ （安装器、运行时，模型在本地下载）
- Qwen2.5：https://ollama.com/library/qwen2.5 （0.5B / 1.5B）
- Sherpa-ONNX：https://github.com/k2-fsa/sherpa-onnx （唤醒、SenseVoice int8 与 MeloTTS 模型）
- MeloTTS：https://github.com/myshell-ai/MeloTTS （语音源模型）
- SenseVoice：https://github.com/FunAudioLLM/SenseVoice

本包不重新分发第三方模型或 Ollama/Python 二进制，只在首次启动时下载。模型及依赖许可仍各自适用；公开或商业发布前请审查各上游许可证、语音数据使用条件，以及原角色、二维码和图片素材的授权。此版为跨平台源码启动测试包，不是已签名的 EXE/MSI 或 DMG/APP 成品，未在真实 Windows/macOS 机器上验证。建议先用一台普通 Windows 集显电脑和一台 Mac 进行断网语音测试，再对外发布。

## 诊断/测试

启动终端保留错误信息。可在对应虚拟环境中运行 `python test_wake_microphone.py` 单独诊断麦克风与唤醒。`_test_local_ai.py` 为本地接口和会话模拟测试，不需要真实模型或录音；其他 `_test_*.py` 为原有动画/互动回归测试。本版测试结果见 `TEST_RESULTS_V269.txt`，旧版记录另存。

## V2.6.4 快速回复与任务牌

常用简单问候、赞美、名字、饥饿、陪伴等短句使用本地规则回复，不调用 Ollama；其他自由聊天仍使用 Qwen。降低唤醒阈值 0.22→0.18、对话音量门槛 0.012→0.006，缩短句尾等待，延长等待说话时间；可能增加误唤醒，需实机调整。短语音缓存，首次模型加载仍需时间。

任务完成时沿用原 QR 牌的动作和边框，仅将 QR 区改为“任務已完成！”。右键选择“测试：任务已完成（点击阿蜥收牌）”，牌子持续显示，左键点击收牌。默认取消随机闲置扫码举牌，原键盘手动触发保留。V2.6.6 中双唤醒或菜单立即对话可临时中断任务牌；未确认任务在对话结束后重新显示。聊天中收到任务也会排队。未确认任务记录在本地 task_notifications，重启后仍可显示。

WorkBuddy 接入尚未实测：如所用版本支持完成事件执行本地脚本，可配置其任务完成事件调用本包的 NOTIFY_TASK_COMPLETED.bat（Windows）或 NOTIFY_TASK_COMPLETED.command（Mac）；或运行 Python 3.11 task_notify.py completed。脚本仅写入本地完成标记，不读取工作内容、不联网、不拦截系统通知。实际 Hook 配置及关闭原弹窗须按 WorkBuddy 版本核实。

新安装器会尝试从同一或相邻阿蜥目录复制已完整安装的 V2.6.0–2.6.5 语音模型，不修改旧目录；找不到时才下载。新目录仍需独立 Python 依赖，pip 可使用系统缓存。

## V2.6.4 修复说明

- Windows 默认恢复键鼠动画；旧版语音交谈期间曾临时收舌收手，V2.6.7 已取消这一限制；任务举牌期间优先保留牌子。Mac 键鼠需系统授权。
- 字幕按实际合成的每句播放，不再只截取最后一句；音频输出时钟驱动字幕和嘴型，结束或取消时清理。嘴型幅度提升；音频包络归一化，渲染目标 33 ms，字幕布局降低重复抓图开销。
- 自由聊天默认 1.5B，第一次需额外下载（旧 0.5B 不删除）。若想先用 0.5B，在首次启动前可选 `START_AXI_2617_LIGHT_WINDOWS.bat` / `START_AXI_2617_LIGHT_MAC.command`，之后可在设置切换。新旧模型都免费，普通 CPU 可运行但速度取决于配置。
- 缩短角色提示，降低随机性；基础句仍直接回答。右键语音状态可查看最近识别结果（仅内存）。
- 保持原素材、任务牌、自动语音监听和双次唤醒。所有测试为离线模拟或素材回归，不等于实机验证；需要在 Windows/Mac 实测麦克风、扬声器、嘴型和键鼠权限。

## V2.6.5 新功能与验证范围

- 两次呼叫：第一声显示问号；3 秒内第二声进入对话，连续双喊也可直接触发。单/双关键词流独立，双词流不会被单次命中重置；音频时间用于三秒计时。新增短语音本地 SenseVoice 后备识别和拼音归一化，接受阿西、阿蜥、阿希、阿溪、阿C、AXI 等同音转写；同一语音不能因两个识别器都识别到而重复计数。拼音后备容许声调差异，可能增加误触发。较弱麦克风、口音、背景音、较慢 CPU 仍可能导致漏识别，需实测。待机短语音可能触发额外本地识别运算，不计云端 token，不保存录音。
- 时间与日期直接读取系统时钟，不依赖 Ollama 或网络。例：“現在幾點？”、“今天星期幾？”
- 天气：Open-Meteo（https://open-meteo.com/），例：“芝加哥今天天氣”、“台北明天天氣”。不自动定位；未填城市时询问，或在右键 → 本地 AI 对话 / 设置填写默认城市。重名城市默认第一个地理搜索结果，回复会标明行政区/国家。
- 新闻：Google News RSS（https://news.google.com/），默认繁体中文台湾版，例：“今天有什麼新聞”、“查一下科技新聞”。朗读最多三条媒体标题和来源、日期；非全文摘要或独立事实查证。RSS 可能随地区、网络和服务变化而不可用。
- 百科：中文维基百科 MediaWiki 查询（https://zh.wikipedia.org/），例：“搜尋一下變色龍”、“上網查台灣歷史”。最多两条百科摘要，不是全网通用搜索。
- 网络查询默认启用，仅在匹配相应提问时调用；在本地 AI 设置可以关闭，不影响本地聊天、日期时间。发送查询文字/城市和普通 HTTPS 网络元数据（如 IP），不会上传录音、聊天历史或 API Key。网络失败明确告知，不让语言模型编造实时资料。
- 公共服务无 AI Token 计费，但存在限额、条款和可用性限制；Open-Meteo 免费接口限非商业用途，商业发布需确认授权或更换合规服务。
- 保留原动画资产、Windows/Mac 启动流程。此包不是已签名安装程序；首次仍需 Python、Ollama 和下载语音模型。测试以模拟接口为主，不代表真实麦克风或第三方服务已连通。
