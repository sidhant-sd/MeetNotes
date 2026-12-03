"""
Phase 1: Audio capture.

Records system audio (WASAPI loopback, i.e. other participants) and the
microphone (me) simultaneously, and writes a single mixed-down, timestamped
WAV file per session to recordings/.

Usage:
    python capture_audio.py                # start now, press Enter to stop
    python capture_audio.py --duration 10   # stop automatically after 10s (testing)
"""

import argparse
import os
import sys
import tempfile
import threading
import wave
from datetime import datetime
from pathlib import Path

import numpy as np
import pyaudiowpatch as pyaudio

RECORDINGS_DIR = Path(__file__).parent / "recordings"
TARGET_RATE = 48000
CHUNK = 1024
# Process audio in segments of this many samples to limit memory usage.
# 48000 * 60 * 5 = 5 minutes of audio at a time (~55 MB per segment).
SEGMENT_SAMPLES = TARGET_RATE * 60 * 5


def get_loopback_and_mic_devices(p: "pyaudio.PyAudio"):
    wasapi_info = p.get_host_api_info_by_type(pyaudio.paWASAPI)

    speakers = p.get_device_info_by_index(wasapi_info["defaultOutputDevice"])
    if not speakers.get("isLoopbackDevice"):
        for loopback in p.get_loopback_device_info_generator():
            if speakers["name"] in loopback["name"]:
                speakers = loopback
                break
        else:
            raise RuntimeError(
                f"Could not find a loopback device matching default output "
                f"'{speakers['name']}'. Is 'Stereo Mix' / loopback enabled?"
            )

    mic = p.get_device_info_by_index(wasapi_info["defaultInputDevice"])
    return speakers, mic


def open_capture_stream(p: "pyaudio.PyAudio", device: dict, temp_file, channels: int, lock: threading.Lock):
    """Opens an audio capture stream that writes directly to a temp file.

    Instead of accumulating chunks in memory, we write raw float32 samples
    to the temp file immediately. This prevents memory exhaustion for long
    recordings.
    """
    def callback(in_data, frame_count, time_info, status):
        with lock:
            temp_file.write(in_data)
        return (None, pyaudio.paContinue)

    stream = p.open(
        format=pyaudio.paFloat32,
        channels=channels,
        rate=int(device["defaultSampleRate"]),
        input=True,
        input_device_index=device["index"],
        frames_per_buffer=CHUNK,
        stream_callback=callback,
    )
    return stream


def read_temp_file_mono(temp_path: str, channels: int, segment_samples: int = SEGMENT_SAMPLES):
    """Generator that yields mono audio segments from a raw float32 temp file.

    Reads the file in chunks to avoid loading everything into memory at once.
    Converts multi-channel audio to mono by averaging channels.
    """
    bytes_per_sample = 4  # float32
    bytes_per_frame = bytes_per_sample * channels
    # Read enough frames to produce segment_samples mono samples
    frames_per_segment = segment_samples
    bytes_per_segment = frames_per_segment * bytes_per_frame

    with open(temp_path, "rb") as f:
        while True:
            data = f.read(bytes_per_segment)
            if not data:
                break
            audio = np.frombuffer(data, dtype=np.float32)
            if channels > 1:
                # Reshape and average channels to mono
                # Handle case where we don't have a complete frame at the end
                complete_frames = len(audio) // channels
                if complete_frames > 0:
                    audio = audio[:complete_frames * channels].reshape(-1, channels).mean(axis=1)
                else:
                    audio = np.zeros(0, dtype=np.float32)
            yield audio


def resample_segment(audio: np.ndarray, src_rate: int, dst_rate: int) -> np.ndarray:
    """Resample a single audio segment."""
    if src_rate == dst_rate or audio.size == 0:
        return audio
    duration = audio.size / src_rate
    dst_length = int(round(duration * dst_rate))
    if dst_length == 0:
        return np.zeros(0, dtype=np.float32)
    src_x = np.linspace(0, duration, num=audio.size, endpoint=False)
    dst_x = np.linspace(0, duration, num=dst_length, endpoint=False)
    return np.interp(dst_x, src_x, audio).astype(np.float32)


def mix_and_write_streaming(
    system_temp_path: str,
    mic_temp_path: str,
    system_channels: int,
    mic_channels: int,
    system_rate: int,
    mic_rate: int,
    out_path: Path,
):
    """Mix two audio streams and write to a WAV file, processing in segments.

    This approach reads both temp files in parallel segments, resamples,
    mixes, and writes incrementally to avoid loading everything into memory.
    """
    RECORDINGS_DIR.mkdir(parents=True, exist_ok=True)

    system_gen = read_temp_file_mono(system_temp_path, system_channels)
    mic_gen = read_temp_file_mono(mic_temp_path, mic_channels)

    total_samples = 0

    with wave.open(str(out_path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(TARGET_RATE)

        system_segment = np.zeros(0, dtype=np.float32)
        mic_segment = np.zeros(0, dtype=np.float32)
        system_done = False
        mic_done = False

        while not (system_done and mic_done):
            # Get next segments if we need more data
            if system_segment.size == 0 and not system_done:
                try:
                    raw = next(system_gen)
                    system_segment = resample_segment(raw, system_rate, TARGET_RATE)
                except StopIteration:
                    system_done = True

            if mic_segment.size == 0 and not mic_done:
                try:
                    raw = next(mic_gen)
                    mic_segment = resample_segment(raw, mic_rate, TARGET_RATE)
                except StopIteration:
                    mic_done = True

            # Determine how many samples to process this iteration
            if system_segment.size == 0 and mic_segment.size == 0:
                break

            # Process the minimum available from both (or whatever is left from one)
            process_len = max(system_segment.size, mic_segment.size)
            if process_len == 0:
                break

            # Pad shorter segment to match
            sys_chunk = np.pad(system_segment, (0, max(0, process_len - system_segment.size)))[:process_len]
            mic_chunk = np.pad(mic_segment, (0, max(0, process_len - mic_segment.size)))[:process_len]

            # Mix and convert to PCM16
            mixed = 0.5 * sys_chunk + 0.5 * mic_chunk
            mixed = np.clip(mixed, -1.0, 1.0)
            pcm16 = (mixed * 32767).astype(np.int16)

            wf.writeframes(pcm16.tobytes())
            total_samples += len(pcm16)

            # Clear processed data
            system_segment = np.zeros(0, dtype=np.float32)
            mic_segment = np.zeros(0, dtype=np.float32)

    return total_samples


def record(
    stop_event: threading.Event,
    out_path: Path | None = None,
    on_started: "callable | None" = None,
) -> Path:
    """Capture loopback + mic audio until `stop_event` is set, then mix and
    write a WAV file. Runs synchronously on the calling thread — callers that
    want to stop it from elsewhere (e.g. a web request handler) should run
    this in a background thread and call `stop_event.set()`.

    `on_started`, if given, is called once streams are open and recording has
    actually begun — used by the CLI to start a duration timer at the right
    moment instead of before device setup.

    Audio is streamed directly to temporary files during recording to avoid
    memory exhaustion with long recordings. Processing is done in segments."""
    p = pyaudio.PyAudio()
    try:
        speakers, mic = get_loopback_and_mic_devices(p)
    except Exception as exc:
        p.terminate()
        raise RuntimeError(f"Failed to find audio devices: {exc}") from exc

    print(f"System audio (loopback): {speakers['name']}")
    print(f"Microphone: {mic['name']}")

    system_channels = int(speakers["maxInputChannels"])
    mic_channels = int(mic["maxInputChannels"])
    system_rate = int(speakers["defaultSampleRate"])
    mic_rate = int(mic["defaultSampleRate"])

    # Create temp files for streaming audio to disk during recording
    system_temp = tempfile.NamedTemporaryFile(delete=False, suffix="_system.raw")
    mic_temp = tempfile.NamedTemporaryFile(delete=False, suffix="_mic.raw")
    system_lock = threading.Lock()
    mic_lock = threading.Lock()

    try:
        system_stream = open_capture_stream(p, speakers, system_temp, system_channels, system_lock)
        mic_stream = open_capture_stream(p, mic, mic_temp, mic_channels, mic_lock)

        print("Recording started.")
        if on_started:
            on_started()
        stop_event.wait()

        system_stream.stop_stream()
        mic_stream.stop_stream()
        system_stream.close()
        mic_stream.close()
        p.terminate()

        # Close temp files so we can read from them
        system_temp.close()
        mic_temp.close()

        print("Recording stopped. Processing...")

        # Check if we captured any audio
        system_size = os.path.getsize(system_temp.name)
        mic_size = os.path.getsize(mic_temp.name)

        if system_size == 0 and mic_size == 0:
            raise RuntimeError("No audio captured — nothing written.")

        if out_path is None:
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            out_path = RECORDINGS_DIR / f"meeting_{timestamp}.wav"

        total_samples = mix_and_write_streaming(
            system_temp.name,
            mic_temp.name,
            system_channels,
            mic_channels,
            system_rate,
            mic_rate,
            out_path,
        )

        duration_s = total_samples / TARGET_RATE
        print(f"Wrote {out_path} ({duration_s:.1f}s, {TARGET_RATE} Hz, mono, 16-bit)")
        return out_path

    finally:
        # Clean up temp files
        try:
            os.unlink(system_temp.name)
        except OSError:
            pass
        try:
            os.unlink(mic_temp.name)
        except OSError:
            pass


def main():
    parser = argparse.ArgumentParser(description="Capture Teams meeting audio to a WAV file.")
    parser.add_argument(
        "--duration",
        type=float,
        default=None,
        help="Stop automatically after N seconds instead of waiting for Enter (useful for testing).",
    )
    args = parser.parse_args()

    stop_event = threading.Event()
    on_started = None

    if args.duration:
        def on_started():
            print(f"Stopping automatically in {args.duration:.1f}s...")
            timer = threading.Timer(args.duration, stop_event.set)
            timer.daemon = True
            timer.start()
    else:
        def _wait_for_enter():
            input("Press Enter to stop recording...\n")
            stop_event.set()

        threading.Thread(target=_wait_for_enter, daemon=True).start()

    try:
        record(stop_event, on_started=on_started)
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
