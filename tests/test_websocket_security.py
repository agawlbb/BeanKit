"""Exercise the production transport with tiny, excessively fragmented messages.

All sockets and credentials are synthetic and confined to this VM test process.
"""
import asyncio
import json
from pathlib import Path
import socket

import pytest
import uvicorn
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed

from server.beankit.app import create_app, digest
from .test_server import FakeHA


@pytest.mark.asyncio
@pytest.mark.parametrize('fragments,rejected', [(32, False), (4097, True)])
async def test_deployed_transport_bounds_fragment_count(tmp_path, fragments, rejected):
    # Use the actual shipped launcher's transport selection, not Uvicorn's
    # possibly different default in a test-only configuration.
    dockerfile = Path(__file__).resolve().parents[1] / 'server' / 'Dockerfile'
    command = next(json.loads(line[4:]) for line in dockerfile.read_text().splitlines() if line.startswith('CMD '))
    transport = command[command.index('--ws') + 1] if '--ws' in command else 'auto'
    app = create_app({'public_url': 'https://beankit.test', 'private_dir': str(tmp_path)}, FakeHA(tmp_path))
    listener = socket.socket()
    listener.bind(('127.0.0.1', 0)); listener.listen(); listener.setblocking(False)
    port = listener.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, log_level='critical', ws=transport,
                                          ws_max_size=24576, ws_max_queue=4))
    task = asyncio.create_task(server.serve(sockets=[listener]))
    try:
        async with asyncio.timeout(5):
            while not server.started:
                if task.done():
                    await task
                await asyncio.sleep(.01)
        app.state.backend.state['credential_hash'] = digest('synthetic-owner')
        url = f'ws://127.0.0.1:{port}/v1/events'
        headers = {'Authorization': 'Bearer synthetic-owner'}
        async with asyncio.timeout(5):
            async with connect(url, additional_headers=headers, compression=None) as ws:
                payload = ['{', *([''] * (fragments - 2)), '}']
                if rejected:
                    with pytest.raises(ConnectionClosed) as closed:
                        await ws.send(payload)
                        await ws.recv()
                    assert closed.value.rcvd is not None
                    assert closed.value.rcvd.code == 1009
                else:
                    await ws.send(payload)
                    assert 'configuration' in json.loads(await ws.recv())['topics']
            # A rejected peer must not disrupt subsequent legitimate clients.
            async with connect(url, additional_headers=headers) as ws:
                await ws.send('{}')
                assert 'configuration' in json.loads(await ws.recv())['topics']
    finally:
        server.should_exit = True
        await asyncio.wait_for(task, 5)
        listener.close()
