"""把 JD 链接变成纯文本。

抓不住是常态而不是异常：招聘网站普遍有登录墙与反爬。所以这一层的输出
只有两种，成功给正文，失败给「换个办法」的提示 —— 绝不抛异常打断流程。
"""

from __future__ import annotations

import re

from .models import FetchedText, FetchFailed, HttpGet

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "zh-CN,zh;q=0.9",
}

# 命中这些字样基本可以断定没拿到正文，拿到的是拦截页。
BLOCK_MARKERS = (
    "请登录",
    "登录后查看",
    "登录查看",
    "人机验证",
    "安全验证",
    "滑动验证",
    "访问过于频繁",
    "请输入验证码",
    "正在加载",
)

# 任何一份 JD 都至少命中一个。一个都不中，说明抓到的不是正文 ——
# 实测 BOSS 直聘返回 200、正文 82 字全是导航，就是这种情况。
JD_MARKERS = ("岗位职责", "任职要求", "工作职责", "职位描述", "岗位要求", "工作内容")

PASTE_HINT = "该页面被登录墙或反爬拦截，请复制 JD 正文，改用粘贴方式提交。"

_TAG = re.compile(r"<[^>]+>")
_BLANK = re.compile(r"\n{3,}")
_SCRIPT_STYLE = re.compile(r"<(script|style)[^>]*>.*?</\1>", re.DOTALL | re.IGNORECASE)


def html_to_text(html: str) -> str:
    """粗粒度去标签。不走 DOM 解析 —— 招聘页结构各不相同，费力不讨好。"""
    without_code = _SCRIPT_STYLE.sub(" ", html)
    spaced = without_code.replace("</p>", "\n").replace("<br>", "\n").replace("<br/>", "\n")
    stripped = _TAG.sub(" ", spaced)
    unescaped = (
        stripped.replace("&nbsp;", " ")
        .replace("&amp;", "&")
        .replace("&lt;", "<")
        .replace("&gt;", ">")
        .replace("&quot;", '"')
    )
    lines = [line.strip() for line in unescaped.splitlines()]
    joined = "\n".join(line for line in lines if line)
    return _BLANK.sub("\n\n", joined).strip()


def _looks_blocked(status: int, body: str, text: str) -> str | None:
    """返回拦截原因；没被拦截返回 None。"""
    if status in (401, 403, 407, 429):
        return f"HTTP {status}"
    for marker in BLOCK_MARKERS:
        if marker in body:
            return f"页面含「{marker}」"
    if len(text) < 50 and "<script" in body.lower():
        return "页面由 JS 渲染，静态抓取拿不到正文"
    if not text:
        return "抓到的页面没有正文"
    if not any(marker in text for marker in JD_MARKERS):
        return "正文里没有任何岗位信息，可能是 JS 渲染壳页或校验页"
    return None


class _HttpxGet:
    """默认 HTTP 实现。只在真正抓取时才 import httpx。"""

    def __init__(self, timeout: float) -> None:
        self._timeout = timeout

    def get(self, url: str, headers: dict[str, str] | None = None) -> tuple[int, str]:
        import httpx

        resp = httpx.get(
            url,
            headers=headers or {},
            timeout=self._timeout,
            follow_redirects=True,
        )
        return resp.status_code, resp.text


class JdFetcher:
    def __init__(self, http: HttpGet | None = None, timeout: float = 15.0) -> None:
        self._http: HttpGet = http if http is not None else _HttpxGet(timeout)

    def fetch(self, url: str) -> FetchedText | FetchFailed:
        try:
            status, body = self._http.get(url, headers=HEADERS)
        except Exception as err:  # noqa: BLE001 —— 网络层的异常种类太多，统一转成提示
            return FetchFailed(reason=f"抓取异常：{type(err).__name__}: {err}", hint=PASTE_HINT)

        text = html_to_text(body)
        blocked = _looks_blocked(status, body, text)
        if blocked is not None:
            return FetchFailed(reason=blocked, hint=PASTE_HINT)

        return FetchedText(text=text, url=url)
