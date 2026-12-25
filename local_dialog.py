"""Local text chat, daily lookup and model settings; UI updates on Qt thread."""
import queue, threading
from PySide6.QtCore import QTimer,Qt
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QLabel,QComboBox,QPushButton,
                               QTextEdit,QLineEdit,QDoubleSpinBox,QCheckBox,QMessageBox)
from local_ai import (MODELS,MODEL_TIERS,model_name,chat,installed_models,pull_model,tier_of,persona_text,DEFAULT_PERSONA_TEXT)
from language_policy import LanguageSession,preferred_locale,strong_detection,HAN,KANA,HANGUL

def edit_persona(cfg,parent=None):
    """人物设定编辑框，托盘菜单与本地 AI 面板共用。保存成功返回 True。"""
    from main import save_config
    dlg=QDialog(parent);dlg.setWindowTitle('阿蜥 · 人物设定');dlg.resize(620,560)
    dv=QVBoxLayout(dlg)
    dv.addWidget(QLabel('每行「项目：内容」，冒号后面就是可改的地方。保存后对话立即生效。'))
    edit=QTextEdit();edit.setPlainText(persona_text());dv.addWidget(edit)
    hint=QLabel('改「说话方式」那一行就能改自称（第一人称 / 第三人称）。自定义后，闲聊不再用写死台词，全部按这里的设定说话。想恢复出厂，点「恢复默认」再保存。')
    hint.setWordWrap(True);dv.addWidget(hint)
    bar=QHBoxLayout();save=QPushButton('保存');reset=QPushButton('恢复默认');cancel=QPushButton('取消')
    bar.addWidget(save);bar.addWidget(reset);bar.addWidget(cancel);dv.addLayout(bar)
    saved=[False]
    def do_save():
        text=edit.toPlainText().strip()
        if not text:
            QMessageBox.warning(dlg,'人物设定','内容不能为空。');return
        cfg.setdefault('persona',{})['text']=text
        save_config(cfg)
        saved[0]=True
        dlg.accept()
    def do_reset():
        edit.setPlainText(DEFAULT_PERSONA_TEXT)
    save.clicked.connect(do_save);reset.clicked.connect(do_reset);cancel.clicked.connect(dlg.reject)
    dlg.exec()
    return saved[0]

def edit_user_memory(parent=None):
    """查看/编辑阿蜥记住的关于你的资料。直接在对话里说「我叫X/我喜欢X」也会自动记。"""
    import user_memory as um
    dlg=QDialog(parent);dlg.setWindowTitle('阿蜥 · 关于我（长期记忆）');dlg.resize(560,520)
    dv=QVBoxLayout(dlg)
    dv.setSpacing(5)
    intro=QLabel('阿蜥会记住你亲口告诉它的资料，存本机 config.json，不上传。也可以直接跟它说「我叫小明」「我喜欢吃火锅」，它会自动记。')
    intro.setWordWrap(True)
    dv.addWidget(intro)
    dv.addSpacing(10)
    form=um.get_profile()
    rows={}
    for key,label in (('name','真实姓名 / 本名（可留空）'),('call','希望阿蜥怎么称呼你（例如 BIN哥）'),('identity','身份 / 职业')):
        dv.addWidget(QLabel(label))
        ed=QLineEdit(form.get(key,''));dv.addWidget(ed);rows[key]=ed
        dv.addSpacing(7)
    for key,label in (('likes','喜欢的东西'),('dislikes','不喜欢的东西'),('notes','其他关于你')):
        dv.addWidget(QLabel(label+'（每行一条）'))
        ed=QTextEdit();ed.setPlainText('\n'.join(form.get(key,[])));ed.setMaximumHeight(80)
        dv.addWidget(ed);rows[key]=ed
        dv.addSpacing(7)
    enabled=QCheckBox('让阿蜥记住并使用这些资料');enabled.setChecked(form.get('enabled',True))
    dv.addWidget(enabled)
    bar=QHBoxLayout();save=QPushButton('保存');clear=QPushButton('清空全部记忆')
    cancel=QPushButton('取消');bar.addWidget(save);bar.addWidget(clear);bar.addWidget(cancel);dv.addLayout(bar)
    saved=[False]
    def collect():
        out={'enabled':enabled.isChecked()}
        for k in ('name','call','identity'):out[k]=rows[k].text().strip()
        for k in ('likes','dislikes','notes'):
            out[k]=[x.strip() for x in rows[k].toPlainText().splitlines() if x.strip()]
        return out
    def do_save():
        um.set_profile(collect());saved[0]=True;dlg.accept()
    def do_clear():
        if QMessageBox.question(dlg,'清空记忆','确定删掉全部已记住的资料吗？此操作不可撤销。')==QMessageBox.Yes:
            um.clear_profile();saved[0]=True;dlg.accept()
    save.clicked.connect(do_save);clear.clicked.connect(do_clear);cancel.clicked.connect(dlg.reject)
    dlg.exec()
    return saved[0]


class LocalDialog(QDialog):
    def __init__(self,parent):
        super().__init__(parent);self.setWindowTitle('阿蜥 V2.6.8 · 免费本地 AI');self.resize(480,650);self.cfg=parent.cfg;self.history=[];self.events=queue.Queue();self.policy=LanguageSession(preferred_locale(self.cfg))
        l=QVBoxLayout(self);l.addWidget(QLabel('本地对话 · 不使用 API Key · 不上传录音'))
        l.addWidget(QLabel('语言模型（点按即下载并切换；下载一次永久可用）'))
        self.tier_buttons={};self.tier_notes={}
        row=QHBoxLayout()
        try:installed=installed_models()
        except Exception:installed=set()
        current=model_name(self.cfg)
        for tier in MODEL_TIERS:
            col=QVBoxLayout()
            btn=QPushButton(tier['label']);btn.setCheckable(True);btn.setChecked(tier['model']==current);btn.setMinimumHeight(34)
            btn.clicked.connect(lambda checked=False,t=tier:self.on_tier(t))
            note=QLabel();note.setWordWrap(True);note.setAlignment(Qt.AlignHCenter)
            note.setText(self._note(tier,current,installed))
            col.addWidget(btn);col.addWidget(note);row.addLayout(col)
            self.tier_buttons[tier['key']]=btn;self.tier_notes[tier['key']]=note
        l.addLayout(row)
        self.tip=QLabel('');self.tip.setWordWrap(True);l.addWidget(self.tip)
        self.persona_btn=QPushButton('人物设定（性格 / 说话方式 / 兴趣…）')
        self.persona_btn.clicked.connect(self.open_persona);l.addWidget(self.persona_btn)
        self.memory_btn=QPushButton('关于我 / 长期记忆（它记住的你的资料）')
        self.memory_btn.clicked.connect(self.open_memory);l.addWidget(self.memory_btn)
        l.addWidget(QLabel('点开可修改阿蜥的人设，每行「项目：内容」，保存后对话立即生效。'))
        l.addWidget(QLabel("默认对话语言（每次会话开始时；跟随系统会自动适配本机语言：中/英/日/韩）"))
        self.lang=QComboBox();self.lang.addItem("跟随系统语言（默认・自动适配本机）","system");self.lang.addItem("中文（简体）","zh_CN");self.lang.addItem("中文（繁體）","zh_TW");self.lang.addItem("English","en_US");self.lang.addItem("日本語","ja_JP");self.lang.addItem("한국어","ko_KR");self.lang.setCurrentIndex(max(0,self.lang.findData(self.cfg.get("local_ai",{}).get("language","system"))));l.addWidget(self.lang);self.lang.currentIndexChanged.connect(self.change_language)
        l.addWidget(QLabel('对话录音灵敏度阈值（越小越灵敏，非唤醒词阈值）'))
        self.threshold=QDoubleSpinBox();self.threshold.setDecimals(3);self.threshold.setRange(.002,.100);self.threshold.setSingleStep(.002);self.threshold.setValue(self.cfg.get('local_ai',{}).get('threshold',.006));l.addWidget(self.threshold);self.threshold.valueChanged.connect(self.save)
        self.net=QCheckBox('允許網頁搜尋、天氣、新聞與百科（只傳送查詢詞）');self.net.setChecked(self.cfg.get('daily_lookup',{}).get('enabled',True));l.addWidget(self.net);self.net.toggled.connect(self.save)
        self.city=QLineEdit(self.cfg.get('daily_lookup',{}).get('city',''));self.city.setPlaceholderText('預設天氣城市（可留空）');l.addWidget(self.city);self.city.editingFinished.connect(self.save)
        self.log=QTextEdit();self.log.setReadOnly(True);l.addWidget(self.log)
        self.msg=QLineEdit();self.msg.setPlaceholderText('输入消息…');l.addWidget(self.msg)
        self.send=QPushButton('发送');l.addWidget(self.send);self.send.clicked.connect(self.start);self.msg.returnPressed.connect(self.start)
        self.timer=QTimer(self);self.timer.timeout.connect(self.poll);self.timer.start(80)
    def _note(self,tier,current,installed):
        state='已下载' if tier['model'] in installed else '未下载'
        mark='● 使用中' if tier['model']==current else state
        return '%s\n%s\n%s'%(tier['model'],tier['size'],mark)
    def refresh_tiers(self,installed=None):
        current=model_name(self.cfg)
        if installed is None:
            try:installed=installed_models()
            except Exception:return
        for tier in MODEL_TIERS:
            self.tier_notes[tier['key']].setText(self._note(tier,current,installed))
            self.tier_buttons[tier['key']].setChecked(tier['model']==current)
    def on_tier(self,tier):
        # 统一走主窗口的模型选择：未安装先问确认，下载完自动启用。
        self.parent()._model_tier_select(tier,self)
    def open_persona(self):
        if edit_persona(self.cfg,self):
            self.tip.setText('人物设定已保存，对话立即生效。')
    def open_memory(self):
        if edit_user_memory(self):
            self.tip.setText('关于你的资料已保存，下次对话起生效。')
    def save(self,*args):
        from main import save_config
        self.cfg.setdefault('local_ai',{}).update(threshold=self.threshold.value(),language=self.lang.currentData());self.cfg['daily_lookup']={'enabled':self.net.isChecked(),'city':self.city.text().strip()[:80]};save_config(self.cfg)
    def change_language(self,*args):
        self.save();self.policy=LanguageSession(preferred_locale(self.cfg));self.history.clear()
    def start(self):
        text=self.msg.text().strip()
        if not text or not self.send.isEnabled():return
        # 用户嫌笨：文字询问 + 弹模型选择窗口，不占用模型回答。
        try:
            from local_ai import dumb_complaint
            if dumb_complaint(text):
                self.log.append('阿蜥：嘿嘿，是不是嫌我不够聪明呀？我这儿有三种脑子可以换，你要试试更好的吗？')
                self.msg.clear()
                QTimer.singleShot(200,self.parent()._offer_better_model)
                return
        except Exception:pass
        try:self.parent()._react_mood(text)
        except Exception:pass
        model=model_name(self.cfg);settings={'enabled':self.net.isChecked(),'city':self.city.text().strip(),'sources_callback':lambda hits:self.events.put(('sources',hits)), 'sources_clear':lambda:self.events.put(('sources',[]))};self.msg.clear();self.log.append('你：'+text.replace('&','&amp;').replace('<','&lt;').replace('>','&gt;'));self.send.setEnabled(False);self.lang.setEnabled(False)
        def work():
            try:
                detected="ja" if KANA.search(text) else "ko" if HANGUL.search(text) else "zh" if HAN.search(text) else "en"
                previous=self.policy.active;result=self.policy.handle(text,detected)
                if previous!=self.policy.active:self.history.clear()
                if result is None:result=chat(self.history,text,model,settings,language=self.policy.active,language_locale=self.policy.locale)
            except Exception as e:result='本地 AI 不可用：'+str(e)
            self.events.put(result)
        threading.Thread(target=work,daemon=True).start()
    def poll(self):
        # 一次处理掉当前所有事件，避免下载进度把聊天回复挤到后面。
        while True:
            try:result=self.events.get_nowait()
            except queue.Empty:break
            if isinstance(result,tuple) and result[0]=='sources':
                from html import escape
                self.parent()._last_web_sources=list(result[1])
                if result[1]:self.log.append('網路來源：'+'；'.join(escape(h.title)+' ('+escape(h.url)+')' for h in result[1]))
                continue
            self.log.append('阿蜥：'+result.replace('&','&amp;').replace('<','&lt;').replace('>','&gt;'));self.send.setEnabled(True);self.lang.setEnabled(True)
        # 下载中也要保持按钮可用状态与当前模型一致。
        current=model_name(self.cfg)
        for tier in MODEL_TIERS:self.tier_buttons[tier['key']].setChecked(tier['model']==current)
