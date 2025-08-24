#!/usr/bin/env python3
import json
import threading
from queue import Queue
from websocket import create_connection, WebSocketConnectionClosedException

import gi
gi.require_version('Gst', '1.0')
gi.require_version('GstWebRTC', '1.0')
gi.require_version('GstSdp', '1.0')
from gi.repository import Gst, GObject, GLib, GstWebRTC, GstSdp

SIGNAL_WS_URL = "ws://127.0.0.1:8080/ws"
PULSE_MONITOR = "PhoneSink.monitor"   # pactl list short sources | grep PhoneSink

Gst.init(None)

class Signaller(threading.Thread):
    def __init__(self):
        super().__init__(daemon=True)
        self.ws = None
        self.outq = Queue()

    def run(self):
        self.ws = create_connection(SIGNAL_WS_URL)
        while True:
            try:
                # send
                try:
                    msg = self.outq.get(timeout=0.05)
                    self.ws.send(msg)
                except Exception:
                    pass
                # recv
                data = self.ws.recv()
                on_signal_message(data)
            except WebSocketConnectionClosedException:
                break
            except Exception:
                pass

    def send(self, obj):
        try:
            self.outq.put_nowait(json.dumps(obj))
        except Exception:
            pass

signaller = None
webrtc = None

def on_offer_created(promise, _):
    promise.wait()
    reply = promise.get_reply()
    offer = reply.get_value("offer")
    webrtc.emit("set-local-description", offer, None)
    signaller.send({"type": "offer", "sdp": offer.sdp.as_text()})

def on_negotiation_needed(element):
    promise = Gst.Promise.new_with_change_func(on_offer_created, None)
    element.emit("create-offer", None, promise)

def on_ice_candidate(element, mlineindex, candidate):
    signaller.send({
        "type": "ice",
        "candidate": {"candidate": candidate, "sdpMLineIndex": int(mlineindex)}
    })

def on_signal_message(text):
    msg = json.loads(text)
    if msg.get("type") == "answer":
        ok, sdpmsg = GstSdp.SDPMessage.new()
        GstSdp.sdp_message_parse_string(msg["sdp"], sdpmsg)
        answer = GstWebRTC.WebRTCSessionDescription.new(GstWebRTC.WebRTCSDPType.ANSWER, sdpmsg)
        GLib.idle_add(webrtc.emit, "set-remote-description", answer, None)
    elif msg.get("type") == "ice" and "candidate" in msg:
        cand = msg["candidate"]
        if "candidate" in cand and "sdpMLineIndex" in cand:
            GLib.idle_add(webrtc.emit, "add-ice-candidate",
                          cand["sdpMLineIndex"], cand["candidate"])

def build_pipeline():
    global webrtc
    pipe = Gst.Pipeline.new("audio-send")

    # --- upstream chain: pulsesrc -> opus -> RTP ---
    src = Gst.ElementFactory.make("pulsesrc", "src")
    src.set_property("device", PULSE_MONITOR)
    conv = Gst.ElementFactory.make("audioconvert", "conv")
    res  = Gst.ElementFactory.make("audioresample", "res")
    caps = Gst.ElementFactory.make("capsfilter", "acaps")
    caps.set_property("caps", Gst.Caps.from_string("audio/x-raw,channels=2,rate=48000"))
    q1   = Gst.ElementFactory.make("queue", "q1")
    enc  = Gst.ElementFactory.make("opusenc", "enc")
    enc.set_property("bitrate", 64000)
    enc.set_property("inband-fec", True)
    pay  = Gst.ElementFactory.make("rtpopuspay", "pay")
    pay.set_property("pt", 96)
    rtp_caps = Gst.ElementFactory.make("capsfilter", "rtpcaps")
    rtp_caps.set_property("caps", Gst.Caps.from_string(
        "application/x-rtp,media=audio,encoding-name=OPUS,payload=96,clock-rate=48000"))
    q2   = Gst.ElementFactory.make("queue", "q2")

    webrtc = Gst.ElementFactory.make("webrtcbin", "webrtc")
    webrtc.set_property("bundle-policy", "max-bundle")
    webrtc.set_property("stun-server", "stun://stun.l.google.com:19302")

    for e in (src, conv, res, caps, q1, enc, pay, rtp_caps, q2, webrtc):
        if e is None:
            raise RuntimeError("Missing GStreamer plugin; check your gstreamer1.0-* packages")
        pipe.add(e)

    # Link linear part
    if not src.link(conv) or not conv.link(res) or not res.link(caps) or not caps.link(q1) \
       or not q1.link(enc) or not enc.link(pay) or not pay.link(rtp_caps) or not rtp_caps.link(q2):
        raise RuntimeError("Failed to link upstream (pulsesrc→opus→RTP)")

    # --- Create SENDONLY audio transceiver so a send RTP sink exists ---
    # Use RTP caps; this ensures we get the right kind of sink pad
    send_caps = Gst.Caps.from_string(
        "application/x-rtp,media=audio,encoding-name=OPUS,payload=96,clock-rate=48000")
    from gi.repository import GstWebRTC as W
    webrtc.emit("add-transceiver", W.WebRTCRTPTransceiverDirection.SENDONLY, send_caps)

    # --- Request a sink pad and link ---
    # Try both common template names
    sinkpad = None
    for name in ("sink_%u", "send_rtp_sink_%u"):
        try:
            if hasattr(webrtc, "request_pad_simple"):
                sinkpad = webrtc.request_pad_simple(name)
            if not sinkpad:
                # fallback: template → PadTemplate → request_pad
                factory = webrtc.get_factory()
                for t in factory.get_static_pad_templates():
                    if t.direction == Gst.PadDirection.SINK and t.presence == Gst.PadPresence.REQUEST and t.name_template == name:
                        sinkpad = webrtc.request_pad(t.get(), None, None)
                        break
        except Exception:
            sinkpad = None
        if sinkpad:
            break
    if not sinkpad:
        tmpls = [(t.name_template, t.direction.value_nick, t.presence.value_nick)
                 for t in webrtc.get_factory().get_static_pad_templates()]
        raise RuntimeError(f"Could not request webrtcbin sink pad; templates={tmpls}")

    pay_src = q2.get_static_pad("src")
    if pay_src.link(sinkpad) != Gst.PadLinkReturn.OK:
        raise RuntimeError("Failed to link RTP to webrtcbin sink")

    # Negotiation + ICE signals
    webrtc.connect("on-negotiation-needed", on_negotiation_needed)
    webrtc.connect("on-ice-candidate", on_ice_candidate)

    return pipe, webrtc

def main():
    global signaller, webrtc
    signaller = Signaller()
    signaller.start()

    pipe, webrtc = build_pipeline()

    bus = pipe.get_bus()
    bus.add_signal_watch()

    def on_msg(bus, msg):
        if msg.type == Gst.MessageType.ERROR:
            err, dbg = msg.parse_error()
            print("ERROR:", err, dbg)
            loop.quit()
        elif msg.type == Gst.MessageType.EOS:
            loop.quit()
    bus.connect("message", on_msg)

    pipe.set_state(Gst.State.PLAYING)
    try:
        loop.run()
    finally:
        pipe.set_state(Gst.State.NULL)

if __name__ == "__main__":
    loop = GLib.MainLoop()
    main()
