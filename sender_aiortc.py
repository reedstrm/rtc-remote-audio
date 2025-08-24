#!/usr/bin/env python3
import asyncio
import json
import sys
import aiohttp

from aiortc import RTCPeerConnection, RTCSessionDescription
from aiortc.contrib.media import MediaPlayer
from aiortc.rtcconfiguration import RTCConfiguration, RTCIceServer

SIGNAL_WS_URL = "ws://127.0.0.1:8080/ws"
PULSE_DEVICE  = "PhoneSink.monitor"
USE_STUN      = False  # host-only for LAN; set True if you actually need STUN

async def run():
    pc = RTCPeerConnection(
        RTCConfiguration(
            iceServers=[] if not USE_STUN else [RTCIceServer(urls=["stun:stun.l.google.com:19302"])]
        )
    )

    @pc.on("connectionstatechange")
    def on_state():
        print("PC state:", pc.connectionState)

    player = MediaPlayer(
        PULSE_DEVICE,
        format="pulse",
        options={"channels": "2", "sample_rate": "48000"}
    )
    if not player.audio:
        print("ERROR: No audio track from Pulse. Check device name and ffmpeg Pulse support.", file=sys.stderr)
        return
    pc.addTrack(player.audio)

    async with aiohttp.ClientSession() as session:
        async with session.ws_connect(SIGNAL_WS_URL) as ws:

            @pc.on("icecandidate")
            async def on_icecandidate(event):
                cand = event.candidate
                if cand is not None:
                    await ws.send_json({
                        "type": "ice",
                        "candidate": {
                            "candidate": cand.to_sdp(),
                            "sdpMid": cand.sdpMid,
                            "sdpMLineIndex": cand.sdpMLineIndex,
                        }
                    })

            offer = await pc.createOffer()
            await pc.setLocalDescription(offer)
            await ws.send_json({"type": "offer", "sdp": pc.localDescription.sdp})

            async for msg in ws:
                if msg.type != aiohttp.WSMsgType.TEXT:
                    continue
                data = json.loads(msg.data)

                if data.get("type") == "answer":
                    await pc.setRemoteDescription(
                        RTCSessionDescription(sdp=data["sdp"], type="answer")
                    )
                # ignore any 'ice' from the phone (we're non-trickle on that side)

if __name__ == "__main__":
    asyncio.run(run())
