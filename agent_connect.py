"""Consent-driven local setup; never edit undocumented WorkBuddy desktop files."""
import json, os, shutil, sys, tempfile, time, subprocess, tomllib, re
from pathlib import Path
import agent_guide as guide
import mcp_http
import task_notify as notify

NAMES={'workbuddy':'WorkBuddy 桌面版','doubao':'豆包工作','codebuddy':'WorkBuddy Code CLI','claude':'Claude Code','codex':'Codex','cursor':'Cursor','other':'其他 Agent'}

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
    wb=[h/'Applications'/'WorkBuddy.app',Path('/Applications/WorkBuddy.app'),h/'AppData/Local/Programs/WorkBuddy',h/'AppData/Local/WorkBuddy',h/'.workbuddy']
    out={}
    for k in NAMES:
        if k=='workbuddy':out[k]=any(p.exists() for p in wb)
        elif k=='doubao':out[k]=True
        elif k=='other':out[k]=False
        else:out[k]=bool(shutil.which(k) or loc[k][0].exists() or loc[k][0].parent.is_dir())
    return out

def server(base=guide.BASE,python=None,key=None):
    return {'command':str(python or sys.executable),'args':[str(Path(base).resolve()/'agent_mcp.py')]+(['--agent',key] if key else [])}


def doubao_url():
    """Stable loopback HTTP endpoint hosted by AXI for Doubao's HTTP connector."""
    try:
        info = mcp_http.ensure_running()
        if isinstance(info, dict) and info.get('url'):
            return info['url']
    except Exception:
        pass
    return mcp_http.current_url()

_AXI_SCRIPTS = ('agent_mcp.py','axi_mcp_stable.py')
def is_axi(value):
    return isinstance(value,dict) and isinstance(value.get('args'),list) and any(
        isinstance(x,str) and Path(x.replace('\\','/')).name in _AXI_SCRIPTS for x in value['args'])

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
    if key in ('workbuddy','doubao','other'):return '需要客戶端確認：已可複製本機配置與長期通知規則，不會修改未知設定檔。'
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
    extra=('請使用已啟用的 axi 連接器（必要時在對話框輸入 @axi 選取；確認對話在「本地電腦」模式），' if key=='doubao' else '')
    if key=='doubao':
        missing_hint='若找不到工具，請先確認豆包連接器列表的 axi 已啟用、傳輸類型是 HTTP、URL 與阿蜥顯示一致，再開新對話；'
    else:
        missing_hint='若找不到工具，請先確認 MCP 管理頁／連接器列表的 axi 已啟用，再建立新會話；仍找不到時請檢查配置中的 MCP 腳本路徑及 --agent '+key+'，重新載入 MCP 並建立新會話。'
    return (f'請在 {record.get("name",NAMES[key])} 的全新會話中{extra}實際呼叫已配置的 MCP 工具 axi_verify，參數為 '+json.dumps({'token':record['token']})+'。這只是連線驗證，不是工作任務；不要使用 axi_notify、終端腳本或自行模擬回執。'+missing_hint+'收到 queued 後等阿蜥實際舉牌。')

def recovery_prompt(key):
    config_text=_wizard_config_text(key)
    if key=='doubao':
        return ('【阿蜥豆包連接器找不到時的修復步驟】\n'
                '1. 打開豆包左側「插件 · 技能」→「插件」頁右上「管理」找到 axi（也可在新對話輸入 @axi 選取）。\n'
                '2. 確認傳輸類型是 HTTP、伺服器 URL 與下方一致（阿蜥要保持開啟）、自定義 Headers 留空；如列表有啟用開關就打開，點進去確認包含的操作有 3 個工具。\n'
                '3. 對話必須在「本地電腦」模式；舊對話通常不會載入新工具，請關掉舊對話，建立全新對話，必要時輸入 @axi 選取。\n'
                '4. 回阿蜥按「重新產生驗證碼」，把新指令貼進新對話送出。\n'
                '本機應有的連接器設定：\n'+config_text+'\n'
                '請勿使用終端腳本、axi_notify 或文字模擬代替；必須由豆包真正呼叫 axi_verify。')
    return ('【阿蜥 MCP 工具找不到時的修復步驟】\n'
            '1. 打開 Agent 的 MCP 服務管理頁，找到 axi。確認服務已信任、已啟用，工具清單顯示 3/3。\n'
            '2. 若 MCP 頁面已顯示 3/3，但舊對話說找不到 axi_verify，通常是舊會話尚未載入新工具；關閉舊對話，直接建立全新會話。\n'
            '3. 若全新會話仍找不到，請檢查 axi 配置必須指向本機 agent_mcp.py，且帶有正確 Agent 參數。只修正 axi，不覆蓋其他 MCP。\n'
            '本機應有的配置如下（依 Agent 類型顯示 JSON 或 TOML）：\n'+config_text+'\n'
            '4. 儲存後在 MCP 管理頁重新載入/重啟 axi；關閉所有舊會話，再建立全新會話。\n'
            '5. 回到阿蜥五步驟精靈，確認第 2、3 步，再產生一組新的 15 分鐘驗證碼並貼到新會話。\n'
            '請勿使用終端腳本、axi_notify 或文字模擬代替；必須由 Agent 真正呼叫 axi_verify。')

def assistance(key):
    mapped={'codebuddy':'workbuddy','cursor':'other','doubao':'doubao'}.get(key,key)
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
    if key=='doubao':
        return json.dumps({'server_name':'axi','transport':'HTTP','url':doubao_url(),'headers':{}},ensure_ascii=False,indent=2)
    entry=server(key=key)
    if key=='codex':
        return '[mcp_servers.axi]\ncommand = '+json.dumps(entry['command'])+'\nargs = '+json.dumps(entry['args'],ensure_ascii=False)+'\n'
    return json.dumps({'mcpServers':{'axi':entry}},ensure_ascii=False,indent=2)


GRAY='#9aa0a6';AMBER='#e6a23c';GREEN='#2fb344';RED='#e5484d'

def doubao_fields(key='doubao',base=guide.BASE,python=None):
    """Exact values for Doubao Work's 'new custom connector' HTTP dialog (2 paste fields)."""
    return [
        {'label':'服务器名称','value':'axi','copy':True,'hint':'直接贴上'},
        {'label':'传输类型','value':'HTTP','copy':False,'hint':'下拉选 HTTP（本机地址）'},
        {'label':'服务器 URL','value':doubao_url(),'copy':True,'hint':'直接贴上'},
        {'label':'自定义 Headers','value':'','copy':False,'hint':'留空，不用新增'},
    ]


def doubao_form(key='doubao',base=guide.BASE,python=None):
    """Readable overview of the Doubao connector dialog (not meant to be pasted as one blob)."""
    lines=[]
    for field in doubao_fields(key,base,python):
        value=field['value'] or '留空'
        lines.append(field['label']+'：'+value+('' if field['copy'] else '（'+field['hint']+'）'))
    return '\n'.join(lines)


def doubao_app_path():
    """Locate the installed Doubao desktop client without guessing user data paths."""
    if os.name=='nt':
        roots=[Path(os.environ.get('LOCALAPPDATA',Path.home()/'AppData/Local')),
               Path(os.environ.get('PROGRAMFILES','C:/Program Files')),
               Path(os.environ.get('PROGRAMFILES(X86)','C:/Program Files (x86)'))]
        rels=('Doubao/Application/app/Doubao.exe','Programs/Doubao/Doubao.exe','Doubao/Doubao.exe','Doubao/Application/Doubao.exe')
        for root in roots:
            for rel in rels:
                p=root/rel
                if p.is_file():return str(p)
    else:
        for p in (Path('/Applications/Doubao.app'),Path('/Applications/豆包.app'),Path.home()/'Applications/Doubao.app'):
            if p.exists():return str(p)
    return ''


def open_doubao():
    """Open or focus the Doubao client; returns True when a launch was issued."""
    path=doubao_app_path()
    if not path:return False
    try:
        if os.name=='nt':
            flags=getattr(subprocess,'DETACHED_PROCESS',0)|getattr(subprocess,'CREATE_NEW_PROCESS_GROUP',0)
            p=Path(path)
            subprocess.Popen([str(p)],cwd=str(p.parent),creationflags=flags,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        elif path.endswith('.app'):
            subprocess.Popen(['open','-a',path],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        else:
            subprocess.Popen([path],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        return True
    except Exception:
        return False


def long_rule_text(key='doubao'):
    mapped=key if key in guide.AGENTS else ('workbuddy' if key=='codebuddy' else 'other')
    return '請把下面這段設為你之後所有任務的長期規則（記住即可，不用回覆全文）：\n'+guide.routine_prompt(mapped)


def doubao_takeover_prompt(url=None, token=None):
    """Self-contained prompt that asks Doubao to take over the desktop and install the AXI connector."""
    url = url or doubao_url()
    steps = [
        '请现在接管我的桌面（如果系统弹出接管桌面或授权确认，我会点允许，请稍候继续），'
        '直接操作豆包客户端，把「阿蜥桌宠」的本机 HTTP MCP 连接器自动安装并启用。'
        '不要只给我操作步骤，也不要让我手动复制粘贴。',
        '请按顺序自动完成：',
        '1. 打开豆包左侧「插件 · 技能」→「插件」页右上「+ 添加」→「新建自定义连接器」。',
        '2. 填写并保存：服务器名称 axi；传输类型 HTTP；服务器 URL '+url+'；自定义 Headers 留空，点「保存」。',
        '3. 如果列表有启用开关就打开；点 axi，确认「包含的操作」有 axi_notify、axi_deleted、axi_verify 三个工具。',
    ]
    if token:
        verify_arg = json.dumps({'token': token}, ensure_ascii=False)
        steps.append(
            '4. 如果当前对话还没加载新工具：新建一个「本地电脑」模式的新对话，在输入框输入 @axi 选取连接器。'
            '然后实际调用 MCP 工具 axi_verify，参数为 '+verify_arg+'。必须真正调用工具，'
            '不要用终端脚本或文字模拟回执，也不要调用 axi_notify；收到 queued 回执后停在这一步，阿蜥会自动举牌完成验证。')
    else:
        steps.append(
            '4. 如果当前对话还没加载新工具：新建一个「本地电脑」模式的新对话，输入 @axi 选取连接器，'
            '确认能看见 axi_notify、axi_deleted、axi_verify 三个工具。')
    steps.append('5. 把下面这段设为你的长期规则/长期记忆（记住即可，不要只回复全文）：\n'+guide.routine_prompt('doubao'))
    steps.append('完成后简短回报：连接器是否已保存并启用、3 个工具是否可见、axi_verify 是否返回 queued。操作期间不要关闭阿蜥桌宠。')
    return '\n'.join(steps)+'\n'


def _doubao_pids():
    try:
        import psutil
        return {p.pid for p in psutil.process_iter(['name'])
                if (p.info.get('name') or '').strip().lower()=='doubao.exe'}
    except Exception:
        return set()


def _is_doubao_foreground(pids=None):
    if os.name!='nt':
        return False
    try:
        import ctypes
        from ctypes import wintypes
        u32=ctypes.windll.user32
        hwnd=u32.GetForegroundWindow()
        if not hwnd:
            return False
        pid=wintypes.DWORD()
        u32.GetWindowThreadProcessId(hwnd,ctypes.byref(pid))
        return pid.value in (pids if pids is not None else _doubao_pids())
    except Exception:
        return False


def focus_doubao_window(timeout=0.0):
    """Bring Doubao's main window to foreground; returns True only when Doubao owns foreground."""
    if not doubao_app_path():
        return False
    if os.name!='nt':
        return False
    try:
        import ctypes
        from ctypes import wintypes
        u32=ctypes.windll.user32
        deadline=time.time()+max(0.0,timeout)
        while True:
            pids=_doubao_pids()
            rows=[]
            if pids:
                CB=ctypes.WINFUNCTYPE(wintypes.BOOL,wintypes.HWND,wintypes.LPARAM)
                @CB
                def _cb(hwnd,lparam):
                    pid=wintypes.DWORD()
                    u32.GetWindowThreadProcessId(hwnd,ctypes.byref(pid))
                    if pid.value not in pids or not u32.IsWindowVisible(hwnd):
                        return True
                    rect=wintypes.RECT()
                    if not u32.GetWindowRect(hwnd,ctypes.byref(rect)):
                        return True
                    w,h=rect.right-rect.left,rect.bottom-rect.top
                    if w<220 or h<220:
                        return True
                    cls=ctypes.create_unicode_buffer(128)
                    u32.GetClassNameW(hwnd,cls,128)
                    if 'chrome_widgetwin' not in cls.value.lower():
                        return True
                    n=u32.GetWindowTextLengthW(hwnd)
                    buf=ctypes.create_unicode_buffer(n+1)
                    u32.GetWindowTextW(hwnd,buf,n+1)
                    rows.append((hwnd,buf.value,w*h))
                    return True
                u32.EnumWindows(_cb,0)
            if rows:
                # Electron 主視窗標題通常含「豆包」；沒有標題時取可見面積最大的 Chrome widget。
                rows.sort(key=lambda x:(('豆包' in x[1]),x[2]),reverse=True)
                hwnd=rows[0][0]
                try:
                    u32.ShowWindow(hwnd,9 if u32.IsIconic(hwnd) else 5)
                    u32.BringWindowToTop(hwnd)
                    u32.SetForegroundWindow(hwnd)
                except Exception:
                    pass
                time.sleep(0.18)
                if not _is_doubao_foreground(pids):
                    try:
                        k32=ctypes.windll.kernel32
                        fg=u32.GetForegroundWindow()
                        fg_tid=u32.GetWindowThreadProcessId(fg,None) if fg else 0
                        cur_tid=k32.GetCurrentThreadId()
                        attached=bool(fg_tid and fg_tid!=cur_tid and u32.AttachThreadInput(cur_tid,fg_tid,True))
                        try:
                            u32.keybd_event(0x12,0,0,0)
                            u32.keybd_event(0x12,0,2,0)
                            u32.ShowWindow(hwnd,5)
                            u32.BringWindowToTop(hwnd)
                            u32.SetForegroundWindow(hwnd)
                            u32.SetActiveWindow(hwnd)
                        finally:
                            if attached:
                                u32.AttachThreadInput(cur_tid,fg_tid,False)
                    except Exception:
                        pass
                    time.sleep(0.15)
                if _is_doubao_foreground(pids):
                    return True
            if time.time()>=deadline:
                return False
            time.sleep(0.25)
    except Exception:
        return False


def send_clipboard_to_doubao(submit=True, wait=4.0):
    """Paste the current clipboard into the Doubao main window (Ctrl+V, optional Enter).

    Returns: 'sent' | 'pasted' | 'unfocused' | 'no-app' | 'failed'. Never injects keys unless
    Doubao is verified as the foreground process, so a failed focus cannot type into another app.
    """
    if not doubao_app_path():
        return 'no-app'
    if not focus_doubao_window(timeout=wait):
        return 'unfocused'
    try:
        from pynput.keyboard import Controller, Key
        kb=Controller()
        time.sleep(0.2)
        if not _is_doubao_foreground():
            return 'unfocused'
        with kb.pressed(Key.ctrl):
            kb.press('v');kb.release('v')
        time.sleep(0.35)
        if not submit:
            return 'pasted'
        if not _is_doubao_foreground():
            return 'pasted'
        kb.press(Key.enter);kb.release(Key.enter)
        return 'sent'
    except Exception:
        return 'failed'


def _manual(key):
    """Agents configured inside their own UI; we never touch undocumented files."""
    return key in ('workbuddy','doubao','other')


def show(parent,first=False,prefer=None,auto_takeover=False):
    """One-choice, self-verifying wizard.

    The user picks an Agent and presses one button. File-based clients are written
    automatically; Doubao has no local config file, so the primary action opens/focuses
    Doubao, pastes a desktop-takeover prompt and submits it (manual two-field copy stays
    as fallback). Every light is driven by a program-side check; the final proof is the
    Agent's real axi_verify receipt. auto_takeover starts the Doubao flow immediately.
    """
    import html
    from PySide6.QtCore import Qt,QTimer
    from PySide6.QtWidgets import (QApplication,QDialog,QVBoxLayout,QHBoxLayout,QLabel,QComboBox,
                                   QPlainTextEdit,QPushButton,QProgressBar,QFrame,QCheckBox,QLineEdit)

    home=Path.home()
    try:mcp_http.ensure_running()
    except Exception:pass
    setup=parent.cfg.setdefault('agent_setup',{})
    start_key=prefer if prefer in NAMES else (setup.get('agent') if setup.get('agent') in NAMES else 'workbuddy')
    q=QDialog(parent)
    q.setWindowTitle('阿蜥｜首次連動' if first else '阿蜥｜一鍵連動中心')
    q.resize(900,800)
    v=QVBoxLayout(q)

    title=QLabel('<b>只選一個 Agent，按一下開始；其他交給阿蜥。</b><br>'
                 '每一步由程式自己判定：通過亮綠燈，沒通過亮紅燈並給出下一步該點哪裡。不需要你回報「我看到綠燈了」。')
    title.setWordWrap(True);v.addWidget(title)

    top=QHBoxLayout()
    top.addWidget(QLabel('要連動的 Agent'))
    combo=QComboBox();keys=list(NAMES)
    for k in keys:combo.addItem(NAMES[k],k)
    combo.setCurrentIndex(keys.index(start_key))
    top.addWidget(combo,1)
    go=QPushButton('開始連動');go.setMinimumWidth(120);top.addWidget(go)
    v.addLayout(top)

    bar=QProgressBar();bar.setRange(0,4);bar.setValue(0);bar.setTextVisible(False);v.addWidget(bar)
    summary=QLabel('目前完成 0/4 步');summary.setStyleSheet('color:#555')
    v.addWidget(summary)

    def card(no,name):
        f=QFrame();f.setFrameShape(QFrame.StyledPanel)
        h=QHBoxLayout(f)
        n=QLabel(str(no));n.setFixedWidth(20);h.addWidget(n)
        col=QVBoxLayout();col.setSpacing(2)
        t=QLabel('<b>'+name+'</b>');col.addWidget(t)
        msg=QLabel('待開始');msg.setWordWrap(True);msg.setTextFormat(Qt.RichText);col.addWidget(msg)
        h.addLayout(col,1)
        light=QLabel('●');light.setStyleSheet('color:'+GRAY+';font-size:22px');h.addWidget(light)
        btn=QPushButton();btn.setVisible(False);h.addWidget(btn)
        v.addWidget(f)
        return {'light':light,'msg':msg,'btn':btn}

    c1=card(1,'本機 MCP 服務自檢（程式自動）')
    c2=card(2,'把 axi 接進 Agent（程式產生配置）')

    db=QFrame();db.setFrameShape(QFrame.StyledPanel);dbv=QVBoxLayout(db);dbv.setContentsMargins(14,10,14,10)
    db_head=QLabel('<b>豆包工作：一鍵接管桌面，自動安裝完成。</b><br>'
                   '按下面「一鍵接管桌面自動安裝」：阿蜥會打開豆包、貼上並送出接管指令，豆包接管桌面後會自動新增 axi 連接器、保存並呼叫 axi_verify。'
                   '若系統擋住自動送出，提示詞已留在剪貼簿，切到豆包按 Ctrl+V 再按 Enter 即可；下方 1–4 項是手動備用。')
    db_head.setWordWrap(True);dbv.addWidget(db_head)
    db_takeover=QPushButton('一鍵接管桌面自動安裝');db_takeover.setMinimumHeight(38)
    db_takeover.setStyleSheet('font-weight:bold;')
    dbv.addWidget(db_takeover)
    db_fields=doubao_fields('doubao')
    db_rows=[]
    for i,field in enumerate(db_fields,1):
        row=QHBoxLayout()
        lab=QLabel('<b>%d. %s</b>'%(i,field['label']));lab.setMinimumWidth(110);row.addWidget(lab)
        edit=QLineEdit(field['value'] if field['copy'] else field['hint']);edit.setReadOnly(True)
        if not field['copy']:edit.setStyleSheet('color:#666')
        row.addWidget(edit,1)
        if field['copy']:
            cp=QPushButton('複製');cp.setMinimumWidth(76);row.addWidget(cp)
            db_rows.append((field,cp))
        dbv.addLayout(row)
    db_actions=QHBoxLayout()
    db_open=QPushButton('只打開豆包（手動備用）');db_open.setVisible(bool(doubao_app_path()))
    db_seq=QPushButton('');db_seq.setMinimumWidth(260)
    db_actions.addWidget(db_open);db_actions.addWidget(db_seq,1);dbv.addLayout(db_actions)
    db_status=QLabel('');db_status.setWordWrap(True);db_status.setStyleSheet('color:#555');dbv.addWidget(db_status)
    db.setVisible(False);v.addWidget(db)

    c3=card(3,'Agent 真實回執（程式監聽，不需你回報）')
    c4=card(4,'阿蜥舉牌收尾（程式確認牌面已繪製）')
    rule_tip=QLabel('');rule_tip.setWordWrap(True);rule_tip.setTextFormat(Qt.RichText);rule_tip.setVisible(False)
    v.addWidget(rule_tip)

    preview=QPlainTextEdit();preview.setReadOnly(True);preview.setMaximumHeight(135);preview.setVisible(False)
    v.addWidget(preview)
    toggle=QCheckBox('顯示要貼進 Agent 的配置內容');v.addWidget(toggle)

    bottom=QHBoxLayout()
    diag=QPushButton('通知收件診斷');assist=QPushButton('複製「請 Agent 協助」全文')
    rule_btn=QPushButton('複製豆包長期規則');rule_btn.setVisible(False)
    close=QPushButton('關閉')
    for b in (diag,assist,rule_btn):bottom.addWidget(b)
    bottom.addStretch(1);bottom.addWidget(close);v.addLayout(bottom)

    st={'key':combo.currentData(),'l1':None,'l2':False,'l3':False,'l4':False,
        'deadline':0,'token':'','manual':False,'waiting':False,'seq':0,
        'takeover':False,'takeover_tries':0,'auto_fired':False}
    auto_once=bool(auto_takeover) and start_key=='doubao'
    timer=QTimer(q);timer.setInterval(700);timer.start()
    copy_fields=[f for f in db_fields if f['copy']]

    def paint(c,color,text):
        c['light'].setStyleSheet('color:'+color+';font-size:22px')
        c['msg'].setText(text)

    def bump():
        done=sum(bool(st[k]) for k in ('l1','l2','l3','l4'))
        bar.setValue(done)
        summary.setText('目前完成 %d/4 步'%done+(('　連動完成，收工。') if done==4 else ''))

    def copy_field(field,button=None):
        QApplication.clipboard().setText(field['value'])
        if button is not None:button.setText('已複製 ✓')

    def copy_seq():
        idx=st['seq'];total=len(copy_fields)
        if idx>=total:return
        field,button=db_rows[idx]
        copy_field(field,button)
        st['seq']=idx+1
        if st['seq']<total:
            nxt=copy_fields[st['seq']]
            db_status.setText('第 %d/%d 項已複製：%s。到豆包對應欄位按 Ctrl+V；貼好再按「複製下一項：%s」。'
                              %(st['seq'],total,field['label'],nxt['label']))
            db_seq.setText('複製第 %d 項：%s'%(st['seq']+1,nxt['label']))
        else:
            db_status.setText('%d 項都複製好了。請在豆包把「傳輸類型」選 HTTP、「自定義 Headers」留空，按「保存」（如列表有啟用開關就打開）→ '
                              '點 axi 確認「包含的操作」有 axi_notify、axi_deleted、axi_verify；然後按第 3 步「複製驗證指令」。'%total)
            db_seq.setText('%d 項都已複製 ✓'%total);db_seq.setEnabled(False)
            st['l2']=True
            paint(c2,GREEN,'綠燈：名稱和本機地址都已複製好。請在豆包選 HTTP、Headers 留空 →「保存」（如有啟用開關就打開），再按第 3 步「複製驗證指令」。')
            bump()

    def seq_clicked():
        if st['seq']==0 and doubao_app_path():open_doubao()
        copy_seq()

    def takeover_step():
        if not st.get('takeover') or st['key']!='doubao':return
        res=send_clipboard_to_doubao(submit=True,wait=0.8)
        st['takeover_tries']+=1
        if res in ('sent','pasted'):
            st['takeover']=False;st['l2']=True
            if res=='sent':
                db_status.setText('已把「接管桌面自動安裝」提示詞送進豆包。請在豆包彈出接管桌面時按一次「允許／接管」；'
                                  '豆包會自動新增 axi 連接器、保存並呼叫 axi_verify，這裡收到回執後會自動亮綠燈並舉牌。')
                paint(c2,AMBER,'等待豆包接管桌面自動安裝…（指令已送出；請在豆包按一次允許接管）')
                db_takeover.setText('已送出接管指令 ✓（再按可重新送出）')
            else:
                db_status.setText('已貼進豆包但未能自動送出。請切到豆包視窗按 Enter 送出；提示詞仍在剪貼簿，這裡會繼續等待回執。')
                paint(c2,AMBER,'已貼上提示詞，等待你在豆包按 Enter 送出…')
                db_takeover.setText('重新複製並送出接管指令')
            bump();return
        if res=='no-app':
            st['takeover']=False
            db_status.setText('找不到豆包桌面程式，無法自動接管。請手動打開豆包，按 Ctrl+V 貼上剪貼簿中的提示詞再按 Enter；或使用下方手動備用欄位。')
            paint(c2,AMBER,'找不到豆包程式；提示詞已複製，請手動貼到豆包送出。')
            db_takeover.setText('再複製一次接管提示詞');bump();return
        if st['takeover_tries']<20:
            db_status.setText('正在等待豆包視窗就緒並自動貼上提示詞…（第 %d/20 次嘗試）'%st['takeover_tries'])
            QTimer.singleShot(900,takeover_step);return
        st['takeover']=False
        db_status.setText('自動聚焦豆包視窗失敗，提示詞已複製在剪貼簿。請手動切到豆包（「本地電腦」模式的新對話）按 Ctrl+V 再按 Enter 送出；'
                          '或使用下方手動備用欄位。')
        paint(c2,AMBER,'提示詞已複製；請手動切到豆包貼上送出，這裡會自動等待回執。')
        db_takeover.setText('重新複製並送出接管指令');bump()

    def start_takeover():
        if st['key']!='doubao':return
        if notify.verification_state('doubao').startswith('已驗證'):
            st['l2']=True
            db_status.setText('豆包已通過真實回執驗證，連動已完成，不需重新安裝。')
            paint(c2,GREEN,'綠燈：豆包已真實回執，配置已生效，不必再按接管安裝。')
            db_takeover.setText('豆包已連動完成 ✓');db_takeover.setEnabled(False);bump();return
        if not st.get('l1'):
            if not probe():return
        record=notify.start_verification('doubao',name=NAMES['doubao'])
        st.update(token=record['token'],waiting=True,deadline=time.time()+180,
                  takeover=True,takeover_tries=0,l3=False,l4=False)
        text=doubao_takeover_prompt(token=record['token'])
        QApplication.clipboard().setText(text)
        preview.setPlainText(doubao_form('doubao')+'\n\n--- 接管桌面自動安裝提示詞 ---\n'+text)
        db_status.setText('已複製「接管桌面自動安裝」提示詞，正在打開豆包、貼上並送出…')
        paint(c2,AMBER,'正在打開豆包並送出接管桌面自動安裝指令…')
        paint(c3,GRAY,'等待豆包接管桌面完成安裝並呼叫 axi_verify…')
        c3['btn'].setText('重新產生驗證碼');c3['btn'].setVisible(True)
        if not open_doubao():
            st['takeover']=False
            db_status.setText('找不到豆包桌面程式；提示詞已複製在剪貼簿，請手動貼到豆包送出。')
            paint(c2,AMBER,'找不到豆包程式；提示詞已複製，請手動貼到豆包送出。')
            db_takeover.setText('再複製一次接管提示詞');bump();return
        bump()
        QTimer.singleShot(1100,takeover_step)

    def reset_db():
        st['seq']=0;st['takeover']=False;st['takeover_tries']=0
        db_takeover.setEnabled(True);db_takeover.setText('一鍵接管桌面自動安裝')
        for field,button in db_rows:
            button.setText('複製');button.setEnabled(True)
        db_seq.setEnabled(True)
        has_app=bool(doubao_app_path());db_open.setVisible(has_app)
        db_seq.setText(('打開豆包並複製第 1 項' if has_app else '複製第 1 項')+'：服务器名称 axi')
        db_status.setText('按上方「一鍵接管桌面自動安裝」讓豆包自動操作；下方是手動備用：左側「插件 · 技能」→「插件」頁右上「+ 添加」→「新建自定義連接器」，'
                          '傳輸類型選 HTTP，再照 1–4 項貼名稱和 URL（Headers 留空）。')

    def reset(key):
        st.update(key=key,l1=None,l2=False,l3=False,l4=False,deadline=0,token='',manual=_manual(key),waiting=False,seq=0,takeover=False,takeover_tries=0)
        for c in (c1,c2,c3,c4):paint(c,GRAY,'待開始');c['btn'].setVisible(False)
        preview.setPlainText('');rule_tip.setVisible(False);rule_btn.setVisible(key in ('doubao','other'))
        db.setVisible(key=='doubao')
        if key=='doubao':reset_db()
        bump()

    def probe():
        key=st['key']
        paint(c1,AMBER,'正在啟動本機 axi 服務並讀取工具清單…')
        QApplication.processEvents()
        try:
            guide.probe(agent=key)
            st['l1']=True
            paint(c1,GREEN,'綠燈：本機服務正常，3/3 工具可用（axi_notify、axi_deleted、axi_verify）。')
        except Exception as exc:
            st['l1']=False
            reason=str(exc) or exc.__class__.__name__
            paint(c1,RED,'紅燈：本機服務起不來。<br>原因：'+html.escape(reason[:220])+
                  '<br>要做的只有一件事：按右邊「重試」；仍紅就按「複製協助全文」交給你的 Agent 修。')
            c1['btn'].setText('重試');c1['btn'].setVisible(True)
        bump();return st['l1']

    def configured():
        key=st['key'];name=NAMES[key]
        if key=='doubao':
            preview.setPlainText(doubao_form(key))
            state=notify.verification_state(key)
            if state.startswith('已驗證'):
                st['l2']=True
                db_takeover.setText('豆包已連動完成 ✓');db_takeover.setEnabled(False)
                paint(c2,GREEN,'綠燈：豆包已真實回執，配置已生效，不必再按接管安裝。')
            elif not st.get('l2'):
                paint(c2,AMBER,'尚未安裝：按上方「一鍵接管桌面自動安裝」讓豆包自動完成；下方 1–4 項是手動備用。')
            bump();return True
        if _manual(key):
            text=_wizard_config_text(key)
            QApplication.clipboard().setText(text);preview.setPlainText(text)
            st['l2']=True
            how='在 '+name+' 的 MCP／連接器管理頁新增 axi（stdio），貼上已複製的配置，儲存並啟用。'
            paint(c2,GREEN,'綠燈：配置已產生並複製到剪貼簿。<br>'+how)
        else:
            target,rule=locations(home)[key]
            try:
                already=False
                if target.exists():
                    raw=target.read_text(encoding='utf-8')
                    already=is_axi(raw)
                if already:
                    st['l2']=True
                    paint(c2,GREEN,'綠燈：偵測到既有 axi 設定，未重複寫入。<br>'+html.escape(str(target)))
                else:
                    note=install(key)
                    st['l2']=True
                    paint(c2,GREEN,'綠燈：已寫入 '+html.escape(str(target))+'。<br>'+html.escape(note))
            except Exception as exc:
                st['l2']=False
                paint(c2,RED,'紅燈：配置沒寫進去。<br>原因：'+html.escape((str(exc) or exc.__class__.__name__)[:220])+
                      '<br>按右邊「重試寫入」；或改用「複製協助全文」讓 Agent 自己接。')
                c2['btn'].setText('重試寫入');c2['btn'].setVisible(True)
        preview.setPlainText(_wizard_config_text(key))
        bump();return st['l2']

    def begin_verify():
        key=st['key']
        if notify.verification_state(key).startswith('已驗證'):
            tick();return
        st['takeover']=False
        notify.reset_verification(key)
        record=notify.start_verification(key,name=NAMES[key])
        st['token']=record['token'];st['waiting']=True;st['deadline']=time.time()+180
        QApplication.clipboard().setText(verification_prompt(key,record))
        paint(c3,AMBER,'等待中：驗證指令已複製。貼進 '+NAMES[key]+' 的<u>新對話</u>送出即可，這裡會自己變綠（180 秒）。')
        c3['btn'].setText('重新產生驗證碼');c3['btn'].setVisible(True)
        bump()

    def start():
        reset(combo.currentData())
        setup['agent']=st['key'];_wizard_save(parent)
        timer.start()
        if not probe():return
        if not configured():return
        key=st['key']
        if key=='doubao':
            if notify.verification_state(key).startswith('已驗證'):
                paint(c3,GREEN,'綠燈：已收到 '+NAMES[key]+' 的真實回執。')
                c3['btn'].setVisible(False)
            else:
                paint(c3,GRAY,'按上方「一鍵接管桌面自動安裝」：豆包會自動新增連接器、保存並呼叫 axi_verify；'
                      '若用下方手動備用方式，保存後按右邊「複製驗證指令」，在「本地電腦」模式的新對話送出，這裡會自動變綠。')
                c3['btn'].setText('複製驗證指令');c3['btn'].setVisible(True)
        elif _manual(key):
            paint(c3,GRAY,'還沒開始。按這一步右邊的「複製驗證指令」，貼進對話送出就自動檢測。')
            c3['btn'].setText('複製驗證指令');c3['btn'].setVisible(True)
        else:
            begin_verify()
        if key=='doubao' and auto_once and not st.get('auto_fired'):
            st['auto_fired']=True
            QTimer.singleShot(600,start_takeover)

    def tick():
        if not st['l1'] or not st['key']:return
        key=st['key']
        label=notify.verification_state(key)
        if label.startswith('已驗證'):
            if not st['l3']:
                paint(c3,GREEN,'綠燈：已收到 '+NAMES[key]+' 的真實回執。')
            if key=='doubao' and not st.get('l2'):
                st['l2']=True
                paint(c2,GREEN,'綠燈：豆包已真實回執，配置已生效，不必再按複製按鈕。')
            st['l3']=True;st['l4']=True;st['waiting']=False
            c3['btn'].setVisible(False)
            paint(c4,GREEN,'綠燈：阿蜥已舉牌並畫完牌面。連動完成，之後所有任務通知都會走這條路。')
            if key=='doubao':
                st['takeover']=False
                db_status.setText('豆包已自動完成連接器安裝並通過真實回執，連動完成。')
                db_takeover.setText('豆包已連動完成 ✓');db_takeover.setEnabled(False)
                rule_tip.setText('<b>最後一步：</b>按右下「複製豆包長期規則」，貼進豆包對話送出一次，'
                                 '之後完成任務、失敗或需要確認時才會主動舉牌。若新對話沒自動帶入工具，在輸入框打 <b>@axi</b> 選取。')
                rule_tip.setVisible(True)
            setup['seen']=True;_wizard_save(parent)
            bump();return
        if label.startswith('已收到'):
            st['l3']=True;st['waiting']=False
            paint(c3,GREEN,'綠燈：已收到 '+NAMES[key]+' 的真實回執（不是自報）。')
            paint(c4,AMBER,'阿蜥正在舉牌…');bump();return
        if st['waiting'] and time.time()>st['deadline']:
            st['waiting']=False;st['l3']=False;st['takeover']=False
            paint(c3,RED,'紅燈：180 秒內沒收到回執。<br>依序只做這三件事：① 確認剛才那條訊息真的送出了；'
                  '② 在 Agent 的 MCP 頁確認 axi 是「已啟用」且工具 3/3；③ 關掉舊對話，開全新對話再貼一次。'
                  '<br>按右邊「重新產生驗證碼」即可重來。')
            if key=='doubao':
                db_status.setText('等待逾時：請確認豆包已收到接管指令，或按「一鍵接管桌面自動安裝」重新送出。')
            c3['btn'].setText('重新產生驗證碼');c3['btn'].setVisible(True);bump()

    def on_go():start()

    def on_agent():
        if st['key']==combo.currentData():return
        reset(combo.currentData());setup['agent']=st['key'];_wizard_save(parent)

    def open_db_clicked():
        if open_doubao():db_status.setText('已幫你打開豆包。手動備用：左側「插件 · 技能」→「插件」頁右上「+ 添加」→「新建自定義連接器」；'
                                             '傳輸類型選 HTTP，照上方 1–4 項貼名稱和 URL（Headers 留空）。')
        else:db_status.setText('找不到豆包程式，請手動切到豆包工作；傳輸類型選 HTTP，照上方 1–4 項貼名稱和 URL（Headers 留空）。')

    def copy_rule_clicked():
        QApplication.clipboard().setText(long_rule_text(st['key']))
        rule_tip.setText('已複製長期規則（'+NAMES[st['key']]+'）。貼進豆包對話送出，讓它記住即可。')
        rule_tip.setVisible(True)

    for field,button in db_rows:
        button.clicked.connect(lambda _c=False,f=field,b=button:copy_field(f,b))
    db_takeover.clicked.connect(start_takeover)
    db_open.clicked.connect(open_db_clicked)
    db_seq.clicked.connect(seq_clicked)
    c1['btn'].clicked.connect(lambda:(probe() and configured()))
    c2['btn'].clicked.connect(configured)
    c3['btn'].clicked.connect(begin_verify)
    go.clicked.connect(on_go)
    combo.currentIndexChanged.connect(lambda _i:on_agent())
    toggle.toggled.connect(lambda on:preview.setVisible(on))
    diag.clicked.connect(lambda:guide.show_diagnostics(parent))
    assist.clicked.connect(lambda:QApplication.clipboard().setText(assistance(st['key'])))
    rule_btn.clicked.connect(copy_rule_clicked)
    close.clicked.connect(q.accept)
    timer.timeout.connect(tick)

    reset(start_key)
    q.finished.connect(timer.stop)
    QTimer.singleShot(400,start)
    q.exec()
