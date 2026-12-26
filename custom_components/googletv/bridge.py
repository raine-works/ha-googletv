"""The TV app (Google TV by Raineworks): its local API (see protocol/README.md).

The app shows Home Assistant's notifications on the TV: pop-ups over whatever
is on screen (apps and HDMI inputs) with text, an image or a video, or in the
notification panel. The integration installs it over ADB, pairs with it over
ADB (no code to type), and sends it notifications.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
import json
from typing import Any

import aiohttp

BRIDGE_PACKAGE = "com.raineworks.tvbridge"
BRIDGE_PORT = 8721
BRIDGE_SERVICE_TYPE = "_rwtvbridge._tcp.local."
# The APK attached to each release (releases/download/v<version>/…), the
# latest one, and master's build for testing
APK_NAME = "raineworks-tv-bridge.apk"
BRIDGE_RELEASES_URL = "https://github.com/raine-works/ha-googletv/releases/download"
BRIDGE_APK_URL = (
    "https://github.com/raine-works/ha-googletv/releases/latest/download/"
    "raineworks-tv-bridge.apk"
)
BRIDGE_DEV_APK_URL = (
    "https://github.com/raine-works/ha-googletv/releases/download/tv-bridge-dev/"
    "raineworks-tv-bridge.apk"
)
# Where the app writes a pairing code for ADB (`via: adb`)
BRIDGE_PAIRING_FILE = f"/sdcard/Android/data/{BRIDGE_PACKAGE}/files/pairing_code"

TIMEOUT = aiohttp.ClientTimeout(total=10)
# The event stream: open for good, a ping every 15 s; silent this long, it's gone
EVENTS_TIMEOUT = aiohttp.ClientTimeout(total=None, connect=10, sock_read=45)


class BridgeError(Exception):
    """The app couldn't be reached, or refused."""


class BridgeAuthError(BridgeError):
    """The app doesn't know the token (it was reinstalled, or forgot pairings)."""


class BridgeUnreachableError(BridgeError):
    """Nothing answers on the app's port: it isn't running (or the TV is away).

    Only when no connection was made, so what was asked surely didn't happen
    and can be asked again.
    """


# What aiohttp raises when no connection was made (refused, no route, timed out)
NOT_CONNECTED = (aiohttp.ClientConnectorError, aiohttp.ConnectionTimeoutError)


class BridgeClient:
    """The TV app's API on one TV."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        host: str,
        token: str | None = None,
        port: int = BRIDGE_PORT,
    ) -> None:
        """Set up the client."""
        self._session = session
        self.host = host
        self.port = port
        self.token = token

    async def _request(
        self, method: str, path: str, body: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        headers = {"Authorization": f"Bearer {self.token}"} if self.token else {}
        url = f"http://{self.host}:{self.port}{path}"
        try:
            async with self._session.request(
                method, url, json=body, headers=headers, timeout=TIMEOUT
            ) as response:
                reply = await response.json(content_type=None)
                if response.status == 401:
                    raise BridgeAuthError(reply.get("error", "Not paired"))
                if response.status >= 400:
                    raise BridgeError(reply.get("error", f"HTTP {response.status}"))
                return reply
        except NOT_CONNECTED as err:
            raise BridgeUnreachableError(
                f"Can't reach the TV app on {self.host}: {err}"
            ) from err
        except (aiohttp.ClientError, TimeoutError, ValueError) as err:
            raise BridgeError(f"Can't reach the TV app on {self.host}: {err}") from err

    async def async_events(self) -> AsyncIterator[dict[str, Any]]:
        """What happens on the TV, as it happens, until the connection ends."""
        headers = {"Authorization": f"Bearer {self.token}"}
        url = f"http://{self.host}:{self.port}/api/events"
        try:
            async with self._session.get(
                url, headers=headers, timeout=EVENTS_TIMEOUT
            ) as response:
                if response.status == 401:
                    raise BridgeAuthError("Not paired")
                if response.status >= 400:
                    raise BridgeError(f"No event stream (HTTP {response.status})")
                async for line in response.content:
                    try:
                        event = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(event, dict):
                        yield event
        except NOT_CONNECTED as err:
            raise BridgeUnreachableError(
                f"Can't reach the TV app on {self.host}: {err}"
            ) from err
        except (aiohttp.ClientError, TimeoutError) as err:
            raise BridgeError(f"Event stream from {self.host} ended: {err}") from err

    async def async_request(
        self, method: str, path: str, body: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """Any of the app's endpoints (see protocol/README.md)."""
        return await self._request(method, path, body)

    async def async_confirm_start(self, name: str) -> str:
        """Ask on the TV whether Home Assistant may connect (Allow on the TV)."""
        reply = await self._request(
            "POST", "/api/pair/start", {"via": "confirm", "name": name}
        )
        return str(reply["pairing_id"])

    async def async_confirm_status(self, pairing_id: str) -> str:
        """How the request stands: ``pending``, ``denied``, ``expired``, ``unknown``,
        or ``allowed`` (its token kept).
        """
        reply = await self._request(
            "POST", "/api/pair/status", {"pairing_id": pairing_id}
        )
        if reply.get("status") == "allowed" and reply.get("token"):
            self.token = str(reply["token"])
        return str(reply.get("status", "unknown"))

    async def async_report(self, integration_version: str, adb: bool) -> None:
        """Tell the app who's connected, and how (for its screen)."""
        await self._request(
            "POST",
            "/api/client",
            {"integration_version": integration_version, "adb": adb},
        )

    async def async_home_assistant_token(self, token: str) -> None:
        """Give the app the TV's own user's token (for cameras over WebRTC)."""
        await self._request("POST", "/api/home_assistant", {"token": token})

    async def async_info(self) -> dict[str, Any]:
        """Who the app is (no token needed)."""
        return await self._request("GET", "/api/info")

    async def async_pair_start(self, via: str) -> str:
        """Start pairing; the code goes on screen (``screen``) or to ADB (``adb``)."""
        reply = await self._request("POST", "/api/pair/start", {"via": via})
        return str(reply["pairing_id"])

    async def async_pair_finish(self, pairing_id: str, code: str) -> str:
        """The token for a right code."""
        reply = await self._request(
            "POST", "/api/pair/finish", {"pairing_id": pairing_id, "code": code}
        )
        self.token = str(reply["token"])
        return self.token

    async def async_state(self) -> dict[str, Any]:
        """The screen, the app in front, the app's permissions."""
        return await self._request("GET", "/api/state")

    async def async_notify(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Show a notification; whether it popped up, went to the panel, and why."""
        return await self._request("POST", "/api/notify", payload)

    async def async_dismiss(self, tag: str | None = None) -> None:
        """Take a pop-up (or all of them) down."""
        await self._request("POST", "/api/dismiss", {"tag": tag} if tag else {})

    async def async_play(self, payload: dict[str, Any]) -> None:
        """Play media full screen, or announce it over what's on."""
        await self._request("POST", "/api/play", payload)

    async def async_dashboard(self, url: str, token: str) -> None:
        """Show a Home Assistant dashboard full screen, signed in with ``token``."""
        await self._request("POST", "/api/dashboard", {"url": url, "token": token})

    async def async_stop(self) -> None:
        """Close the player and dashboard, and stop announcing."""
        await self._request("POST", "/api/stop")

    async def async_unpair(self) -> None:
        """Make the app forget this token."""
        await self._request("POST", "/api/unpair")

    async def async_rules(
        self, changes: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """The rules (hidden apps, pop-ups'), changed first if ``changes`` given."""
        if changes:
            return await self._request("POST", "/api/rules", changes)
        return await self._request("GET", "/api/rules")


def parse_pairing_file(text: str) -> tuple[str, str] | None:
    """``<pairing_id> <code>`` from the app's pairing file, if it's there."""
    parts = text.split()
    if len(parts) == 2 and parts[1].isdigit() and len(parts[1]) == 6:
        return parts[0], parts[1]
    return None
