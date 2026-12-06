"""Board-local geometry and measured wrapping, independent of Qt for unit tests."""
import re

def _tokens(text):
    """Split into wrap units: keep ASCII words and CJK phrases whole.

    Spaces are kept so a word can still move to the next line as a unit; the
    word itself (e.g. ``WorkBuddy``) is never split across lines. A run of CJK
    characters is likewise kept whole -- :func:`fit` shrinks the font rather
    than breaking a Chinese word mid-way (e.g. 任務已完成 -> 任務已完 / 成).
    """
    return re.findall(r'[A-Za-z0-9_]+(?:[.\-+][A-Za-z0-9_]+)*|[\u3400-\u9fff]+|\s+|.', text)

def rectangles(manifest,index):
    m=manifest; q=m['pixel_ratio']; s=m['board_width']/683; w=m['poses'][index]['wrist']; h=m['hand_scale']
    x=w[0]+(59.5-76)*h-m['board_width']/2;y=w[1]-193*h+.6-642*s
    def rect(a,b,c,d):return ((x+a*s)*q,(y+b*s)*q,(c-a)*s*q,(d-b)*s*q)
    return rect(31,30,651,611),rect(91,100,592,542),100*s*q

def wrap(text,width,measure):
    """Wrap by word units; ASCII words are never split across lines.

    If a word alone exceeds the width it stays intact on its own line, and
    :func:`fit` reduces the font size instead of breaking the word.
    """
    lines=[]
    for paragraph in text.split('\n'):
        line=''
        for token in _tokens(paragraph):
            candidate=line+token
            if line and measure(candidate)>width:
                lines.append(line.rstrip());line=token.lstrip()
            else:line=candidate
        lines.append(line.rstrip())
    return lines

def fit(text,width,height,metrics,min_size=14,max_size=78):
    for size in range(max_size,min_size-1,-1):
        measure,line_height=metrics(size);lines=wrap(text,width,measure)
        if len(lines)*line_height<=height and all(measure(x)<=width for x in lines):return size,lines,line_height
    measure,line_height=metrics(min_size);lines=wrap(text,width,measure)
    # 最小字号下仍超宽的词块（超长标题/自訂文字）才逐字强拆，保证不出界。
    forced=[]
    for line in lines:
        if measure(line)<=width:forced.append(line);continue
        cur=''
        for ch in line:
            if cur and measure(cur+ch)>width:forced.append(cur);cur=ch
            else:cur+=ch
        if cur:forced.append(cur)
    lines=forced
    n=max(1,int(height//line_height));lines=lines[:n]
    if not lines:lines=['']
    last=lines[-1]
    while last and measure(last+'…')>width:last=last[:-1]
    lines[-1]=last+'…' if measure(last+'…')<=width else ''
    return min_size,lines,line_height

def render(base,manifest,index,text):
    from PySide6.QtCore import QRectF,Qt
    from PySide6.QtGui import QPainter,QFont,QFontMetricsF,QColor
    im=base.copy();face,safe,radius=rectangles(manifest,index);p=QPainter(im)
    try:
        p.setRenderHint(QPainter.Antialiasing,True);p.setRenderHint(QPainter.TextAntialiasing,True)
        # Preserve every pixel of the source alpha, including early-frame reveal mask.
        p.setCompositionMode(QPainter.CompositionMode_SourceAtop)
        p.setPen(Qt.NoPen);p.setBrush(QColor('white'));p.drawRoundedRect(QRectF(*face),radius,radius)
        x,y,w,h=safe;p.setClipRect(QRectF(*safe));p.setPen(QColor('#293a24'))
        def font(size):
            f=QFont();f.setBold(True);f.setPixelSize(size);return f
        def metrics(size):
            fm=QFontMetricsF(font(size));return fm.horizontalAdvance,fm.height()+2
        size,lines,lh=fit(text,w-6,h-6,metrics);p.setFont(font(size));top=y+(h-len(lines)*lh)/2
        for j,line in enumerate(lines):p.drawText(QRectF(x+3,top+j*lh,w-6,lh),Qt.AlignCenter,line)
    finally:p.end()
    return im
