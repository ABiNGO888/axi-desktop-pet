"""Consent-driven local setup; never edit undocumented WorkBuddy desktop files."""
import json, os, shutil, sys, tempfile, time, subprocess, tomllib, re
from pathlib import Path
import agent_guide as guide
import task_notify as notify

NAMES={'workbuddy':'WorkBuddy 桌面版','codebuddy':'WorkBuddy Code CLI','claude':'Claude Code','codex':'Codex','cursor':'Cursor','other':'其他 Agent'}

def locations(home=None):
    h=Path(home or Path.home())
    cb=Path(os.environ.get('CODEBUDDY_CONFIG_DIR',h/'.codebuddy'))
    candidates=(cb/'.mcp.json',cb/'mcp.json',h/'.codebuddy.json')
    cb_mcp=next((p for p in candidates if p.exists()),candidates[0])
    return {'codebuddy':(cb_mcp,cb/'CODEBUDDY.md'),
            'claude':(h/'.claude.json',h/'.claude'/'CLAUDE.md'),
            'cursor':(h/'.cursor'/'mcp.json',None),
            'codex':(Path(os.environ.get('CODEX_HOME',h/'.codex'))/'config.toml',Path(os.environ.get('CODEX_HOME',h/'.codex'))/'AGENTS.md')}

def detect(home=None):
    h=Path(home or Path.home()); loc=locations(h)
    apps=[h/'Applications'/'WorkBuddy.app',Path('/Applications/WorkBuddy.app'),h/'AppData/Local/Programs/WorkBuddy',h/'AppData/Local/WorkBuddy',h/'.workbuddy']
    return {k:(any(p.exists() for p in apps) if k=='workbuddy' else bool(k!='other' and (shutil.which(k if k!='codebuddy' else 'codebuddy') or loc[k][0].exists() or loc[k][0].parent!=h and loc[k][0].parent.is_dir()))) for k in NAMES}

def server(base=guide.BASE,python=None,key=None):
    return {'command':str(python or sys.executable),'args':[str(Path(base).resolve()/'agent_mcp.py')]+(['--agent',key] if key else [])}

def is_axi(value):
    return isinstance(value,dict) and isinstance(value.get('args'),list) and any(isinstance(x,str) and Path(x.replace('\\','/')).name=='agent_mcp.py' for x in value['args'])

def backup(path):
    if path.exists():
        p=path.with_name(path.name+'.axi-backup-'+str(time.time_ns()))
        shutil.copy2(path,p);return p

def atomic_write(path,text):
    path.parent.mkdir(parents=True,exist_ok=True)
    fd,name=tempfile.mkstemp(prefix='.axi-',dir=path.parent)
    try:
        with os.fdopen(fd,'w',encoding='utf-8',newline='') as f:f.write(text)
        if path.exists():shutil.copymode(path,name)
        os.replace(name,path)
    finally:
        if os.path.exists(name):os.unlink(name)

def merge_json(path,entry):
    path=Path(path);data=json.loads(path.read_text(encoding='utf-8-sig')) if path.exists() else {}
    if not isinstance(data,dict):raise ValueError('非 JSON 物件，請手動設定')
    servers=data.setdefault('mcpServers',{})
    if not isinstance(servers,dict):raise ValueError('mcpServers 格式不符')
    if 'axi' in servers and not is_axi(servers['axi']):raise ValueError('已有其他同名 axi 服務，不自動覆蓋')
    if all(servers.get('axi',{}).get(k)==v for k,v in entry.items()):return False
    servers['axi']={**servers.get('axi',{}),**entry};backup(path);atomic_write(path,json.dumps(data,ensure_ascii=False,indent=2)+'\n');return True

BEGIN='<!-- AXI-NOTIFY-BEGIN -->';END='<!-- AXI-NOTIFY-END -->'
def merge_rule(path,text):
    path=Path(path);old=path.read_text(encoding='utf-8') if path.exists() else ''
    block=BEGIN+'\n'+text+'\n'+END
    if BEGIN in old or END in old:
        if old.count(BEGIN)!=1 or old.count(END)!=1 or old.index(BEGIN)>old.index(END):raise ValueError('通知規則標記不完整，請手動修正')
        new=old[:old.index(BEGIN)]+block+old[old.index(END)+len(END):]
    else:new=old.rstrip()+'\n\n'+block+'\n'
    if new!=old:backup(path);atomic_write(path,new)

def repair_codex(path,entry):
    raw=path.read_text(encoding='utf-8');before=tomllib.loads(raw)
    old=before.get('mcp_servers',{}).get('axi')
    if not is_axi(old):raise ValueError('既有 axi 不是可辨識的阿蜥服務，不自動覆蓋')
    m=re.search(r'(?m)^\s*\[mcp_servers\.axi\]\s*(?:#.*)?$',raw)
    if not m:raise ValueError('Codex 非標準設定格式，請用進階教學修復')
    end=re.search(r'(?m)^\s*\[',raw[m.end():]);end=m.end()+end.start() if end else len(raw)
    block=raw[m.end():end]
    for key,value in entry.items():
        pattern=r'(?m)^([ \t]*'+key+r'[ \t]*=[ \t]*).*$'
        block,n=re.subn(pattern,lambda x:x[1]+json.dumps(value,ensure_ascii=False),block)
        if n!=1:raise ValueError('Codex 多行或非標準欄位，請用進階教學修復')
    new=raw[:m.end()]+block+raw[end:];expected=before;expected['mcp_servers']['axi'].update(entry)
    if tomllib.loads(new)!=expected:raise ValueError('修復會改動其他欄位，已停止')
    backup(path);atomic_write(path,new)

def install(key,home=None,base=guide.BASE,python=None):
    if key in ('workbuddy','other'):return '需要客戶端確認：已可複製本機配置與長期通知規則，不會修改未知設定檔。'
    path,rule=locations(home)[key];entry=server(base,python,key)
    if key=='codex':
        data=tomllib.loads(path.read_text(encoding='utf-8')) if path.exists() else {};old=data.get('mcp_servers',{}).get('axi')
        if not isinstance(old,dict) or any(old.get(k)!=v for k,v in entry.items()):
            if old is not None:repair_codex(path,entry)
            else:
                exe=shutil.which('codex')
                if not exe:raise ValueError('找不到 Codex CLI，請使用進階教學。')
                backup(path)
                subprocess.run([exe,'mcp','add','axi','--',entry['command'],*entry['args']],check=True,capture_output=True,timeout=20)
            actual=tomllib.loads(path.read_text(encoding='utf-8')).get('mcp_servers',{}).get('axi',{})
            if any(actual.get(k)!=v for k,v in entry.items()):raise ValueError('Codex 寫入位置未核對成功，請檢查客戶端配置')
    else:merge_json(path,entry)
    agent={'codebuddy':'workbuddy','claude':'claude','codex':'codex','cursor':'other'}[key]
    if rule:merge_rule(rule,guide.routine_prompt(agent))
    return '已配置 MCP'+('及使用者級長期規則' if rule else '；仍需在 Cursor 加入專案規則')+'。請重載 Agent 並完成真實任務驗證。'

def verification_prompt(key,record):
    return (f'請在 {record.get("name",NAMES[key])} 的全新會話中實際呼叫已配置的 MCP 工具 axi_verify，參數為 '+json.dumps({'token':record['token']})+'。這只是連線驗證，不是工作任務；不要使用 axi_notify、終端腳本或自行模擬回執。若找不到工具，請先確認 MCP 管理頁的 axi 已啟用，再建立新會話；仍找不到時請檢查配置中的 agent_mcp.py 路徑及 --agent '+key+'，重新載入 MCP 並建立新會話。收到 queued 後等阿蜥實際舉牌。')

def recovery_prompt(key):
    config_text=_wizard_config_text(key)
    return ('【阿蜥 MCP 工具找不到時的修復步驟】\n'
            '1. 打開 Agent 的 MCP 服務管理頁，找到 axi。確認服務已信任、已啟用，工具清單顯示 3/3。\n'
            '2. 若 MCP 頁面已顯示 3/3，但舊對話說找不到 axi_verify，通常是舊會話尚未載入新工具；關閉舊對話，直接建立全新會話。\n'
            '3. 若全新會話仍找不到，請檢查 axi 配置必須指向本機 agent_mcp.py，且帶有正確 Agent 參數。只修正 axi，不覆蓋其他 MCP。\n'
            '本機應有的配置如下（依 Agent 類型顯示 JSON 或 TOML）：\n'+config_text+'\n'
            '4. 儲存後在 MCP 管理頁重新載入/重啟 axi；關閉所有舊會話，再建立全新會話。\n'
            '5. 回到阿蜥五步驟精靈，確認第 2、3 步，再產生一組新的 15 分鐘驗證碼並貼到新會話。\n'
            '請勿使用終端腳本、axi_notify 或文字模擬代替；必須由 Agent 真正呼叫 axi_verify。')

def assistance(key):
    mapped={'codebuddy':'workbuddy','cursor':'other'}.get(key,key)
    text=guide.assistance_prompt(mapped)
    if key!=mapped:
        text=text.replace(guide.configuration(mapped),json.dumps({'mcpServers':{'axi':server(key=key)}},ensure_ascii=False,indent=2))
        text=text.replace(guide.AGENTS[mapped],NAMES[key])
    return text

def _wizard_record(parent,key):
    root=parent.cfg.setdefault('agent_setup',{}).setdefault('wizard',{})
    return root.setdefault(key,{})

def _wizard_save(parent):
    save=getattr(parent,'_save_agent_setup',None)
    if callable(save):save()

def wizard_ready(record):
    """Step 4 is unavailable until configuration, trust and a fresh session are confirmed."""
    return bool(record.get('configured') and record.get('trusted') and record.get('new_session'))

def _wizard_set(parent,key,**values):
    rec=_wizard_record(parent,key);rec.update(values);_wizard_save(parent);return rec

def _wizard_config_text(key):
    entry=server(key=key)
    if key=='codex':
        return '[mcp_servers.axi]\ncommand = '+json.dumps(entry['command'])+'\nargs = '+json.dumps(entry['args'],ensure_ascii=False)+'\n'
    return json.dumps({'mcpServers':{'axi':entry}},ensure_ascii=False,indent=2)

def show(parent,first=False):
    """Five-step, evidence-based MCP wizard. Manual steps are acknowledged explicitly;
    only an actual axi_verify call and a painted sign can complete steps 4 and 5.
    """
    from PySide6.QtWidgets import (QApplication,QDialog,QVBoxLayout,QHBoxLayout,QLabel,
        QPushButton,QPlainTextEdit,QMessageBox,QComboBox,QGroupBox,QScrollArea,QWidget,QProgressBar)
    from PySide6.QtCore import Qt,QTimer
    d=QDialog(parent);d.setWindowTitle('阿蜥｜首次連動' if first else '阿蜥｜AI Agent 五步驟連動');d.resize(740,700)
    v=QVBoxLayout(d);v.setSpacing(8)
    title=QLabel('跟著 1 → 5 完成連動。每一步都有明確操作；只有收到 Agent 真正的 MCP 回執並由阿蜥舉牌，才算成功。')
    title.setWordWrap(True);v.addWidget(title)
    progress_row=QHBoxLayout();v.addLayout(progress_row)
    progress_label=QLabel('目前完成 0 / 5 步');progress_row.addWidget(progress_label)
    progress=QProgressBar();progress.setRange(0,5);progress.setValue(0);progress.setTextVisible(False);progress.setMaximumHeight(10);progress_row.addWidget(progress,1)

    top=QHBoxLayout();v.addLayout(top);top.addWidget(QLabel('選擇 Agent：'))
    choice=QComboBox()
    for k,n in NAMES.items():choice.addItem(n,k)
    top.addWidget(choice,1)

    detected=detect()
    first_detected=next((k for k,x in detected.items() if x),'workbuddy')
    choice.setCurrentIndex(choice.findData(first_detected))
    detected_names='、'.join(NAMES[k] for k,x in detected.items() if x)
    detect_label=QLabel('本機偵測（只代表找到可能的安裝，不代表已連線）： '+(detected_names or '未偵測到，仍可手動選擇'))
    detect_label.setWordWrap(True);detect_label.setStyleSheet('color:#777;');v.addWidget(detect_label)
    scroll=QScrollArea();scroll.setWidgetResizable(True);scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    content=QWidget();steps_layout=QVBoxLayout(content);steps_layout.setContentsMargins(2,2,8,2);steps_layout.setSpacing(7)
    scroll.setWidget(content);v.addWidget(scroll,1)

    def step_box(number,heading,detail):
        box=QGroupBox();layout=QVBoxLayout(box);layout.setContentsMargins(10,8,10,8)
        row=QHBoxLayout();layout.addLayout(row)
        num=QLabel(number);num.setFixedWidth(28);num.setAlignment(Qt.AlignCenter);num.setStyleSheet('font-size:16px;font-weight:bold;border:1px solid #888;border-radius:14px;padding:3px;')
        row.addWidget(num)
        name=QLabel(heading);name.setStyleSheet('font-weight:bold;font-size:13px;');row.addWidget(name,1)
        mark=QLabel('○ 尚未完成');mark.setStyleSheet('color:#a87820;');row.addWidget(mark)
        desc=QLabel(detail);desc.setWordWrap(True);layout.addWidget(desc)
        steps_layout.addWidget(box)
        return box,mark,desc,layout

    _,m1,d1,l1=step_box('1','準備並加入 MCP 配置','阿蜥會依照目前安裝位置產生配置。WorkBuddy 桌面版需貼入 MCP 管理頁；支援本機配置檔的 Agent 由阿蜥自動寫入並備份。')
    config=QPlainTextEdit();config.setReadOnly(True);config.setMaximumHeight(92);config.setPlaceholderText('選擇 Agent 後，這裡會顯示本機專屬配置。');l1.addWidget(config)
    row1=QHBoxLayout();l1.addLayout(row1)
    prepare_btn=QPushButton('一鍵準備 / 修復配置');row1.addWidget(prepare_btn)
    copy_config_btn=QPushButton('複製 MCP 配置');row1.addWidget(copy_config_btn)
    confirm_config_btn=QPushButton('我已加入並儲存配置');row1.addWidget(confirm_config_btn)

    _,m2,d2,l2=step_box('2','在 Agent 裡信任並啟用 axi','WorkBuddy：開啟「MCP 服務管理」→ 找到 axi → 確認右側開關是綠色，並顯示「3/3 個工具已啟用」。這只代表 MCP 服務已啟用，還不代表目前對話已載入工具。其他 Agent 也請在 MCP 管理頁確認 axi 已信任、啟用。')
    trust_btn=QPushButton('我已看到 axi 綠色開關＋3/3 工具');l2.addWidget(trust_btn)

    _,m3,d3,l3=step_box('3','重新開啟一個全新的 Agent 會話（先關閉舊對話）','MCP 工具通常在會話開始時載入。請先結束/關閉舊對話，再按 Agent 的「新對話 / New Chat」建立一個全新會話。舊會話不會自動載入剛新增的 MCP 工具；即使 MCP 管理頁已顯示 3/3，舊對話仍可能找不到 axi_verify。')
    session_btn=QPushButton('我已關閉舊對話並建立新會話');l3.addWidget(session_btn)

    _,m4,d4,l4=step_box('4','讓 Agent 真正呼叫 axi_verify','點擊複製，把指令貼到剛建立的新會話並送出。Agent 必須實際呼叫 axi_verify；只回覆「已連接」或呼叫 axi_notify 都不算驗證。驗證碼產生後 15 分鐘有效。')
    row4=QHBoxLayout();l4.addLayout(row4)
    verify_btn=QPushButton('複製專屬驗證指令（15 分鐘有效）');row4.addWidget(verify_btn)
    recovery_btn=QPushButton('找不到 axi_verify？複製修復步驟');row4.addWidget(recovery_btn)

    _,m5,d5,l5=step_box('5','阿蜥舉牌，確認連動成功','收到回執後請關閉本視窗，讓阿蜥回到桌面顯示實名成功牌。牌面實際繪製後才會打勾；重新打開連動中心可查看最終結果。')
    final_note=QLabel('成功牌面分成三行顯示：「與」／「WorkBuddy」／「連動成功！」；英文單字不會從中間拆開。');final_note.setWordWrap(True);l5.addWidget(final_note)

    status=QLabel('尚未開始。請先選擇 Agent，按第 1 步。');status.setWordWrap(True);status.setTextFormat(Qt.PlainText);status.setStyleSheet('padding:6px;background:rgba(120,120,120,0.08);');v.addWidget(status)
    bottom=QHBoxLayout();v.addLayout(bottom)
    assistance_btn=QPushButton('複製請自己的 Agent 協助設定');bottom.addWidget(assistance_btn)
    diagnostics_btn=QPushButton('通知收件診斷');bottom.addWidget(diagnostics_btn)
    bottom.addStretch(1)
    close_btn=QPushButton('稍後 / 關閉');bottom.addWidget(close_btn)

    def selected():return choice.currentData()
    def state(key):return _wizard_record(parent,key)
    def set_mark(widget,done,text_done,text_wait='○ 尚未完成'):
        widget.setText(('✓ '+text_done) if done else text_wait)
        widget.setStyleSheet('color:#16833b;font-weight:bold;' if done else 'color:#a87820;')
    def safe_set_checked(box,value):
        box.blockSignals(True);box.setChecked(bool(value));box.blockSignals(False)
    def refresh():
        key=selected();rec=state(key);record=notify.verification(notify.ROOT,key);vstate=notify.verification_state(key)
        prepared=bool(rec.get('prepared'));configured=bool(rec.get('configured'));trusted=bool(rec.get('trusted'));new_session=bool(rec.get('new_session'))
        queued=vstate in ('已收到回執，等待舉牌','已驗證：阿蜥已舉牌')
        painted=vstate=='已驗證：阿蜥已舉牌'
        set_mark(m1,configured,'配置已加入並儲存','○ 尚未完成')
        set_mark(m2,trusted,'已確認信任並啟用 axi','○ 等待確認')
        set_mark(m3,new_session,'已建立全新會話','○ 等待建立新會話')
        set_mark(m4,queued,'已收到 Agent 真正的 MCP 回執',('○ 等待 Agent 呼叫 axi_verify' if record else '○ 尚未產生驗證碼'))
        set_mark(m5,painted,'阿蜥已實際舉牌：連動成功！','○ 等待阿蜥在桌面舉牌')
        done_count=sum((configured,trusted,new_session,queued,painted))
        progress.setValue(done_count);progress_label.setText(f'目前完成 {done_count} / 5 步')
        d1.setText(('配置已寫入：'+str(rec.get('config_path','')) if rec.get('config_path') else ('已產生 WorkBuddy 專屬配置，且阿蜥本機三工具檢查通過；請貼入 MCP 管理頁並儲存。' if key=='workbuddy' else '已產生本機配置，阿蜥本機三工具檢查通過；請完成儲存。')) if prepared else '按「一鍵準備 / 修復配置」後，阿蜥會產生或更新此 Agent 的 MCP 配置。')
        d2.setText('請到 MCP 服務管理頁找到 axi，確認右側是綠色開關，且顯示 3/3 個工具已啟用。完成後再按下方確認。')
        d3.setText('請關閉目前舊對話，再按「新對話 / New Chat」。新會話才會載入剛啟用的 MCP 工具。完成後再按下方確認。')
        if queued:
            d4.setText('已收到真正的 axi_verify 回執。請關閉本視窗，讓阿蜥回到桌面舉牌；不要再重複呼叫。')
        elif vstate=='驗證逾時，請重新測試':
            d4.setText('驗證碼已逾時。請確認新會話中的 axi 工具已載入，再重新產生一組驗證碼。')
        elif record:
            d4.setText('驗證碼已建立（15 分鐘有效）。請將剪貼簿中的指令貼到所選 Agent 的全新會話並送出。若 Agent 說找不到 axi_verify，先按右側「複製修復步驟」。狀態：'+vstate)
        else:
            d4.setText('完成第 2、3 步後，才會產生一次性驗證碼，避免你還沒重開會話就先過期。若新會話仍說找不到 axi_verify：回第 1 步核對 server command/args 是否指向本機 agent_mcp.py 並帶有 --agent '+key+'，再重載 MCP 並重新開新會話。')
        if painted:
            status.setText('✓ '+NAMES[key]+' 已收到真實 MCP 回執，且阿蜥已完成牌面繪製。這個 Agent 的連動驗證成功。')
        elif queued:
            status.setText('✓ 已收到 '+NAMES[key]+' 的真實工具回執。現在請關閉本視窗，讓阿蜥實際舉牌；舉牌完成後第 5 步會打勾。')
        elif vstate=='驗證逾時，請重新測試':status.setText('驗證逾時。請重新產生驗證碼，不要使用舊指令。')
        elif record and vstate=='等待 Agent 實際呼叫':status.setText('已產生並複製專屬驗證指令。請貼到剛建立的新會話並送出，等待阿蜥收到真實工具回執。')
        elif new_session and trusted:status.setText('前 3 步已完成，可以產生專屬驗證指令。')
        elif configured:status.setText('MCP 配置已準備。請依序確認信任/啟用，再建立全新會話。')
        else:status.setText('請依照 1 → 5 操作。只有最後看到阿蜥舉起該 Agent 的成功牌，才算真正連線。')
        trust_btn.setEnabled(configured and not trusted)
        session_btn.setEnabled(trusted and not new_session)
        verify_btn.setEnabled(wizard_ready(rec) and not queued and vstate!='已驗證：阿蜥已舉牌')
        recovery_btn.setEnabled(prepared)
        copy_config_btn.setEnabled(prepared)
        confirm_config_btn.setVisible(key in ('workbuddy','other'))
        confirm_config_btn.setEnabled(prepared and not configured)
        if painted:close_btn.setText('完成 / 關閉')
        elif queued:close_btn.setText('關閉視窗，查看阿蜥舉牌')
        else:close_btn.setText('稍後 / 關閉')

    def on_agent_change():
        key=selected()
        config.setPlainText(_wizard_config_text(key))
        rec=state(key)
        if rec.get('prepared') and rec.get('config_preview'):
            config.setPlainText(rec['config_preview'])
        else:
            config.setPlainText(_wizard_config_text(key))
        refresh()

    def prepare():
        key=selected()
        try:
            if key not in ('workbuddy','other'):
                targets='\n'.join(str(p) for p in locations()[key] if p)
                answer=QMessageBox.question(d,'同意配置','阿蜥將先備份，再新增或更新此 Agent 的 axi MCP 配置及必要的長期通知規則；其他 MCP 服務與原有文字會保留。\n\n將修改：\n'+targets+'\n\n是否繼續？',QMessageBox.Yes|QMessageBox.No,QMessageBox.No)
                if answer!=QMessageBox.Yes:return
            result=install(key)
            # Verify the agent-bound server exposes the verification tool locally;
            # this is package validation only, not proof the external client loaded it.
            guide.probe(agent=key)
            preview=_wizard_config_text(key)
            path=''
            if key in locations():
                path='；'.join(str(p) for p in locations()[key] if p)
            rec=_wizard_set(parent,key,prepared=True,configured=key not in ('workbuddy','other'),trusted=False,new_session=False,config_preview=preview,config_path=path,prepare_result=result)
            notify.reset_verification(key)
            config.setPlainText(preview)
            if key in ('workbuddy','other'):
                QApplication.clipboard().setText(preview)
                status.setText('阿蜥本機 MCP 三工具檢查成功（axi_notify／axi_deleted／axi_verify）；這不代表 WorkBuddy 已載入。'+result+' 已將專屬配置複製到剪貼簿；請貼到 Agent 的 MCP 管理頁，只新增/更新 axi，不要覆蓋其他服務。儲存後按「我已加入並儲存配置」。')
            else:
                status.setText('阿蜥本機 MCP 三工具檢查成功（axi_notify／axi_deleted／axi_verify）；這不代表外部 Agent 已載入。'+result+' 已核對本機配置位置：'+(path or '由 Agent CLI 管理')+'。第 1 步已自動打勾。')
            refresh()
        except Exception as e:
            status.setText('配置準備失敗：'+str(e)+'。沒有標記完成，請查看進階教學。')

    def confirm_config():
        key=selected();rec=state(key)
        if not rec.get('prepared'):return
        _wizard_set(parent,key,configured=True,trusted=False,new_session=False)
        status.setText('已記錄你確認配置已加入並儲存。接著請到 MCP 管理頁信任並啟用 axi。')
        refresh()

    def confirm_trust():
        key=selected();rec=state(key)
        if not rec.get('configured'):return
        _wizard_set(parent,key,trusted=True,new_session=False)
        refresh()

    def confirm_session():
        key=selected();rec=state(key)
        if not rec.get('trusted'):return
        _wizard_set(parent,key,new_session=True)
        refresh()

    def copy_verify():
        key=selected();rec=state(key)
        if not wizard_ready(rec):return
        old=notify.verification(notify.ROOT,key);vstate=notify.verification_state(key)
        if vstate in ('等待 Agent 實際呼叫','已收到回執，等待舉牌'):
            record=old
        else:
            name=None
            if key=='other':
                from PySide6.QtWidgets import QInputDialog
                name,ok=QInputDialog.getText(d,'自訂 Agent 名稱','請輸入 Agent 實際名稱：')
                if not ok or not name.strip():return
            record=notify.start_verification(key,name=name)
        QApplication.clipboard().setText(verification_prompt(key,record))
        status.setText('已複製 '+record.get('name',NAMES[key])+' 的專屬一次性驗證指令（15 分鐘有效）。請貼到剛建立的新會話並送出，必須由 Agent 實際呼叫 axi_verify。')
        refresh()

    def copy_recovery():
        key=selected();QApplication.clipboard().setText(recovery_prompt(key))
        status.setText('已複製 '+NAMES[key]+' 的 MCP 工具載入修復步驟。請先確認綠燈與 3/3，再重開新會話；不要使用舊驗證碼。')

    def copy_assistance():
        key=selected();QApplication.clipboard().setText(assistance(key))
        status.setText('已複製 '+NAMES[key]+' 配置協助指令。請貼給自己的 Agent，依指引完成配置；最後仍要回到第 4 步實際呼叫 axi_verify。')

    prepare_btn.clicked.connect(prepare)
    copy_config_btn.clicked.connect(lambda:QApplication.clipboard().setText(config.toPlainText()))
    confirm_config_btn.clicked.connect(confirm_config)
    trust_btn.clicked.connect(confirm_trust)
    session_btn.clicked.connect(confirm_session)
    verify_btn.clicked.connect(copy_verify)
    recovery_btn.clicked.connect(copy_recovery)
    assistance_btn.clicked.connect(copy_assistance)
    diagnostics_btn.clicked.connect(lambda:guide.show_diagnostics(parent))
    close_btn.clicked.connect(d.accept)
    choice.currentIndexChanged.connect(on_agent_change)
    timer=QTimer(d);timer.timeout.connect(refresh);timer.start(500)
    on_agent_change()
    d.exec();timer.stop()
    parent.cfg.setdefault('agent_setup',{})['seen']=True;_wizard_save(parent)
