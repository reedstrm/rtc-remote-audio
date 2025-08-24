#!/usr/bin/env python3
import asyncio
from aiohttp import web, WSMsgType

clients = set()

async def ws_handler(request):
    ws = web.WebSocketResponse()
    await ws.prepare(request)
    clients.add(ws)
    try:
        async for msg in ws:
            if msg.type == WSMsgType.TEXT:
                # Fan-out to everyone else (1:1 in this demo)
                for peer in list(clients):
                    if peer is not ws:
                        await peer.send_str(msg.data)
    finally:
        clients.discard(ws)
    return ws

async def index(request):
    # Serve the receiver page to the phone
    return web.FileResponse('receiver.html')

app = web.Application()
app.router.add_get('/', index)
app.router.add_get('/ws', ws_handler)

if __name__ == '__main__':
    web.run_app(app, host='0.0.0.0', port=8080)
