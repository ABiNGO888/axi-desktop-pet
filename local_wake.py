"""Opt-in, offline keyword spotting. No network, audio file or credential access."""
import queue
import threading
import time
import tempfile
import itertools
from pathlib import Path
from collections import deque
from wake_phonetics import fallback_count, WakeSequence
import mic_guard

MODEL_NAME='sherpa-onnx-kws-zipformer-wenetspeech-3.3M-2024-01-01'
STEM='epoch-12-avg-2-chunk-16-left-64'
SINGLE='ā x ī'
DOUBLE=SINGLE+' '+SINGLE
BOOST=2.0  # 关键词加权：提高连读「阿西阿西」双词命中率
# 同音 ASR 兜底节流：没有 KWS 命中时，至少要有约 0.4 秒有效人声，且短噪声不要
# 反复触发；连续有声（音乐/视频）时仍按约 3 秒窗口检查（保留音乐中唤醒跟手度）。
ASR_MIN_VOICED=10
ASR_MIN_GAP=2.5
ASR_CONT_GAP=1.5
DEBUG_LOG=Path(__file__).resolve().parent/'wake_debug.log'

def debug_log(msg):
    try:
        if DEBUG_LOG.exists() and DEBUG_LOG.stat().st_size>200000:
            DEBUG_LOG.replace(DEBUG_LOG.with_suffix('.old'))
        with open(DEBUG_LOG,'a',encoding='utf-8') as f:
            f.write(time.strftime('[%Y-%m-%d %H:%M:%S] ')+str(msg)+'\n')
    except Exception:
        pass

def model_files(root):
    root=Path(root)
    tokens=root/'tokens.txt'
    for suffix in ('.int8.onnx','.onnx'):
        paths=[root/(part+'-'+STEM+suffix) for part in ('encoder','decoder','joiner')]
        if tokens.is_file() and all(p.is_file() for p in paths):
            symbols={line.split()[0] for line in tokens.read_text(encoding='utf-8-sig').splitlines() if line.strip()}
            if not set(SINGLE.split())<=symbols:raise ValueError('模型词表不匹配')
            return tokens,*paths
    raise FileNotFoundError('缺少离线唤醒模型，请重新运行启动脚本')

def _loonbao_phrase_variants(symbols):
    if not {'l','b'} <= symbols:
        return None
    second1=[t for t in ('óng','ǒng','ōng','ong','o') if t in symbols]
    second2=[t for t in ('ǎo','áo','āo','ao','ào') if t in symbols]
    if not second1 or not second2:
        return None
    names=[' '.join(('l',a,'b',b)) for a in second1 for b in second2]
    single=[f'{n} :{BOOST} @龙宝' for n in names]
    double=[f'{n} {n} :{BOOST} @龙宝龙宝' for n in names]
    # mixed pairs where the two 龙宝 say different tones
    for i,a in enumerate(names):
        for b in names[i+1:]:
            double.append(f'{a} {b} :{BOOST} @龙宝龙宝')
    return {'single.txt':single,'double.txt':double}


def keyword_variants(symbols):
    lb=_loonbao_phrase_variants(symbols)
    if lb is not None:
        return lb
    names=[SINGLE]
    for a,i in itertools.product(('ā','á','ǎ','à','a'),('ī','í','ǐ','ì','i')):
        name=f'{a} x {i}'
        if name!=SINGLE and set(name.split())<=symbols:names.append(name)
    # A canonical pair and mixed-tone pairs; two noncanonical hits also
    # wake through the independent single stream (avoids a quadratic KWS graph).
    pairs=[DOUBLE]
    for name in names[1:]:pairs.extend((name+' '+name,SINGLE+' '+name,name+' '+SINGLE))
    return {'single.txt':[f'{n} :{BOOST} @阿西' for n in names], 'double.txt':[f'{n} :{BOOST} @阿西阿西' for n in pairs]}

class LocalWake:
    def __init__(self,root,threshold=.16,seconds=3.,energy_floor=.0025,eating=None,character='axi'):
        self.root=Path(root);self.threshold=max(.10,min(.85,float(threshold)))
        self.character='loonbao' if str(character).lower() in ('loonbao','loongbao') else 'axi'
        self.tag_single='龙宝' if self.character=='loonbao' else '阿西'
        self.tag_double=self.tag_single*2
        self.seconds=max(1.,min(10.,float(seconds)));self.energy_floor=max(.0005,min(.02,float(energy_floor)))
        self.events=queue.Queue(maxsize=32);self.stop=threading.Event();self.thread=None
        self.status="未启动";self.level=0.;self.peak=0.;self.last_hit="无";self.device_name="未知";self._spotters=None;self.diagnostic="尚未识别";self.fallback_status="未加载";self.last_source="无"
        # 吃东西检测（可选，走同一条麦克风流，不影响唤醒词）
        self.eating_cfg=dict(eating or {});self.eating_enabled=bool(self.eating_cfg.get('enabled',True))
        # 让路状态：别的应用（豆包/微信/WorkBuddy 等）正在用麦克风时，阿蜥暂停采集并记下对方名字
        self._mic_yield_to=None
    def _emit(self,kind,value):
        try:self.events.put_nowait((kind,value))
        except queue.Full:pass
    def start(self):
        if self.thread and self.thread.is_alive():return
        self.stop.clear();self.clear();self.status="正在加载模型";self.level=0.;self.peak=0.
        self._mic_yield_to=None
        self.diagnostic="等待语音";self.fallback_status="加载中"
        self.thread=threading.Thread(target=self._run,daemon=True,name='axi-offline-wake');self.thread.start()
    def clear(self):
        while True:
            try:self.events.get_nowait()
            except queue.Empty:return
    def pause(self,timeout=2.):
        self.stop.set()
        if self.thread:self.thread.join(timeout)
        if self.thread and self.thread.is_alive():
            self.status="正在释放麦克风";return False
        self.clear();self.level=0.;self.status="已暂停"
        return True
    def _run(self):
        try:
            tokens,enc,dec,joi=model_files(self.root)
            import sherpa_onnx as so
            import sounddevice as sd
            import numpy as np
            # Some Windows devices reject 16 kHz. Sherpa accepts the actual input rate.
            try:
                sd.check_input_settings(channels=1,dtype="float32",samplerate=16000)
                rate=16000
            except Exception:
                rate=int(sd.query_devices(kind="input")["default_samplerate"])
                sd.check_input_settings(channels=1,dtype="float32",samplerate=rate)
            # Separate streams prevent a short detection from swallowing the second syllable.
            def make(keyword, directory):
                return so.KeywordSpotter(tokens=str(tokens),encoder=str(enc),decoder=str(dec),joiner=str(joi),keywords_file=str(directory/keyword),num_threads=1,provider='cpu',keywords_threshold=self.threshold,num_trailing_blanks=1,max_active_paths=32)
            if self._spotters is None:
                # Add tone variants only if the installed model actually has those tokens.
                symbols={line.split()[0] for line in tokens.read_text(encoding='utf-8-sig').splitlines() if line.strip()}
                with tempfile.TemporaryDirectory(prefix='axi-kws-') as tmp:
                    directory=Path(tmp)
                    for filename,lines in keyword_variants(symbols).items():
                        (directory/filename).write_text('\n'.join(lines)+'\n',encoding='utf-8')
                    self._spotters=(make('single.txt',directory),make('double.txt',directory))
            singles,doubles=self._spotters
            # ASR is a supplemental path, never a prerequisite for KWS.
            fallback=None
            try:
                from local_ai import recognizer, transcribe
                # 唤醒兜底只需要同音转写，固定加载 int8 轻量模型（~230MB），
                # 不再在待机时加载 900MB 的 fp32 高精度模型。
                self.status='正在加载本地同音识别模型';recognizer("zh","int8");fallback=transcribe
                self.fallback_status='可用'
            except Exception as e:
                self.fallback_status='不可用：'+type(e).__name__
            # 咀嚼检测器：复用同一条 16kHz 流，独立于唤醒词解码。
            # 始终创建，开关在循环里实时判断，切换菜单无需重启麦克风。
            chew=None
            try:
                from chew_detect import ChewDetector
                ec=self.eating_cfg
                chew=ChewDetector(rate,sensitivity=ec.get('sensitivity',1.0))
            except Exception as e:
                self.diagnostic='吃东西检测未启用：'+type(e).__name__

            # 外层：采集流开/关循环。别的应用在用麦克风时在这里等待（线程活着、麦克风已释放），
            # 对方用完再重新打开采集流恢复监听。
            while not self.stop.is_set():
                # ---- 麦克风让路：豆包 / WorkBuddy / 微信等开启语音识别时，阿蜥不碰麦克风 ----
                try:others=mic_guard.other_mic_users()
                except Exception:others=[]
                if others:
                    self._mic_yield_to=others[0]
                    self.status='已让出麦克风（'+others[0]+' 正在使用），暂停监听'
                    self.diagnostic='让路：'+', '.join(others)
                    self.level=0.
                    self.stop.wait(.25)
                    continue
                if self._mic_yield_to:
                    self._mic_yield_to=None
                    self._emit('mic_resumed',None)

                ss=singles.create_stream();ds=doubles.create_stream()
                audio=queue.Queue(maxsize=150);overflow=threading.Event()
                def callback(indata,frames,timing,status):
                    if self.stop.is_set():return
                    chunk=indata[:,0].copy()
                    self.level=float(np.sqrt(np.mean(chunk*chunk)))
                    self.peak=max(self.peak,self.level)
                    try:audio.put_nowait((time.monotonic(),chunk))
                    except queue.Full:overflow.set()
                if self.stop.is_set():return
                yielded=False
                with sd.InputStream(samplerate=rate,channels=1,dtype='float32',blocksize=max(1,int(rate*.04)),callback=callback):
                    self.device_name=str(sd.query_devices(kind="input").get("name","默认麦克风"))
                    self.status="监听中（离线）";self._emit('ready',None)
                    sequence=WakeSequence(self.seconds);last_audio=time.monotonic()
                    pre=deque(maxlen=8);phrase=[];quiet=0;voiced=0;phrase_hits=0;last_loud=None
                    last_single=None;last_guard=0.;recent=deque(maxlen=50);last_asr_at=0.
                    def publish(count,at,source):
                        kind=sequence.hit(count,at)
                        debug_log(f'hit count={count} source={source} -> {kind} (window={sequence.seconds:.1f}s)')
                        self.last_hit=self.tag_double if kind=='double' else self.tag_single
                        self.last_source=source;self.diagnostic=source+' → '+kind
                        self.status=('识别到两次'+self.tag_single+'，准备对话' if self.character=='loonbao' else '识别到两次阿西，准备对话') if kind=='double' else ('识别到一次'+self.tag_single if self.character=='loonbao' else '识别到一次阿西')
                        self._emit(kind,at)
                        return kind=='double'
                    while not self.stop.is_set():
                        # 每 0.25 秒看一眼麦克风会话：别的应用一开始采集就 break，
                        # 退出 with 即关闭采集流、把麦克风让出去。
                        now_g=time.monotonic()
                        if now_g-last_guard>=.25:
                            last_guard=now_g
                            try:others=mic_guard.other_mic_users()
                            except Exception:others=[]
                            if others:
                                yielded=True;self._mic_yield_to=others[0]
                                self.status='已让出麦克风（'+others[0]+' 正在使用），暂停监听'
                                self.diagnostic='让路：'+', '.join(others)
                                self._emit('mic_yield',others[0])
                                break
                        try:at,chunk=audio.get(timeout=.1)
                        except queue.Empty:
                            if time.monotonic()-last_audio>5.:raise RuntimeError("no microphone frames")
                            continue
                        last_audio=time.monotonic()
                        if overflow.is_set():
                            overflow.clear();singles.reset_stream(ss);doubles.reset_stream(ds);sequence.reset()
                            pre.clear();phrase=[];quiet=voiced=phrase_hits=0;last_loud=last_single=None;recent.clear()
                            self.diagnostic='音频积压，已重新监听'
                            debug_log('overflow reset')
                            while True:
                                try:audio.get_nowait()
                                except queue.Empty:break
                            continue
                        # Do not reset the double decoder on expiry of the previous
                        # single: it may already contain the beginning of a new pair.
                        rms=float(np.sqrt(np.mean(chunk*chunk)))
                        recent.append(rms)
                        if len(recent)>=10:
                            ordered=sorted(recent)
                            ambient=ordered[max(0,len(ordered)//5-1)]  # 最近2秒背景底噪
                            gate=max(self.energy_floor,min(.03,ambient*2.2))
                        else:
                            gate=self.energy_floor
                        loud=rms>=gate
                        if not phrase:
                            pre.append(chunk)
                            if loud:phrase=list(pre);voiced=1;quiet=0;phrase_hits=0;last_loud=at
                        else:
                            phrase.append(chunk)
                            if loud:voiced+=1;quiet=0;last_loud=at
                            else:quiet+=1
                        hits=[]
                        for kws,stream in ((doubles,ds),(singles,ss)):
                            stream.accept_waveform(rate,chunk)
                            while kws.is_ready(stream):
                                kws.decode_stream(stream)
                                hit=kws.get_result(stream)
                                if hit:
                                    hits.append(hit);kws.reset_stream(stream);break
                        # 吃东西检测：与唤醒词并行。唤醒词命中时暂停；说话由检测器
                        # 自身的持续发声/占空比逻辑排除（不能用 loud，咀嚼声本身也 loud）。
                        if chew is not None and self.eating_enabled:
                            if hits:
                                chew.suspend(2.0);self._emit('eating_pause',None)
                            else:
                                try:
                                    if chew.feed(chunk,at):
                                        self._emit('eating',at)
                                        self.diagnostic='检测到吃东西声'
                                        chew.suspend(self.eating_cfg.get('cooldown',25.))
                                except Exception:
                                    pass
                        if self.tag_double in hits:
                            publish(2,at,'双词 KWS');break
                        if self.tag_single in hits and (last_single is None or at-last_single>=.24):
                            last_single=at;phrase_hits+=1
                            if publish(1,at,'单词 KWS'):break
                        # Close short phrases sooner, and inspect bounded long phrases
                        # rather than silently discarding them in background noise.
                        # 持续有声（音乐/视频伴奏，quiet 永远为 0）时把同音 ASR 窗口缩到约 2.9 秒，
                        # 播放音乐时唤醒更跟手；普通安静环境仍按 8 块静音 / 4 秒上限。
                        if phrase and (quiet>=8 or len(phrase)>=100 or (quiet==0 and len(phrase)>=72)):
                            asr_checked=False
                            now_asr=time.monotonic()
                            continuous=quiet==0 and len(phrase)>=72
                            min_gap=ASR_CONT_GAP if continuous else ASR_MIN_GAP
                            # 已有 KWS 命中（例如只听到第一声阿西）时不受间隔限制，优先补抓第二声；
                            # 否则短噪声要够长，且按间隔节流，避免待机时反复空转 ASR。
                            enough=voiced>=(3 if phrase_hits>0 else ASR_MIN_VOICED)
                            due=phrase_hits>0 or (now_asr-last_asr_at)>=min_gap
                            if fallback is not None and enough and due:
                                last_asr_at=now_asr
                                try:
                                    samples=np.concatenate(phrase)
                                    peak=float(np.max(np.abs(samples)))
                                    if 0<peak<.12:samples=samples*min(8.,.12/peak)
                                    text=fallback(samples,rate)
                                    asr_checked=True
                                    count=fallback_count(text,phrase_hits,self.character)
                                    debug_log(f'ASR text={text!r} phrase_hits={phrase_hits} count={count} voiced={voiced} blocks={len(phrase)}')
                                    self.fallback_status='可用；最近转写匹配 '+str(count)+' 次（已去重）'
                                    self.diagnostic='同音 ASR：'+('匹配' if count else '未新增命中')
                                    if self.stop.is_set():break
                                    if count and publish(count,max(last_loud or at,last_single or 0.),'同音 ASR'):break
                                except Exception as e:
                                    self.fallback_status='识别失败：'+type(e).__name__
                            # Both decoders have consumed this phrase. Reset at this
                            # boundary so a delayed KWS cannot recount an ASR hit.
                            if asr_checked:
                                singles.reset_stream(ss);doubles.reset_stream(ds)
                            pre.clear();phrase=[];quiet=voiced=phrase_hits=0;last_loud=None
                # with 退出 = 采集流已关闭，麦克风真正释放。
                self.level=0.
                if self.stop.is_set():break
                if not yielded:break
                # 让路了：等对方把麦克风用完再回外层循环重开采集流
                while not self.stop.is_set():
                    try:others=mic_guard.other_mic_users()
                    except Exception:others=[]
                    if not others:break
                    self.stop.wait(.25)

        except Exception as e:
            if not self.stop.is_set():
                debug_log(f'error {type(e).__name__}: {e}')
                if isinstance(e,FileNotFoundError): reason='缺少模型，请重新运行启动脚本'
                elif isinstance(e,ImportError): reason='缺少依赖，请重新运行启动脚本'
                elif type(e).__name__=='PortAudioError': reason='无法打开麦克风，请检查 系统麦克风权限及默认输入设备'
                elif isinstance(e,ValueError): reason='模型词表或配置不匹配，请重新安装模型'
                elif isinstance(e,RuntimeError) and str(e)=='no microphone frames':reason='麦克风5秒未返回音频，将自动重试'
                else: reason='初始化失败（'+type(e).__name__+'）'
                self.status='不可用：'+reason;self._emit('error',self.status+'。鼠标唤醒仍可使用。')
        finally:
            self.level=0.