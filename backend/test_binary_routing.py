"""
Regression tests for the fixes applied to the demo-blocking defects.

The bug that motivated this file: binary frames were routed to the audio or the
vision pipeline by byte size alone. The client encodes at 32 kbps, so every
utterance longer than ~2.5 seconds crossed the 10 KB threshold and was handed
to the image handler. Push-to-talk was broken for any real sentence.

Requirements: 1.3 (transcription), 4.1 (visual analysis), 15.3/15.4 (TTS cache)
"""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from main import classify_binary_frame
from config import settings


WEBM_HEADER = b"\x1a\x45\xdf\xa3"
OGG_HEADER = b"OggS"
JPEG_HEADER = b"\xff\xd8\xff\xe0"
PNG_HEADER = b"\x89PNG\r\n\x1a\n"


class TestBinaryClassification:
    """Frames are classified by container header, not by how big they are"""

    def test_long_webm_utterance_is_audio(self):
        # 60 KB of Opus: six times over the old threshold, still speech
        frame = WEBM_HEADER + b"\x00" * 60_000
        assert classify_binary_frame(frame) == "audio"

    def test_long_ogg_utterance_is_audio(self):
        assert classify_binary_frame(OGG_HEADER + b"\x00" * 60_000) == "audio"

    def test_small_jpeg_is_an_image(self):
        # A heavily compressed screenshot can land under the old threshold
        assert classify_binary_frame(JPEG_HEADER + b"\x00" * 2_000) == "image"

    def test_png_is_an_image(self):
        assert classify_binary_frame(PNG_HEADER + b"\x00" * 2_000) == "image"

    def test_wav_and_webp_are_told_apart_despite_sharing_riff(self):
        wav = b"RIFF" + b"\x00\x00\x00\x00" + b"WAVE" + b"\x00" * 40_000
        webp = b"RIFF" + b"\x00\x00\x00\x00" + b"WEBP" + b"\x00" * 40_000

        assert classify_binary_frame(wav) == "audio"
        assert classify_binary_frame(webp) == "image"

    def test_mp4_audio_is_audio(self):
        frame = b"\x00\x00\x00\x20" + b"ftyp" + b"M4A " + b"\x00" * 30_000
        assert classify_binary_frame(frame) == "audio"

    def test_headerless_bytes_fall_back_to_size(self):
        # Undecodable either way; the fallback just has to stay predictable
        assert classify_binary_frame(b"x" * 2_000) == "audio"
        assert classify_binary_frame(b"x" * 20_000) == "image"


class TestVisionRoutesByDomain:
    """The design domain reaches Claude; everything else reaches GPT-4V"""

    @pytest.fixture
    def processor(self):
        from vision_processor import VisionProcessor
        return VisionProcessor()

    @pytest.mark.asyncio
    async def test_design_domain_uses_claude(self, processor):
        with patch.object(
            processor, "validate_and_compress", return_value=(b"jpeg-bytes", {
                "width": 800, "height": 600, "compressed_size": 10,
                "original_format": "JPEG", "original_size": 20,
                "compression_ratio": "50%",
            })
        ), patch.object(
            processor, "analyze_with_claude", new_callable=AsyncMock
        ) as claude, patch.object(
            processor, "analyze_with_gpt4v", new_callable=AsyncMock
        ) as gpt4v:
            claude.return_value = {
                "visual_ref_id": "ref-1",
                "content_types": ["ui_ux_design"],
                "design_elements": {"composition": "balanced"},
                "analysis_text": "Contrast is below 4.5:1 on the caption.",
                "model": "claude-3-5-sonnet",
                "domain": "design",
            }

            ref_id, analysis, text = await processor.process_image_for_analysis(
                b"raw", domain="design"
            )

        claude.assert_awaited_once()
        gpt4v.assert_not_awaited()
        assert ref_id == "ref-1"
        assert analysis.content_types == ["ui_ux_design"]
        assert analysis.design_elements == {"composition": "balanced"}
        assert "4.5:1" in text

    @pytest.mark.asyncio
    async def test_mathematics_domain_uses_gpt4v(self, processor):
        from models import VisualAnalysis

        with patch.object(
            processor, "validate_and_compress", return_value=(b"jpeg-bytes", {
                "width": 800, "height": 600, "compressed_size": 10,
                "original_format": "JPEG", "original_size": 20,
                "compression_ratio": "50%",
            })
        ), patch.object(
            processor, "analyze_with_claude", new_callable=AsyncMock
        ) as claude, patch.object(
            processor, "analyze_with_gpt4v", new_callable=AsyncMock
        ) as gpt4v:
            gpt4v.return_value = (
                "ref-2",
                VisualAnalysis(visual_ref_id="ref-2", content_types=["equation"]),
                "Visual Analysis (mathematics)",
            )

            ref_id, _, _ = await processor.process_image_for_analysis(
                b"raw", domain="mathematics"
            )

        gpt4v.assert_awaited_once()
        claude.assert_not_awaited()
        assert ref_id == "ref-2"


class TestVisionCostReflectsRealUsage:
    """Cost is recorded from the response, not guessed before the call"""

    @pytest.mark.asyncio
    async def test_tokens_come_from_the_api_response(self):
        from cost_tracker import cost_tracker
        from vision_processor import VisionProcessor

        processor = VisionProcessor()
        cost_tracker.reset()

        response = MagicMock()
        response.choices = [MagicMock()]
        response.choices[0].message.content = '{"content_types": ["equation"]}'
        response.usage.prompt_tokens = 1234
        response.usage.completion_tokens = 321

        with patch.object(
            processor.openai_client.chat.completions, "create",
            new_callable=AsyncMock, return_value=response,
        ):
            await processor.analyze_with_gpt4v(b"jpeg-bytes", domain="mathematics")

        totals = cost_tracker.totals_by_service()
        assert totals[settings.vision_model].input_tokens == 1234
        assert totals[settings.vision_model].output_tokens == 321
        cost_tracker.reset()
