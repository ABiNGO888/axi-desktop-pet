"""Session-scoped language selection. Recognition hints never authorize switching."""
import os
import re
import locale
from functools import lru_cache

SUPPORTED={'zh','en','ja','ko'}  # Installed SenseVoice ASR + MeloTTS voices (zh_en/ja/ko).
TTS_VOICES={'zh':'vits-melo-tts-zh_en','en':'vits-melo-tts-zh_en','ja':'vits-melo-tts-ja','ko':'vits-melo-tts-ko'}
NAMES={'zh':'中文','en':'英文','ja':'日文','ko':'韓文','yue':'粵語','fr':'法文','es':'西班牙文','de':'德文'}
EN_NAMES={'zh':'Chinese','en':'English','ja':'Japanese','ko':'Korean','yue':'Cantonese','fr':'French','es':'Spanish','de':'German'}
ALIASES={'zh':r'中文|普通話|普通话|國語|国语|mandarin|chinese','en':r'英文|英語|英语|english','ja':r'日文|日語|日语|Japanese','ko':r'韓文|韩文|韓語|韩语|Korean','yue':r'粵語|粤语|廣東話|广东话|Cantonese','fr':r'法文|法語|法语|French','es':r'西班牙文|西班牙語|西班牙语|Spanish','de':r'德文|德語|德语|German'}
HAN=re.compile(r'[\u3400-\u9fff]'); KANA=re.compile(r'[\u3040-\u30ff\uff66-\uff9f]'); HANGUL=re.compile(r'[\u1100-\u11ff\u3130-\u318f\uac00-\ud7af]')

def system_locale():
    # Windows: read the real OS locale first. Qt's QLocale.system() follows the
    # LANG env var, which terminals often set to en_US.UTF-8 even on a zh-CN
    # machine — that made "follow system language" wrongly resolve to English.
    if os.name=='nt':
        try:
            import ctypes
            buf=ctypes.create_unicode_buffer(85)
            # GetUserDefaultLocaleName returns e.g. zh-CN / en-US / zh-TW.
            if ctypes.windll.kernel32.GetUserDefaultLocaleName(buf,len(buf)):
                return buf.value.replace('-','_')
        except (AttributeError,OSError,ValueError):
            pass
    try:
        from PySide6.QtCore import QLocale
        return QLocale.system().name()
    except (ImportError,RuntimeError):
        return locale.getlocale()[0] or 'zh_CN'

def preferred_locale(cfg=None):
    setting=(cfg or {}).get('local_ai',{}).get('language','system')
    return system_locale() if setting=='system' else setting

def base_language(tag):
    tag=str(tag or '').lower().replace('-','_'); base=tag.split('_')[0]
    if base in SUPPORTED:return base
    # 本机语言是其他语系（fr_FR 等）时退回英文，避免硬掰成中文。
    if tag in ('','zh') or base in ('zh','cn','yue'):return 'zh'
    return 'en'

def traditional(tag):
    return any(x in str(tag).lower().replace('-','_').split('_') for x in ('tw','hk','mo','hant'))

@lru_cache(maxsize=2)
def converter(style):
    from opencc import OpenCC
    return OpenCC(style)

def localize(text,lang,tag):
    if lang!='zh':return text
    try:return converter('s2t' if traditional(tag) else 't2s').convert(text)
    except ImportError:return text  # Legacy environments; installer adds OpenCC.

def language_tag(tag):
    return str(tag or '').strip().lower().replace('<|','').replace('|>','').replace('_','-').split('-')[0]

def explicit_target(text):
    # Require a switch/speaking intent, not merely discussing a language.
    raw=str(text or '')
    for lang,aliases in ALIASES.items():
        name='(?:'+aliases+')'
        if re.search(r'(?:切換|切换|改用|換成|换成|換個|换个|用|講|讲|說|说|聊|switch\s+to\s+|speak\s+|talk\s+in\s+|respond\s+in\s+)\s*'+name+r'(?:\b|(?=[\u3400-\u9fff])|$)',raw,re.I) or re.search(name+r'\s*(?:聊天|對話|对话|回答|交流)',raw,re.I):
            return lang
    if re.search(r'日本語(?:で|に)(?:話|答|会話|して|切り替|切替|変更)|日本語(?:で|に)お願い',raw):return 'ja'
    if re.search(r'한국어(?:로)?\s*(?:말|이야기|대화|바꿔|전환|해)|한국어로\s*부탁',raw):return 'ko'
    return None

def strong_detection(text,tag):
    if tag=='en':return len(re.findall(r"[A-Za-z]+(?:'[A-Za-z]+)?",text))>=3 and not HAN.search(text)
    if tag=='ja':return len(KANA.findall(text))>=4
    if tag=='ko':return len(HANGUL.findall(text))>=4
    if tag=='zh':return len(HAN.findall(text))>=4 and not KANA.search(text) and not HANGUL.search(text)
    return False

def valid_reply(text,lang):
    s=str(text or '')
    if lang=='zh':return not KANA.search(s) and not HANGUL.search(s) and bool(HAN.search(s))  # Chinese with Latin names/terms is fine.
    if lang=='en':return not HAN.search(s) and not KANA.search(s) and not HANGUL.search(s) and bool(re.search('[A-Za-z]',s))
    if lang=='ja':return bool(KANA.search(s)) and not HANGUL.search(s)
    if lang=='ko':return bool(HANGUL.search(s)) and not KANA.search(s)
    return not KANA.search(s) and not HANGUL.search(s) and bool(HAN.search(s))

CONF_PUNCT=re.compile(r"[\s。！!，,？?、.~～…「」『』\"'“”‘’()（）:：;；\-_/]+")
_YES={'好','好的','好呀','好啊','好喔','好嘞','是','是的','對','对','對的','对的','可以','行','確認','确认','確定','确定','同意','沒問題','没问题','嗯','嗯嗯','要','要的',
 'yes','yeah','yep','yup','sure','ok','okay','correct','certainly','ofcourse','yesplease','doyes','goahead','alright','right',
 'はい','うん','ええ','お願いします','おねがいします','切り替えて','きりかえて','了解','わかりました',
 '네','예','응','좋아요','좋아','그래요','그래','해줘','전환해줘','알겠어',
 'oui',"d'accord",'si','sí','claro','vale','ja','gerne'}
_NO={'不','不是','不用','不要','不必','不用了','不要了','不行','不好','算了','取消','否','免了','不要啦','先不用','先不要','不了',
 'no','nope','nah','cancel','notnow','nothanks','donot','dont','nevermind','stop','noway',
 'いいえ','いや','いやだ','やめて','やめ','結構です','けっこうです','大丈夫','だいじょうぶ','だめ','嫌','いらない','キャンセル',
 '아니요','아니오','아니','싫어요','싫어','괜찮아요','괜찮아','안돼','안돼요','취소','하지마',
 'non','no gracias','nein','neindanke','nicht'}

def confirmation(text):
    t=CONF_PUNCT.sub('',str(text or '')).lower()
    # “はい”だけ・“네”だけでも拾えるよう、記号と空白だけを除いて比較する。
    if not t:return None
    if t in _YES:return True
    if t in _NO:return False
    return None

# 确认/取消提示：一律用「对方刚才说的语言」来问，而不是继续用旧的会话语言。
PROMPTS={
 'zh':'你想改用{name}聊天嗎？請說「確認」或「取消」。',
 'yue':'你想唔想改用{name}傾偈？請講「確認」或者「取消」。',
 'en':'Do you want to switch to {name}? Please say yes or no.',
 'ja':'{name}に切り替えますか？「はい」か「いいえ」で答えてください。',
 'ko':'{name}로 바꿀까요? "예" 또는 "아니요"라고 대답해 주세요.',
 'fr':'Voulez-vous passer en {name} ? Dites oui ou non.',
 'es':'¿Quieres cambiar a {name}? Di sí o no.',
 'de':'Möchtest du auf {name} wechseln? Sag bitte Ja oder Nein.',
}
LANG_NAMES={
 'zh':NAMES,'yue':{'zh':'中文','en':'英文','ja':'日文','ko':'韓文','yue':'粵語','fr':'法文','es':'西班牙文','de':'德文'},
 'en':EN_NAMES,
 'ja':{'zh':'中国語','en':'英語','ja':'日本語','ko':'韓国語','yue':'広東語','fr':'フランス語','es':'スペイン語','de':'ドイツ語'},
 'ko':{'zh':'중국어','en':'영어','ja':'일본어','ko':'한국어','yue':'광둥어','fr':'프랑스어','es':'스페인어','de':'독일어'},
 'fr':{'zh':'le chinois','en':"l'anglais",'ja':'le japonais','ko':'le coréen','yue':'le cantonais','fr':'le français','es':"l'espagnol",'de':"l'allemand"},
 'es':{'zh':'el chino','en':'el inglés','ja':'el japonés','ko':'el coreano','yue':'el cantonés','fr':'el francés','es':'el español','de':'el alemán'},
 'de':{'zh':'Chinesisch','en':'Englisch','ja':'Japanisch','ko':'Koreanisch','yue':'Kantonesisch','fr':'Französisch','es':'Spanisch','de':'Deutsch'},
}
ACCEPTED={
 'zh':'好呀，我們現在用{name}聊天！',
 'en':"Sure! Let's chat in {name} now.",
 'ja':'{name}でお話ししましょう！',
 'ko':'좋아요! 이제 {name}로 이야기해요.',
}
DECLINED={
 'zh':'好的，我們繼續用{cur}。',
 'en':'Okay, let us keep using {cur}.',
 'ja':'わかりました。{cur}のまま話すね。',
 'ko':'알겠어요. 계속 {cur}로 이야기할게요.',
 'fr':"D'accord, continuons en {cur}.",
 'es':'De acuerdo, seguimos en {cur}.',
 'de':'Alles klar, wir bleiben bei {cur}.',
 'yue':'好呀，我哋繼續用{cur}。',
}
UNSUPPORTED={
 'zh':'目前離線語音只支援中文和英文，我們先保持原語言吧。',
 'en':'Offline speech currently supports only Chinese and English. Let us keep our current language.',
 'ja':'ごめんね、今のオフライン音声は中国語と英語だけなんだ。今の言語のまま続けるね。',
 'ko':'미안해요, 지금 오프라인 음성은 중국어와 영어만 지원해요. 지금 언어로 계속 이야기할게요.',
 'fr':"La voix hors ligne ne prend en charge que le chinois et l'anglais pour le moment. Gardons notre langue actuelle.",
 'es':'La voz sin conexión solo admite chino e inglés por ahora. Sigamos con el idioma actual.',
 'de':'Die Offline-Sprachausgabe unterstützt derzeit nur Chinesisch und Englisch. Bleiben wir bei unserer Sprache.',
 'yue':'而家離線語音只支援中文同英文，我哋保持原本嘅語言先啦。',
}

def lang_name(say_lang,target,locale='zh_CN'):
    names=LANG_NAMES.get(say_lang) or LANG_NAMES['en']
    name=names.get(target) or NAMES.get(target) or str(target)
    return localize(name,'zh',locale) if say_lang=='zh' else name

class LanguageSession:
    def __init__(self,tag='zh_CN'):
        self.locale=tag;self.active=base_language(tag);self.pending=None;self.pending_lang=None
    def phrase(self,zh,en):return localize(zh if self.active=='zh' else en,self.active,self.locale)
    def _say(self,table,lang,**kw):
        text=(table.get(lang) or table.get('en') or table.get('zh') or '')
        try:text=text.format(**kw)
        except Exception:pass
        return localize(text,'zh',self.locale) if lang=='zh' else text
    def _say_prompt(self,lang,target):
        tpl=PROMPTS.get(lang) or PROMPTS['en']
        text=tpl.format(name=lang_name(lang,target,self.locale))
        return localize(text,'zh',self.locale) if lang=='zh' else text
    def prompt(self,target,ask_lang=None):
        return self._say_prompt(ask_lang if ask_lang in PROMPTS else self.active,target)
    def handle(self,text,detected=''):
        """Return a local spoken response, or None to pass text to the LLM."""
        target=explicit_target(text)
        asked=detected if detected in PROMPTS else ''
        if self.pending:
            plang=self.pending_lang if self.pending_lang in PROMPTS else self.active
            decision=confirmation(text)
            if decision is True:
                target=self.pending;self.pending=None;self.pending_lang=None
                if target not in SUPPORTED:return self._say(UNSUPPORTED,plang)
                self.active=target
                return self._say(ACCEPTED,target,name=lang_name(target,target,self.locale))
            if decision is False:
                self.pending=None;self.pending_lang=None
                return self._say(DECLINED,plang,cur=lang_name(plang,self.active,self.locale))
            # Unrelated speech cancels the proposal, not the current language.
            # An explicit different request may replace it; otherwise ask again only for foreign speech.
            old=self.pending;oldlang=plang;self.pending=None;self.pending_lang=None
            if target is None and strong_detection(text,detected) and detected!=self.active:
                self.pending=old;self.pending_lang=oldlang
                return self._say_prompt(asked or oldlang,old)
        if target is None and detected!=self.active and strong_detection(text,detected):target=detected
        if target in NAMES and target!=self.active:
            self.pending=target
            self.pending_lang=asked or self.active
            return self._say_prompt(self.pending_lang,target)
        return None
