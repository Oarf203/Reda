"""Shared tokenization for skill and history ranking."""
import re


def terms(text):
    text = text.casefold()
    words = set(re.findall(r'[a-z0-9][a-z0-9_.-]*', text))
    for run in re.findall(r'[\u3400-\u9fff]+', text):
        words.update(run[i:i+2] for i in range(max(1, len(run)-1)))
    return words
