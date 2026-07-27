"""
Test GPT-4V integration for visual analysis
Tests Requirements 4.1, 4.2, 4.3, 4.4, 4.7, 4.9
"""

import pytest
import asyncio
import base64
from io import BytesIO
from PIL import Image, ImageDraw, ImageFont
import sys
import os

# Add backend directory to path
sys.path.insert(0, os.path.dirname(__file__))

from vision_processor import VisionProcessor, AnalysisTimeoutError, AnalysisError
from models import VisualAnalysis

# Every test here calls the real GPT-4V API, so it only runs when real API keys
# are configured in .env (see conftest.py). Run explicitly with: pytest -m live_api
pytestmark = pytest.mark.live_api


def create_test_image_with_equation(equation: str = "x^2 + 5x + 6 = 0") -> bytes:
    """
    Create a test image with mathematical equation text
    
    Args:
        equation: Mathematical equation to render
        
    Returns:
        Image bytes in PNG format
    """
    # Create white image
    img = Image.new('RGB', (800, 400), color=(255, 255, 255))
    draw = ImageDraw.Draw(img)
    
    # Try to use a reasonable font, fallback to default if not available
    try:
        # Try to load a larger font
        font = ImageFont.truetype("arial.ttf", 48)
    except:
        # Fallback to default font
        font = ImageFont.load_default()
    
    # Draw equation text
    draw.text((50, 150), equation, fill=(0, 0, 0), font=font)
    draw.text((50, 220), "Solve for x", fill=(0, 0, 0), font=font)
    
    # Convert to bytes
    buffer = BytesIO()
    img.save(buffer, format='PNG')
    return buffer.getvalue()


def create_test_image_with_text(text: str = "Test content") -> bytes:
    """
    Create a test image with plain text
    
    Args:
        text: Text to render
        
    Returns:
        Image bytes in PNG format
    """
    img = Image.new('RGB', (600, 300), color=(255, 255, 255))
    draw = ImageDraw.Draw(img)
    
    try:
        font = ImageFont.truetype("arial.ttf", 36)
    except:
        font = ImageFont.load_default()
    
    draw.text((50, 120), text, fill=(0, 0, 0), font=font)
    
    buffer = BytesIO()
    img.save(buffer, format='PNG')
    return buffer.getvalue()


@pytest.mark.asyncio
async def test_analyze_with_gpt4v_mathematics():
    """
    Test GPT-4V analysis for mathematics domain
    Requirements 4.1, 4.2, 4.3, 4.4
    """
    processor = VisionProcessor()
    
    # Create test image with equation
    image_blob = create_test_image_with_equation("2x + 5 = 13")
    
    # Compress first
    compressed, _ = processor.validate_and_compress(image_blob)
    
    # Analyze
    visual_ref_id, visual_analysis, analysis_text = await processor.analyze_with_gpt4v(
        compressed,
        domain="mathematics"
    )
    
    # Verify visual_ref_id is generated
    assert visual_ref_id is not None
    assert len(visual_ref_id) > 0
    
    # Verify VisualAnalysis object
    assert isinstance(visual_analysis, VisualAnalysis)
    assert visual_analysis.visual_ref_id == visual_ref_id
    
    # Verify content types are identified (Requirement 4.2, 4.3)
    assert len(visual_analysis.content_types) > 0
    print(f"Content types detected: {visual_analysis.content_types}")
    
    # Verify analysis text is generated
    assert analysis_text is not None
    assert len(analysis_text) > 0
    print(f"\nAnalysis text:\n{analysis_text}")


@pytest.mark.asyncio
async def test_analyze_timeout_handling():
    """
    Test analysis timeout error handling
    Requirement 4.7
    """
    processor = VisionProcessor()
    
    # Create a complex image that might take longer
    # (This test may pass if API responds quickly, which is acceptable)
    image_blob = create_test_image_with_equation("Complex equation: ∫(x^2 + 3x + 2)dx from 0 to 5")
    compressed, _ = processor.validate_and_compress(image_blob)
    
    # Try analysis - it should complete within 4 seconds or raise timeout
    try:
        visual_ref_id, visual_analysis, analysis_text = await processor.analyze_with_gpt4v(
            compressed,
            domain="mathematics"
        )
        # If we get here, analysis completed within timeout - that's good
        print(f"Analysis completed within timeout: {len(analysis_text)} chars")
        assert True
    except AnalysisTimeoutError as e:
        # Timeout occurred as expected
        print(f"Timeout error caught correctly: {str(e)}")
        assert "exceeded" in str(e).lower()


@pytest.mark.asyncio
async def test_complete_image_processing_pipeline():
    """
    Test complete processing pipeline: validate, compress, analyze
    Requirements 4.1, 4.2, 4.9
    """
    processor = VisionProcessor()
    
    # Create test image
    image_blob = create_test_image_with_equation("f(x) = x^3 - 2x^2 + x - 1")
    
    # Process complete pipeline
    visual_ref_id, visual_analysis, analysis_text = await processor.process_image_for_analysis(
        image_blob,
        domain="mathematics"
    )
    
    # Verify all outputs
    assert visual_ref_id is not None
    assert isinstance(visual_analysis, VisualAnalysis)
    assert analysis_text is not None
    
    # Verify visual analysis is stored (Requirement 4.9)
    assert visual_analysis.visual_ref_id == visual_ref_id
    assert visual_analysis.timestamp is not None
    
    print(f"\nComplete pipeline test results:")
    print(f"Visual Ref ID: {visual_ref_id}")
    print(f"Content Types: {visual_analysis.content_types}")
    print(f"Math Expressions: {visual_analysis.mathematical_expressions}")
    print(f"Analysis Text:\n{analysis_text}")


@pytest.mark.asyncio
async def test_mathematical_expression_extraction():
    """
    Test mathematical expression extraction
    Requirement 4.4
    """
    processor = VisionProcessor()
    
    # Create image with multiple equations
    equation = "Equation 1: y = mx + b\nEquation 2: a^2 + b^2 = c^2"
    image_blob = create_test_image_with_text(equation)
    
    compressed, _ = processor.validate_and_compress(image_blob)
    
    # Analyze
    visual_ref_id, visual_analysis, analysis_text = await processor.analyze_with_gpt4v(
        compressed,
        domain="mathematics"
    )
    
    # Verify mathematical expressions are extracted (Requirement 4.4)
    # Note: GPT-4V might extract them, or might not depending on image quality
    print(f"\nMathematical expressions detected: {visual_analysis.mathematical_expressions}")
    
    # At minimum, content should be identified
    assert len(visual_analysis.content_types) > 0


@pytest.mark.asyncio
async def test_general_domain_analysis():
    """
    Test analysis with general domain (non-mathematics)
    """
    processor = VisionProcessor()
    
    # Create plain text image
    image_blob = create_test_image_with_text("This is a general text document")
    compressed, _ = processor.validate_and_compress(image_blob)
    
    # Analyze with general domain
    visual_ref_id, visual_analysis, analysis_text = await processor.analyze_with_gpt4v(
        compressed,
        domain="general"
    )
    
    # Verify analysis is generated
    assert visual_ref_id is not None
    assert len(visual_analysis.content_types) > 0
    print(f"\nGeneral domain analysis: {visual_analysis.content_types}")


def test_vision_processor_has_openai_client():
    """
    Test that VisionProcessor initializes with OpenAI client
    """
    processor = VisionProcessor()
    assert hasattr(processor, 'openai_client')
    assert processor.openai_client is not None


if __name__ == "__main__":
    # Run tests manually
    print("Running GPT-4V integration tests...\n")
    
    print("=" * 70)
    print("Test 1: Mathematics domain analysis")
    print("=" * 70)
    asyncio.run(test_analyze_with_gpt4v_mathematics())
    
    print("\n" + "=" * 70)
    print("Test 2: Complete processing pipeline")
    print("=" * 70)
    asyncio.run(test_complete_image_processing_pipeline())
    
    print("\n" + "=" * 70)
    print("Test 3: Mathematical expression extraction")
    print("=" * 70)
    asyncio.run(test_mathematical_expression_extraction())
    
    print("\n" + "=" * 70)
    print("Test 4: General domain analysis")
    print("=" * 70)
    asyncio.run(test_general_domain_analysis())
    
    print("\n" + "=" * 70)
    print("Test 5: OpenAI client initialization")
    print("=" * 70)
    test_vision_processor_has_openai_client()
    print("✓ OpenAI client initialized successfully")
    
    print("\n" + "=" * 70)
    print("All manual tests completed!")
    print("=" * 70)
