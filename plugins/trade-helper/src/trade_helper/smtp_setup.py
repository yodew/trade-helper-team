from __future__ import annotations

import getpass
import smtplib
import ssl
from dataclasses import dataclass
from email.message import EmailMessage
from typing import Any, Callable

from .config import write_smtp_config


@dataclass(frozen=True)
class Provider:
    label: str
    host: str
    port: int
    use_tls: bool = True
    use_ssl: bool = False


PROVIDERS = {
    "1": Provider("QQ 邮箱", "smtp.qq.com", 465, use_tls=False, use_ssl=True),
    "2": Provider("163 邮箱", "smtp.163.com", 465, use_tls=False, use_ssl=True),
    "3": Provider("腾讯企业邮箱", "smtp.exmail.qq.com", 465, use_tls=False, use_ssl=True),
    "4": Provider("阿里企业邮箱", "smtp.qiye.aliyun.com", 465, use_tls=False, use_ssl=True),
    "5": Provider("Gmail / Google Workspace", "smtp.gmail.com", 587),
    "6": Provider("Outlook / Microsoft 365", "smtp.office365.com", 587),
}


def _ask(prompt: str, default: str = "", input_fn: Callable[[str], str] = input) -> str:
    suffix = f" [{default}]" if default else ""
    value = input_fn(f"{prompt}{suffix}: ").strip()
    return value or default


def test_smtp_connection(config: dict[str, Any]) -> None:
    server_class = smtplib.SMTP_SSL if config.get("use_ssl") else smtplib.SMTP
    kwargs: dict[str, Any] = {"host": config["host"], "port": int(config["port"]), "timeout": 20}
    if config.get("use_ssl"):
        kwargs["context"] = ssl.create_default_context()
    with server_class(**kwargs) as server:
        if not config.get("use_ssl") and config.get("use_tls", True):
            server.starttls(context=ssl.create_default_context())
        if config.get("username"):
            server.login(config["username"], config["password"])


def send_test_email(config: dict[str, Any], recipient: str) -> None:
    message = EmailMessage()
    message["From"] = config["from_email"]
    message["To"] = recipient
    message["Subject"] = "Trade Helper email setup test"
    message.set_content("Your Trade Helper sender mailbox is configured successfully.")
    server_class = smtplib.SMTP_SSL if config.get("use_ssl") else smtplib.SMTP
    kwargs: dict[str, Any] = {"host": config["host"], "port": int(config["port"]), "timeout": 20}
    if config.get("use_ssl"):
        kwargs["context"] = ssl.create_default_context()
    with server_class(**kwargs) as server:
        if not config.get("use_ssl") and config.get("use_tls", True):
            server.starttls(context=ssl.create_default_context())
        if config.get("username"):
            server.login(config["username"], config["password"])
        server.send_message(message)


def configure_email(
    *,
    input_fn: Callable[[str], str] = input,
    password_fn: Callable[[str], str] = getpass.getpass,
    test_connection: bool = True,
) -> dict[str, Any]:
    print("\n邮箱配置向导")
    print("请使用邮箱服务商生成的 SMTP 授权码或应用专用密码，不要填写网页登录密码。")
    for key, provider in PROVIDERS.items():
        print(f"  {key}. {provider.label}")
    print("  7. 其他邮箱（手动配置）")
    choice = _ask("请选择邮箱类型", "1", input_fn)
    provider = PROVIDERS.get(choice)
    if provider:
        host, port = provider.host, provider.port
        use_tls, use_ssl = provider.use_tls, provider.use_ssl
    elif choice == "7":
        host = _ask("SMTP 服务器地址", input_fn=input_fn)
        port = int(_ask("SMTP 端口", "587", input_fn))
        mode = _ask("加密方式（STARTTLS/SSL/无）", "STARTTLS", input_fn).casefold()
        use_ssl = mode == "ssl"
        use_tls = mode in {"starttls", "tls"}
    else:
        raise ValueError("邮箱类型无效，请输入 1 到 7。")
    email = _ask("发件邮箱", input_fn=input_fn)
    if "@" not in email:
        raise ValueError("发件邮箱格式不正确。")
    payload = {
        "host": host,
        "port": port,
        "username": _ask("SMTP 用户名", email, input_fn),
        "password": password_fn("SMTP 授权码/应用专用密码: "),
        "from_email": email,
        "from_name": _ask("发件人姓名", input_fn=input_fn),
        "reply_to": _ask("回复邮箱", email, input_fn),
        "sender_company": _ask("公司名称", input_fn=input_fn),
        "use_tls": use_tls,
        "use_ssl": use_ssl,
    }
    if not payload["password"]:
        raise ValueError("SMTP 授权码不能为空。")
    if test_connection:
        print("正在测试 SMTP 登录……")
        test_smtp_connection(payload)
        print("SMTP 登录测试成功。")
    path = write_smtp_config(payload)
    print(f"邮箱配置已保存：{path}")
    print("配置文件已限制为仅当前系统用户可读。")
    if test_connection and _ask("是否向自己的邮箱发送一封测试邮件？（是/否）", "否", input_fn) in {"是", "yes", "y", "Y"}:
        recipient = _ask("测试邮件收件地址", email, input_fn)
        send_test_email(payload, recipient)
        print(f"测试邮件已发送到：{recipient}")
    return payload
