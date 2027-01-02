from __future__ import annotations

import json

from app.events import EventBus


async def test_a_full_queue_tells_the_client_to_refetch():
    bus = EventBus(queue_size=2)
    q = bus.subscribe("p")
    for i in range(3):
        bus.publish("p", "message.updated", {"id": i})
    assert json.loads(q.get_nowait())["type"] == "resync" and q.empty()
    bus.publish("p", "activity")
    assert json.loads(q.get_nowait())["type"] == "activity"
