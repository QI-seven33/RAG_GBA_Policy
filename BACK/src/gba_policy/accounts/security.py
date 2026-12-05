# 这是账号系统的密码学原语工具箱 —— 负责把邮箱规范化、把密码 / 会话令牌 / 验证码分别算成 “只能比对、不能还原” 的摘要，并统一校验 `ACCOUNT_SECRET` 是否配置到位

import hashlib
import hmac
import os
import re
import secrets

from fastapi import HTTPException

# 把邮箱去首尾空格、统一转小写，再用一条正则做个 “够用就行” 的格式校验
def email_address(value: str) -> str:
    address = value.strip().lower()
    # `re.fullmatch()` 要求**整串**都匹配才算成功，返回 `Match` 对象；不匹配返回 `None`。所以 `not` 能直接把它当布尔用
    if len(address) > 254 or not re.fullmatch(r"[a-z0-9.!#$%&'*+/=?^_`{|}~-]+@[a-z0-9-]+(?:\.[a-z0-9-]+)+", address):
        raise HTTPException(400, "invalid_email")
    return address

# 从环境变量读 `ACCOUNT_SECRET`，短于 32 字符就抛 503 `account_secret_missing`，返回这把根密钥
def account_secret() -> str:
    value = os.getenv("ACCOUNT_SECRET", "")
    if len(value) < 32:
        raise HTTPException(503, "account_secret_missing")
    return value

# 没给盐就现场生成 16 字节随机盐，跑 600,000 轮 PBKDF2-HMAC-SHA256，返回 `"盐hex:摘要hex"` 一条自带盐的字符串
def password_digest(password: str, salt: bytes | None = None) -> str:
    salt = salt if salt is not None else secrets.token_bytes(16)# `secrets.token_bytes(16)` 造 16 个密码学安全随机字节（底层 `os.urandom`）
    # `password.encode()` —— `str` 转 `bytes`，默认 UTF-8
    # 迭代轮数，`600_000` 这种下划线写法就是 600000，纯为可读。这个数不是随便写的，它决定了 “算一次要多久”：设得高，暴力破解成本就高，但你自己登录也要等同样久，所以是安全与体验的折中
    # `dklen` 省略 —— 默认输出长度等于哈希长度，SHA-256 就是 32 字节
    derived = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 600_000)
    return f"{salt.hex()}:{derived.hex()}"

# 从已存串里把盐切出来，用同一个函数重算一遍，再用 `secrets.compare_digest` 做常数时间比较
def password_matches(password: str, saved: str | None) -> bool:
    salt = bytes.fromhex(saved.split(":", 1)[0]) if saved else bytes(16)
    digest = password_digest(password, salt)
    return saved is not None and secrets.compare_digest(digest, saved)

# 对会话令牌做一次无盐 SHA-256
def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()

# 以 `account_secret` 为密钥、`"signup:邮箱:验证码"` 为消息做 HMAC-SHA256
def email_code_digest(email: str, code: str) -> str:
    return hmac.digest(account_secret().encode(), f"signup:{email}:{code}".encode(), "sha256").hex()
