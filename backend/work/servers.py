"""The user's servers, called by name. A model only ever learns the names: address, user and key file stay on this computer, and the key
is read by ssh and by nobody else."""

from __future__ import annotations

import json
import re
import shutil
import threading
from pathlib import Path
from typing import Any

from backend.config import DATA_DIR

FILE = DATA_DIR / "servers.json"
SSH_CONFIG = DATA_DIR / "ssh_config"  # the same servers in ssh's own form, for the commands Antigravity writes
_lock = threading.Lock()


def _load() -> list[dict[str, Any]]:
    try:
        data = json.loads(FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [s for s in data if isinstance(s, dict) and s.get("name") and s.get("host")] if isinstance(data, list) else []


def listing() -> list[dict[str, Any]]:
    with _lock:
        return _load()


def names() -> list[str]:
    return [s["name"] for s in listing()]


def clean(entry: dict[str, Any]) -> dict[str, Any]:
    """Values that end up on a command line: anything that could become an option of ssh is refused."""
    name, host, user = (str(entry.get(k) or "").strip() for k in ("name", "host", "user"))
    if not re.fullmatch(r"[\w][\w .-]{0,39}", name):
        raise ValueError("name")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.:_-]{0,252}", host):
        raise ValueError("host")
    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9._@\\-]{0,63}", user):
        raise ValueError("user")
    try:
        port = int(entry.get("port") or 22)
    except (TypeError, ValueError):
        raise ValueError("port") from None
    if not 1 <= port <= 65535:
        raise ValueError("port")
    key = str(entry.get("key") or "").strip().strip('"')
    if "PRIVATE KEY" in key:
        raise ValueError("key_content")
    if key and not Path(key).expanduser().is_file():
        raise ValueError("key")
    if key.endswith(".pub"):
        raise ValueError("key_public")
    return {"name": name, "host": host, "user": user, "port": port, "key": str(Path(key).expanduser()) if key else ""}


def replace_all(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    ready = [clean(e) for e in entries]
    if len({e["name"].lower() for e in ready}) != len(ready):
        raise ValueError("twice")
    with _lock:
        FILE.parent.mkdir(parents=True, exist_ok=True)
        FILE.write_text(json.dumps(ready, ensure_ascii=False, indent=1), encoding="utf-8")
        blocks = []
        for e in ready:
            lines = [f"Host {alias(e['name'])}", f"  HostName {e['host']}", f"  User {e['user']}", f"  Port {e['port']}"]
            lines += [f'  IdentityFile "{e["key"]}"', "  IdentitiesOnly yes"] if e["key"] else []
            blocks.append("\n".join([*lines, "  BatchMode yes", "  StrictHostKeyChecking accept-new", "  ConnectTimeout 15"]))
        SSH_CONFIG.write_text("\n\n".join(blocks) + "\n", encoding="utf-8")
    return ready


def alias(name: str) -> str:
    return re.sub(r"\s+", "-", name.strip().lower())


def find(name: str) -> dict[str, Any]:
    wanted, all_of_them = alias(name), listing()
    for server in all_of_them:
        if alias(server["name"]) == wanted:
            return server
    known = ", ".join(s["name"] for s in all_of_them)
    raise ValueError(f"There is no server '{name}'. " + (f"The user has: {known}." if known else "The user has not added any: it is done in Settings, Servers."))


def _options(server: dict[str, Any]) -> list[str]:
    # BatchMode: a password or a passphrase cannot be typed from here, so better an error at once than waiting for ever
    options = ["-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=accept-new", "-o", "ConnectTimeout=15", "-o", "ServerAliveInterval=20"]
    if server["key"]:
        options += ["-i", server["key"], "-o", "IdentitiesOnly=yes"]
    return options


def ssh_command(server: dict[str, Any]) -> list[str]:
    program = shutil.which("ssh")
    if not program:
        raise ValueError("ssh is not installed on this computer: in Windows Settings, Optional features, add 'OpenSSH Client'.")
    return [program, "-T", *_options(server), "-p", str(server["port"]), "-l", server["user"], server["host"]]


def scp_command(server: dict[str, Any], here: str, there: str, upload: bool) -> list[str]:
    program = shutil.which("scp")
    if not program:
        raise ValueError("scp is not installed on this computer.")
    host = f"[{server['host']}]" if ":" in server["host"] else server["host"]
    far = f"{server['user']}@{host}:{there}"
    pair = [here, far] if upload else [far, here]
    return [program, "-r", *_options(server), "-P", str(server["port"]), "--", *pair]


_REFUSALS = {
    "refused_key": (r"permission denied", "The server refused the key: check user and key file in Settings, Servers. A key with a passphrase works only if ssh-agent has it."),
    "changed": (r"host key verification failed|remote host identification has changed", "The server's identity is not the one seen last time. It may have been reinstalled, or someone is in the middle: do not go on, tell the user."),
    "unknown_host": (r"could not resolve|name or service not known", "The address of the server does not exist: check it in Settings, Servers."),
    "silent": (r"timed out|no route to host|connection refused|unreachable", "The server does not answer: it may be off, or the port may be closed."),
    "open_key": (r"unprotected private key|bad permissions", "ssh refuses the key file because other users of this computer can read it."),
    "bad_key": (r"invalid format|error in libcrypto|load key", "ssh cannot read that key file: it must be a private key in OpenSSH format (PuTTY's .ppk must be converted)."),
}  # fmt: skip


def refusal(output: str) -> str:
    """Which of ssh's usual refusals this is, '' when none."""
    # The most precise first: a key that cannot be read also ends with "permission denied"
    order = ("changed", "unknown_host", "open_key", "bad_key", "refused_key", "silent")
    return next((key for key in order if re.search(_REFUSALS[key][0], output, re.IGNORECASE)), "")


def explain(output: str) -> str:
    """The same, in words that say what to do."""
    key = refusal(output)
    return _REFUSALS[key][1] if key else ""


def secrets() -> list[str]:
    """What must not reach a model even by accident, in the message of an error for instance."""
    return [v for s in listing() for v in (s["key"], s["host"]) if v]
