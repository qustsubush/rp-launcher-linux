from __future__ import annotations

import json
import re
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

GITHUB_URL = "https://github.com/qustsubush/rp-launcher-linux"
YOUTUBE_URL = "https://www.youtube.com/@qustgta5"

DISCORD_GUILD_ID = "1456902912361107551"
DISCORD_FALLBACK_INVITE = "https://discord.com/invite/VMwH8B7k"

_ALLOWED_INVITE_HOSTS = {"discord.com", "www.discord.com", "discord.gg"}
_INVITE_CODE = re.compile(r"^[A-Za-z0-9_-]+$")


class LinkError(RuntimeError):
    pass


def validate_discord_invite(value: object) -> str:
    if not isinstance(value, str) or not value:
        raise LinkError("Discord invite is missing")
    try:
        parts = urlsplit(value)
        port = parts.port
    except ValueError as e:
        raise LinkError("Invalid Discord invite URL") from e
    host = (parts.hostname or "").lower()
    if (
        parts.scheme != "https"
        or host not in _ALLOWED_INVITE_HOSTS
        or parts.username is not None
        or parts.password is not None
        or port not in (None, 443)
        or parts.query
        or parts.fragment
    ):
        raise LinkError("Invalid Discord invite URL")
    segments = [part for part in parts.path.split("/") if part]
    if host == "discord.gg":
        if len(segments) != 1:
            raise LinkError("Invalid Discord invite URL")
    elif len(segments) != 2 or segments[0] != "invite":
        raise LinkError("Invalid Discord invite URL")
    if not _INVITE_CODE.fullmatch(segments[-1]):
        raise LinkError("Invalid Discord invite URL")
    return value


def fetch_discord_invite(guild_id: str = DISCORD_GUILD_ID, timeout: float = 4.0) -> str:
    if not guild_id.isdigit():
        raise LinkError("Invalid Discord guild ID")
    query = urlencode({"with_counts": "true", "_": int(time.time() * 1000)})
    url = f"https://discord.com/api/guilds/{guild_id}/widget.json?{query}"
    request = Request(
        url,
        headers={
            "Accept": "application/json",
            "Cache-Control": "no-cache",
            "User-Agent": "RP-Launcher-Linux/1.0 (+https://github.com/qustsubush/rp-launcher-linux)",
        },
    )
    try:
        with urlopen(request, timeout=timeout) as response:
            if response.status != 200:
                raise LinkError(f"Discord widget returned HTTP {response.status}")
            payload = json.load(response)
    except LinkError:
        raise
    except (HTTPError, URLError, OSError, TimeoutError, ValueError) as e:
        raise LinkError(f"Discord widget request failed: {e}") from e
    if not isinstance(payload, dict):
        raise LinkError("Unexpected Discord widget response")
    return validate_discord_invite(payload.get("instant_invite"))
