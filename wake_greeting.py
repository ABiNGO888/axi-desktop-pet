import random

# 叫「龍寶」時的回應：開心、主動問對方找他有什麼好玩的事。
# 疑惑只保留給「聽不懂」的情境，不再拿來當被叫名字的反應。
CALL_QUESTION = "你找我啊？有什么好玩的事情？"
GREETINGS = (CALL_QUESTION,)


def choose_greeting(previous=None, chooser=random.choice):
    choices = tuple(s for s in GREETINGS if s != previous) or tuple(GREETINGS)
    return chooser(choices)