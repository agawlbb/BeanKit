"""Coalesced invalidations; waiters never clear a change received during work."""
import asyncio
import time


class Changes:
    def __init__(self):
        self.revision = 0
        self.event = asyncio.Event()

    def notify(self):
        self.revision += 1
        self.event.set()

    async def wait(self, revision, deadline=None):
        while revision == self.revision:
            self.event.clear()
            if deadline is None:
                await self.event.wait()
            else:
                remaining = deadline - time.time()
                if remaining <= 0:
                    return
                try:
                    await asyncio.wait_for(self.event.wait(), remaining)
                except TimeoutError:
                    return
