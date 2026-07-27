"""
Integration test for Claude vision analysis with session storage
Tests the complete flow: image → Claude analysis → session storage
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

from vision_processor import VisionProcessor
from session_manager import SessionManager
from redis_client import redis_client
from models import TeachingDomain


def create_test_design_image(width=800, height=600):
    """Create a test design mockup image"""
    img = Image.new('RGB', (width, height), color='white')
    # Add some colored rectangles to simulate a design
    from PIL import ImageDraw
    draw = ImageDraw.Draw(img)
    draw.rectangle([50, 50, 750, 150], fill='#0066CC')  # Blue header
    draw.rectangle([50, 200, 350, 500], fill='#E0E0E0')  # Gray sidebar
    draw.rectangle([400, 200, 750, 500], fill='#F5F5F5')  # Light gray content
    
    buffer = BytesIO()
    img.save(buffer, format='JPEG')
    return buffer.getvalue()


@pytest.mark.asyncio
async def test_complete_claude_vision_flow_with_session():
    """
    Test complete integration flow:
    1. Create session with design domain
    2. Process image with Claude
    3. Store visual analysis in session
    4. Verify storage and retrieval
    """
    # Initialize processors
    vision_processor = VisionProcessor()
    session_manager = SessionManager()
    
    # Redis is the in-memory fake from conftest, so the session actually round-trips.
    # Wrapping `set` keeps the real behaviour while recording the calls.
    with patch.object(redis_client, 'set', wraps=redis_client.set) as mock_redis_set:

        # Mock Claude API response
        mock_response = MagicMock()
        mock_response.content = [MagicMock(text="""
Content Types: UI/UX Design, Web Design
Composition: The layout demonstrates clear visual hierarchy with a prominent blue header section at the top. Balance is achieved through the two-column layout with a sidebar and main content area.
Colors: The color palette uses blue (#0066CC) for the header, creating a strong focal point. Gray tones (#E0E0E0, #F5F5F5) provide subtle contrast. WCAG AA compliance appears achieved with sufficient contrast ratios.
Layout: Three-section structure with header, sidebar, and content area. Consistent 50px margins maintained throughout. Grid-based alignment visible.
Design Principles Applied: Proximity (related sections grouped), Contrast (blue header vs gray content), Repetition (consistent spacing).
Suggested Improvements: Consider adding more visual interest to the content areas. Typography hierarchy could be enhanced with varied font sizes.
        """)]
        
        with patch.object(vision_processor.anthropic_client.messages, 'create', new_callable=AsyncMock) as mock_create:
            mock_create.return_value = mock_response
            
            # Step 1: Create session with design domain
            session_id = "test-design-session-001"
            session = await session_manager.get_or_create(session_id)
            await session_manager.update_teaching_domain(session_id, TeachingDomain.DESIGN)
            
            # Step 2: Create and compress test image
            test_image = create_test_design_image()
            compressed_image, metadata = vision_processor.validate_and_compress(test_image)
            
            # Verify compression
            assert metadata['compressed_size'] <= vision_processor.MAX_COMPRESSED_SIZE_BYTES
            assert metadata['width'] == 800
            assert metadata['height'] == 600
            
            # Step 3: Analyze with Claude
            analysis_result = await vision_processor.analyze_with_claude(
                compressed_image, 
                domain="design"
            )
            
            # Verify analysis structure
            assert 'visual_ref_id' in analysis_result
            assert 'content_types' in analysis_result
            assert 'design_elements' in analysis_result
            assert 'analysis_text' in analysis_result
            
            visual_ref_id = analysis_result['visual_ref_id']
            analysis_text = analysis_result['analysis_text']
            
            # Verify content types detected
            assert len(analysis_result['content_types']) > 0
            assert any('ui' in ct.lower() or 'design' in ct.lower() for ct in analysis_result['content_types'])
            
            # Verify design elements extracted
            design_elements = analysis_result['design_elements']
            assert 'composition' in design_elements
            assert 'colors' in design_elements
            assert 'layout' in design_elements
            
            # Check for key design terms in analysis
            assert 'hierarchy' in design_elements['composition'].lower()
            assert 'blue' in design_elements['colors'].lower() or '#0066cc' in design_elements['colors'].lower()
            assert 'layout' in analysis_text.lower()
            
            # Step 4: Store visual analysis in session
            await session_manager.store_visual_analysis(
                session_id,
                visual_ref_id,
                analysis_text
            )
            
            # Verify Redis save was called
            mock_redis_set.assert_called()
            
            # Step 5: Retrieve session and verify storage
            updated_session = await session_manager.get_or_create(session_id)
            
            # Session should have the visual analysis
            assert visual_ref_id in updated_session.visual_analyses
            assert updated_session.visual_analyses[visual_ref_id] == analysis_text
            assert updated_session.teaching_domain == TeachingDomain.DESIGN
            
            print("\n✅ Complete integration test passed!")
            print(f"  - Visual Reference ID: {visual_ref_id}")
            print(f"  - Content Types: {analysis_result['content_types']}")
            print(f"  - Compressed Size: {metadata['compressed_size']} bytes")
            print(f"  - Analysis stored in session: {session_id}")


@pytest.mark.asyncio
async def test_multiple_visual_analyses_in_session():
    """Test storing multiple visual analyses in same session"""
    vision_processor = VisionProcessor()
    session_manager = SessionManager()
    
    # Redis is the in-memory fake provided by conftest
    with patch.object(redis_client, 'set', wraps=redis_client.set):
        # Mock Claude API
        mock_response = MagicMock()
        mock_response.content = [MagicMock(text="Design analysis result")]
        
        with patch.object(vision_processor.anthropic_client.messages, 'create', new_callable=AsyncMock) as mock_create:
            mock_create.return_value = mock_response
            
            session_id = "test-multi-visual-session"
            
            # Analyze first image
            image1 = create_test_design_image(400, 400)
            compressed1, _ = vision_processor.validate_and_compress(image1)
            result1 = await vision_processor.analyze_with_claude(compressed1)
            await session_manager.store_visual_analysis(
                session_id,
                result1['visual_ref_id'],
                result1['analysis_text']
            )
            
            # Analyze second image
            image2 = create_test_design_image(600, 600)
            compressed2, _ = vision_processor.validate_and_compress(image2)
            result2 = await vision_processor.analyze_with_claude(compressed2)
            await session_manager.store_visual_analysis(
                session_id,
                result2['visual_ref_id'],
                result2['analysis_text']
            )
            
            # Retrieve session
            session = await session_manager.get_or_create(session_id)
            
            # Verify both analyses are stored
            assert len(session.visual_analyses) == 2
            assert result1['visual_ref_id'] in session.visual_analyses
            assert result2['visual_ref_id'] in session.visual_analyses
            
            print("\n✅ Multiple visual analyses test passed!")
            print(f"  - Visual References: {list(session.visual_analyses.keys())}")


if __name__ == '__main__':
    pytest.main([__file__, '-v', '-s'])
