"""Cisco Webex REST API provider skeleton (group @mentions and direct messages)."""

from datetime import UTC, datetime
from typing import Any

from clock_in.config import WebexConfig
from clock_in.http import HttpError, HttpTransport
from clock_in.models import SourceName, StatusItem, UpdateCategory
from clock_in.providers.base import (
    ConfigurationError,
    ProviderError,
    parse_api_timestamp,
    truncate_text,
)


class WebexProvider:
    """Fetches recent @mentions in Webex spaces and new 1:1 direct messages."""

    name = SourceName.WEBEX.value

    def __init__(
        self,
        config: WebexConfig,
        transport: HttpTransport,
        *,
        ignore_self: bool = True,
    ) -> None:
        self._config = config
        self._transport = transport
        self._ignore_self = ignore_self

    def is_enabled(self) -> bool:
        return self._config.enabled

    def is_configured(self) -> bool:
        return bool(self._config.base_url and self._config.token)

    def configuration_hint(self) -> str:
        return f"Missing Webex token: set {self._config.token_env}"

    def fetch_updates(self, since: datetime) -> list[StatusItem]:
        if not self.is_configured():
            raise ConfigurationError(self.configuration_hint())

        since_utc = since.astimezone(UTC)
        try:
            me = self._get_me()
            my_id = str(me.get("id") or "")
            rooms = self._list_recent_rooms(since_utc)

            items: list[StatusItem] = []
            for room in rooms:
                room_type = str(room.get("type") or "")
                room_id = str(room.get("id") or "")
                room_title = str(room.get("title") or "Webex Space")
                if not room_id:
                    continue

                if room_type == "group" and self._config.check_mentions:
                    items.extend(self._fetch_room_mentions(room_id, room_title, since_utc, my_id))
                elif room_type == "direct" and self._config.check_direct_messages:
                    items.extend(self._fetch_direct_messages(room_id, room_title, since_utc, my_id))
            return items
        except HttpError as exc:
            raise ProviderError(str(exc)) from exc

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._config.token or ''}"}

    def _get_me(self) -> dict[str, Any]:
        payload = self._transport.request_json(
            "GET",
            f"{self._config.base_url}/people/me",
            headers=self._headers(),
        )
        return payload if isinstance(payload, dict) else {}

    def _list_recent_rooms(self, since: datetime) -> list[dict[str, Any]]:
        payload = self._transport.request_json(
            "GET",
            f"{self._config.base_url}/rooms",
            headers=self._headers(),
            params={"sortBy": "lastactivity", "max": self._config.max_rooms},
        )
        if not isinstance(payload, dict):
            return []
        rooms = payload.get("items", [])
        if not isinstance(rooms, list):
            return []

        active: list[dict[str, Any]] = []
        for room in rooms:
            last_activity_raw = room.get("lastActivity")
            if last_activity_raw and parse_api_timestamp(last_activity_raw) < since:
                # Rooms are sorted descending by lastActivity, so we can stop scanning early.
                break
            active.append(room)
        return active

    def _fetch_room_mentions(
        self,
        room_id: str,
        room_title: str,
        since: datetime,
        my_id: str,
    ) -> list[StatusItem]:
        payload = self._transport.request_json(
            "GET",
            f"{self._config.base_url}/messages",
            headers=self._headers(),
            params={"roomId": room_id, "mentionedPeople": "me", "max": 50},
        )
        return self._normalize_messages(
            payload,
            category=UpdateCategory.WEBEX_MENTION,
            title=room_title,
            room_id=room_id,
            since=since,
            my_id=my_id,
            exclude_self=self._ignore_self,
        )

    def _fetch_direct_messages(
        self,
        room_id: str,
        room_title: str,
        since: datetime,
        my_id: str,
    ) -> list[StatusItem]:
        payload = self._transport.request_json(
            "GET",
            f"{self._config.base_url}/messages",
            headers=self._headers(),
            params={"roomId": room_id, "max": 50},
        )
        return self._normalize_messages(
            payload,
            category=UpdateCategory.WEBEX_DM,
            title=f"DM: {room_title}",
            room_id=room_id,
            since=since,
            my_id=my_id,
            exclude_self=True,
        )

    def _normalize_messages(
        self,
        payload: Any,
        *,
        category: UpdateCategory,
        title: str,
        room_id: str,
        since: datetime,
        my_id: str,
        exclude_self: bool,
    ) -> list[StatusItem]:
        if not isinstance(payload, dict):
            return []
        messages = payload.get("items", [])
        if not isinstance(messages, list):
            return []

        items: list[StatusItem] = []
        for msg in messages:
            created_at = parse_api_timestamp(msg.get("created"))
            if created_at < since:
                continue
            sender_id = str(msg.get("personId") or "")
            if exclude_self and my_id and sender_id == my_id:
                continue

            msg_id = str(msg.get("id") or int(created_at.timestamp()))
            author = str(msg.get("personEmail") or sender_id or "Webex User")
            text = truncate_text(msg.get("text") or "(Attachment / card message)")
            items.append(
                StatusItem(
                    category=category,
                    source=SourceName.WEBEX,
                    title=title,
                    summary=text,
                    author=author,
                    timestamp=created_at,
                    # TODO: Map to Webex deep link (`webexteams://im?space=<room_id>`) if desired.
                    url=None,
                    external_id=f"webex-msg-{msg_id}",
                    metadata={"room_id": room_id, "message_id": msg_id},
                )
            )
        return items
