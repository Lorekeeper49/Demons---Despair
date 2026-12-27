"""The player's side of a roll the DM calls for, shared by both apps: a request arrives over the table
connection (core/network.py), the person at this app rolls it in the app's own roll prompt, and the
result goes back to the DM who asked. desktop/roll_calls.py is the DM's side (and uses this for a
desktop player); the phone's app sets one up in mobile/app.py.

Nothing in a request is taken for granted (core.roll_call.request_from_message checks it), only the DM
who sent a request can call it off, and if that DM leaves the table the prompt goes away with them."""
from __future__ import annotations

import asyncio
import logging
from typing import Awaitable, Callable

from core.roll_call import RollRequest, request_from_message

_log = logging.getLogger(__name__)


class RollAnswers:
    """Answers `network`'s roll requests. `prompt(request)` has the person here roll it and returns the
    result; `notify(text, kind)` tells them something ("info", "warning" or "negative"). One prompt is
    shown at a time: a second request waits for the first to be rolled."""

    def __init__(self, network, prompt: Callable[[RollRequest], Awaitable[int]],
                 notify: Callable[[str, str], None]) -> None:
        self.network, self.prompt, self.notify = network, prompt, notify
        self.tasks: dict[tuple[str, str], asyncio.Task] = {}  # (who asked, their id) -> the roll
        self._one_at_a_time = asyncio.Lock()
        network.handlers.update(roll_request=self._on_request, roll_cancel=self._on_cancel)
        network.watchers.append(self._on_connections)

    @property
    def waiting(self) -> int:
        """How many asked-for rolls haven't been sent back yet."""
        return len(self.tasks)

    def _on_request(self, msg: dict) -> None:
        key = (str(msg.get("from")), str(msg.get("id")))
        if key in self.tasks:  # the same request twice: it's being answered already
            return
        task = self.tasks[key] = asyncio.ensure_future(self._answer(key[0], msg))
        task.add_done_callback(lambda done: self.tasks.pop(key, None) if self.tasks.get(key) is done else None)

    async def _answer(self, sender: str, msg: dict) -> None:
        reply = {"type": "roll_result", "to": [sender], "id": msg.get("id")}
        try:
            request = request_from_message(msg.get("request"))
            await self.network.send({"type": "roll_ack", "to": [sender], "id": msg.get("id")})
            self.notify(f"{sender} calls for a roll: {request.name}, {request.what}", "info")
            async with self._one_at_a_time:
                reply["value"] = await self.prompt(request)
        except asyncio.CancelledError:
            raise  # called off: nothing goes back
        except Exception as exc:
            _log.exception("couldn't roll what %s asked for", sender)
            reply["error"] = str(exc)
        error = await self.network.send(reply)
        if error and "value" in reply:
            self.notify(f"Couldn't send your roll ({reply['value']}): {error}. Tell the DM.", "negative")

    def _on_cancel(self, msg: dict) -> None:
        task = self.tasks.pop((str(msg.get("from")), str(msg.get("id"))), None)
        if task is not None:
            task.cancel()
            self.notify(f"{msg.get('from')} called off the roll.", "info")

    def _on_connections(self) -> None:
        """Whoever asked has left the table (or this app has): their rolls are off."""
        for key in [key for key in self.tasks if key[0] not in self.network.available_clients]:
            self.tasks.pop(key).cancel()
