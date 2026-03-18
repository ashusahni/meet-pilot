"""
audio_capture.py — PyAudio system audio capture for MeetPilot.
Captures from VB-CABLE (Windows) or BlackHole (Mac) virtual audio device.
Falls back to default microphone if virtual cable not found.

Standalone test:
    python -m backend.audio_capture
"""

import asyncio
import time
from typing import Optional
from backend.config import (
    AUDIO_INPUT_DEVICE,
    AUDIO_SAMPLE_RATE,
    AUDIO_CHANNELS,
    AUDIO_CHUNK_SIZE,
)

# PyAudio format constant (paInt16 = 16-bit PCM)
PYAUDIO_FORMAT = None  # set after import


def _get_pyaudio():
    """Lazy import PyAudio — avoids import error if not installed."""
    try:
        import pyaudio
        return pyaudio
    except ImportError:
        raise RuntimeError(
            "PyAudio not installed. On Windows run:\n"
            "  pip install pipwin && pipwin install pyaudio\n"
            "Or download wheel from https://www.lfd.uci.edu/~gohlke/pythonlibs/#pyaudio"
        )


def get_virtual_cable_device_index() -> Optional[int]:
    """
    Scan PyAudio devices for VB-CABLE (Windows) or BlackHole (Mac).
    Returns device index if found, None otherwise (caller uses default mic).
    """
    pyaudio = _get_pyaudio()
    p = pyaudio.PyAudio()
    found = None
    try:
        for i in range(p.get_device_count()):
            info = p.get_device_info_by_index(i)
            name = info["name"].lower()
            max_inputs = info.get("maxInputChannels", 0)
            if max_inputs < 1:
                continue  # output-only device, skip
            if "cable output" in name or "blackhole" in name or "vb-audio" in name:
                print(f"[Audio] Found virtual device: {info['name']} (index {i})")
                found = i
                break
    finally:
        p.terminate()

    if found is None:
        print("[Audio] Virtual audio device not found. Will use default microphone.")

    return found


def list_audio_devices() -> list[dict]:
    """Return all available input devices (for UI selector)."""
    pyaudio = _get_pyaudio()
    p = pyaudio.PyAudio()
    devices = []
    try:
        for i in range(p.get_device_count()):
            info = p.get_device_info_by_index(i)
            if info.get("maxInputChannels", 0) > 0:
                devices.append({
                    "index": i,
                    "name": info["name"],
                    "sample_rate": int(info.get("defaultSampleRate", AUDIO_SAMPLE_RATE)),
                })
    finally:
        p.terminate()
    return devices


class AudioCapture:
    """
    Captures audio from a PyAudio input device and feeds chunks into an async queue.

    Usage:
        capture = AudioCapture()
        await capture.start()
        # Read from capture.queue
        chunk = await capture.queue.get()
        await capture.stop()
    """

    def __init__(self, device_index: Optional[int] = None):
        self.device_index = device_index  # None = auto-detect or default
        self.queue: asyncio.Queue = asyncio.Queue(maxsize=100)
        self._stream = None
        self._pa = None
        self._capturing = False
        self.device_name: str = "Unknown"
        self._loop = None  # captured at start() for thread-safe queue access

    @property
    def capturing(self) -> bool:
        return self._capturing

    def _audio_callback(self, input_data, _frame_count, _time_info, _status_flags):
        """
        PyAudio callback — runs on a C audio thread, NOT the asyncio thread.
        Must use call_soon_threadsafe to safely put data into the asyncio queue.
        """
        if self._loop and not self.queue.full():
            self._loop.call_soon_threadsafe(self.queue.put_nowait, input_data)
        return (input_data, self._pyaudio_continue)

    async def start(self) -> dict:
        """
        Start audio capture. Returns status dict.
        Auto-detects virtual cable if device_index not set.
        """
        if self._capturing:
            return {"capturing": True, "device": self.device_name}

        self._loop = asyncio.get_running_loop()  # capture for thread-safe callback use
        pyaudio = _get_pyaudio()
        self._pyaudio_continue = pyaudio.paContinue

        self._pa = pyaudio.PyAudio()

        # Determine device
        if self.device_index is None:
            if AUDIO_INPUT_DEVICE is not None:
                idx = AUDIO_INPUT_DEVICE
            else:
                idx = get_virtual_cable_device_index()
        else:
            idx = self.device_index

        # Get device name for status reporting
        try:
            if idx is not None:
                info = self._pa.get_device_info_by_index(idx)
                self.device_name = info["name"]
            else:
                info = self._pa.get_default_input_device_info()
                self.device_name = info["name"] + " (default mic)"
        except Exception:
            self.device_name = "Default microphone"

        try:
            self._stream = self._pa.open(
                format=pyaudio.paInt16,
                channels=AUDIO_CHANNELS,
                rate=AUDIO_SAMPLE_RATE,
                input=True,
                input_device_index=idx,
                frames_per_buffer=AUDIO_CHUNK_SIZE,
                stream_callback=self._audio_callback,
            )
            self._stream.start_stream()
            self._capturing = True
            print(f"[Audio] Capturing from: {self.device_name}")
            return {"capturing": True, "device": self.device_name}

        except Exception as e:
            self._pa.terminate()
            self._pa = None
            raise RuntimeError(f"Failed to open audio device: {e}")

    async def stop(self):
        """Stop audio capture and release resources."""
        if not self._capturing:
            return
        self._capturing = False
        if self._stream:
            self._stream.stop_stream()
            self._stream.close()
            self._stream = None
        if self._pa:
            self._pa.terminate()
            self._pa = None
        print("[Audio] Capture stopped.")

    async def read_chunks(self):
        """Async generator yielding audio chunks while capturing."""
        while self._capturing:
            try:
                chunk = await asyncio.wait_for(self.queue.get(), timeout=1.0)
                yield chunk
            except asyncio.TimeoutError:
                continue


# ===== STANDALONE TEST =====
async def _test():
    """Play audio (e.g. YouTube) and confirm bytes are flowing."""
    print("MeetPilot Audio Capture Test")
    print("=" * 40)

    devices = list_audio_devices()
    print(f"Found {len(devices)} input device(s):")
    for d in devices:
        print(f"  [{d['index']}] {d['name']}")
    print()

    capture = AudioCapture()
    status = await capture.start()
    print(f"Status: {status}")
    print("Capturing for 5 seconds... (play audio to test)")

    start = time.time()
    total_bytes = 0
    chunk_count = 0

    async for chunk in capture.read_chunks():
        total_bytes += len(chunk)
        chunk_count += 1
        if chunk_count % 10 == 0:
            elapsed = time.time() - start
            print(f"  {elapsed:.1f}s | {chunk_count} chunks | {total_bytes:,} bytes")
        if time.time() - start > 5:
            break

    await capture.stop()
    print(f"\nResult: {chunk_count} chunks, {total_bytes:,} bytes in 5 seconds")
    if chunk_count == 0:
        print("WARNING: No audio captured. Check device permissions.")
    else:
        print("SUCCESS: Audio is flowing correctly.")


if __name__ == "__main__":
    asyncio.run(_test())
