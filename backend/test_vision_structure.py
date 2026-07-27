"""
Test vision processor structure without requiring API keys
Validates code structure, initialization, and error handling
"""

import sys
import os
from io import BytesIO
from PIL import Image

# Add backend directory to path
sys.path.insert(0, os.path.dirname(__file__))

def test_imports():
    """Test that all required modules can be imported"""
    print("Testing imports...")
    
    try:
        from vision_processor import (
            VisionProcessor,
            VisionProcessorError,
            InvalidImageFormatError,
            ImageQualityError,
            CompressionError,
            AnalysisTimeoutError,
            AnalysisError
        )
        print("✓ VisionProcessor and error classes imported successfully")
    except Exception as e:
        print(f"✗ Import failed: {e}")
        return False
    
    try:
        from models import VisualAnalysis
        print("✓ VisualAnalysis model imported successfully")
    except Exception as e:
        print(f"✗ VisualAnalysis import failed: {e}")
        return False
    
    return True


def test_vision_processor_initialization():
    """Test VisionProcessor can be initialized"""
    print("\nTesting VisionProcessor initialization...")
    
    try:
        from vision_processor import VisionProcessor
        processor = VisionProcessor()
        print("✓ VisionProcessor initialized successfully")
        
        # Check that it has the expected attributes
        assert hasattr(processor, 'openai_client'), "Missing openai_client attribute"
        print("✓ VisionProcessor has openai_client attribute")
        
        assert hasattr(processor, 'validate_format'), "Missing validate_format method"
        assert hasattr(processor, 'validate_resolution'), "Missing validate_resolution method"
        assert hasattr(processor, 'compress_image'), "Missing compress_image method"
        assert hasattr(processor, 'validate_and_compress'), "Missing validate_and_compress method"
        assert hasattr(processor, 'analyze_with_gpt4v'), "Missing analyze_with_gpt4v method"
        assert hasattr(processor, 'process_image_for_analysis'), "Missing process_image_for_analysis method"
        print("✓ VisionProcessor has all required methods")
        
        return True
    except Exception as e:
        print(f"✗ Initialization failed: {e}")
        import traceback
        traceback.print_exc()
        return False


def test_image_validation():
    """Test image validation without API calls"""
    print("\nTesting image validation...")
    
    try:
        from vision_processor import VisionProcessor, InvalidImageFormatError, ImageQualityError
        from io import BytesIO
        processor = VisionProcessor()
        
        # Test 1: Valid image (save to buffer first to set format)
        img = Image.new('RGB', (800, 600), color=(255, 255, 255))
        buffer = BytesIO()
        img.save(buffer, format='PNG')
        buffer.seek(0)
        img_with_format = Image.open(buffer)
        
        processor.validate_format(img_with_format)
        processor.validate_resolution(img_with_format)
        print("✓ Valid image passes validation")
        
        # Test 2: Small image should fail validation
        small_img = Image.new('RGB', (100, 100), color=(255, 255, 255))
        small_buffer = BytesIO()
        small_img.save(small_buffer, format='PNG')
        small_buffer.seek(0)
        small_img_with_format = Image.open(small_buffer)
        
        try:
            processor.validate_resolution(small_img_with_format)
            print("✗ Small image should have failed validation")
            return False
        except ImageQualityError:
            print("✓ Small image correctly rejected")
        
        return True
    except Exception as e:
        print(f"✗ Validation test failed: {e}")
        import traceback
        traceback.print_exc()
        return False


def test_image_compression():
    """Test image compression without API calls"""
    print("\nTesting image compression...")
    
    try:
        from vision_processor import VisionProcessor
        processor = VisionProcessor()
        
        # Create a test image
        img = Image.new('RGB', (800, 600), color=(255, 255, 255))
        buffer = BytesIO()
        img.save(buffer, format='PNG')
        image_bytes = buffer.getvalue()
        
        print(f"  Original size: {len(image_bytes)} bytes")
        
        # Compress image
        compressed, metadata = processor.validate_and_compress(image_bytes)
        
        print(f"  Compressed size: {len(compressed)} bytes")
        print(f"  Compression ratio: {metadata['compression_ratio']}")
        
        # Verify compressed size is within limit
        assert len(compressed) <= processor.MAX_COMPRESSED_SIZE_BYTES, "Compressed image exceeds size limit"
        print("✓ Image compressed successfully within size limit")
        
        return True
    except Exception as e:
        print(f"✗ Compression test failed: {e}")
        import traceback
        traceback.print_exc()
        return False


def test_main_py_integration():
    """Test that main.py can import vision processor components"""
    print("\nTesting main.py integration...")
    
    try:
        # Simulate the imports in main.py
        from vision_processor import (
            VisionProcessor, 
            InvalidImageFormatError, 
            ImageQualityError,
            CompressionError,
            AnalysisTimeoutError,
            AnalysisError
        )
        print("✓ All vision processor components can be imported in main.py")
        return True
    except Exception as e:
        print(f"✗ main.py integration test failed: {e}")
        return False


def run_all_tests():
    """Run all structure tests"""
    print("=" * 70)
    print("VISION PROCESSOR STRUCTURE TESTS")
    print("=" * 70)
    
    results = []
    
    results.append(("Imports", test_imports()))
    results.append(("Initialization", test_vision_processor_initialization()))
    results.append(("Image Validation", test_image_validation()))
    results.append(("Image Compression", test_image_compression()))
    results.append(("Main.py Integration", test_main_py_integration()))
    
    print("\n" + "=" * 70)
    print("TEST SUMMARY")
    print("=" * 70)
    
    passed = sum(1 for _, result in results if result)
    total = len(results)
    
    for test_name, result in results:
        status = "✓ PASS" if result else "✗ FAIL"
        print(f"{test_name}: {status}")
    
    print(f"\nTotal: {passed}/{total} tests passed")
    print("=" * 70)
    
    return passed == total


if __name__ == "__main__":
    success = run_all_tests()
    sys.exit(0 if success else 1)
