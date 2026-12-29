"""修复 httpx 在部分 NO_PROXY 写法下的解析崩溃。

有些代理软件会把 IPv6 例外写成 ``[::1]``。httpx 0.28/0.29 在构造代理
匹配表时无法解析这种带方括号的条目，会在创建客户端时直接抛出
``httpx.InvalidURL: Invalid port``。这里在启动时把方括号去掉并去重，
让 httpx 能正常处理；不改变“哪些地址直连/走代理”的实际语义。
"""

from __future__ import annotations

import os
from collections.abc import MutableMapping


def _clean_host(host: str) -> str:
    host = host.strip()
    if host.startswith("[") and host.endswith("]"):
        host = host[1:-1]
    return host


def normalize_no_proxy(environ: MutableMapping[str, str] | None = None) -> None:
    env = os.environ if environ is None else environ
    keys = [key for key in list(env) if key.lower() == "no_proxy"]
    if not keys:
        return

    raw = ""
    for key in keys:
        value = env.get(key, "")
        if value:
            raw = f"{raw},{value}" if raw else value

    cleaned: list[str] = []
    for item in raw.split(","):
        host = _clean_host(item)
        if host and host not in cleaned:
            cleaned.append(host)

    value = ",".join(cleaned)
    for key in keys:
        env[key] = value


def normalize_proxy_env() -> None:
    normalize_no_proxy(os.environ)
