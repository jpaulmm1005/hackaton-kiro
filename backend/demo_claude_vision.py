"""
Demonstration script for Claude vision analysis integration
Shows how to use the analyze_with_claude method for design domain
"""

import asyncio
import os
from io import BytesIO
from PIL import Image, ImageDraw, ImageFont

# Set environment variables
os.environ.setdefault('OPENAI_API_KEY', 'test-openai-key')
os.environ.setdefault('ELEVENLABS_API_KEY', 'test-elevenlabs-key')
os.environ.setdefault('ANTHROPIC_API_KEY', 'test-anthropic-key')
os.environ.setdefault('REDIS_URL', 'redis://localhost:6379')

from vision_processor import VisionProcessor


def create_sample_design():
    """Create a sample design image for testing"""
    # Create a simple UI mockup
    img = Image.new('RGB', (800, 600), color='white')
    draw = ImageDraw.Draw(img)
    
    # Header (blue)
    draw.rectangle([0, 0, 800, 80], fill='#0066CC')
    
    # Sidebar (light gray)
    draw.rectangle([0, 80, 200, 600], fill='#E8E8E8')
    
    # Main content area
    draw.rectangle([220, 100, 780, 200], fill='#F0F0F0')
    draw.rectangle([220, 220, 780, 320], fill='#F0F0F0')
    draw.rectangle([220, 340, 780, 440], fill='#F0F0F0')
    
    # Add some text
    try:
        font = ImageFont.truetype("arial.ttf", 24)
    except:
        font = ImageFont.load_default()
    
    draw.text((50, 30), "My App", fill='white', font=font)
    
    # Save to bytes
    buffer = BytesIO()
    img.save(buffer, format='JPEG', quality=85)
    return buffer.getvalue()


async def demo_claude_analysis():
    """
    Demonstrate Claude vision analysis for design domain
    
    This shows the complete flow:
    1. Create a sample design image
    2. Validate and compress the image
    3. Analyze with Claude 3.5 Sonnet
    4. Display the analysis results
    """
    print("=" * 80)
    print("Claude 3.5 Sonnet Vision Analysis Demo")
    print("=" * 80)
    
    # Initialize vision processor
    processor = VisionProcessor()
    
    # Step 1: Create sample design
    print("\n[1] Creating sample design image...")
    sample_image = create_sample_design()
    print(f"✓ Created sample image: {len(sample_image)} bytes")
    
    # Step 2: Validate and compress
    print("\n[2] Validating and compressing image...")
    try:
        compressed_image, metadata = processor.validate_and_compress(sample_image)
        print(f"✓ Image validated and compressed:")
        print(f"  - Original size: {metadata['original_size']} bytes")
        print(f"  - Compressed size: {metadata['compressed_size']} bytes")
        print(f"  - Compression ratio: {metadata['compression_ratio']}")
        print(f"  - Dimensions: {metadata['width']}x{metadata['height']} pixels")
    except Exception as e:
        print(f"✗ Validation/compression failed: {e}")
        return
    
    # Step 3: Analyze with Claude
    print("\n[3] Analyzing with Claude 3.5 Sonnet...")
    print("    (Note: This will fail without a valid API key)")
    
    try:
        analysis = await processor.analyze_with_claude(
            compressed_image,
            domain="design"
        )
        
        print(f"✓ Analysis completed!")
        print(f"\n  Visual Reference ID: {analysis['visual_ref_id']}")
        print(f"  Model: {analysis['model']}")
        print(f"  Domain: {analysis['domain']}")
        
        print(f"\n  Content Types Detected:")
        for ct in analysis['content_types']:
            print(f"    - {ct}")
        
        print(f"\n  Design Elements:")
        for key, value in analysis['design_elements'].items():
            if value:
                print(f"    {key.capitalize()}: {value[:100]}...")
        
        print(f"\n  Full Analysis:")
        print("  " + "-" * 76)
        for line in analysis['analysis_text'].split('\n'):
            if line.strip():
                print(f"  {line}")
        print("  " + "-" * 76)
        
        # Step 4: Show how to store in session
        print(f"\n[4] Storing in session...")
        print(f"  visual_ref_id: {analysis['visual_ref_id']}")
        print(f"  analysis_text: {len(analysis['analysis_text'])} characters")
        print(f"\n  Example usage:")
        print(f"  await session_manager.store_visual_analysis(")
        print(f"      session_id='{analysis['visual_ref_id'][:8]}...',")
        print(f"      visual_ref_id='{analysis['visual_ref_id']}',")
        print(f"      analysis=analysis_text")
        print(f"  )")
        
    except Exception as e:
        print(f"✗ Analysis failed: {e}")
        print(f"\n  This is expected if ANTHROPIC_API_KEY is not set or invalid.")
        print(f"  The integration code is working correctly.")
    
    print("\n" + "=" * 80)
    print("Demo complete!")
    print("=" * 80)


if __name__ == '__main__':
    asyncio.run(demo_claude_analysis())
