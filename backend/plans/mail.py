"""E-mail to the user's own address, and to nobody else: from their mailbox, with a password made for this program only."""

from __future__ import annotations

import base64
import ctypes
import re
import smtplib
import socket
import ssl
import sys
from email.message import EmailMessage
from email.utils import formatdate, make_msgid

from backend.config import AppSettings

ADDRESS = re.compile(r"[^@\s,;<>\"']+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
SERVERS = {
    "gmail.com": "smtp.gmail.com", "googlemail.com": "smtp.gmail.com", "icloud.com": "smtp.mail.me.com", "me.com": "smtp.mail.me.com", "mac.com": "smtp.mail.me.com",
    "yahoo.com": "smtp.mail.yahoo.com", "yahoo.it": "smtp.mail.yahoo.com", "libero.it": "smtp.libero.it:465", "virgilio.it": "out.virgilio.it:465",
    "fastmail.com": "smtp.fastmail.com:465", "gmx.com": "mail.gmx.com", "aruba.it": "smtps.aruba.it:465", "pec.it": "smtps.pec.aruba.it:465",
}  # fmt: skip
CLOSED = {"outlook.com", "outlook.it", "hotmail.com", "hotmail.it", "live.com", "live.it", "msn.com"}  # Microsoft no longer lets programs in with a password


class MailError(Exception):
    """`reason`: address, server, closed, refused, network, rejected."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def server_for(address: str) -> str:
    domain = address.rsplit("@", 1)[-1].lower()
    return SERVERS.get(domain, "")


def check(address: str, server: str) -> tuple[str, str]:
    clean = address.strip()
    if not ADDRESS.fullmatch(clean):
        raise MailError("address")
    if clean.rsplit("@", 1)[-1].lower() in CLOSED:
        raise MailError("closed")
    place = server.strip() or server_for(clean)
    if not re.fullmatch(r"[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+(?::\d{2,5})?", place):
        raise MailError("server")
    return clean, place


def ready(settings: AppSettings) -> bool:
    return bool(settings.mail_address and settings.mail_password)


def send(settings: AppSettings, subject: str, text: str) -> None:
    address, place = check(settings.mail_address, settings.mail_server)
    host, _, port = place.partition(":")
    message = EmailMessage()
    message["From"] = message["To"] = address
    message["Subject"] = " ".join(subject.split())[:150]
    message["Date"] = formatdate(localtime=True)
    message["Message-ID"] = make_msgid(domain=address.rsplit("@", 1)[-1])
    message.set_content(text)
    password = unlock(settings.mail_password)
    if host == "smtp.gmail.com":
        password = password.replace(" ", "")  # Google shows it in four groups
    safe = ssl.create_default_context()
    try:
        if port == "465":
            line: smtplib.SMTP = smtplib.SMTP_SSL(host, 465, timeout=40, context=safe)
        else:
            line = smtplib.SMTP(host, int(port or 587), timeout=40)
        with line:
            if port != "465":
                line.starttls(context=safe)
            line.login(address, password)
            line.send_message(message)
    except smtplib.SMTPAuthenticationError:
        raise MailError("refused") from None
    except (smtplib.SMTPNotSupportedError, smtplib.SMTPHeloError, ssl.SSLError, UnicodeEncodeError):
        raise MailError("server") from None
    except (smtplib.SMTPRecipientsRefused, smtplib.SMTPSenderRefused, smtplib.SMTPDataError):
        raise MailError("rejected") from None
    except socket.gaierror:
        raise MailError("network" if server_for(address) == place else "server") from None
    except (smtplib.SMTPException, OSError):
        raise MailError("network") from None


# ---------------------------------------------------------------- the password: only this Windows user can read it back


class _Blob(ctypes.Structure):
    _fields_ = [("size", ctypes.c_ulong), ("data", ctypes.POINTER(ctypes.c_char))]


def _windows(data: bytes, protect: bool) -> bytes:
    crypt, kernel = ctypes.WinDLL("crypt32"), ctypes.WinDLL("kernel32")
    source, result = _Blob(len(data), ctypes.cast(ctypes.create_string_buffer(data, len(data)), ctypes.POINTER(ctypes.c_char))), _Blob()
    act = crypt.CryptProtectData if protect else crypt.CryptUnprotectData
    if not act(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(result)):
        raise OSError("Windows could not protect the password.")
    try:
        return ctypes.string_at(result.data, result.size)
    finally:
        kernel.LocalFree(ctypes.cast(result.data, ctypes.c_void_p))


def lock(password: str) -> str:
    data = password.encode("utf-8")
    if sys.platform == "win32":
        return "win:" + base64.b64encode(_windows(data, True)).decode()
    return "b64:" + base64.b64encode(data).decode()


def unlock(kept: str) -> str:
    kind, _, value = kept.partition(":")
    try:
        data = base64.b64decode(value)
        return (_windows(data, False) if kind == "win" else data).decode("utf-8")
    except (OSError, ValueError):
        raise MailError("refused") from None  # copied from another computer: it has to be written again
