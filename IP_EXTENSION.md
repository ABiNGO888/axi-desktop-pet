# 角色 IP 扩展接口（V2.6.12）

当前内置阿蜥 `axi` 与第二 IP 龍寶 `loonbao` 已注册；本版预留可信代码注册接口，不提供未经确认的新角色画面或下载包代码自动执行。`loonbao` 的素材位于 `assets/ips/loonbao/`（v14，素材与行为见下），渲染器位于 `loonbao_ip.py`（打字/抱头采用统一肩锚点＋共享圆曲度 `BoneArmTemplate`，机制在共享 `animation_rig.py`；吹口哨为 3 字嘴）；换班选择通过 `config.json` 的 `character_ip` 记忆。

## 接入方法（开发者）

1. 新角色使用独立的素材目录，例如 `assets/ips/<id>/`。不得覆盖原阿蜥的素材及锚点。建议单独维护素材清单、版本及授权。
2. 实现 `render_<id>(pet, painter, stage='all')`：在 Qt 逻辑窗口坐标绘制角色场景（透明背景），支持 `stage='all' | 'back' | 'front'` 三段合成（`back`=身体/尾/眼/举牌；`front`=手臂/音符等前景；键鼠道具由窗口在 `stage='all'` 或换班时统一绘制）。使用 `pet.current`、`pet._typing_active`、`pet._mouse_active`、`pet.frame_data`、`pet.sign_state`、`pet._task_text`、`pet.idle_action`、`pet.x()/y()` 等现有状态。绘制器不可阻塞、执行 I/O 或改变监控/AI 状态，不自行绘制全局键字符气泡；全局气泡由主窗口最后绘制。必须以新 IP 专用锚点实现键鼠接触、待机、语音口型、任务举牌和删除动作（阿蜥的删除动作道具可复用 `delete_visual.draw`，但腕部锚点需适配）。
   - **统一休息姿势骨骼契约（所有 IP 共用）**：新 IP 的 `meta.json` 必须新增 `skeleton` 区块（`source:"rest_pose"`, `arms.{left,right}.{shoulder,rest_tip}`, `head_sides.{left,right}`, `spine.{waist_y,upper_rigid_y,hips_fixed_y}`），`shoulder` 取平常不做动作时原始手臂顶端的关节中心，`rest_tip` 取该姿态指尖；动画里禁止再各自写肩点或目标点，一律调用共享 `animation_rig.skeleton_arm(meta, side)`、`skeleton_head_sides(meta)`、`skeleton_spine(meta, ...)`。`meta.anchors.arm_*_pivot` 与 `meta.arms.*.shoulder/rest_tip` 必须和 `meta.skeleton` 同一组值；举牌、打字、滑鼠、抱头都从骨架读取，肩膀相对躯干固定不漂移，头保持刚体只随身体整体变换。
   - **圆曲度骨骼模板引擎（所有 IP 共用，`animation_rig.BoneArmTemplate`）**：凡是要做带曲度又不变形的手臂动作（打字、抱头、伸臂），统一用共享 `BoneArmTemplate(rgba, wrist_row, wrist_center, style)`：固定肩锚点 S 读 `meta.skeleton`，S→肘锚 E→腕锚 W 用两段三次 Bézier 组成 C1 连续圆曲线（曲率有界、无明显角度关节），腕点 W 由手掌刚性反解（手掌固定 `hand_scale` 不放大不缩小，袖条法线等宽采样只变长不变粗），指尖精确落目标。打字用 `BONE_ARM_STYLE`（`hand_scale=0.88`），抱头用 `HUG_ARM_STYLE`＋`hug_bone_params`（`hand_scale=0.80`，终点落 `head_sides`）；肩根融合统一用 `hide_limb_root_in_mask` 或 `merge_root_behind_torso`。各 IP 只提供 `meta.skeleton` 与原画裁片，不在 IP 文件另写骨骼算法。
3. 由审核过的应用代码在 `PetWindow` 初始化后调用 `win.register_character('your_ip', '角色名', render_your_ip)`。注册 ID 不得重复；不会自动加载任意外部 Python。右键「角色 IP / 換班」会列出已注册项目。
4. `ShiftChange` 等待当前举牌、对话、拖拽及删除动作空闲后执行 1.1 秒换班：**阿蜥从右边滑出、龍寶从左边滑入**；反向切换为龍寶从左滑出、阿蜥从右滑入。换班时键盘和鼠标道具固定在窗口原位、不随角色移动；角色分「身体后层 → 固定键鼠道具 → 手臂前景」三段合成。使用透明缓冲区，保持原监听、按键通道和任务邮箱。换班只改变渲染器，不重新初始化桌宠。
   - **待制作关键帧（已记录，后续绘制）**：两人交班时在舞台中央**击掌**——阿蜥从右侧离场、龍寶从左侧进场，走到中间抬手击掌，再各自就位/退场；现有滑出滑入为占位时间轴，后续替换为逐帧关键帧动画，键盘鼠标仍保持固定。
5. 发布新 IP 前必须逐项验证：缩放、拖动、左右手、键泡、控鼠、语音、舉牌边界、删除、进出动画、不同操作系统/分辨率；与阿蜥来回切换时原状态不丢失。不可把单张替代图片称作完整角色支持。已注册的 `loonbao` 即按此结构接入（身体/尾巴/三段手臂/独立脸颊弧线/多表情眼嘴分层，可在托盘「角色 IP / 換班」与阿蜥来回切换）。

## 龍寶 `loonbao` 当前实现说明（统一 `meta.skeleton` 固定肩＋共享圆曲度 `BoneArmTemplate`，吹口哨 3 字嘴）

- **吹口哨嘴（v15 补充，跨 IP 共用「3」字嘴）**：所有 IP 的吹口哨嘴型统一用圆角手写「3」墨线（`animation_rig.WHISTLE_MOUTH_STYLE`＋`animation_rig.whistle_three_points(cx, cy, scale)`，Catmull-Rom C1 平滑曲线，无折角、两端圆帽）。新 IP 若做吹口哨素材，调用该共享函数在本 IP 的嘴心 `(cx, cy)` 生成笔画再栅格化即可（描边粗细与墨色直接用 `WHISTLE_MOUTH_STYLE` 默认值或与各 IP 主墨线一致）；`mouth_whistle.png` 弧腹内部保持透明，不画椭圆填充盖脸。

- **打字手臂（圆曲度 `BoneArmTemplate`，跨 IP 共用 `animation_rig.py`）**：`_draw_rig_arm` 的 `mode=='type'` 直接用共享 `BoneArmTemplate.render(S_src, K_src, side, press=...)`：
  - 固定肩 `S_src` 取 `rig.skeleton_arm(meta, side)['shoulder']`；目标键 `target` 经绕腰刚性逆变换 `_win_to_local(xf_arm, target)` 得到局部 `K_src`，画笔端 `_apply_waist_rigid` 正变换画回，倾身任意角度下屏幕指尖横向偏差 0.000px。
  - 中心线为固定肩 S → 圆肘 E（`elbow_offset`／`BONE_ARM_STYLE` 给定平滑外下偏移）→ 腕 W 的两段三次 Bézier C1 连续曲线，`palm_max_tilt_deg` 限制手腕倾角，手指方向朝下对准键帽，无明显角度关节；`press` 仅产生沿手指方向的压键下沉（`press_dip_src=8` 源像素 ≈ 窗口 1.32px）。
  - 袖管按曲线法线等宽截面（`sleeve_scale=0.88`）只变长不变粗；手掌裁片 `hy0=wr-16` 原图零修改（不删行、不重涂黑线），固定 `hand_scale=0.88` 刚性变换，手腕 `W_sleeve` 沿手掌方向延伸 `cuff_overlap_src=20` 重叠，`wrist_dir_blend=0.85` 让袖腕切线与手指方向顺滑对齐、手腕黑线不断裂。
  - 手部分工在 `main._update_hand_targets`：单键只激活一只手（`_visual_key` 把 PrintScreen/Delete 等映射 `Backspace`、F5 等回退 `KeyJ`）；鼠标激活且鼠标在左侧时锁定左手 `mode='mouse'`、右手跨全键盘。旧 `poses_type` 120 张节点 PNG 仅保留兼容旧测试，运行时已不引用。
  - 头晕抱头 `_draw_dizzy_arms` 同样调用 `BoneArmTemplate.render` 配 `hug_bone_params(u)`（指尖目标由休息指尖连续过渡到 `meta.skeleton.head_sides`），手掌朝内抱头两侧，肩根用 `merge_root_behind_torso` 深度融合不脱肩。

## 龍寶 `loonbao` v14 实现说明

- **统一休息姿势骨骼（`meta.json` version 11）**：`meta.skeleton` 是唯一骨架来源——左右肩 `[591,946]`／`[948,946]`（休息手臂原图顶端中心）、`rest_tip [578,1231]`／`[965,1230]`、抱头头侧目标 `[482,594]`／`[1054,594]`、腰线 `1125`／上身刚体线 `1000`／臀部固定线 `1190`。`anchors.arm_*_pivot`、`arms.*.shoulder/rest_tip` 与运行时 `animation_rig.skeleton_arm/skeleton_head_sides/skeleton_spine` 全部同源；举牌、打字、滑鼠、抱头不再各自设肩点。
- **锁定官方原图特征（`meta.json` version 9）**：`expr/eyes_open.png` 由 `龙宝坐姿.png` 原像素直接抠出双眼（粗黑轮廓、外侧月牙眼白、向鼻侧偏移的蓝渐变虹膜、大深色椭圆瞳孔、内上大高光+外下小高光）；眼下那条横跨左右脸的长弧线是**脸颊层**，从原图提取为独立 `assets/ips/loonbao/cheek.png`（根目录层 `layers.cheek`），渲染顺序固定 `body→eyes→cheek→mouth→stars`，任何表情/闭眼/晕眩都保留且不遮眼。其余眼状态全部由原图 `eyes_open` 像素派生：生气/伤心/困惑/困倦/呆滞用斜切上眼睑保留原虹膜与高光，星星眼/晕眩眼保留原眼外轮廓只替换内部为眼白+星/漩涡，开心/眨眼/睡着用同粗细墨线弯弧；新增呆滞表情 `eyes_dazed`+`mouth_daze`。嘴巴共 15 个 `mouth_*`（neutral/talk_a/b/c/laugh/surprise/cheer/pout 咬牙/sad/confused/wink_tongue/sleepy/sleep_drool/daze/dizzy），睡眠口水只在右嘴角画一滴。另有 16 帧晕眩漩涡眼 `dizzy_eyes_f00..15` + 16 帧头顶星星 `stars_f00..15`。
- **素材分层**：`body.png`（无手无尾干净身体，已清地面阴影残条及右臀旁残影虚线）；`tail.png`（原图完整尾巴，含两个白色背刺与粗黑描边）；`arm_left.png`/`arm_right.png`（原画完整手臂）；`arm_{left,right}_sleeve.png`（原画袖管）+ `arm_{left,right}_hand.png`（原画完整四指手：前方三指+侧拇指，原像素不拉伸）；旧 `arm_*_mouse`/`arm_*_type` 与 `eye_base_*/iris_*/eyelid_*` 保留兼容。
- **头刚体、臀固定、不上下飘**：`_warp_body_image` 从 `meta.skeleton.spine`（经 `rig.skeleton_spine()`；预设腰线 1125、上身刚体线 1000、臀部固定线 1190）取值，臀部以下完全固定、上身含整个头只做刚体旋转，绝不拉扯/蒙皮。摸鼠时仅上身绕腰微微向左倾 `_MOUSE_LEAN_DEG=12°`，臀部与脚不动；`animation.float_enabled=false, breath_enabled=false`。
- **摸滑鼠（手压滑鼠 + 滑鼠跟随真实光标）**：`main._update_mouse_prop` 当 `cur_ip=='loonbao'` 且 `_mouse_active`（含滑鼠移动同时打字）时，滑鼠走与阿蜥相同的光标映射/缓动/边缘夹紧逻辑，但使用较窄的 `props.mouse.loonbao_area`（left .105 / right .195 / top .878 / bottom .928，避免手臂追太远被拉长）与 `loonbao_follow_ease=.30`；空闲/未摸鼠时回固定位 `props.mouse`。`_draw_mouse_arm` 用共享 `rig.keyframe_bone_limb` 直骨（固定休息肩根、袖子等宽只伸长、手掌 0.80 不放大、肩根用共享遮罩融入躯干）：目标触点 `_MOUSE_TOUCH_UV=(0.29,0.30)`（滑鼠左键按键面正中心，避开 v≥0.48 滚轮；右滑鼠镜像），并精确匹配 `main.py` 绘制原点（`mw//2`）与按键按下 +2px 位移；`_MOUSE_HAND_OUT_DEG=24` 在身体左倾 12° 的局部坐标中补偿后，窗口空间手指方向约 -14.5°（向下微微朝外），指尖落左键偏差 <0.05px；`reach` 让进出摸鼠时外展角平滑过渡。原四指手掌保持刚性，不拉伸。
- **打键盘（当前圆曲度版）**：复用 `_update_hand_targets` 的 `_type_targets[side]` 与 `hand_press`，`_draw_rig_arm` 的打字分支走共享圆曲度 `BoneArmTemplate`（见上方当前说明），指尖精确落键且手掌不缩放；同一时刻只有一个按键手 active，另一手保持休息手臂（滑鼠锁定时另一手单手可跨按全套 60 键）。
- **头晕抱头**：与打字共用固定休息肩根 `meta.skeleton` 和共享圆曲度 `BoneArmTemplate`（配 `HUG_ARM_STYLE` 与 `hug_bone_params(u)`），手臂带曲度外绕到脑袋两侧，手掌朝内、掌心终点固定在头侧 `[482,594]`／`[1054,594]`（`head_sides`），手掌 `0.80` 不放大；肩根用共享 `merge_root_behind_torso` 融入躯干不脱肩、无横穿胸脸黑线；头保持刚体，躯干带整个头晃动两圈再恢复。
- **抱胸**：静态 `arms_crossed.png` 由批准参考图提取并贴合腰部，重建时把参考图的偏橙黄校正为身体同色（黄色亮部中位 253/204/81，身体 252/204/78），保留墨线、阴影与抗锯齿。
- **尾巴随机摆动并真正换边**：`_tail_state` 初始在原图右侧 `side=+1`；每 2.4–4.8s 有 88% 概率取反 `side_target`，`side_cur` 以 `rig.ease(2.6,dt)` 平滑经 0 收进身体后方再镜像到左髋，停稳后绕根枢轴做 ±~11° 随机摆动（`sway_deg 11`，打字/音乐增 25%）。镜像轴为身体中线 src x=762（不是 content bbox 中心），`tail_pivot [1042,1215]`；`recess_src_px 42` 让尾巴再收进臀后 42 源像素，只露尾尖。
- **三段渲染**：`render_loonbao(pet,p,stage)` 的 `back` 画任务牌→尾巴→身体（含脸颊线）→口水→表情眼/嘴/星星；窗口 `all` 时 `_draw_props(compensate_scale=False)` 画键鼠道具；`front` 画手臂（待机/打字/摸鼠）与音符/Z。换班时仍按原三段结构滑出滑入，键鼠只画一次。
