"""吃东西（咀嚼）声检测：纯本地音频信号分析，不联网、不落盘。

思路：咀嚼 = 一连串"短促冲击 + 间隔"，冲击间隔有节律（约 2~6 次/秒），
且冲击之间有明显低谷。说话是"持续声 + 音节起伏"，单次冲击不会这么规律。
因此用短时能量包络找冲击点，再用间隔的规律性 + 冲击占空比来判别，
宁可漏判也不误判，避免打扰用户。

用法（在 16kHz、40ms 块的音频循环里）：
    d = ChewDetector(rate)
    if d.feed(chunk, now):   # 返回 True 表示判定"正在吃东西"
        ...
"""
import time
from collections import deque

import numpy as np


class ChewDetector:
    def __init__(self, rate=16000, *, window=6.0, min_chews=5,
                 min_gap=0.13, max_gap=0.85, regularity=0.45,
                 burst_max=0.14, floor=0.006, ratio=1.9,
                 cooldown=25.0, voice_gap=0.55, duty_max=0.42,
                 silence_ratio=1.35, sensitivity=1.0):
        self.rate = int(rate or 16000)
        # 灵敏度 0.5~2.0：越高越容易触发（降低门限、放宽规律要求）
        sens = max(0.5, min(2.0, float(sensitivity)))
        self.window = float(window)          # 统计窗口（秒）
        self.min_chews = max(3, int(round(min_chews / (1.0 + (sens - 1.0) * 0.5))))  # 窗口内最少冲击次数
        self.min_gap = float(min_gap)        # 最小咀嚼间隔
        self.max_gap = float(max_gap)        # 最大咀嚼间隔
        self.regularity = float(regularity) / (1.0 + (sens - 1.0) * 0.45)  # 间隔变异系数上限
        self.burst_max = float(burst_max) * (1.0 + (sens - 1.0) * 0.25)  # 单次冲击最长持续
        self.floor = float(floor) / sens    # 绝对能量门限，过滤底噪
        self.ratio = float(ratio) / (1.0 + (sens - 1.0) * 0.25)  # 冲击相对噪声底的倍数
        self.cooldown = float(cooldown)      # 触发后静默秒数
        self.voice_gap = float(voice_gap)    # 连续发声超过该时长视为说话，清空冲击
        self.duty_max = float(duty_max) * (1.0 + (sens - 1.0) * 0.25)  # 高能量占空比上限
        self.silence_ratio = float(silence_ratio) / (1.0 + (sens - 1.0) * 0.2)  # 冲击间低谷要求
        self.reset()

    def reset(self):
        self._env = deque()          # (t, rms)
        self._impacts = deque()      # 冲击时间点
        self._burst_start = None
        self._burst_peak = 0.0
        self._last_fire = -1e9
        self._speech_until = 0.0
        self._had_silence = True     # 两次冲击之间是否出现过真安静

    def suspend(self, seconds=1.0):
        """外部说话/播报时调用：暂停判定并清空已积累的冲击。"""
        self._speech_until = time.monotonic() + max(0.0, float(seconds))
        self._burst_start = None
        self._impacts.clear()

    def _noise_floor(self):
        if len(self._env) < 6:
            return 0.0
        vals = np.fromiter((v for _, v in self._env), dtype=float)
        return float(np.percentile(vals, 30))

    def feed(self, chunk, now=None):
        """喂入一块 16kHz float32 单声道音频；返回是否判定为吃东西。

        约定：调用方在说话、播报、对话中应调用 suspend()，避免把语音当咀嚼。
        """
        now = float(now if now is not None else time.monotonic())
        if now < self._speech_until:
            return False
        arr = np.asarray(chunk, dtype=np.float32)
        if arr.size == 0:
            return False
        rms = float(np.sqrt(np.mean(arr * arr)))
        nf = self._noise_floor()
        thr = max(self.floor, nf * self.ratio)
        silence_thr = max(self.floor * 0.7, nf * self.silence_ratio)

        if rms >= thr:
            if self._burst_start is None:
                self._burst_start = now
                self._burst_peak = rms
            else:
                self._burst_peak = max(self._burst_peak, rms)
            # 持续发声过久：说话或环境持续声，丢弃这段并清空
            if now - self._burst_start > max(self.voice_gap, self.burst_max * 3):
                self._burst_start = None
                self._burst_peak = 0.0
                self._impacts.clear()
                self._had_silence = True
        elif rms <= silence_thr:
            # 真正的低谷（而非语音起伏），允许登记下一次冲击
            self._had_silence = True
            if self._burst_start is not None:
                dur = now - self._burst_start
                # 只登记"短促且够强、且两次之间真安静过"的冲击
                if dur <= self.burst_max and self._burst_peak >= thr and self._had_silence:
                    self._impacts.append(self._burst_start)
                    self._had_silence = False
                self._burst_start = None
                self._burst_peak = 0.0

        self._env.append((now, rms))
        cutoff = now - self.window
        while self._env and self._env[0][0] < cutoff:
            self._env.popleft()
        while self._impacts and self._impacts[0] < cutoff:
            self._impacts.popleft()

        # 持续高能量占空比过高 => 是说话/音乐这类持续声，不是断续咀嚼
        recent = self._env
        if recent:
            loud = sum(1 for _, v in recent if v >= thr)
            if loud / len(recent) > self.duty_max:
                self._impacts.clear()
                self._burst_start = None
                self._had_silence = True
                return False

        impacts = list(self._impacts)
        if len(impacts) < self.min_chews:
            return False
        gaps = np.diff(impacts)
        gaps = gaps[(gaps >= self.min_gap) & (gaps <= self.max_gap)]
        if len(gaps) < self.min_chews - 1:
            return False
        mean = float(np.mean(gaps))
        if mean <= 0:
            return False
        cv = float(np.std(gaps) / mean)  # 变异系数
        if cv > self.regularity:
            return False
        if now - self._last_fire < self.cooldown:
            return False
        self._last_fire = now
        self._impacts.clear()
        return True


def simulate(rate, blocks, *, block_s=0.04, seed=0):
    """测试辅助：把若干 (t, chunk) 生成器跑一遍，返回是否触发。"""
    d = ChewDetector(rate)
    for t, chunk in blocks:
        if d.feed(chunk, t):
            return True
    return False
