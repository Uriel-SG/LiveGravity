"""What a command does to the computer: only looks, changes something, or does what cannot be taken back.

It is a safety net made of known commands, not a proof: a script written a moment ago can contain anything. That is why a job as a
whole needs a yes, and why what is not recognised counts as a change.
"""

from __future__ import annotations

import re
from typing import Any, Literal

Effect = Literal["read", "change", "danger"]

# Lost for good, seen by others, or able to lock the user out. Looked for in the whole text, whatever surrounds it.
_DANGER = re.compile(
    r"""
    (?<![\w.-])(?:
        rm\s+(?:-\w*\s+)*(?:-\w*[rf]\w*|--recursive|--force)          # rm -rf
      | (?:remove-item|ri|del|erase|rd|rmdir|rm|unlink|shred|srm)\s
      | clear-(?:content|recyclebin|disk|eventlog) | format(?:-volume)?\s | diskpart | mkfs | fdisk | parted
      | dd\s[^|;]*\bof= | cipher\s+/w | vssadmin\s+delete | wbadmin\s+delete | bcdedit
      | (?:stop-process|spps|taskkill|pkill|killall|skill|kill)\s     # what was not saved is lost
      | shutdown | reboot | poweroff | halt\b | restart-computer | stop-computer | logoff
      | reg(?:\.exe)?\s+delete | remove-itemproperty | sc(?:\.exe)?\s+delete | remove-\w+
      | userdel | deluser | groupdel | passwd | chpasswd | net\s+user\s | usermod | visudo
      | uninstall-\w+ | (?:winget|choco|scoop|brew|snap)\s+(?:uninstall|remove) | msiexec[^|;]*/x
      | (?:apt|apt-get|dnf|yum|zypper|pacman|apk)\s+(?:-\w+\s+)*(?:remove|purge|autoremove|erase|-R\w*)
      | git\s+(?:-\S+\s+)*(?:push|clean|filter-branch|reset\s+--hard|checkout\s+--|branch\s+-D|stash\s+(?:drop|clear))
      | (?:npm|pnpm|yarn|cargo|twine|poetry|gem)\s+(?:publish|upload) | gh\s+(?:release|repo|pr|issue|secret)\s+(?:create|delete|edit|merge|set|close)
      | docker\s+(?:system\s+prune|(?:volume|image|container|network)\s+(?:rm|prune)|rm\b|rmi\b|compose\s[^|;]*down[^|;]*(?:-v\b|--volumes))
      | kubectl\s+(?:delete|drain) | terraform\s+(?:destroy|apply) | (?:aws|gcloud|az)\s[^|;]*\b(?:delete|terminate|remove)
      | iptables\s[^|;]*(?:-F|--flush|DROP) | ufw\s+(?:enable|disable|reset|deny) | netsh\s+advfirewall | set-netfirewall\w*
      | systemctl\s+(?:stop|disable|mask)\s | crontab\s+-r | truncate\s | tee\s+/(?:etc|boot|dev)
      | chmod\s+(?:-\w+\s+)*[0-7]?777 | chown\s+-R | icacls\s[^|;]*/(?:reset|remove|deny) | takeown
      | (?:send-mailmessage|sendmail|mailx?)\s
    )
    | \b(?:drop|truncate)\s+(?:table|database|schema|user|index) | \bdelete\s+from\s
    | \bfind\s[^|;]*\s-(?:delete|exec(?:dir)?\s+rm) | \bxargs\s+(?:-\S+\s+)*rm\b
    | \b(?:rmtree|unlink|removedirs)\s*\( | \bos\.(?:remove|rmdir)\s*\( | \bfs\.(?:rm|unlink|rmdir)\w*\(
    | >\s*/dev/(?:sd|nvme|disk|hd) | :\(\)\s*\{
    | \|\s*(?:sudo\s+)?(?:ba|z|da|k)?sh\b | \b(?:iex|invoke-expression)\b | -e(?:nc|ncodedcommand)?\s+[A-Za-z0-9+/=]{16,}
    | frombase64string | base64\s+(?:-d|--decode)[^|;]*\| | \bdownloadstring\b
    | sshd_config | authorized_keys | /etc/(?:passwd|shadow|sudoers|fstab)
    """,
    re.IGNORECASE | re.VERBOSE,
)
# Reading these gives away the keys of the user's servers and accounts
_SECRET = re.compile(
    r"(?:^|[\\/\s\"'~])(?:id_(?:rsa|dsa|ecdsa|ed25519)(?!\.pub)\b|\.env(?:\.\w+)?\b|[\w.-]+\.(?:pem|ppk|pfx|p12|kdbx|key)\b|\.aws[\\/]credentials"
    r"|\.git-credentials|\.netrc|oauth_creds|login data\b|cookies\b|servers\.json)|\b(?:cmdkey|vaultcmd|get-credential|security\s+find-)",
    re.IGNORECASE,
)

_READERS = frozenset(
    """
    ls dir pwd cd cat type more less head tail grep egrep rg findstr find where which whereis whoami hostname uname date uptime df du free top
    ps tasklist systeminfo ver id groups env printenv echo printf wc sort uniq cut tr nl stat file tree test true false exit
    get-childitem gci get-content gc get-item gi get-itemproperty get-process gps get-service gsv get-location gl get-date get-command gcm
    get-host get-help get-member gm get-computerinfo get-ciminstance get-wmiobject get-psdrive get-volume get-disk get-partition
    get-netipaddress get-netadapter get-netipconfiguration get-nettcpconnection get-dnsclientserveraddress get-hotfix get-winevent get-eventlog
    get-filehash get-acl get-localuser get-localgroup get-localgroupmember get-package get-module get-variable get-alias get-history
    get-scheduledtask get-timezone get-culture get-uptime test-path test-connection test-netconnection resolve-path resolve-dnsname
    select-object select select-string sls where-object ? foreach-object % sort-object group-object measure-object measure format-table ft
    format-list fl format-wide out-string out-host write-output write-host write convertto-json convertfrom-json convertto-csv
    convertfrom-csv compare-object split-path join-path
    ipconfig ifconfig ip ping tracert traceroute nslookup dig host netstat ss arp route getent lsblk lscpu lsusb lspci lsof journalctl dmesg
    last w who jq awk column basename dirname realpath readlink md5sum sha1sum sha256sum certutil
    """.split()
)
# Programs that look or change depending on what follows
_READING_WORDS: dict[str, re.Pattern[str]] = {
    name: re.compile(words, re.IGNORECASE)
    for name, words in {
        "git": r"^(?:-\S+\s+\S+\s+)*(?:status|log|diff|show|branch(?:\s+-\w*[avr]\w*)?$|remote(?:\s+-v)?$|rev-parse|ls-files|blame|describe|--version|config\s+--(?:get|list))",
        "docker": r"^(?:ps|images|logs|inspect|info|version|stats|top|port|--version|compose\s+(?:ps|logs|config|ls)|volume\s+ls|network\s+ls)",
        "systemctl": r"^(?:status|list-\S+|is-\S+|show|cat|--version)", "service": r"\bstatus$", "kubectl": r"^(?:get|describe|logs|version|top)",
        "npm": r"^(?:ls|list|view|outdated|-v|--version|config\s+get)", "node": r"^(?:-v|--version)$", "python": r"^(?:-V|--version)$",
        "python3": r"^(?:-V|--version)$", "py": r"^(?:-\S+\s+)?(?:-V|--version)$", "pip": r"^(?:list|show|freeze|--version|check)",
        "pip3": r"^(?:list|show|freeze|--version|check)", "winget": r"^(?:list|show|search|--version|source\s+list)",
        "apt": r"^(?:list|show|search|policy)", "apt-cache": r"", "dpkg": r"^-[lLsS]", "rpm": r"^-q", "gh": r"^\S+\s+(?:list|view|status)",
        "nginx": r"^-[vVtT]", "sc": r"^q", "sc.exe": r"^q", "reg": r"^query", "schtasks": r"^/query", "ufw": r"^status", "net": r"^(?:view|statistics|config)",
        "curl": r"^(?!.*(?:(?:^|\s)-\w*(?-i:[XdFToO])|--(?:request|data|form|upload|output|remote)))", "openssl": r"^(?:version|x509|s_client)",
    }.items()
}  # fmt: skip
_SEPARATORS = re.compile(r"\|\||&&|[;|\n{}]|(?<![>&])&(?!>)")
_WRITES = re.compile(r"(?<![<\-=0-9&])\d?>{1,2}(?!\s*(?:&\d|\$null|/dev/null|nul\b))|\b(?:out-file|set-content|add-content|tee-object)\b", re.IGNORECASE)
_SSH = re.compile(r"^\s*(?:&\s*)?\"?(?:\S*[\\/])?ssh(?:\.exe)?\"?\s+((?:-[A-Za-z]\s+(?:\"[^\"]*\"|\S+)\s+|-[A-Za-z]\s+)*)(\S+)\s+(.+)$", re.IGNORECASE | re.DOTALL)


def _blank_quotes(text: str) -> str:
    """Words inside quotes are data, and a ';' in them separates nothing. The length does not change."""
    return re.sub(r"'[^']*'|\"[^\"]*\"", lambda m: m.group()[0] + "_" * (len(m.group()) - 2) + m.group()[0], text)


def _reads(segment: str) -> bool:
    words = segment.strip().lstrip("(&{").strip()
    words = re.sub(r"^(?:(?:sudo|time|nice|command)\s+(?:-\w\s+)*|\w+=\S*\s+)+", "", words)
    if not words:
        return True
    name, _, rest = words.partition(" ")
    name = name.strip("\"'(){}").lower().removesuffix(".exe").rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
    if name.startswith("$") or (name.startswith("[") and "::" in words):  # a variable or a .NET call: it can do anything
        return bool(re.fullmatch(r"\$[\w.:\[\]]+(?:\s+-\w+\s+[^=()]+)?\s*", words))  # "$_.Length -gt 1MB" only compares
    if name in _READERS:
        return True
    if name in _READING_WORDS:
        return bool(_READING_WORDS[name].search(rest.strip()))
    return rest.strip() in {"--version", "-version", "--help", "-h", "/?"}


def effect_of(command: str) -> Effect:
    text = (command or "").strip()
    if not text:
        return "read"
    if _SECRET.search(text) or _DANGER.search(text):
        return "danger"
    remote = _SSH.match(text)
    if remote:  # what matters is what the server is told to do
        return effect_of(remote.group(3).strip().strip("\"'"))
    plain = _blank_quotes(text)
    if "$(" in plain or "`" in plain or re.search(r"\$\(|`", text) or _WRITES.search(plain):
        return "change"
    return "read" if all(_reads(part) for part in _SEPARATORS.split(plain)) else "change"


def is_secret(path: str) -> bool:
    return bool(_SECRET.search(f" {path}"))


_PRIVATE_KEY = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)", re.DOTALL)
_TOKENS = re.compile(r"\b(?:AIza[\w-]{30,}|AQ\.[\w-]{20,}|sk-[\w-]{20,}|gh[pousr]_\w{30,}|github_pat_\w{30,}|xox[abprs]-[\w-]{10,}|AKIA[0-9A-Z]{16}|\d{8,10}:AA[\w-]{32,}|private-[0-9a-f]{16,})")


def scrub(text: str, *known: str) -> str:
    """Takes keys out of what is about to be sent to a model."""
    clean = _TOKENS.sub("[hidden key]", _PRIVATE_KEY.sub("[hidden private key]", text or ""))
    for secret in known:
        if secret and len(secret) >= 6:
            clean = clean.replace(secret, "[hidden]")
    return clean


def needs_a_yes(effect: Effect, safety_mode: str) -> bool:
    """The job itself has already been approved: in smart mode only what cannot be undone is asked again."""
    if safety_mode == "auto":
        return False
    return effect == "danger" or (safety_mode == "confirm" and effect == "change")


def effect_of_step(kind: str, title: str, details: dict[str, Any] | None = None) -> Effect:
    """For the steps Antigravity asks about: it says what kind they are, and gives the command when there is one."""
    command = str((details or {}).get("CommandLine") or (details or {}).get("command") or "")
    if command or kind == "execute":
        return effect_of(command or title)
    if any(is_secret(str(v)) for v in (details or {}).values()):
        return "danger"
    return {"read": "read", "search": "read", "fetch": "read", "think": "read", "delete": "danger"}.get(kind, "change")  # type: ignore[return-value]
