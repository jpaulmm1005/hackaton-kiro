"""
Unit tests for Claude vision analysis integration
Tests the analyze_with_claude method in VisionProcessor
"""

import os
import pytest
import asyncio
from unittest.mock import AsyncMock, MagicMock, patch
from io import BytesIO
from PIL import Image

# Set environment variables before importing modules
os.environ.setdefault('OPENAI_API_KEY', 'test-openai-key')
os.environ.setdefault('ELEVENLABS_API_KEY', 'test-elevenlabs-key')
os.environ.setdefault('ANTHROPIC_API_KEY', 'test-anthropic-key')
os.environ.setdefault('REDIS_URL', 'redis://localhost:6379')

from vision_processor import VisionProcessor, AnalysisError, AnalysisTimeoutError


def create_test_image(width=400, height=400, format='JPEG'):
    """Create a test image in memory"""
    img = Image.new('RGB', (width, height), color='white')
    buffer = BytesIO()
    img.save(buffer, format=format)
    return buffer.getvalue()


@pytest.mark.asyncio
async def test_analyze_with_claude_success():
    """Test successful Claude analysis for design domain"""
    processor = VisionProcessor()
    
    # Create mock response
    mock_response = MagicMock()
    mock_response.content = [MagicMock(text="""
Content Types: UI/UX Design, Web Design
Composition: The layout demonstrates clear visual hierarchy with a prominent header and well-organized content sections. Balance is achieved through centered alignment.
Colors: The color palette uses blue (#0066CC) and white with good contrast. WCAG AA compliance achieved with 4.8:1 contrast ratio for normal text.
Layout: Grid-based structure with consistent spacing. 24px margins and 16px padding maintained throughout.
Design Principles Applied: Proximity (related elements grouped), Repetition (consistent styling), Contrast (clear differentiation).
Suggested Improvements: Consider increasing line-height for better readability. Add more whitespace between sections.
    """)]
    
    # Mock the Anthropic client
    with patch.object(processor.anthropic_client.messages, 'create', new_callable=AsyncMock) as mock_create:
        mock_create.return_value = mock_response
        
        # Test image
        test_image = create_test_image()
        
        # Run analysis
        result = await processor.analyze_with_claude(test_image, domain="design")
        
        # Assertions
        assert 'visual_ref_id' in result
        assert 'content_types' in result
        assert 'design_elements' in result
        assert 'analysis_text' in result
        assert result['model'] == 'claude-3-5-sonnet'
        assert result['domain'] == 'design'
        
        # Check content types extraction
        assert len(result['content_types']) > 0
        assert any('ui' in ct.lower() or 'design' in ct.lower() for ct in result['content_types'])
        
        # Check design elements structure
        assert 'composition' in result['design_elements']
        assert 'colors' in result['design_elements']
        assert 'layout' in result['design_elements']
        
        # Verify API was called correctly
        mock_create.assert_called_once()
        call_args = mock_create.call_args
        assert call_args.kwargs['model'] == 'claude-3-5-sonnet-20241022'
        assert call_args.kwargs['max_tokens'] == 500


@pytest.mark.asyncio
async def test_analyze_with_claude_timeout():
    """Test Claude analysis timeout handling"""
    processor = VisionProcessor()
    
    # Mock the Anthropic client to simulate timeout
    with patch.object(processor.anthropic_client.messages, 'create', new_callable=AsyncMock) as mock_create:
        # Simulate timeout by making the call hang
        async def timeout_side_effect(*args, **kwargs):
            await asyncio.sleep(10)  # Longer than ANALYSIS_TIMEOUT_SECONDS (4s)
        
        mock_create.side_effect = timeout_side_effect
        
        test_image = create_test_image()
        
        # Expect timeout error
        with pytest.raises(AnalysisTimeoutError) as exc_info:
            await processor.analyze_with_claude(test_image)
        
        assert "exceeded" in str(exc_info.value).lower()


@pytest.mark.asyncio
async def test_analyze_with_claude_api_error():
    """Test Claude analysis handles API errors gracefully"""
    processor = VisionProcessor()
    
    # Mock the Anthropic client to raise an error
    with patch.object(processor.anthropic_client.messages, 'create', new_callable=AsyncMock) as mock_create:
        mock_create.side_effect = Exception("API error: Rate limit exceeded")
        
        test_image = create_test_image()
        
        # Expect analysis error
        with pytest.raises(AnalysisError) as exc_info:
            await processor.analyze_with_claude(test_image)
        
        assert "analysis failed" in str(exc_info.value).lower()


@pytest.mark.asyncio
async def test_extract_content_types():
    """Test content type extraction from analysis text"""
    processor = VisionProcessor()
    
    # Test UI/UX detection
    text_ui = "This is a UI design with interface elements"
    types_ui = processor._extract_content_types(text_ui)
    assert 'ui_ux_design' in types_ui
    
    # Test typography detection
    text_typo = "The typography uses a modern typeface with good font hierarchy"
    types_typo = processor._extract_content_types(text_typo)
    assert 'typography' in types_typo
    
    # Test graphic design detection
    text_graphic = "This is a graphic design poster with bold elements"
    types_graphic = processor._extract_content_types(text_graphic)
    assert 'graphic_design' in types_graphic
    
    # Test default case
    text_generic = "Some random text without design keywords"
    types_generic = processor._extract_content_types(text_generic)
    assert 'design_element' in types_generic


@pytest.mark.asyncio
async def test_extract_design_elements():
    """Test design elements extraction from analysis text"""
    processor = VisionProcessor()
    
    analysis_text = """
Composition: The layout has good visual hierarchy
Colors: Blue and white palette with 4.5:1 contrast
Layout: Grid-based with consistent spacing
Design Principles Applied: Proximity and contrast
Suggested Improvements: Add more whitespace
    """
    
    elements = processor._extract_design_elements(analysis_text)
    
    # Check all expected keys exist
    assert 'composition' in elements
    assert 'colors' in elements
    assert 'layout' in elements
    assert 'principles' in elements
    assert 'suggestions' in elements
    
    # Check content was extracted
    assert 'hierarchy' in elements['composition'].lower()
    assert 'contrast' in elements['colors'].lower()
    assert 'grid' in elements['layout'].lower()
    assert 'proximity' in elements['principles'].lower()
    assert 'whitespace' in elements['suggestions'].lower()


@pytest.mark.asyncio
async def test_analyze_with_claude_base64_encoding():
    """Test that image is properly base64 encoded for Claude API"""
    processor = VisionProcessor()
    
    mock_response = MagicMock()
    mock_response.content = [MagicMock(text="Design analysis result")]
    
    with patch.object(processor.anthropic_client.messages, 'create', new_callable=AsyncMock) as mock_create:
        mock_create.return_value = mock_response
        
        test_image = create_test_image()
        
        await processor.analyze_with_claude(test_image)
        
        # Verify the API call included base64 encoded image
        call_args = mock_create.call_args
        messages = call_args.kwargs['messages']
        assert len(messages) == 1
        assert len(messages[0]['content']) == 2  # Image + text
        
        # Check image content
        image_content = messages[0]['content'][0]
        assert image_content['type'] == 'image'
        assert image_content['source']['type'] == 'base64'
        assert image_content['source']['media_type'] == 'image/jpeg'
        assert len(image_content['source']['data']) > 0  # Base64 data exists


if __name__ == '__main__':
    pytest.main([__file__, '-v'])
