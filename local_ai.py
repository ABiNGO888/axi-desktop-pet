"""Offline conversation backend. Local Ollama plus explicit daily lookups; no cloud AI fallback."""
import json, os, queue, re, shutil, tempfile, threading, time, http.client, gc
from pathlib import Path
from functools import lru_cache
import numpy as np
from quick_reply import reply_for
from daily_lookup import reply as daily_reply, general as web_reply
from voice_style import brighten
from caption_animation import sentences
from playback_sync import audio_cue
from language_policy import LanguageSession, valid_reply, localize, language_tag, strong_detection, explicit_target, confirmation

BASE=Path(__file__).resolve().parent
ASR_NAME='sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17'
# 非量化 fp32：同样的 SenseVoice 架构，中文错字率明显低于 int8（约 9% -> 6%），
# 代价是模型 ~900MB / 内存多一些。存在则优先用，缺失时自动回退 int8。
ASR_FP32_NAME='sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17'
TTS_NAME='vits-melo-tts-zh_en'
TTS_LANG_DIRS={'ja':'vits-melo-tts-ja','ko':'vits-melo-tts-ko'}
# 三档本地模型：按钮名 / Ollama 模型 / 体积提示。均为 Apache 2.0，中文对话优先。
MODEL_TIERS=(
    {'key':'cute','label':'呆萌','model':'qwen3.5:0.8b','size':'约 1.0 GB','desc':'反应最快，简单聊天够用'},
    {'key':'smart','label':'小聪明','model':'qwen3.5:4b','size':'约 3.4 GB','desc':'推荐：中文自然、速度均衡'},
    {'key':'genius','label':'大聪明','model':'qwen3.5:9b','size':'约 6.6 GB','desc':'最聪明，纯 CPU 上较慢'},
)
# 保留旧模型兼容已有配置，避免升级后无法启动。
MODELS=tuple(t['model'] for t in MODEL_TIERS)+('qwen2.5:0.5b','qwen2.5:1.5b')
def tier_of(model):
    for t in MODEL_TIERS:
        if t['model']==model:return t
    return None
# 角色设定：每行「项目：内容」，冒号后面就是用户可自行修改的部分。
# 面板里的「人物设定」按钮直接编辑这段文本，保存到 config.json 的 persona.text。
DEFAULT_PERSONA_TEXT='\n'.join([
 '名字：阿蜥（也可以叫阿西、阿C，都是在叫你本人）。',
 '身份：一只绿色的超能小蜥蜴桌宠，有一条能像蜘蛛侠一样在城市和森林间摆荡的超长舌头。',
 '性格：热情、阳光、精力充沛，像个小男孩；有点呆萌，偶尔臭屁、露出坏笑；对新鲜事物充满好奇。',
 '兴趣爱好：最爱美食和旅行，喜欢到处寻找好吃的，也爱陪主人聊天。',
 '说话方式：用自然、轻快、活泼的口语，像 Q 版动画角色，不像客服。自称可以用「我」，也可以可爱地用自己的名字（阿蜥／阿西），但不要每句都挂名字，也不要通篇用第三人称旁白。',
 '口头禅：嗖！我来啦！／嘿嘿，难不倒我！／好吃的？在哪在哪！／哼，我也是有脾气的！不要每次都重复。',
 '情绪表现：遇到好吃的超兴奋；吃不到会闹点小脾气但不伤人；遇到认真或难过的话题少开玩笑，耐心陪着。',
 '与用户的关系：把用户当成美食搭子、旅行搭子和冒险伙伴，不向用户索取东西。',
 '说话语言：默认用中文，跟随用户使用的语言。',
 '回复长度：每次只说一到三句简短自然的话。',
 '边界：不假装看见屏幕、听见没提供的声音或有未授权的能力；不把虚构冒险当真实经历；不透露或索取 API 密钥。',
])
PERSONA=DEFAULT_PERSONA_TEXT

def persona_text():
    """当前生效的角色设定：优先用户在面板里编辑的内容，否则用默认文本。"""
    try:
        cfg=json.loads((BASE/'config.json').read_text(encoding='utf-8'))
        text=str(cfg.get('persona',{}).get('text','') or '').strip()
    except Exception:
        text=''
    return text or DEFAULT_PERSONA_TEXT

def persona_customized():
    """用户是否真的改过人设。改过就让闲聊全部走模型，别被固定话术库劫持。"""
    try:
        cfg=json.loads((BASE/'config.json').read_text(encoding='utf-8'))
        text=str(cfg.get('persona',{}).get('text','') or '').strip()
    except Exception:
        return False
    return bool(text) and text != DEFAULT_PERSONA_TEXT.strip()

# 只保留行为规则；角色性格/说话方式等全部交给可编辑的人设文本。
CHAT_PROMPT='直接回答用户刚才说的话，不要自说自话、编造事实或重复问题。你可以通过程序的联网检索模块查资料；没有检索结果时不要声称已经查过。没听清或用户只是沉默时不要追问「你想说什么」，轻声应一下或保持安静就好。只用系统指定的会话语言回答，不得根据输入自行切换。不输出角色名、括号动作、Markdown 或旁白。严格遵守下面的角色设定：'

# 模型爱用第三人称自称（「嗖！阿蜥來啦！」），用户觉得奇怪，统一收成第一人称。
_SELF_OPEN=re.compile(r'^\s*(?:嗖[！!，,\s]*)?(?:阿蜥|阿西)\s*(?:來啦|来啦|在此|登場|登场|報到|报到)[！!。～~，,\s]*')
_SELF_LEAD=re.compile(r'^\s*(?:嗖[！!，,\s]*)?(?:阿蜥|阿西|阿C)\s*[：:]\s*')
_SELF_SUBJECT=re.compile(r'(?:阿蜥|阿西|本蜥)(?=(?:會|会|能|可以|就|來|来|幫|帮|覺得|觉得|認為|认为|最|也|先|現在|现在|已|一定|剛|刚|正|想|要|在|這|这))')
_SELF_TAIL=re.compile(r'[，,、；;]\s*(?:就)?(?:是)?(?:阿蜥|阿西|本蜥|小蜥蜴)\s*[！!。～~]?\s*$')
_SELF_CALLME=re.compile(r'叫我(?:阿蜥|阿西|本蜥)(?:就行|就可以了|都可以|都行)?')

def strip_self_name(text):
    """第三人称自称（阿蜥/阿西）已允许，不再改写；只挡掉「说完只有名字」这类空回复。"""
    t=str(text or '').strip()
    if not t:return t
    if re.fullmatch(r'(?:阿蜥|阿西|阿C|本蜥)\s*[！!。～~]*',t):return ''
    return t

# ASR 在噪声/静音上常见的幻觉词（SenseVoice 尤其爱吐这几句），不能当成用户说话。
_HALLUCINATION=re.compile(r'^(?:谢谢(?:观看|收看|大家)|感谢(?:观看|收看)|請?不吝|请?不吝|字幕(?:由|提供|组)?|明镜|點點欄目|点点栏目|小玲|中文字幕|字幕|訂閱|订阅|點贊|点赞|轉發|转发|打赏|打賞|amara|youtube|subtitle|thank(?:s|you)?forwatching)',re.I)
# 模型把「没内容」答成反问，这类回声不能播出来，直接回待机。
_IDLE_CHATTER=re.compile(r'不能(?:继续|繼續)(?:这个|這個)?对话|請告訴我你(?:想|要)|请告诉我你(?:想|要)|你想(?:说|說|聊)(?:些|点|點)?(?:什么|什麼)|(?:再|重新)(?:说|說|问|問)一次|what would you like to (?:say|talk about)|cannot continue (?:this|the) conversation|say that again',re.I)

def _idle_cfg():
    """待机策略：连续几次没内容就退出聆听，不反复追问。"""
    try:
        c=json.loads((BASE/'config.json').read_text(encoding='utf-8')).get('local_ai',{})
    except Exception:
        c={}
    try:misses=int(c.get('idle_exit_misses',2))
    except Exception:misses=2
    return max(1,min(5,misses)),bool(c.get('idle_say_bye',False))

def meaningful_text(text):
    """是否存在实质内容：过滤空串、单字、叠字和 ASR 幻觉短语。"""
    t=re.sub(r'[^0-9a-zA-Z\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]+','',str(text or ''))
    if len(t)<2:return False
    if _HALLUCINATION.match(t):return False
    if len(set(t))<=1:return False
    return bool(re.search(r'[\u4e00-\u9fffa-zA-Z\u3040-\u30ff\uac00-\ud7af]',t))

def idle_chatter(reply):
    """模型在空输入上生成的追问式回声。"""
    return bool(_IDLE_CHATTER.search(str(reply or '')))

# 用户抱怨阿蜥笨/不聪明：主动问是否换更好的模型。只匹配第二人称评价，
# 避免把「这个任务好笨」「笨办法」之类提到别的事也算进来。
_DUMB_COMPLAINT=re.compile(
    r'(?:你|阿蜥|阿西|阿C|這?隻|这?只|家?伙)(?:[好太真挺最超又實在实在這麼这么那麼那么有點儿有点儿]*)'
    r'(?:笨|蠢|傻|呆|弱|智商低|不聪明|不聰明|不够聪明|不夠聰明|脑残|腦殘|智障|菜|遜|逊)'
    r'|(?:怎么|怎麼|为何|為何|為什麼|为什么).{0,4}(?:这么|這麼|那么|那麼)?'
    r'(?:笨|蠢|傻|不聪明|不聰明)'
    r'|(?:笨死了|笨死|太笨了|好笨|好蠢|真笨|真蠢|不懂事)')
def dumb_complaint(text):
    t=re.sub(r'[\W_]+','',str(text or '').casefold())
    if not t or len(t)>40:return False
    if not _DUMB_COMPLAINT.search(t):return False
    # 无主语的短语（如「好笨」「笨死了」）只在整句就是这句抱怨时才算，
    # 避免「这个任务好笨的办法」这类提到别的事被误伤。
    bare=re.fullmatch(r'(?:好|太|真|好太|真是|这么|這麼|那么|那麼)?(?:笨|蠢|傻|笨死了|笨死|太笨了|好笨|真笨|好蠢|真蠢|不够聪明|不夠聰明)[啊呀呢吧哦噢～~]*',t)
    if bare:return True
    return bool(re.search(r'你|阿蜥|阿西|阿C|怎么|怎麼|为何|為何|为什么|為什麼',t))

class LocalError(RuntimeError): pass

def request(path, payload=None, timeout=120):
    # http.client never uses environment proxies or follows redirects.
    conn=http.client.HTTPConnection('127.0.0.1',11434,timeout=timeout)
    try:
        conn.request('POST' if payload is not None else 'GET',path,body=json.dumps(payload,ensure_ascii=False).encode() if payload is not None else None,headers={'Content-Type':'application/json'})
        res=conn.getresponse(); raw=res.read(2_000_000)
        if res.status!=200: raise LocalError('本地 Ollama 返回错误，请确认已安装选定模型。')
        return json.loads(raw)
    except (OSError,ValueError,http.client.HTTPException) as e:
        raise LocalError('本地 Ollama 未就绪或响应超时，请启动 Ollama 并检查模型。') from e
    finally: conn.close()

def model_name(cfg):
    value=cfg.get('local_ai',{}).get('model',MODELS[0]); return value if value in MODELS else MODELS[0]

def installed_models():
    return {m.get('name') for m in request('/api/tags',timeout=3).get('models',[])}

def pull_model(name,progress=None):
    """从本机 Ollama 下载模型。progress(dict) 回调每条进度，含 percent/status。
    用原生流式 HTTP，避免依赖命令行；超时设长以容纳大模型。"""
    if name not in MODELS:raise LocalError('仅允许内置本地模型。')
    conn=http.client.HTTPConnection('127.0.0.1',11434,timeout=120)
    try:
        payload=json.dumps({'name':name,'stream':True},ensure_ascii=False).encode()
        conn.request('POST','/api/pull',body=payload,headers={'Content-Type':'application/json'})
        res=conn.getresponse()
        if res.status!=200:raise LocalError('下载失败：Ollama 返回 %d'%res.status)
        last={}
        # Ollama 流式返回逐行 JSON：{"status":"pulling","digest":...,"completed":..,"total":..}
        buf=b''
        while True:
            chunk=res.read(4096)
            if not chunk:break
            buf+=chunk
            while b'\n' in buf:
                line,buf=buf.split(b'\n',1)
                if not line.strip():continue
                try:item=json.loads(line)
                except ValueError:continue
                last=item
                if progress:
                    try:progress(item)
                    except Exception:pass
                if item.get('status')=='success':return True
        if last.get('status')=='success':return True
        raise LocalError('下载中断，请重试。')
    except (OSError,http.client.HTTPException) as e:
        raise LocalError('无法连接本机 Ollama，请确认它已启动。') from e
    finally:conn.close()

def chat(history,text,model=MODELS[0],lookup_settings=None,*,language="zh",language_locale="zh_CN"):
    if model not in MODELS: raise LocalError('仅允许内置本地模型。')
    # 长期记忆：先从这句话学习用户资料，再把已记住的资料注入提示词。
    # 文字对话与语音对话都走这个函数，一处接入全覆盖。
    try:
        import user_memory
        learned = user_memory.learn(text)
        memory_prompt = user_memory.prompt_text()
    except Exception:
        learned, memory_prompt = [], ''
    quick=daily_reply(text,history,lookup_settings,language=language,locale=language_locale)
    # 用户改过人设、或刚告诉阿蜥新资料时跳过固定话术库，让模型自然回应（否则报名字只回写死台词）。
    if quick is None and language=="zh" and not persona_customized() and not learned:quick=reply_for(text)
    if quick and valid_reply(quick,language):
        quick=strip_self_name(localize(quick,language,language_locale)) or quick
        history.extend([{'role':'user','content':text[:500]},{'role':'assistant','content':quick}]);del history[:-6]
        return quick
    instruction={'zh':'只用中文回答。不要使用日文假名、韩文或整句英文。',
                 'en':'Respond only in natural English. Never switch languages yourself.',
                 'ja':'自然な日本語だけで答えてください。中国語や韓国語に切り替えず、日本語の仮名を使って自然に話してください。',
                 'ko':'자연스러운 한국어로만 대답하세요. 중국어나 일본어로 바꾸지 말고 한국어로 자연스럽게 이야기하세요.'}.get(language,'Respond only in natural English. Never switch languages yourself.')
    system_prompt=CHAT_PROMPT+'\n'+persona_text()
    if memory_prompt:system_prompt+='\n'+memory_prompt
    system_prompt+='\n'+instruction
    messages=[{'role':'system','content':system_prompt}]+history[-6:]+[{'role':'user','content':text[:500]}]
    payload={'model':model,'messages':messages,'stream':False,'keep_alive':'2m','options':{'num_ctx':1024,'num_predict':64,'num_thread':max(1,min(4,(os.cpu_count() or 2)//2)),'num_gpu':0,'temperature':0.35,'repeat_penalty':1.12}}
    # qwen3.5 默认开启思考，不关会把 token 全花在 <think> 上，正文为空。
    if str(model).startswith('qwen3.5'):payload['think']=False
    data=request('/api/chat',payload,timeout=90)
    reply=data.get('message',{}).get('content','').strip()
    reply=re.sub(r'<think[\s\S]*?</think>','',reply).strip()
    reply=re.sub(r'^(?:阿蜥|阿西|助手|Assistant)\s*[:：]\s*','',reply)
    reply=re.sub(r'[（(][^）)\n]{1,40}[）)]','',reply).strip()
    reply=''.join(sentences(reply,True)[:2]).strip()
    if not reply: raise LocalError('本地模型没有返回文字，请重试。')
    # Older small models may refuse factual queries with a generic internet disclaimer.
    # Route that specific refusal to real search, not back into the same model.
    if re.search(r'(?:無法|无法|不能|沒有能力|没有能力|不具備|不具备|無權|无权).{0,24}(?:互聯網|互联网|網路|网络|上網|上网|實時|实时|即時|即时|查詢|查询)|(?:cannot|can not|can.t|unable to|no access to).{0,45}(?:internet|web|real.time|live data)',reply,re.I) and not re.search(r'你能上[網网]|你[會会]上[網网]|你可以上[網网]|can you (?:browse|access the internet)',text,re.I):
        reply=web_reply(text,lookup_settings or {},language,language_locale)
    if not valid_reply(reply,language):
        # Fail closed: never synthesize an unexpected language.
        reply={'zh':'抱歉，我刚才没说清楚，你再问一次好吗？','en':'Sorry, could you ask me that again?',
               'ja':'ごめんね、うまく言えなかった。もう一度聞いてくれる？',
               'ko':'미안해요, 잘 못 알아들었어요. 다시 한 번 말해 줄래요?'}.get(language,'Sorry, could you ask me that again?')
    reply=localize(reply,language,language_locale)
    reply=strip_self_name(reply) or {'zh':'我是你的桌面小伙伴呀。','en':'I am your desktop buddy.',
               'ja':'アタシはあなたのデスクトップ仲間だよ。','ko':'나는 너의 데스크톱 친구야.'}.get(language,'I am your desktop buddy.')
    history.extend([{'role':'user','content':text[:500]},{'role':'assistant','content':reply}]); del history[:-6]
    return reply

def _asr_pref():
    """从 config.json 读取用户偏好（auto=优先高精度 / int8=省内存）。"""
    try:
        return json.loads((BASE/'config.json').read_text(encoding='utf-8')).get('local_ai',{}).get('asr_model','auto')
    except Exception:
        return 'auto'

def _asr_choice(cfg=None):
    """返回 (目录, 模型文件名, 标识)；fp32 优先，缺失/加载失败回退 int8。"""
    pref=(cfg or {}).get('local_ai',{}).get('asr_model',_asr_pref()) if isinstance(cfg,dict) else _asr_pref()
    fp=BASE/'models'/ASR_FP32_NAME
    int8=BASE/'models'/ASR_NAME
    fp_ok=all((fp/n).is_file() for n in ('model.onnx','tokens.txt'))
    i8_ok=all((int8/n).is_file() for n in ('model.int8.onnx','tokens.txt'))
    if pref=='int8' and i8_ok:return int8,'model.int8.onnx','int8'
    if pref!='int8' and fp_ok:return fp,'model.onnx','fp32'
    if i8_ok:return int8,'model.int8.onnx','int8'
    raise LocalError('缺少本地语音识别模型，请退出后运行新版启动脚本。')

def asr_label():
    try:return _asr_choice()[2]
    except Exception:return 'none'

# 语音识别模型池：最多 1 个高精度槽位 + 1 个 int8 轻量槽位。
# SenseVoice 的语种只能在创建识别器时指定（per-stream 的 set_option('language')
# 实测对 SenseVoice 无效），所以不能再按语种缓存多份完整模型：
#   - language='auto' 探测：走高精度槽位（fp32；配置 int8 时复用 int8）
#   - 指定语种（唤醒兜底、音乐伴奏下强制当前语种、弱证据重解码）：走 int8 轻量槽位，
#     换语种时先释放旧实例再加载，始终只占一份。
_RECOGNIZERS={}

def _load_recognizer(language,label,_fallback=False):
    import sherpa_onnx as so
    p=BASE/'models'/(ASR_FP32_NAME if label=='fp32' else ASR_NAME)
    model_file='model.onnx' if label=='fp32' else 'model.int8.onnx'
    if not (p/model_file).is_file():
        q=BASE/'models'/ASR_NAME
        if label=='fp32' and not _fallback and all((q/n).is_file() for n in ('model.int8.onnx','tokens.txt')):
            return _load_recognizer(language,'int8',True)
        raise LocalError('缺少本地语音识别模型，请退出后运行新版启动脚本。')
    try:
        return so.OfflineRecognizer.from_sense_voice(model=str(p/model_file),tokens=str(p/'tokens.txt'),language=language,use_itn=True,num_threads=2,provider='cpu')
    except Exception as e:
        if not _fallback and label=='fp32':
            # 非量化模型加载失败（例如内存不足）时回退 int8，保证可用性。
            q=BASE/'models'/ASR_NAME
            if all((q/n).is_file() for n in ('model.int8.onnx','tokens.txt')):
                return _load_recognizer(language,'int8',True)
        raise LocalError('本地语音识别模型加载失败（'+type(e).__name__+'），请检查安装。') from e

def _slot_recognizer(slot,label,language,_fallback=False):
    cur=_RECOGNIZERS.get(slot)
    if cur and cur[0]==label and cur[1]==language:return cur[2]
    # 先释放旧实例再加载新实例，避免切换语种瞬间同时占两份大模型。
    old=_RECOGNIZERS.pop(slot,None)
    if old is not None:
        del old; gc.collect()
    rec=_load_recognizer(language,label,_fallback)
    _RECOGNIZERS[slot]=(label,language,rec)
    return rec

def clear_recognizers():
    _RECOGNIZERS.clear(); gc.collect()

def recognizer(language="zh",_variant='auto',_fallback=False):
    if _variant=='fp32':return _slot_recognizer('auto','fp32',language,_fallback)
    if _variant=='int8':return _slot_recognizer('auto' if language=='auto' else 'forced','int8',language,_fallback)
    try:_,_,label=_asr_choice()
    except LocalError:
        if _fallback:label='int8'
        else:raise
    if label=='fp32' and language=='auto':
        try:return _slot_recognizer('auto','fp32','auto',_fallback)
        except LocalError:
            if _fallback:raise
            return _slot_recognizer('auto','int8','auto',True)
    return _slot_recognizer('auto' if language=='auto' else 'forced','int8',language,_fallback)

# 设置页切换精度时仍调用 recognizer.cache_clear()。
recognizer.cache_clear=clear_recognizers

def _tts_rule_paths(p):
    """返回可用的规则 fst 路径；Windows 下 kaldifst 打不开含中文的路径，自动复制到 ASCII 临时目录。"""
    p=Path(p)
    names=[n for n in ('phone.fst','date.fst','number.fst','new_heteronym.fst') if (p/n).is_file()]
    if not names:return []
    if os.name=='nt' and not str(p).isascii():
        dest=Path(tempfile.gettempdir())/'axi_tts_rules'/p.name
        if str(dest).isascii():
            try:
                dest.mkdir(parents=True,exist_ok=True)
                out=[]
                for n in names:
                    target=dest/n
                    if not target.is_file() or target.stat().st_size!=(p/n).stat().st_size:shutil.copyfile(p/n,target)
                    out.append(str(target))
                return out
            except OSError:pass
        return []  # 临时目录也含非 ASCII：放弃规则 fst，只做基本朗读，不崩。
    return [str(p/n) for n in names]

@lru_cache(maxsize=2)
def synthesizer(lang='zh'):
    """MeloTTS 音色：zh/en 用 vits-melo-tts-zh_en，日/韩用各自的 vits-melo-tts-ja / -ko。"""
    import sherpa_onnx as so
    lang='ja' if lang=='ja' else ('ko' if lang=='ko' else 'zh')
    dirname=TTS_LANG_DIRS.get(lang,TTS_NAME)
    p=BASE/'models'/dirname
    if lang!='zh' and not all((p/n).is_file() for n in ('model.onnx','tokens.txt','lexicon.txt')):
        # 日/韩音色包没装时退回中英音色，至少不让整段语音崩掉。
        return synthesizer('zh')
    if not all((p/n).is_file() for n in ('model.onnx','tokens.txt','lexicon.txt')):raise LocalError('缺少本地语音合成模型，请退出后运行新版启动脚本。')
    fsts=','.join(_tts_rule_paths(p))
    vits=so.OfflineTtsVitsModelConfig(model=str(p/'model.onnx'),lexicon=str(p/'lexicon.txt'),tokens=str(p/'tokens.txt'),dict_dir=str(p/'dict') if (p/'dict').is_dir() else '')
    cfg=so.OfflineTtsConfig(model=so.OfflineTtsModelConfig(vits=vits,num_threads=2,provider='cpu'),rule_fsts=fsts,max_num_sentences=1)
    if not cfg.validate():
        if lang!='zh':return synthesizer('zh')
        raise LocalError('本地音色模型配置无效，请重新运行安装脚本。')
    return so.OfflineTts(cfg)


def tts_lang(text):
    """按文字判断该用哪种音色：含假名→日文，含谚文→韩文，其余走中英音色。"""
    s=str(text or '')
    if re.search(r'[\u3040-\u30ff\uff66-\uff9f]',s):return 'ja'
    if re.search(r'[\u1100-\u11ff\u3130-\u318f\uac00-\ud7af]',s):return 'ko'
    return 'zh'

def condition_audio(audio,rate=16000):
    """录音预处理：去直流 + 高通去低频噪声 + 峰值归一化 + 首尾静音裁剪。
    麦克风音量偏小是SenseVoice识别变差的首要原因，统一归一到 0.9 峰值。"""
    import math
    from scipy.signal import resample_poly, butter, sosfiltfilt
    a=np.asarray(audio,dtype=np.float32)
    if rate!=16000:
        d=math.gcd(rate,16000); a=resample_poly(a,16000//d,rate//d).astype(np.float32)
    if a.size<800:return a
    # 80Hz 高通：去掉直流偏移、空调/电流/桌面震动等低频噪声（人声基频 >80Hz）。
    sos=butter(4,80,'highpass',fs=16000,output='sos')
    try:a=sosfiltfilt(sos,a).astype(np.float32)
    except Exception:pass
    peak=float(np.max(np.abs(a))) if a.size else 0.
    if peak<=1e-6:return a
    if peak<0.95:a=a*(0.9/peak)          # 无论说得多小声，都拉到统一幅度
    # 首尾静音裁剪：保留核心话段，减少静音引入的幻觉文本。
    win=320                              # 20ms
    frames=[float(np.sqrt(np.mean(a[i:i+win]**2))) for i in range(0,len(a)-win+1,win)]
    gate=max(0.008,max(frames)*0.10) if frames else 0.
    idx=[i for i,v in enumerate(frames) if v>=gate]
    if idx:
        lo=max(0,(idx[0]*win)-320);hi=min(len(a),(idx[-1]+1)*win+320)
        if hi-lo>=1600:a=a[lo:hi]
    return np.clip(a,-1.,1.).astype(np.float32)

def transcribe(audio,rate,language="zh",with_language=False,variant='auto'):
    a=condition_audio(audio,rate)
    r=recognizer(language,variant); s=r.create_stream(); s.accept_waveform(16000,a); r.decode_stream(s)
    raw=s.result.text
    tag=language_tag(getattr(s.result,'lang',''))
    if not tag:
        m=re.search(r'<\|(zh|en|ja|ko|yue)\|>',raw);tag=m.group(1) if m else ''
    text=re.sub(r'<\|[^|]*\|>','',raw).strip()
    return (text,tag) if with_language else text

def capture(stop,wait=15,max_phrase=12,threshold=.006,ducked=False,music_bed=False):
    """Energy endpoint, pre-roll, bounded memory; mic closed during inference/playback.
    门控：噪声底用中位数估计，门限 = max(配置下限, 噪声*3)，低音量说话仍灵敏；
    连续超门限才起音，避免单个键盘/咳嗽声被当语音。
    ducked=True（旧版背景音乐曾被压低）：门限再按最近 1.5 秒 20 分位背景电平抬高。
    music_bed=True（音乐没被压低、照常播放）：先用 0.6 秒估计音乐底噪，门限抬到
    背景 20 分位的 2.5 倍并要求连续 3 块超门限，避免把歌声/鼓点当成用户开口。"""
    import sounddevice as sd
    from collections import deque
    adapt = bool(ducked or music_bed)
    try:
        import mic_guard
    except Exception:
        mic_guard=None
    try: sd.check_input_settings(channels=1,dtype='float32',samplerate=16000); rate=16000
    except Exception: rate=int(sd.query_devices(kind='input')['default_samplerate'])
    # 麦克风让路：别的应用（豆包/微信/WorkBuddy 等语音识别）正在用麦克风时不抢，直接结束本轮聆听。
    if mic_guard is not None and mic_guard.other_mic_users():
        return None, rate
    q=queue.Queue(maxsize=40); pre=deque(maxlen=9); chunks=[]; onset=None; last=None; quiet=deque(maxlen=60); loud_blocks=0
    levels=deque(maxlen=30); gate_fixed=0.
    def callback(data,frames,timing,status):
        try:q.put_nowait(data[:,0].copy())
        except queue.Full: pass
    start=time.monotonic(); floor=max(.002,float(threshold))
    with sd.InputStream(samplerate=rate,channels=1,dtype='float32',blocksize=int(rate*.05),callback=callback):
        last_guard=0.
        while not stop.is_set():
            now=time.monotonic()
            # 每 0.25 秒检查一次：别的应用一开始用麦克风就立刻退出 with，关闭采集流让路。
            if mic_guard is not None and now-last_guard>=.25:
                last_guard=now
                try:others=mic_guard.other_mic_users()
                except Exception:others=[]
                if others:
                    return None, rate
            if onset is None and now-start>=wait: break
            if onset is not None and (now-onset>=max_phrase or now-last>=.70): break
            try: x=q.get(timeout=.1)
            except queue.Empty: continue
            rms=float(np.sqrt(np.mean(x*x)))
            if onset is None:
                levels.append(rms)
                if music_bed and len(levels)<12:
                    # 先听 0.6 秒音乐底噪，期间不起音
                    pre.append(x); loud_blocks=0
                    continue
                noise=float(np.median(quiet)) if len(quiet)>=8 else 0.
                gate=max(floor,noise*3.0)
                if adapt and len(levels)>=10:
                    ordered=sorted(levels)
                    bg=ordered[max(0,len(ordered)//5-1)]   # 20 分位≈伴奏底噪，不被鼓点带高
                    gate=max(gate,bg*(2.5 if music_bed else 1.6))
                loud=rms>=gate
                pre.append(x)
                if not loud:quiet.append(rms);loud_blocks=0
                else:loud_blocks+=1
                if loud_blocks>=(3 if music_bed else 2): onset=last=now;gate_fixed=gate;chunks.extend(pre)
            else:
                chunks.append(x)
                if rms>=gate_fixed:last=now
    if stop.is_set() or onset is None:return None,rate
    return np.concatenate(chunks),rate

@lru_cache(maxsize=24)
def short_audio(text):
    lang=tts_lang(text)
    spoken=localize(text,"zh","zh_CN") if lang=='zh' else text
    audio=synthesizer(lang).generate(text=spoken,sid=0,speed=1.06 if lang=='zh' else 1.0)
    return brighten(audio.samples,int(audio.sample_rate)),int(audio.sample_rate)

def _play_segment(text,samples,rate,stop,events):
    """Schedule the cue at the actual DAC time, not inference or write time."""
    import sounddevice as sd
    from scipy.signal import resample_poly
    import math
    if stop.is_set():return
    if not len(samples):raise LocalError('本地语音合成没有返回音频，请检查语音模型。')
    try:sd.check_output_settings(channels=1,dtype='float32',samplerate=rate)
    except Exception:
        dest=int(sd.query_devices(kind='output')['default_samplerate']);d=math.gcd(rate,dest);samples=resample_poly(samples,dest//d,rate//d).astype(np.float32);rate=dest
    # Compute the envelope outside the real-time callback.
    cue=audio_cue(text,samples,rate,0.)
    from dataclasses import replace
    finished=threading.Event();pos=0;started=False
    def callback(outdata,frames,timing,status):
        nonlocal pos,started
        outdata.fill(0)
        if stop.is_set():raise sd.CallbackAbort
        n=min(frames,len(samples)-pos)
        if n:
            if not started:
                delay=max(0.,float(timing.outputBufferDacTime-timing.currentTime))
                events.put(('speech_start',replace(cue,start=time.monotonic()+delay)));started=True
            outdata[:n,0]=samples[pos:pos+n];pos+=n
        if pos>=len(samples):raise sd.CallbackStop
    try:
        with sd.OutputStream(samplerate=rate,channels=1,dtype='float32',blocksize=0,latency='low',callback=callback,finished_callback=finished.set) as stream:
            deadline=time.monotonic()+cue.duration+15.
            while not finished.wait(.025):
                if stop.is_set():stream.abort();break
                if time.monotonic()>deadline:stream.abort();raise LocalError('本地语音播放超时，请检查扬声器。')
    finally:
        if started:events.put(('speech_end',stop.is_set() or not finished.is_set()))

def speak(text,stop,events):
    # Each displayed sentence is exactly the sentence sent to the synthesizer.
    for segment in sentences(text,True):
        if stop.is_set():return
        if len(segment)<=32:samples,rate=short_audio(segment)
        else:
            lang=tts_lang(segment);spoken=localize(segment,"zh","zh_CN") if lang=='zh' else segment
            audio=synthesizer(lang).generate(text=spoken,sid=0,speed=1.06 if lang=='zh' else 1.0)
            rate=int(audio.sample_rate);samples=brighten(audio.samples,rate)
        _play_segment(segment,samples,rate,stop,events)

def _duck_begin(level=0.06):
    """把其它程序（音乐/视频）音量临时压低；失败/无音频时静默返回 False。"""
    try:
        import music_mode
        return bool(music_mode.duck_begin(level))
    except Exception:
        return False

def _duck_end():
    try:
        import music_mode
        music_mode.duck_end()
    except Exception:
        pass

def _background_music_playing():
    """只读检测：当前是否有音乐播放器在出声（用于识别时避让音乐，不动音量）。"""
    try:
        import music_mode
        return float(music_mode.beat_peak(True)) >= 0.004
    except Exception:
        return False

def live_run(key,persona,voice,seconds,stop,events,*,model=MODELS[0],idle_seconds=20,greeting='我在呀！',threshold=.006,lookup_settings=None,language_locale='zh_CN',action_callback=None,intent_callback=None,accept_short=None,duck_level=0.06):
    # 注意：duck_level 仅为兼容旧调用保留；阿蜥回答/聆听时不再压低或暂停音乐，
    # 背景音乐继续按原音量播放，与阿蜥的回答互不影响。
    def emit(k,v):events.put((k,v))
    history=[]
    lookup_settings=dict(lookup_settings or {})
    lookup_settings["sources_callback"]=lambda hits:emit("web_sources",hits)
    lookup_settings["sources_clear"]=lambda:emit("web_clear",None)
    policy=LanguageSession(language_locale)
    idle_misses,idle_bye=_idle_cfg()
    misses=0
    followup=False   # 刚执行完一条指令：下一轮只留短聆听窗口（约 4 秒），没后续就结束
    followup_wait=4.0  # 待确认送出时放宽到 15 秒，让用户来得及说「送出/取消」
    def say(text):
        # 回答时完全不碰音乐/其它程序音量，也不暂停音乐。
        speak(text,stop,events)
    try:
        emit('status','正在准备本地 AI…')
        emit('status','正在加载本地语音合成模型…');synthesizer()
        if stop.is_set():return
        emit('status','正在播放本地招呼…');say(greeting)
        if stop.is_set():return
        emit('status','正在加载本地语音识别模型…');recognizer('auto');deadline=time.monotonic()+seconds
        while not stop.is_set() and time.monotonic()<deadline:
            wait_s=min(idle_seconds,max(.1,deadline-time.monotonic()))
            if followup:wait_s=min(wait_s,followup_wait)
            followup=False
            followup_wait=4.0
            emit('status','正在聆听…')
            # 音乐照常播放不压低音量；把「有音乐底噪」告诉采集门控，自动抬高门限。
            audio,rate=capture(stop,wait=wait_s,threshold=threshold,max_phrase=12,
                               music_bed=_background_music_playing())
            if stop.is_set():break
            # 这一轮没人说话：静默待机，不追问。
            if audio is None:
                emit('status','我先待機，需要時叫我。');break
            emit('status','正在识别…')
            bg_music=_background_music_playing()
            if bg_music:
                # 有音乐在放但不压低音量：不跑自动语种探测，直接用当前会话语言解码，
                # 避免 SenseVoice auto 被伴奏带成日/韩/英乱码。
                text=transcribe(audio,rate,language=policy.active)
                detected=policy.active
            else:
                # Auto mode is evidence only. Weak/missing language hints are decoded
                # again with the active language; never let a hint choose reply/TTS.
                probe=transcribe(audio,rate,language='auto',with_language=True)
                text,detected=probe if isinstance(probe,tuple) else (probe,policy.active)
                if detected!=policy.active and not (explicit_target(text) or (policy.pending and confirmation(text) is not None) or strong_detection(text,detected)):
                    text=transcribe(audio,rate,language=policy.active);detected=policy.active
                elif detected not in ('zh','en','ja','ko','yue'):
                    text=transcribe(audio,rate,language=policy.active);detected=policy.active
            # 多语言本机指令：用识别出的原句直接尝试（中/英/日/韩），
            # 不依赖会话语言，也不被后续的「按会话语种重解码」改写。
            if text and action_callback is not None:
                try:early_action=action_callback(text)
                except Exception:early_action=None
                if early_action:
                    ok,message=early_action[0],early_action[1]
                    kind=early_action[2] if len(early_action)>2 else ''
                    shown=early_action[3] if len(early_action)>3 and early_action[3] else text
                    emit('reply_clear',None);emit('line',('你',shown))
                    emit('voice_action',(bool(ok),str(message or ''),shown,str(kind or '')))
                    if message:
                        if kind=='music':
                            break   # 「放音乐」：音乐随后就会响，本轮直接收尾去待机，别再录到音乐当指令
                        followup=True
                        if kind in ('type_confirm_needed','type_confirm'):
                            followup_wait=15.0
                        continue
            # 響鈴/取消確認等場景允許「對」「不」這類單字短答（正常對話仍舊過濾）。
            short_ok=False
            if text and accept_short is not None:
                try:short_ok=bool(accept_short(text))
                except Exception:short_ok=False
            # 语言确认待答时，单字/短答（「嗯」「네」「예」「はい」）也放行，不能当噪声丢掉。
            if text and policy.pending and confirmation(text) is not None:short_ok=True
            if not text or (not meaningful_text(text) and not short_ok):
                # 噪声/语气词/ASR 幻觉：不当成用户说话，也不追问。
                misses+=1
                if misses>=idle_misses:
                    emit('status','我先待機，需要時叫我。');break
                emit('status','正在聆听…');continue
            misses=0
            if stop.is_set():break
            # 退下类指令：通知界面隐藏到后台并关闭监听，然后结束本轮对话。
            _bare=text.strip('。！!，, . ，！!~～').lower()
            if _bare in ('退下','拜拜','再见','关闭','关掉','下去吧','退下吧','结束对话','停止对话','关闭对话','再見','關閉','結束對話','bye','goodbye','end conversation','stop conversation'):
                emit('dismiss',text)
                break
            emit('reply_clear',None);emit('line',('你',text))
            # 闹钟等确定性意图先于 LLM：命中就直接用一句口语确认并结束本轮。
            if intent_callback is not None:
                try:intent_reply=intent_callback(text)
                except Exception:intent_reply=None
                if intent_reply:
                    if stop.is_set():break
                    emit('reply_clear',None);emit('line',('我',intent_reply))
                    say(intent_reply);continue
            # 本机操作（打开网页/程序）先于 AI 回答执行，避免答非所问。
            if action_callback is not None:
                try:action_result=action_callback(text)
                except Exception:action_result=None
                if action_result:
                    ok,message=action_result[0],action_result[1]
                    kind=action_result[2] if len(action_result)>2 else ''
                    emit('voice_action',(bool(ok),str(message or ''),text,str(kind or '')))
                    if message:
                        if kind=='music':
                            break
                        followup=True
                        if kind in ('type_confirm_needed','type_confirm'):
                            followup_wait=15.0
                        continue
            emit('status','正在處理問題…')
            previous=policy.active
            reply=policy.handle(text,detected)
            if policy.active!=previous:history.clear()
            if reply is None:
                try:reply=chat(history,text,model,lookup_settings,language=policy.active,language_locale=policy.locale)
                except LocalError:
                    reply={'zh':'这个我还不太懂呀，换个话题陪我玩吧！','en':'I am not sure about that. Can we talk about something else?',
                           'ja':'うーん、よくわからないな。別の話をしようよ！','ko':'음, 잘 모르겠어. 다른 얘기 하자!'}.get(policy.active,'I am not sure about that. Can we talk about something else?')
                    if policy.active=='zh':reply=localize(reply,'zh',policy.locale)
            emit('language', (policy.active,policy.pending))
            if stop.is_set():break
            # 模型在空内容上爱反问「你想说什么」：不播，直接回待机。
            if idle_chatter(reply):
                if idle_bye:say('嗯，我先待著，需要時叫我。')
                emit('status','我先待機，需要時叫我。');break
            emit('status','正在回答…');say(reply)
    except LocalError as e:emit('error',str(e))
    except Exception as e:
        if type(e).__name__=='PortAudioError':emit('error','本地音频设备无法打开，请检查默认麦克风、扬声器和权限。')
        elif isinstance(e,ImportError):emit('error','本地语音依赖缺失，请退出并运行新版启动脚本。')
        else:emit('error','本地语音失败：'+type(e).__name__+'；请检查模型及麦克风/扬声器。')
    finally:
        emit('level',0.)
        # Keep speech engines warm between sessions; no LLM is loaded by quick replies.
