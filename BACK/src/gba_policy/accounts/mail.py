# 读 SMTP 配置、把六位验证码写成中英双语的纯文本邮件，再走 TLS 直连发出去；它不碰 HTTP，也不碰数据库
import os
import smtplib
import ssl
from email.message import EmailMessage

from fastapi import HTTPException

# 从环境变量凑出一个四元组 `(host, port, user, auth_code)`，发件邮箱和授权码缺任何一个就在**尝试发信之前**抛 503 `smtp_not_configured`
# 端口默认 `465` 并顺手 `int()` 成数字，host 默认 `smtp.qq.com`，所以这套默认值本来就是照着 QQ 邮箱写的
def smtp_settings() -> tuple[str, int, str, str]:
    address = os.getenv("SMTP_USER", "").strip()
    password = os.getenv("SMTP_AUTH_CODE", "").strip()
    if not address or not password:
        raise HTTPException(503, "smtp_not_configured")
    return os.getenv("SMTP_HOST", "smtp.qq.com"), int(os.getenv("SMTP_PORT", "465")), address, password

# 用 `EmailMessage` 拼一封 `From` / `To` / `Subject` 齐全的纯文本信，正文中英各一句，并明确告诉收件人 “10 分钟内有效”
def send_registration_code(settings: tuple[str, int, str, str], recipient: str, code: str) -> None:
    host, port, address, password = settings
    message = EmailMessage()
    message["From"] = address # **头部字段**
    message["To"] = recipient
    message["Subject"] = "Explore 邮箱注册验证码"
    # `message.set_content(...)` —— 设**正文**（payload
    message.set_content(f"你的 Explore 注册验证码是 {code}，10 分钟内有效。\n\nYour Explore signup code is {code}. It expires in 10 minutes.")
    # 建加密连接 → `login` → `send_message`，全程同步阻塞，靠 12 秒超时兜底，所以调用方用 `asyncio.to_thread` 把它挪出事件循环
    # `SMTP_SSL(host, port)` 一建立连接就先做 TLS 握手
    # `context=ssl.create_default_context()` 表示用系统根证书**验证服务器身份**
    with smtplib.SMTP_SSL(host, port, context=ssl.create_default_context(), timeout=12) as smtp:
        smtp.login(address, password)
        smtp.send_message(message)
