# 角色 IP 扩展接口（V2.6.12）

当前内置阿蜥 `axi` 与第二 IP 龍寶 `loonbao` 已注册；本版预留可信代码注册接口，不提供未经确认的新角色画面或下载包代码自动执行。`loonbao` 的素材位于 `assets/ips/loonbao/`（v9，素材与行为见下），渲染器位于 `loonbao_ip.py`；换班选择通过 `config.json` 的 `character_ip` 记忆。

## 接入方法（开发者）

1. 新角色使用独立的素材目录，例如 `assets/ips/<id>/`。不得覆盖原阿蜥的素材及锚点。建议单独维护素材清单、版本及授权。
2. 实现 `render_<id>(pet, painter, stage='all')`：在 Qt 逻辑窗口坐标绘制角色场景（透明背景），支持 `stage='all' | 'back' | 'front'` 三段合成（`back`=身体/尾/眼/举牌；`front`=手臂/音符等前景；键鼠道具由窗口在 `stage='all'` 或换班时统一绘制）。使用 `pet.current`、`pet._typing_active`、`pet._mouse_active`、`pet.frame_data`、`pet.sign_state`、`pet._task_text`、`pet.idle_action`、`pet.x()/y()` 等现有状态。绘制器不可阻塞、执行 I/O 或改变监控/AI 状态，不自行绘制全局键字符气泡；全局气泡由主窗口最后绘制。必须以新 IP 专用锚点实现键鼠接触、待机、语音口型、任务举牌和删除动作（阿蜥的删除动作道具可复用 `delete_visual.draw`，但腕部锚点需适配）。
3. 由审核过的应用代码在 `PetWindow` 初始化后调用 `win.register_character('your_ip', '角色名', render_your_ip)`。注册 ID 不得重复；不会自动加载任意外部 Python。右键「角色 IP / 換班」会列出已注册项目。
4. `ShiftChange` 等待当前举牌、对话、拖拽及删除动作空闲后执行 1.1 秒换班：**阿蜥从右边滑出、龍寶从左边滑入**；反向切换为龍寶从左滑出、阿蜥从右滑入。换班时键盘和鼠标道具固定在窗口原位、不随角色移动；角色分「身体后层 → 固定键鼠道具 → 手臂前景」三段合成。使用透明缓冲区，保持原监听、按键通道和任务邮箱。换班只改变渲染器，不重新初始化桌宠。
   - **待制作关键帧（已记录，后续绘制）**：两人交班时在舞台中央**击掌**——阿蜥从右侧离场、龍寶从左侧进场，走到中间抬手击掌，再各自就位/退场；现有滑出滑入为占位时间轴，后续替换为逐帧关键帧动画，键盘鼠标仍保持固定。
5. 发布新 IP 前必须逐项验证：缩放、拖动、左右手、键泡、控鼠、语音、舉牌边界、删除、进出动画、不同操作系统/分辨率；与阿蜥来回切换时原状态不丢失。不可把单张替代图片称作完整角色支持。已注册的 `loonbao` 即按此结构接入（身体/尾巴/三段手臂/独立脸颊弧线/多表情眼嘴分层，可在托盘「角色 IP / 換班」与阿蜥来回切换）。

## 龍寶 `loonbao` v9 实现说明

- **锁定官方原图特征（`meta.json` version 9）**：`expr/eyes_open.png` 由 `龙宝坐姿.png` 原像素直接抠出双眼（粗黑轮廓、外侧月牙眼白、向鼻侧偏移的蓝渐变虹膜、大深色椭圆瞳孔、内上大高光+外下小高光）；眼下那条横跨左右脸的长弧线是**脸颊层**，从原图提取为独立 `assets/ips/loonbao/cheek.png`（根目录层 `layers.cheek`），渲染顺序固定 `body→eyes→cheek→mouth→stars`，任何表情/闭眼/晕眩都保留且不遮眼。其余眼状态全部由原图 `eyes_open` 像素派生：生气/伤心/困惑/困倦/呆滞用斜切上眼睑保留原虹膜与高光，星星眼/晕眩眼保留原眼外轮廓只替换内部为眼白+星/漩涡，开心/眨眼/睡着用同粗细墨线弯弧；新增呆滞表情 `eyes_dazed`+`mouth_daze`。嘴巴共 15 个 `mouth_*`（neutral/talk_a/b/c/laugh/surprise/cheer/pout 咬牙/sad/confused/wink_tongue/sleepy/sleep_drool/daze/dizzy），睡眠口水只在右嘴角画一滴。另有 16 帧晕眩漩涡眼 `dizzy_eyes_f00..15` + 16 帧头顶星星 `stars_f00..15`。
- **素材分层**：`body.png`（无手无尾干净身体，已清地面阴影残条及右臀旁残影虚线）；`tail.png`（原图完整尾巴，含两个白色背刺与粗黑描边）；`arm_left.png`/`arm_right.png`（原画完整手臂）；`arm_{left,right}_sleeve.png`（原画袖管）+ `arm_{left,right}_hand.png`（原画完整四指手：前方三指+侧拇指，原像素不拉伸）；旧 `arm_*_mouse`/`arm_*_type` 与 `eye_base_*/iris_*/eyelid_*` 保留兼容。
- **头刚体、臀固定、不上下飘**：`_warp_body_image` 以 `_WAIST_SRC_Y=1125` 为腰线、`_HIPS_FIXED_SRC_Y=1190` 以下完全固定；`_UPPER_RIGID_SRC_Y=1000` 以上（含整个头）只做刚体旋转，绝不拉扯/蒙皮。摸鼠时仅上身绕腰微微向左倾 `_MOUSE_LEAN_DEG=12°`，臀部与脚不动；`animation.float_enabled=false, breath_enabled=false`。
- **摸滑鼠（手压滑鼠 + 滑鼠跟随真实光标）**：`main._update_mouse_prop` 当 `cur_ip=='loonbao'` 且 `_mouse_active and not _typing_active` 时，滑鼠走与阿蜥相同的光标映射/缓动/边缘夹紧逻辑，但使用较窄的 `props.mouse.loonbao_area`（left .105 / right .195 / top .878 / bottom .928，避免手臂追太远被拉长）与 `loonbao_follow_ease=.30`；空闲/打字时回固定位 `props.mouse`。`_draw_mouse_arm` 以鼠标中央按键区 UV `(0.44,0.66)` 换算的触点 `T=(mx-0.06*mw, my+0.16*mh)` 为中指尖目标，并将手腕弯角 `_MOUSE_WRIST_BEND_DEG` 设为 0，让三根前指水平横跨左键/滚轮/右键，而不是斜着挂到鼠标右缘：完整原画手只做刚体旋转（腕弯 `_MOUSE_WRIST_BEND_DEG=0°`，配合身体左倾让手掌平贴滑鼠顶面），袖子仅沿肩→腕缩放长度（clamp 0.45..2.55）画在手之上盖住腕部切缝；绝不拉伸手指或把整臂当软管。`_mouse_pose` 仍用 `_MOUSE_ENTER_KEYS/_MOUSE_EXIT_KEYS` 做 0.46s 进出过冲。
- **打键盘**：复用阿蜥 `_update_hand_targets` 的 `_type_targets[side]` 与 `hand_press`，`_draw_rig_arm` 走 `arm_*_type` 原画手型，逆腰部变换落点固定键帽。
- **尾巴随机摆动并真正换边**：`_tail_state` 初始在原图右侧 `side=+1`；每 2.4–4.8s 有 88% 概率取反 `side_target`，`side_cur` 以 `rig.ease(2.6,dt)` 平滑经 0 收进身体后方再镜像到左髋，停稳后绕根枢轴做 ±~11° 随机摆动（`sway_deg 11`，打字/音乐增 25%）。镜像轴为身体中线 src x=762（不是 content bbox 中心），`tail_pivot [1042,1215]`；`recess_src_px 42` 让尾巴再收进臀后 42 源像素，只露尾尖。
- **三段渲染**：`render_loonbao(pet,p,stage)` 的 `back` 画任务牌→尾巴→身体（含脸颊线）→口水→表情眼/嘴/星星；窗口 `all` 时 `_draw_props(compensate_scale=False)` 画键鼠道具；`front` 画手臂（待机/打字/摸鼠）与音符/Z。换班时仍按原三段结构滑出滑入，键鼠只画一次。
