# rtc-remote-audio

Stream your Linux desktop audio to your Android phone over **WebRTC**, then listen on any headset paired to the phone.
Low-latency, LAN-friendly, and simple to run.

---

## How it works

`remote-stream.py` is a tiny **aiohttp** server that:
- serves the phone UI (`receiver.html`, `favicon.svg`, `site.webmanifest`, `sw.js`);
- captures a PulseAudio/PipeWire **monitor** source (typically a **null sink** monitor);
- creates a WebRTC **offer** via WebSocket; the phone answers (non-trickle);
- encodes audio as **Opus** and streams it using **aiortc**.

---

## Requirements

- Linux desktop with PulseAudio/PipeWire
- Python 3.10+ (recommend `/usr/bin/python3`)
- System package: `ffmpeg`
- Python packages: `aiohttp`, `aiortc`

---

## Installation

    # Clone
    git clone https://github.com/reedstrm/rtc-remote-audio.git
    cd rtc-remote-audio

    # System deps
    sudo apt update
    sudo apt install -y ffmpeg python3-pip

    # Python deps
    python3 -m pip install --user -U aiohttp aiortc

---

## Usage

1) Create a **null sink** (once per boot/session):

    pactl load-module module-null-sink sink_name=PhoneSink sink_properties=device.description=PhoneSink

2) Run the server:

    /usr/bin/python3 remote-stream.py

3) On your **Android phone** (same LAN), open:

    http://<desktop-ip>:8080

Tap **Start** (you can “Add to Home screen” to install as a PWA).
Tap **Blank screen** to pocket the phone safely.

4) On your **desktop**, route an app into the null sink so the stream has signal:

    pactl list short sink-inputs            # note <ID> of the app
    pactl move-sink-input <ID> PhoneSink
    # (optional) make PhoneSink the default for new streams
    pactl set-default-sink PhoneSink

---

## Configuration

### Choose the capture source

Default: `PhoneSink.monitor`. Override with `PULSE_DEVICE`:

    PULSE_DEVICE=alsa_output.pci-0000_00_1f.3.analog-stereo.monitor /usr/bin/python3 remote-stream.py

### LAN / ICE

- Default is **LAN-only** (no STUN) for lowest latency.
- If you must cross subnets/NAT, enable STUN in the script and allow UDP both ways.

---

## Android tips

- Browser app → **Battery**: set to **Unrestricted**.
- Allow browser **background data**.
- If power button pauses audio, use **Blank screen** instead of locking, or adjust lock timing (e.g., “lock after timeout”).
- Chrome often background-throttles less than Firefox.
- Install as a PWA for one-tap launch.

---

## Troubleshooting

**No audio on phone**

    ffmpeg -hide_banner -f pulse -i PhoneSink.monitor -t 3 -f null -
    # If silent, you haven’t moved an app to PhoneSink yet.

**Stuck at “connecting”**
- Phone and desktop must be on the **same LAN** (or allow UDP between them).
- Keep STUN off for local-network use unless you really need it.

**Disconnects on lock**
- Use **Blank screen** and leave **Auto-reconnect** enabled (default).
- After unlock, any tap resumes audio if the browser suspended the AudioContext.

**pyenv quirks**
- Prefer `/usr/bin/python3` for this project to avoid GI/FFmpeg path issues.

---

## Handy commands

    # list sources / confirm monitor exists
    pactl list short sources | grep -E 'PhoneSink|monitor'

    # move an app to PhoneSink
    pactl list short sink-inputs
    pactl move-sink-input <ID> PhoneSink

    # unload the null sink (hard stop)
    pactl list short modules | awk '/module-null-sink/ {print $1}' | xargs -r -n1 pactl unload-module

---

## Optional: systemd (user) service

Create `~/.config/systemd/user/rtc-remote-audio.service`:

    [Unit]
    Description=RTC Remote Audio server
    After=default.target

    [Service]
    ExecStart=/usr/bin/python3 %h/rtc-remote-audio/remote-stream.py
    Environment=PULSE_DEVICE=PhoneSink.monitor
    Restart=on-failure

    [Install]
    WantedBy=default.target

Enable & run:

    systemctl --user daemon-reload
    systemctl --user enable --now rtc-remote-audio.service

---

## Security

Designed for **trusted LAN** use (no auth/TLS/TURN). If exposing beyond your LAN, add **TLS**, **authentication**, and consider **TURN**.

## License

MIT (add a `LICENSE` file).
