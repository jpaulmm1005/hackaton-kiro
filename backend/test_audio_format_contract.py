"""
Contract between what the browser records and what the backend accepts

These tests exist because the two sides were mocked against different
assumptions: the frontend records webm/opus while the backend validated the
bytes as WAV, so every real utterance was rejected as "too short".

Requirements: 1.1, 1.3, 1.4, 1.5
"""

import io
import wave

import pytest

from audio_processor import AudioProcessor, AudioValidationError


# Real container headers, as produced by MediaRecorder and friends
WEBM_HEADER = b"\x1a\x45\xdf\xa3"
OGG_HEADER = b"OggS"
MP3_HEADER = b"ID3"


def make_wav(duration_seconds=1.0, sample_rate=16000):
    """A valid mono 16-bit WAV of the requested length"""
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(sample_rate)
        wav_file.writeframes(b"\x00\x00" * int(sample_rate * duration_seconds))
    return buffer.getvalue()


def make_webm(duration_seconds=1.0, bits_per_second=AudioProcessor.ENCODER_BITS_PER_SECOND):
    """Opus-in-webm bytes of roughly the requested length"""
    size = int(duration_seconds * bits_per_second / 8)
    return WEBM_HEADER + b"\x00" * (size - len(WEBM_HEADER))


@pytest.fixture
def processor():
    return AudioProcessor()


class TestFormatDetection:
    """The container is identified from its magic bytes"""

    @pytest.mark.parametrize("data,expected", [
        (make_wav(), "wav"),
        (WEBM_HEADER + b"\x00" * 100, "webm"),
        (OGG_HEADER + b"\x00" * 100, "ogg"),
        (MP3_HEADER + b"\x00" * 100, "mp3"),
        # MP4 puts a 4-byte box size before the 'ftyp' marker
        (b"\x00\x00\x00\x20" + b"ftyp" + b"\x00" * 100, "m4a"),
        (b"\x00" * 100, "pcm"),
    ], ids=["wav", "webm", "ogg", "mp3", "m4a", "headerless"])
    def test_detects_container(self, processor, data, expected):
        assert processor.detect_format(data) == expected

    def test_browser_recording_is_not_mistaken_for_wav(self, processor):
        """The bug: webm bytes were sent to Whisper labelled as audio.wav"""
        assert processor.detect_format(make_webm()) != "wav"


class TestDurationOfBrowserAudio:
    """A recorded utterance passes the duration limits (Requirements 1.4, 1.5)"""

    def test_wav_duration_is_exact(self, processor):
        assert processor._get_audio_duration(make_wav(2.0)) == pytest.approx(2.0, abs=0.01)

    @pytest.mark.parametrize("seconds", [1.0, 5.0, 30.0])
    def test_webm_duration_is_estimated_from_size(self, processor, seconds):
        estimated = processor._get_audio_duration(make_webm(seconds))
        assert estimated == pytest.approx(seconds, rel=0.05)

    def test_a_normal_utterance_is_not_rejected_as_too_short(self, processor):
        """
        Regression: a 3 second webm recording used to measure as 0.75s under the
        raw-PCM assumption and was rejected before it ever reached Whisper.
        """
        duration = processor._get_audio_duration(make_webm(3.0))
        assert duration >= processor.MIN_DURATION_SECONDS

    def test_a_single_encoder_slice_is_still_too_short(self, processor):
        """One 100ms slice remains invalid input on its own"""
        duration = processor._get_audio_duration(make_webm(0.1))
        assert duration < processor.MIN_DURATION_SECONDS

    def test_empty_audio_is_rejected(self, processor):
        with pytest.raises(AudioValidationError):
            processor._get_audio_duration(b"")

    def test_corrupt_wav_is_rejected(self, processor):
        with pytest.raises(AudioValidationError):
            processor._get_audio_duration(b"RIFF" + b"\x00" * 20)


class TestTruncation:
    """Long audio is handled without corrupting the stream (Requirement 1.5)"""

    def test_wav_is_truncated_to_the_limit(self, processor):
        long_wav = make_wav(130.0)
        truncated = processor._truncate_audio(long_wav, processor.MAX_DURATION_SECONDS)

        assert processor._get_audio_duration(truncated) <= processor.MAX_DURATION_SECONDS

    def test_compressed_audio_is_left_intact(self, processor):
        """
        Cutting a webm stream by byte offset produces a file no decoder accepts,
        so the client-side 120s cap is the real safeguard.
        """
        long_webm = make_webm(130.0)
        result = processor._truncate_audio(long_webm, processor.MAX_DURATION_SECONDS)

        assert result == long_webm


class TestWhisperFilename:
    """Whisper picks its decoder from the filename it is given"""

    @pytest.mark.asyncio
    async def test_extension_matches_the_recorded_container(self, processor, monkeypatch):
        captured = {}

        class FakeTranscriptions:
            async def create(self, model, file, response_format):
                captured["name"] = file.name
                return "hola"

        monkeypatch.setattr(
            processor.client, "audio",
            type("Audio", (), {"transcriptions": FakeTranscriptions()})()
        )

        transcript = await processor._transcribe_with_retry(
            make_webm(2.0), audio_format=processor.detect_format(make_webm(2.0))
        )

        assert transcript == "hola"
        assert captured["name"].endswith(".webm")
