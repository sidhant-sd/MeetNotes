"""
Phase 2, Path A: local transcription.

faster-whisper (ASR, CPU int8) for text + timestamps, sherpa-onnx
(pyannote segmentation + NeMo TitaNet embedding + clustering) for speaker
diarization. Results are merged by picking, for each whisper segment, the
diarized speaker with the greatest time overlap.

Usage:
    python transcribe_local.py recordings/meeting_20260818_142742.wav
    python transcribe_local.py recordings/meeting_....wav --num-speakers 3
"""

import argparse
import wave
from pathlib import Path

import numpy as np
import sherpa_onnx
from faster_whisper import WhisperModel

from capture_audio import resample_segment as resample
from transcript_schema import build_transcript, save_transcript

MODELS_DIR = Path(__file__).parent / "models" / "diarization"
SEGMENTATION_MODEL = MODELS_DIR / "sherpa-onnx-pyannote-segmentation-3-0" / "model.int8.onnx"
EMBEDDING_MODEL = MODELS_DIR / "nemo_en_titanet_small.onnx"

WHISPER_MODEL_SIZE = "base.en"
WHISPER_COMPUTE_TYPE = "int8"


def read_wav_mono_float32(path: Path):
    with wave.open(str(path), "rb") as wf:
        channels = wf.getnchannels()
        rate = wf.getframerate()
        sampwidth = wf.getsampwidth()
        raw = wf.readframes(wf.getnframes())
    if sampwidth != 2:
        raise ValueError(f"Expected 16-bit PCM WAV, got sampwidth={sampwidth} bytes for {path}")
    audio = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    if channels > 1:
        audio = audio.reshape(-1, channels).mean(axis=1)
    return audio, rate


def init_diarization(num_speakers: int, cluster_threshold: float):
    for model_path in (SEGMENTATION_MODEL, EMBEDDING_MODEL):
        if not model_path.is_file():
            raise FileNotFoundError(f"Diarization model not found: {model_path}")

    config = sherpa_onnx.OfflineSpeakerDiarizationConfig(
        segmentation=sherpa_onnx.OfflineSpeakerSegmentationModelConfig(
            pyannote=sherpa_onnx.OfflineSpeakerSegmentationPyannoteModelConfig(
                model=str(SEGMENTATION_MODEL)
            ),
        ),
        embedding=sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=str(EMBEDDING_MODEL)),
        clustering=sherpa_onnx.FastClusteringConfig(
            num_clusters=num_speakers, threshold=cluster_threshold
        ),
        min_duration_on=0.3,
        min_duration_off=0.5,
    )
    if not config.validate():
        raise RuntimeError("sherpa-onnx diarization config failed validation.")
    return sherpa_onnx.OfflineSpeakerDiarization(config)


def diarize(audio: np.ndarray, src_rate: int, num_speakers: int, cluster_threshold: float):
    sd = init_diarization(num_speakers, cluster_threshold)
    audio_resampled = resample(audio, src_rate, sd.sample_rate)
    result = sd.process(audio_resampled).sort_by_start_time()
    return [(r.start, r.end, r.speaker) for r in result]


def speaker_for_span(diar_segments, start: float, end: float):
    best_speaker, best_overlap = None, 0.0
    for d_start, d_end, speaker in diar_segments:
        overlap = min(end, d_end) - max(start, d_start)
        if overlap > best_overlap:
            best_overlap, best_speaker = overlap, speaker
    return f"SPEAKER_{best_speaker:02}" if best_speaker is not None else None


def transcribe(wav_path: Path, num_speakers: int, cluster_threshold: float):
    audio, rate = read_wav_mono_float32(wav_path)
    duration_s = audio.size / rate

    print(f"Running faster-whisper ({WHISPER_MODEL_SIZE}, compute_type={WHISPER_COMPUTE_TYPE})...")
    model = WhisperModel(WHISPER_MODEL_SIZE, device="cpu", compute_type=WHISPER_COMPUTE_TYPE)
    whisper_segments, _ = model.transcribe(str(wav_path), vad_filter=True)
    whisper_segments = list(whisper_segments)

    print("Running sherpa-onnx speaker diarization...")
    diar_segments = diarize(audio, rate, num_speakers, cluster_threshold)

    segments = []
    for seg in whisper_segments:
        # faster-whisper's VAD chunking can report a trailing segment's end
        # time past the audio's real duration; clamp so downstream consumers
        # never see a timestamp that couldn't exist.
        start = min(seg.start, duration_s)
        end = min(seg.end, duration_s)
        speaker = speaker_for_span(diar_segments, start, end)
        segments.append(
            {
                "start": round(start, 2),
                "end": round(end, 2),
                "speaker": speaker,
                "text": seg.text.strip(),
            }
        )

    return build_transcript(str(wav_path), "faster-whisper+sherpa-onnx", duration_s, segments)


def main():
    parser = argparse.ArgumentParser(
        description="Transcribe a meeting WAV via faster-whisper + sherpa-onnx diarization."
    )
    parser.add_argument("wav_path", type=Path)
    parser.add_argument(
        "--num-speakers", type=int, default=-1, help="Known speaker count, or -1 to auto-detect."
    )
    parser.add_argument("--cluster-threshold", type=float, default=0.5)
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()

    transcript = transcribe(args.wav_path, args.num_speakers, args.cluster_threshold)

    out_path = args.out or args.wav_path.with_name(args.wav_path.stem + "_local.json")
    save_transcript(transcript, out_path)
    print(f"Wrote {out_path}")
    for seg in transcript["segments"]:
        print(f"[{seg['start']:.2f}-{seg['end']:.2f}] {seg['speaker']}: {seg['text']}")


if __name__ == "__main__":
    main()
