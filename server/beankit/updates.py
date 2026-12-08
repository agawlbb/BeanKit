"""Bounded foreground subscriptions. A new connection always reconciles state."""
import asyncio
import secrets


class Updates:
    def __init__(self, backend):
        self.backend = backend
        self.subscribers = {}

    def subscribe(self, watch_id=None, secret=None, owner_hash=None):
        if len(self.subscribers) >= 64:
            raise ValueError('Too many subscriptions')
        queue = asyncio.Queue(maxsize=1)
        self.subscribers[queue] = (watch_id, secret, owner_hash)
        queue.put_nowait({'configuration', 'observations', 'flights', 'car_automations'})
        return queue

    def current(self, queue):
        watch_id, secret, owner_hash = self.subscribers[queue]
        if owner_hash is not None:
            return secrets.compare_digest(owner_hash, self.backend.state.get('credential_hash', ''))
        watch = self.backend.runtime['manager'].watches.get(watch_id, {})
        return secret is not None and secrets.compare_digest(secret, watch.get('companion', {}).get('secret', ''))

    def publish(self, topics, watch_id=None, entity=None):
        for queue, (recipient, _, _) in list(self.subscribers.items()):
            if not self.current(queue):
                pending = {'revoked'}
            elif watch_id is not None and recipient is not None and recipient != watch_id:
                continue
            else:
                if entity and recipient:
                    watch = self.backend.runtime['manager'].watches.get(recipient, {})
                    entities = {d['entity'] for d in watch.get('devices', [])}
                    entities.update(v for p in watch.get('panels', []) for k, v in p.items() if k.endswith('_entity'))
                    if entity not in entities:
                        continue
                pending = set(topics)
            if not queue.empty():
                pending.update(queue.get_nowait())
            queue.put_nowait(pending)

    async def close(self):
        self.publish({'revoked'})
