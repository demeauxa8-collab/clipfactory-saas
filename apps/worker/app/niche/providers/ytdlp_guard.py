"""yt-dlp behind a network fence. Executed by path, in a process of its own:

    python -I ytdlp_guard.py <yt-dlp arguments>

The provider only submits canonical video URLs of three platforms. This file keeps that
promise whatever happens next (redirect, URL embedded in a page, proxy setting, DNS
answer): a name outside the platforms is never resolved, a connection only leaves for a
public address on port 443, and no other program can start, since it would escape these
checks.
"""

from __future__ import annotations

import ipaddress
import resource
import sys

# Pages, public APIs and caption files. YouTube serves its media from googlevideo.com,
# which is absent on purpose.
HOSTS = (
    "youtube.com",
    "tiktok.com",
    "tiktokcdn.com",
    "tiktokcdn-eu.com",
    "tiktokcdn-us.com",
    "tiktokv.com",
    "instagram.com",
    "cdninstagram.com",
    "fbcdn.net",
)
DATAGRAMS = frozenset({"socket.sendto", "socket.sendmsg"})
PROCESSES = frozenset(
    {
        "subprocess.Popen",
        "os.system",
        "os.exec",
        "os.posix_spawn",
        "os.fork",
        "os.forkpty",
        "pty.spawn",
    }
)
MAX_FILE_BYTES = 2 * 1024 * 1024
# Exit status when the network fence refused at least one destination.
REFUSED = 97
_NAT64 = ipaddress.ip_network("64:ff9b::/96")


def is_public(address: str) -> bool:
    """True for a global unicast address, looking through IPv4 embedded in IPv6."""
    ip = ipaddress.ip_address(address.partition("%")[0])
    if isinstance(ip, ipaddress.IPv6Address):
        if ip in _NAT64 or int(ip) >> 32 == 0:
            ip = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
        else:
            ip = ip.ipv4_mapped or ip.sixtofour or (ip.teredo[1] if ip.teredo else ip)
    return ip.is_global and not (ip.is_multicast or ip.is_reserved)


def refusal(event: str, args: tuple) -> str | None:
    """Reason to refuse this audited operation, or None to let it through.

    "port" is not an alarm: YouTube sends the clients it doubts to plain HTTP.
    """
    if event == "socket.getaddrinfo":
        host = args[0].decode("ascii", "replace") if isinstance(args[0], bytes) else str(args[0])
        host = host.rstrip(".").lower()
        if not any(host == name or host.endswith("." + name) for name in HOSTS):
            return "host"
    elif event == "socket.connect":
        address = args[1]
        try:
            public = isinstance(address, tuple) and is_public(address[0])
        except ValueError:
            public = False
        if not public:
            return "address"
        if address[1] != 443:
            return "port"
    elif event in DATAGRAMS:
        return "datagram"
    elif event in PROCESSES:
        return "process"
    return None


def main(arguments: list[str]) -> None:
    refused = []

    def fence(event: str, args: tuple) -> None:
        reason = refusal(event, args)
        if reason is None:
            return
        # yt-dlp also looks for ffmpeg on every run, and copes without it.
        if reason not in ("process", "port"):
            refused.append(reason)
        raise PermissionError(f"niche fence: {reason} refused")

    # libcurl opens its own sockets, invisible to audit hooks.
    sys.modules["curl_cffi"] = None
    import yt_dlp

    resource.setrlimit(resource.RLIMIT_FSIZE, (MAX_FILE_BYTES, MAX_FILE_BYTES))
    sys.addaudithook(fence)
    try:
        yt_dlp.main(arguments)
    except SystemExit:
        if refused:
            raise SystemExit(REFUSED) from None
        raise


if __name__ == "__main__":
    main(sys.argv[1:])
