"""Recognize names by sound, not the ASR engine's choice of characters."""
import re, unicodedata
from functools import lru_cache

# Common ASR spellings work even before the optional pronunciation lookup.
FIRST=set('阿啊呵吖錒锕')
SECOND=set('西蜥希夕兮吸溪汐熙曦晰昔惜析嘻嘻嬉稀膝犀悉息奚僖禧熹蹊皙淅硒唏欷浠栖棲樨蟋螅鼷郗羲翕歙醯穸粞矽锡錫席習习襲袭媳息洗喜戲戏細细係系繫')

def compact(text):
    return re.sub(r'[\W_]+','',unicodedata.normalize('NFKC',str(text)).casefold())

def _sound(ch,expected):
    if ch in (FIRST if expected=='a' else SECOND):return True
    try:
        from pypinyin import pinyin, Style
        return expected in pinyin(ch,style=Style.NORMAL,heteronym=True)[0]
    except (ImportError,IndexError,TypeError):return False

def name_count(text):
    """Accept one or two complete names, never arbitrary sentences containing 西."""
    s=compact(text)
    if s in ('axi','axiaxi'):return 2 if s=='axiaxi' else 1
    # English letter C / romanized xi are sometimes returned by mixed-language ASR.
    s=s.replace('asee','阿西').replace('asea','阿西').replace('asi','阿西').replace('axi','阿西').replace('ac','阿西').replace('see','西').replace('xi','西').replace('c','西')
    if len(s) not in (2,4):return 0
    return len(s)//2 if all(_sound(s[i],'a') and _sound(s[i+1],'xi') for i in range(0,len(s),2)) else 0

@lru_cache(maxsize=256)
def _pinyins(ch):
    try:
        from pypinyin import pinyin, Style
        return tuple(pinyin(ch,style=Style.NORMAL,heteronym=True)[0])
    except (ImportError,IndexError,TypeError):return ()

def _loose_part(ch,expected):
    """Fuzzy fallback for short ASR errors: 阿信/阿星/阿行/阿香/阿夏/阿谢/阿现/阿且..."""
    pys=_pinyins(ch)
    if expected=='a':
        return any((p in ('a','ya','wa','ha','la','na','ta','da','ga','ka','ma','fa','ba','pa','za','ca','sa','zha','cha','sha')
                    or p.endswith('a')) for p in pys)
    for p in pys:
        for ini in ('zh','ch','sh','z','c','s','j','q','x'):
            if p.startswith(ini) and p[len(ini):].startswith('i'):return True
    return False

def _loose_name(two):
    return len(two)==2 and _loose_part(two[0],'a') and _loose_part(two[1],'xi')

def _loose_double_inside(s):
    """Find 'a-xi a-xi' sounding 4-char window anywhere in a short ASR sentence."""
    for i in range(0,max(0,len(s)-3)):
        w=s[i:i+4]
        if _loose_name(w[:2]) and _loose_name(w[2:4]):return True
    return False

def longbao_count(text):
    """Count '龙宝' (or pinyin long+bao) occurrences in a short wake phrase."""
    s=compact(text).replace('longbao','龙宝').replace('long bao','龙宝')
    n=0; i=0
    while i+1 < len(s):
        a,b=s[i],s[i+1]
        if a in '龙龍隆咙笼珑' and b in '宝寶保饱堡葆': n+=1; i+=2; continue
        pa,pb=_pinyins(a),_pinyins(b)
        if any(p=='long' for p in pa) and any(p=='bao' for p in pb): n+=1; i+=2; continue
        i+=1
    return min(n,2)


def fallback_count(text,keyword_hits,name='axi'):
    raw=str(text or '').strip()
    if name=='loongbao' or name=='loonbao':
        return longbao_count(raw)
    # English wake: "Axi" / "Axi Axi" / "Hey Axi" / "OK Axi, open calculator"
    m=re.match(r'^\s*(?:(?:hey|ok|okay|hi)\s+)?(?:axi|阿西|阿蜥)(?:[\s,.!，。！]+(?:axi|阿西|阿蜥))?',raw,re.I)
    if m and re.search(r'axi',m.group(0),re.I):
        early=2 if len(re.findall(r'axi',m.group(0),re.I))==2 else 1
        if early==2:return 2
        if not keyword_hits:return 1
    # English wake: "Hey Axi" / "OK Axi" / "Axi Axi" → strip the greeting prefix.
    s=re.sub(r'^(?:hey|ok|okay)(?=a(?:xi|see|sea|si))','',compact(text))
    count=name_count(s)
    # SenseVoice often appends words to the same breath. A complete leading
    # double name is enough; a lone name embedded in a sentence is not.
    if count<2:
        for n in range(4,min(12,len(s))+1):
            if name_count(s[:n])==2:
                count=2;break
    # Short wake words are often mistranscribed by SenseVoice (阿信阿信/阿星阿星/
    # 阿行阿信/阿香阿信...). Accept a fuzzy a-xi a-xi window anywhere.
    if count<2 and _loose_double_inside(s):
        count=2
    return count if count==2 or (count==1 and not keyword_hits) else 0

def strip_name(text):
    s=compact(text)
    for n in (4,2):
        if len(s)>n and name_count(s[:n])==n//2:return s[n:]
    return s

class WakeSequence:
    """One source of truth for the 3-second interval, using captured audio time."""
    def __init__(self,seconds=3.):self.seconds=seconds;self.first=None
    def reset(self):self.first=None
    def hit(self,count,at):
        if count>=2 or (self.first is not None and 0<=at-self.first<=self.seconds):
            self.reset();return 'double'
        self.first=at;return 'single'
