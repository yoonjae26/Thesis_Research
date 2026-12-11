import re

_HYPHEN = re.compile(r"(\w)-\n(\w)")
_PAGE_NUM = re.compile(r"^\s*\d{1,4}\s*$", re.M)


def clean(text: str) -> str:
    text = text.replace("\x00", "").replace("­", "")
    text = _HYPHEN.sub(r"\1\2", text)          # re-join words broken across lines
    text = _PAGE_NUM.sub("", text)             # bare page numbers
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()
