#!/usr/bin/env python3
import asyncio
import json
import os
import re
from pathlib import Path

from aiohttp import web

# aiortc bits
from aiortc import RTCPeerConnection, RTCSessionDescription
from aiortc.contrib.media import MediaPlayer
from aiortc.rtcconfiguration import RTCConfiguration, RTCIceServer

HERE = Path(__file__).parent.resolve()
RECEIVER_HTML = HERE / "receiver.html"

# ---- Adjust these if needed ----
PULSE_DEVICE = os.environ.get("PULSE_DEVICE", "PhoneSink.monitor")
USE_STUN = False   # True if you really need STUN; LAN-only is fastest & simplest
STUNS = [RTCIceServer(urls=["stun:stun.l.google.com:19302"])]
# --------------------------------

def tune_opus_sdp(sdp: str) -> str:
    m = re.search(r'^a=rtpmap:(\d+)\s*opus/48000', sdp, flags=re.M|re.I)
    if not m: return sdp
    pt = m.group(1)
    # Ensure a compact 10ms packet time, mono, FEC, modest bitrate
    fmtp = f"a=fmtp:{pt} minptime=10; ptime=10; stereo=0; sprop-stereo=0; " \
           f"useinbandfec=1; maxaveragebitrate=64000"
    if re.search(rf'^a=fmtp:{pt}\s', sdp, flags=re.M):
        sdp = re.sub(rf'^a=fmtp:{pt}.*$', fmtp, sdp, flags=re.M)
    else:
        sdp = re.sub(rf'(^a=rtpmap:{pt}.*$)', rf'\1\n{fmtp}', sdp, flags=re.M)
    return sdp

async def wait_for_ice_complete(pc: RTCPeerConnection):
    # Non-trickle: wait until all local ICE candidates are baked into localDescription.sdp
    while pc.iceGatheringState != "complete":
        await asyncio.sleep(0.05)

async def index(_):
    # Serve the receiver page
    return web.FileResponse(RECEIVER_HTML)

async def ws_handler(request: web.Request):
    ws = web.WebSocketResponse()
    await ws.prepare(request)

    # Create a per-connection RTCPeerConnection
    pc = RTCPeerConnection(
        RTCConfiguration(iceServers=STUNS if USE_STUN else [])
    )

    @pc.on("connectionstatechange")
    def _on_state_change():
        print("PC state:", pc.connectionState)

    # Capture Pulse monitor via FFmpeg (PyAV)
    player = MediaPlayer(
        PULSE_DEVICE,
        format="pulse",
        # mono is lower latency/bw and fine for speech
        options={"channels": "1", "sample_rate": "48000"}
    )
    if not player.audio:
        await ws.close(message=b"No Pulse/FFmpeg audio; check PULSE_DEVICE and ffmpeg pulse")
        await pc.close()
        return ws
    pc.addTrack(player.audio)

    # Build non-trickle OFFER (include all our candidates)
    offer = await pc.createOffer()
    offer = RTCSessionDescription(sdp=tune_opus_sdp(offer.sdp), type=offer.type)
    await pc.setLocalDescription(offer)
    await wait_for_ice_complete(pc)
    await ws.send_json({"type": "offer", "sdp": pc.localDescription.sdp})

    try:
        async for msg in ws:
            if msg.type != web.WSMsgType.TEXT:
                continue
            data = json.loads(msg.data)

            if data.get("type") == "answer":
                await pc.setRemoteDescription(
                    RTCSessionDescription(sdp=data["sdp"], type="answer")
                )
            # We ignore any "ice" from the phone; the page sends a consolidated answer.

    finally:
        await pc.close()
        await ws.close()

    return ws

def make_app():
    app = web.Application()
    app.router.add_get("/", index)
    app.router.add_get("/ws", ws_handler)
    app.router.add_static("/", str(HERE))
    return app

if __name__ == "__main__":
    web.run_app(make_app(), host="0.0.0.0", port=8080)
