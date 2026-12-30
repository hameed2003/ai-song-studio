"""Conservative YAMNet pre-screen for vocal songs with instrumental backing.

This is a candidate filter, not proof of copyright ownership or a final content
approval. It requires singing and identifiable instruments to co-occur across
a meaningful part of the recording. Ambiguous tracks fail closed.
"""
from __future__ import annotations

import csv
import subprocess
from pathlib import Path
from typing import Sequence

YAMNET_URL = "https://tfhub.dev/google/yamnet/1"
MODEL_LICENSE = "Apache-2.0"
SAMPLE_RATE = 16000

SINGING_LABELS = {
    "singing", "male singing", "female singing", "child singing", "choir"
}
INSTRUMENT_LABELS = {
    "acoustic guitar", "bass guitar", "electric guitar", "guitar",
    "piano", "keyboard (musical)", "drum kit", "drum", "violin, fiddle",
    "cello", "string section", "orchestra", "flute", "trumpet",
    "saxophone", "accordion", "harp", "banjo", "mandolin", "ukulele",
    "organ", "synthesizer", "trombone", "clarinet", "oboe",
    "bass drum", "snare drum", "cymbal", "percussion"
}
SPEECH_LABELS = {
    "speech", "male speech", "female speech", "conversation",
    "narration", "child speech"
}

SINGING_THRESHOLD = 0.10
INSTRUMENT_THRESHOLD = 0.10
COOCCURRENCE_THRESHOLD = 0.08
MIN_SINGING_COVERAGE = 0.12
MIN_INSTRUMENT_COVERAGE = 0.12
MIN_COOCCURRENCE_COVERAGE = 0.08
MAX_SPEECH_COVERAGE = 0.75

_MODEL = None
_LABELS: list[str] | None = None


def summarize_scores(
    scores: Sequence[Sequence[float]],
    labels: Sequence[str],
) -> dict:
    """Summarize framewise YAMNet scores without importing TensorFlow."""
    if not scores:
        raise ValueError("YAMNet returned no score frames")
    normalized = [str(label).strip().lower() for label in labels]
    groups = {
        "singing": [i for i, label in enumerate(normalized) if label in SINGING_LABELS],
        "instruments": [i for i, label in enumerate(normalized) if label in INSTRUMENT_LABELS],
        "speech": [i for i, label in enumerate(normalized) if label in SPEECH_LABELS],
    }
    if not groups["singing"] or not groups["instruments"]:
        raise RuntimeError("YAMNet label map is missing required singing/instrument classes")

    def frame_max(row, indices):
        return max((float(row[i]) for i in indices), default=0.0)

    singing_values = [frame_max(row, groups["singing"]) for row in scores]
    instrument_values = [frame_max(row, groups["instruments"]) for row in scores]
    speech_values = [frame_max(row, groups["speech"]) for row in scores]
    count = len(scores)

    singing_flags = [value >= SINGING_THRESHOLD for value in singing_values]
    instrument_flags = [value >= INSTRUMENT_THRESHOLD for value in instrument_values]
    both_flags = [
        singing and instrument
        for singing, instrument in zip(singing_flags, instrument_flags)
    ]
    speech_flags = [value >= 0.20 for value in speech_values]

    singing_coverage = sum(singing_flags) / count
    instrument_coverage = sum(instrument_flags) / count
    cooccurrence_coverage = sum(both_flags) / count
    speech_coverage = sum(speech_flags) / count

    passed = (
        singing_coverage >= MIN_SINGING_COVERAGE
        and instrument_coverage >= MIN_INSTRUMENT_COVERAGE
        and cooccurrence_coverage >= MIN_COOCCURRENCE_COVERAGE
        and not (
            speech_coverage > MAX_SPEECH_COVERAGE
            and singing_coverage < MIN_SINGING_COVERAGE * 2
        )
    )

    label_means = []
    for index, label in enumerate(labels):
        mean_score = sum(float(row[index]) for row in scores) / count
        label_means.append((mean_score, str(label)))
    top_labels = [
        {"label": label, "mean_score": round(score, 4)}
        for score, label in sorted(label_means, reverse=True)[:8]
    ]

    reasons = []
    if singing_coverage < MIN_SINGING_COVERAGE:
        reasons.append("singing signal too weak or absent")
    if instrument_coverage < MIN_INSTRUMENT_COVERAGE:
        reasons.append("instrument signal too weak or absent")
    if cooccurrence_coverage < MIN_COOCCURRENCE_COVERAGE:
        reasons.append("singing and instruments rarely overlap")
    if (
        speech_coverage > MAX_SPEECH_COVERAGE
        and singing_coverage < MIN_SINGING_COVERAGE * 2
    ):
        reasons.append("speech dominates the recording")

    return {
        "model": "Google YAMNet / AudioSet",
        "model_license": MODEL_LICENSE,
        "status": "likely_vocal_with_instrumental" if passed else "rejected",
        "singing_coverage": round(singing_coverage, 4),
        "instrument_coverage": round(instrument_coverage, 4),
        "cooccurrence_coverage": round(cooccurrence_coverage, 4),
        "speech_coverage": round(speech_coverage, 4),
        "top_labels": top_labels,
        "reasons": reasons,
        "human_review_still_required": True,
    }


def _load_yamnet():
    global _MODEL, _LABELS
    if _MODEL is not None and _LABELS is not None:
        return _MODEL, _LABELS

    import tensorflow as tf
    import tensorflow_hub as hub

    model = hub.load(YAMNET_URL)
    class_map_path = model.class_map_path().numpy().decode("utf-8")
    with tf.io.gfile.GFile(class_map_path) as handle:
        rows = list(csv.DictReader(handle))
    labels = [row["display_name"] for row in rows]
    _MODEL, _LABELS = model, labels
    return model, labels


def screen_audio(path: Path) -> dict:
    """Decode audio and require vocal + instrumental evidence from YAMNet."""
    import numpy as np

    model, labels = _load_yamnet()
    decoded = subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(path),
            "-vn", "-ac", "1", "-ar", str(SAMPLE_RATE), "-f", "f32le", "-"
        ],
        check=True,
        capture_output=True,
    )
    waveform = np.frombuffer(decoded.stdout, dtype="<f4")
    if waveform.size < SAMPLE_RATE * 5:
        raise ValueError("Audio is too short for reliable content screening")
    scores, _, _ = model(waveform)
    return summarize_scores(scores.numpy().tolist(), labels)
