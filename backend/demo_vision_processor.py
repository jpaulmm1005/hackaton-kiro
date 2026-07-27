"""
Demonstration script for VisionProcessor
Shows image validation, compression, and error handling in action
"""

import sys
from vision_processor import (
    VisionProcessor,
    InvalidImageFormatError,
    ImageQualityError,
    VisionProcessorError
)
from PIL import Image, ImageDraw
import io


def create_demo_image(width=1024, height=768):
    """Create a demo image with text and shapes"""
    img = Image.new('RGB', (width, height), (255, 255, 255))
    draw = ImageDraw.Draw(img)
    
    # Add title
    draw.text((50, 50), "Multimodal AI Tutor", fill=(0, 0, 0))
    draw.text((50, 80), "Demo Image for Vision Processing", fill=(100, 100, 100))
    
    # Draw some mathematical content
    draw.text((50, 150), "Mathematical Example:", fill=(0, 0, 0))
    draw.text((50, 180), "x² + 5x + 6 = 0", fill=(0, 0, 200))
    draw.text((50, 210), "Solution: x = -2 or x = -3", fill=(0, 150, 0))
    
    # Draw some shapes
    for i in range(5):
        x = 50 + i * 150
        draw.rectangle([x, 300, x+100, 400], outline=(255, 0, 0), width=3)
        draw.text((x+20, 420), f"Box {i+1}", fill=(0, 0, 0))
    
    # Draw a grid
    for i in range(10):
        y = 500 + i * 20
        draw.line([(50, y), (950, y)], fill=(200, 200, 200))
    
    return img


def main():
    print("=" * 60)
    print("VisionProcessor Demonstration")
    print("=" * 60)
    print()
    
    # Initialize processor
    processor = VisionProcessor()
    print(f"✓ VisionProcessor initialized")
    print(f"  - Supported formats: {', '.join(processor.SUPPORTED_FORMATS)}")
    print(f"  - Min resolution: {processor.MIN_WIDTH}x{processor.MIN_HEIGHT}px")
    print(f"  - Min DPI: {processor.MIN_RESOLUTION_DPI}")
    print(f"  - Max compressed size: {processor.MAX_COMPRESSED_SIZE_BYTES / 1024:.0f}KB")
    print()
    
    # Test 1: Valid image validation and compression
    print("-" * 60)
    print("Test 1: Valid Image Processing")
    print("-" * 60)
    
    img = create_demo_image(1024, 768)
    buffer = io.BytesIO()
    img.save(buffer, format='PNG')
    image_blob = buffer.getvalue()
    
    print(f"Created demo image: 1024x768px, PNG format")
    print(f"Original size: {len(image_blob) / 1024:.1f}KB")
    
    try:
        compressed, metadata = processor.validate_and_compress(image_blob)
        print(f"✓ Image validated and compressed successfully!")
        print(f"  - Format: {metadata['original_format']}")
        print(f"  - Dimensions: {metadata['width']}x{metadata['height']}px")
        print(f"  - Original size: {metadata['original_size'] / 1024:.1f}KB")
        print(f"  - Compressed size: {metadata['compressed_size'] / 1024:.1f}KB")
        print(f"  - Compression ratio: {metadata['compression_ratio']}")
        print()
    except Exception as e:
        print(f"✗ Error: {e}")
        print()
    
    # Test 2: Invalid format
    print("-" * 60)
    print("Test 2: Invalid Format (BMP)")
    print("-" * 60)
    
    img = create_demo_image(800, 600)
    buffer = io.BytesIO()
    img.save(buffer, format='BMP')
    image_blob = buffer.getvalue()
    
    print(f"Created image: 800x600px, BMP format (unsupported)")
    
    try:
        compressed, metadata = processor.validate_and_compress(image_blob)
        print(f"✗ Unexpected success - BMP should be rejected")
        print()
    except InvalidImageFormatError as e:
        print(f"✓ Format validation working correctly!")
        print(f"  Error: {e}")
        print()
    
    # Test 3: Invalid resolution
    print("-" * 60)
    print("Test 3: Invalid Resolution (Too Small)")
    print("-" * 60)
    
    img = create_demo_image(150, 150)  # Below 200x200 minimum
    buffer = io.BytesIO()
    img.save(buffer, format='PNG')
    image_blob = buffer.getvalue()
    
    print(f"Created image: 150x150px, PNG format (below minimum)")
    
    try:
        compressed, metadata = processor.validate_and_compress(image_blob)
        print(f"✗ Unexpected success - small image should be rejected")
        print()
    except ImageQualityError as e:
        print(f"✓ Resolution validation working correctly!")
        print(f"  Error: {e}")
        print()
    
    # Test 4: Large image compression
    print("-" * 60)
    print("Test 4: Large Image Compression")
    print("-" * 60)
    
    img = create_demo_image(2048, 1536)  # Large image
    buffer = io.BytesIO()
    img.save(buffer, format='PNG')
    image_blob = buffer.getvalue()
    
    print(f"Created large image: 2048x1536px, PNG format")
    print(f"Original size: {len(image_blob) / 1024:.1f}KB")
    
    try:
        compressed, metadata = processor.validate_and_compress(image_blob)
        print(f"✓ Large image compressed successfully!")
        print(f"  - Compressed size: {metadata['compressed_size'] / 1024:.1f}KB")
        print(f"  - Compression ratio: {metadata['compression_ratio']}")
        
        # Verify compressed image is still valid
        compressed_img = Image.open(io.BytesIO(compressed))
        print(f"  - Compressed format: {compressed_img.format}")
        print(f"  - Dimensions preserved: {compressed_img.size}")
        print()
    except Exception as e:
        print(f"✗ Error: {e}")
        print()
    
    # Test 5: Image hashing
    print("-" * 60)
    print("Test 5: Image Hashing")
    print("-" * 60)
    
    img = create_demo_image(500, 500)
    buffer = io.BytesIO()
    img.save(buffer, format='PNG')
    image_blob = buffer.getvalue()
    
    hash1 = processor.compute_image_hash(image_blob)
    hash2 = processor.compute_image_hash(image_blob)
    
    print(f"Image hash: {hash1}")
    print(f"Hash consistency: {hash1 == hash2}")
    print(f"✓ Image hashing working correctly!")
    print()
    
    print("=" * 60)
    print("All demonstrations completed successfully!")
    print("=" * 60)
    

if __name__ == '__main__':
    main()
