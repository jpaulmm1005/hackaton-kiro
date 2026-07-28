"""
Vision Processor Module
Handles image validation, compression, and preprocessing for vision API analysis
Integrates with OpenAI GPT-4V for mathematics domain visual analysis
Integrates with Anthropic Claude 3.5 Sonnet for design domain visual analysis
"""

import io
import base64
import hashlib
import uuid
import asyncio
from typing import Tuple, Optional, Dict, List, Any, Any
from PIL import Image
import logging
import openai
from openai import AsyncOpenAI
from anthropic import AsyncAnthropic

from config import settings
from models import VisualAnalysis
from cost_tracker import cost_tracker
from rate_limiter import rate_limiter

logger = logging.getLogger(__name__)


class VisionProcessorError(Exception):
    """Base exception for vision processor errors"""
    pass


class InvalidImageFormatError(VisionProcessorError):
    """Raised when image format is not supported"""
    pass


class ImageQualityError(VisionProcessorError):
    """Raised when image quality is below minimum requirements"""
    pass


class CompressionError(VisionProcessorError):
    """Raised when image compression fails"""
    pass


class AnalysisTimeoutError(VisionProcessorError):
    """Raised when analysis exceeds timeout threshold"""
    pass


class AnalysisError(VisionProcessorError):
    """Raised when vision analysis fails"""
    pass


class VisionProcessor:
    """
    Handles image validation, compression, and preprocessing for AI vision analysis
    
    Requirements:
    - Validate image formats (PNG, JPEG, GIF, WEBP)
    - Validate resolution (>150 DPI, >200x200px)
    - Compress images to <200KB while preserving text legibility (10pt font minimum)
    """
    
    SUPPORTED_FORMATS = ['PNG', 'JPEG', 'GIF', 'WEBP']
    MIN_RESOLUTION_DPI = 150
    MIN_WIDTH = 200
    MIN_HEIGHT = 200
    MAX_COMPRESSED_SIZE_BYTES = 200 * 1024  # 200KB
    MIN_QUALITY = 20  # Minimum JPEG quality to preserve legibility
    INITIAL_QUALITY = 85  # Starting quality for compression
    ANALYSIS_TIMEOUT_SECONDS = 4  # Maximum time for visual analysis per Requirement 4.7
    
    def __init__(self):
        """Initialize the vision processor with Gemini and Anthropic clients"""
        self.logger = logging.getLogger(__name__)

        # Gemini serves the mathematics domain through its OpenAI-compatible
        # endpoint, so the attribute name and call shape stay unchanged.
        self.openai_client = AsyncOpenAI(
            api_key=settings.gemini_api_key,
            base_url=settings.gemini_base_url,
        )

        # Claude 3.5 Sonnet still backs the design domain, which sits outside
        # the MVP. Without a key the client still constructs — calls fail at
        # request time rather than taking the whole app down at import.
        self.anthropic_client = AsyncAnthropic(
            api_key=settings.anthropic_api_key or "unset"
        )
    
    def validate_format(self, image: Image.Image) -> None:
        """
        Validate that the image format is supported
        
        Args:
            image: PIL Image object
            
        Raises:
            InvalidImageFormatError: If format is not supported
        """
        if image.format not in self.SUPPORTED_FORMATS:
            raise InvalidImageFormatError(
                f"Format {image.format} not supported. Use PNG, JPEG, GIF, or WEBP."
            )
        self.logger.debug(f"Image format validated: {image.format}")
    
    def validate_resolution(self, image: Image.Image) -> None:
        """
        Validate that the image meets minimum resolution requirements
        
        Args:
            image: PIL Image object
            
        Raises:
            ImageQualityError: If resolution is below minimum requirements
        """
        width, height = image.size
        
        # Check dimensions
        if width < self.MIN_WIDTH or height < self.MIN_HEIGHT:
            raise ImageQualityError(
                f"Image resolution too low ({width}x{height}px). "
                f"Minimum required: {self.MIN_WIDTH}x{self.MIN_HEIGHT}px. "
                f"Please capture at higher quality."
            )
        
        # Check DPI if available in image info
        dpi = image.info.get('dpi', None)
        if dpi:
            # DPI can be a tuple (x_dpi, y_dpi)
            if isinstance(dpi, tuple):
                dpi_value = min(dpi)
            else:
                dpi_value = dpi
            
            if dpi_value < self.MIN_RESOLUTION_DPI:
                raise ImageQualityError(
                    f"Image DPI too low ({dpi_value}). "
                    f"Minimum required: {self.MIN_RESOLUTION_DPI} DPI. "
                    f"Please capture at higher quality."
                )
        
        self.logger.debug(f"Image resolution validated: {width}x{height}px")
    
    def compress_image(
        self, 
        image_blob: bytes, 
        max_size: int = MAX_COMPRESSED_SIZE_BYTES
    ) -> bytes:
        """
        Compress image to target size while preserving text legibility
        
        Uses iterative quality reduction to meet size constraints while
        maintaining readability of 10pt font or larger.
        
        Args:
            image_blob: Raw image bytes
            max_size: Maximum compressed size in bytes (default: 200KB)
            
        Returns:
            Compressed image bytes in JPEG format
            
        Raises:
            CompressionError: If compression fails or cannot meet size constraints
        """
        try:
            # Load image. The mode conversions below drop `format`, so read it
            # while it is still there.
            img = Image.open(io.BytesIO(image_blob))
            original_format = img.format

            # Convert RGBA to RGB if necessary (for JPEG compatibility)
            if img.mode in ('RGBA', 'LA', 'P'):
                # Create white background
                background = Image.new('RGB', img.size, (255, 255, 255))
                if img.mode == 'P':
                    img = img.convert('RGBA')
                # Paste image on white background using alpha channel as mask
                if 'A' in img.mode:
                    background.paste(img, mask=img.split()[-1])
                else:
                    background.paste(img)
                img = background
            elif img.mode not in ('RGB', 'L'):
                img = img.convert('RGB')
            
            # Re-encoding a JPEG that already fits only makes it bigger: the
            # screen captures arrive at quality 85 with no chroma subsampling,
            # and a second pass inflated one 114KB capture to 135KB. Sending
            # the original costs less and loses no detail to a second lossy
            # round-trip.
            if original_format == 'JPEG' and len(image_blob) <= max_size:
                self.logger.info(
                    f"Image already within budget at {len(image_blob)} bytes, kept as-is"
                )
                return image_blob

            quality = self.INITIAL_QUALITY
            compressed = None

            # Iteratively reduce quality until size constraint is met
            while quality >= self.MIN_QUALITY:
                buffer = io.BytesIO()
                
                # Save with current quality
                img.save(
                    buffer, 
                    format='JPEG', 
                    quality=quality, 
                    optimize=True,
                    # Preserve some sharpness for text legibility
                    subsampling=0 if quality >= 70 else 2
                )
                
                compressed = buffer.getvalue()
                compressed_size = len(compressed)
                
                self.logger.debug(
                    f"Compression attempt: quality={quality}, size={compressed_size} bytes"
                )
                
                # Check if we met the size constraint
                if compressed_size <= max_size:
                    self.logger.info(
                        f"Image compressed successfully: {len(image_blob)} -> {compressed_size} bytes "
                        f"(quality={quality})"
                    )
                    return compressed
                
                # Reduce quality for next iteration
                if compressed_size > max_size * 1.5:
                    quality -= 10  # Faster reduction if size is much larger
                else:
                    quality -= 5   # Slower reduction when close to target
            
            # If we reach here, we couldn't compress enough even at minimum quality
            # Return the minimum quality version as best effort
            if compressed:
                self.logger.warning(
                    f"Image compression reached minimum quality ({self.MIN_QUALITY}). "
                    f"Final size: {len(compressed)} bytes (target: {max_size} bytes)"
                )
                return compressed
            
            raise CompressionError(
                f"Failed to compress image to {max_size} bytes. "
                f"Please use a smaller image or different content."
            )
            
        except Exception as e:
            if isinstance(e, CompressionError):
                raise
            self.logger.error(f"Image compression failed: {str(e)}")
            raise CompressionError(f"Image compression failed: {str(e)}")
    
    def validate_and_compress(
        self, 
        image_blob: bytes,
        max_size: int = MAX_COMPRESSED_SIZE_BYTES
    ) -> Tuple[bytes, dict]:
        """
        Validate and compress an image in one operation
        
        Args:
            image_blob: Raw image bytes
            max_size: Maximum compressed size in bytes (default: 200KB)
            
        Returns:
            Tuple of (compressed_bytes, metadata_dict)
            metadata_dict contains: format, width, height, original_size, compressed_size
            
        Raises:
            InvalidImageFormatError: If format is not supported
            ImageQualityError: If resolution is below minimum
            CompressionError: If compression fails
        """
        try:
            # Load and validate image
            img = Image.open(io.BytesIO(image_blob))
            
            # Store original metadata
            original_format = img.format
            original_size = len(image_blob)
            width, height = img.size
            
            # Validate format and resolution
            self.validate_format(img)
            self.validate_resolution(img)
            
            # Compress image
            compressed = self.compress_image(image_blob, max_size)
            
            # Prepare metadata
            metadata = {
                'original_format': original_format,
                'width': width,
                'height': height,
                'original_size': original_size,
                'compressed_size': len(compressed),
                'compression_ratio': f"{(1 - len(compressed) / original_size) * 100:.1f}%"
            }
            
            self.logger.info(f"Image validated and compressed: {metadata}")
            
            return compressed, metadata
            
        except (InvalidImageFormatError, ImageQualityError, CompressionError):
            raise
        except Exception as e:
            self.logger.error(f"Image validation and compression failed: {str(e)}")
            raise VisionProcessorError(f"Image processing failed: {str(e)}")
    
    @staticmethod
    def compute_image_hash(image_blob: bytes) -> str:
        """
        Compute SHA256 hash of image for caching/deduplication
        
        Args:
            image_blob: Raw image bytes
            
        Returns:
            Hex string of SHA256 hash
        """
        return hashlib.sha256(image_blob).hexdigest()
    
    async def analyze_with_gpt4v(
        self,
        image_blob: bytes,
        domain: str = "mathematics"
    ) -> Tuple[str, VisualAnalysis]:
        """
        Analyze image content using OpenAI GPT-4V API
        
        Extracts structured analysis including:
        - Content types (text, diagrams, equations, code, design elements)
        - Mathematical expressions (for mathematics domain)
        - Text content
        
        Args:
            image_blob: Compressed image bytes
            domain: Teaching domain (default: "mathematics")
            
        Returns:
            Tuple of (visual_ref_id, VisualAnalysis object)
            
        Raises:
            AnalysisTimeoutError: If analysis exceeds 4 seconds
            AnalysisError: If analysis fails
        """
        try:
            # Generate unique reference ID
            visual_ref_id = str(uuid.uuid4())
            
            # Convert image to base64
            image_base64 = base64.b64encode(image_blob).decode('utf-8')
            
            # Prepare domain-specific prompt
            if domain == "mathematics":
                analysis_prompt = """Analyze this image and provide a structured analysis:

1. Identify content types present (choose from: text, diagram, equation, graph, table, handwritten_notation, code)
2. Extract any mathematical expressions or equations you see
3. Extract any readable text content
4. Describe the overall content and context

Format your response as JSON with the following structure:
{
  "content_types": ["list", "of", "types"],
  "mathematical_expressions": ["list", "of", "equations"],
  "extracted_text": "any visible text",
  "description": "overall description"
}"""
            else:
                # Somebody is going to be talked through this screen without
                # ever seeing it themselves, so cataloguing what is present is
                # not enough: the tutor needs to be able to say "the orange
                # button at the bottom of the left sidebar". Asked only for a
                # description, it invented locations instead — it sent people
                # to the top right for a button that was at the bottom left.
                analysis_prompt = """You are the eyes of a tutor who is talking someone through this screen over a voice call. The tutor cannot see the image. Everything it knows comes from you.

1. Identify content types present (choose from: text, diagram, design_element, code, image, screenshot)
2. Name the application or website and which screen of it this is
3. List the things the user can click or type into. For each one, give its exact visible label and where it sits, in plain words a person could follow: "left sidebar, near the bottom", "top right of the window", "below the message box". Only list what you can actually see.
4. Say what state the screen is in: what is selected, open, empty, or in focus
5. Extract any readable text content

Format your response as JSON with the following structure:
{
  "content_types": ["list", "of", "types"],
  "application": "what app or site this is, and which screen",
  "interactive_elements": ["exact label — where it is", "exact label — where it is"],
  "screen_state": "what is currently selected, open or focused",
  "extracted_text": "any visible text",
  "description": "overall description"
}"""
            
            # Call GPT-4V with timeout
            start_time = asyncio.get_event_loop().time()

            # Stay within the per-service request budget (Requirements 15.5, 15.6)
            await rate_limiter.acquire("openai")

            try:
                response = await asyncio.wait_for(
                    self.openai_client.chat.completions.create(
                        model=settings.vision_model,
                        messages=[
                            {
                                "role": "user",
                                "content": [
                                    {
                                        "type": "text",
                                        "text": analysis_prompt
                                    },
                                    {
                                        "type": "image_url",
                                        "image_url": {
                                            "url": f"data:image/jpeg;base64,{image_base64}",
                                            "detail": "high"  # Use high detail for better text recognition
                                        }
                                    }
                                ]
                            }
                        ],
                        max_tokens=500,
                        temperature=0.3,  # Lower temperature for more consistent analysis
                        reasoning_effort=settings.vision_reasoning_effort,
                        # Both domain prompts ask for JSON, but the model wraps
                        # it in prose and markdown unless constrained, which
                        # dropped every extracted equation into the raw-text
                        # fallback below.
                        response_format={"type": "json_object"}
                    ),
                    timeout=self.ANALYSIS_TIMEOUT_SECONDS
                )
            except asyncio.TimeoutError:
                elapsed_time = asyncio.get_event_loop().time() - start_time
                self.logger.error(
                    f"Vision analysis timeout: {elapsed_time:.2f}s (max: {self.ANALYSIS_TIMEOUT_SECONDS}s)"
                )
                raise AnalysisTimeoutError(
                    f"Visual analysis exceeded {self.ANALYSIS_TIMEOUT_SECONDS} seconds. "
                    f"Please try again with a simpler image."
                )
            
            elapsed_time = asyncio.get_event_loop().time() - start_time
            self.logger.info(f"Vision analysis completed in {elapsed_time:.2f}s")

            # Bill what the call actually consumed, not a guess made before it
            # was sent (Requirements 15.7, 15.8)
            usage = getattr(response, "usage", None)
            cost_tracker.record(
                settings.vision_model,
                images=1,
                input_tokens=getattr(usage, "prompt_tokens", 0) if usage else 0,
                output_tokens=getattr(usage, "completion_tokens", 0) if usage else 0,
            )

            # Extract response
            analysis_text = response.choices[0].message.content
            
            # Parse JSON response (with fallback for non-JSON responses)
            import json
            try:
                analysis_data = json.loads(analysis_text)
                content_types = analysis_data.get("content_types", [])
                mathematical_expressions = analysis_data.get("mathematical_expressions", [])
                extracted_text = analysis_data.get("extracted_text", "")
                description = analysis_data.get("description", "")
                application = analysis_data.get("application", "")
                interactive_elements = analysis_data.get("interactive_elements", []) or []
                screen_state = analysis_data.get("screen_state", "")
            except json.JSONDecodeError:
                # Fallback: treat entire response as description
                self.logger.warning("Could not parse JSON from GPT-4V response, using raw text")
                content_types = ["text"]
                mathematical_expressions = []
                extracted_text = ""
                description = analysis_text
                application = ""
                interactive_elements = []
                screen_state = ""
            
            # Create VisualAnalysis object
            visual_analysis = VisualAnalysis(
                visual_ref_id=visual_ref_id,
                content_types=content_types,
                extracted_text=extracted_text,
                mathematical_expressions=mathematical_expressions,
                design_elements=None  # Not used for mathematics domain
            )
            
            # Create full analysis text for session storage. The elements and
            # their positions come first: they are what the tutor needs to say
            # "click the orange button at the bottom of the sidebar" instead of
            # guessing where a button might be.
            element_lines = "\n".join(f"- {element}" for element in interactive_elements)
            full_analysis = f"""Visual Analysis ({domain}):
Content Types: {', '.join(content_types)}
{f'Application: {application}' if application else ''}
{f'''What the user can click or type into:
{element_lines}''' if element_lines else ''}
{f'Current state: {screen_state}' if screen_state else ''}
{f'Mathematical Expressions: {", ".join(mathematical_expressions)}' if mathematical_expressions else ''}
{f'Extracted Text: {extracted_text}' if extracted_text else ''}
Description: {description}"""
            
            self.logger.info(
                f"Visual analysis created: {visual_ref_id}, "
                f"types={content_types}, "
                f"math_expr_count={len(mathematical_expressions)}"
            )
            
            return visual_ref_id, visual_analysis, full_analysis
            
        except AnalysisTimeoutError:
            raise
        except Exception as e:
            self.logger.error(f"Vision analysis failed: {str(e)}")
            raise AnalysisError(f"Vision analysis failed: {str(e)}")
    
    async def process_image_for_analysis(
        self,
        image_blob: bytes,
        domain: str = "mathematics"
    ) -> Tuple[str, VisualAnalysis, str]:
        """
        Complete image processing pipeline: validate, compress, and analyze
        
        Args:
            image_blob: Raw image bytes
            domain: Teaching domain for analysis
            
        Returns:
            Tuple of (visual_ref_id, VisualAnalysis object, analysis_text)

        Raises:
            InvalidImageFormatError: If format is not supported
            ImageQualityError: If resolution is below minimum
            CompressionError: If compression fails
            AnalysisTimeoutError: If analysis exceeds 4 seconds
            AnalysisError: If analysis fails
        """
        # Step 1: Validate and compress
        compressed_image, metadata = self.validate_and_compress(image_blob)

        self.logger.info(
            f"Image prepared for analysis: {metadata['width']}x{metadata['height']}px, "
            f"compressed to {metadata['compressed_size']} bytes"
        )

        # Step 2: Analyze with the model that suits the domain. Claude reads
        # composition and colour better; GPT-4V is stronger on notation.
        if domain == "design":
            return await self._analyze_design_with_claude(compressed_image, domain)

        return await self.analyze_with_gpt4v(compressed_image, domain)

    async def _analyze_design_with_claude(
        self,
        compressed_image: bytes,
        domain: str = "design",
    ) -> Tuple[str, VisualAnalysis, str]:
        """
        Run the Claude design analysis and shape it like the GPT-4V result.

        `analyze_with_claude` returns a dictionary because it is also used on
        its own; the pipeline needs the same triple every other path returns.
        """
        result = await self.analyze_with_claude(compressed_image, domain)

        visual_analysis = VisualAnalysis(
            visual_ref_id=result['visual_ref_id'],
            content_types=result['content_types'],
            extracted_text=None,
            mathematical_expressions=[],
            design_elements=result['design_elements'],
        )

        full_analysis = f"Visual Analysis ({domain}):\n{result['analysis_text']}"

        return result['visual_ref_id'], visual_analysis, full_analysis

    async def analyze_with_claude(
        self, 
        compressed_image: bytes,
        domain: str = "design"
    ) -> Dict[str, Any]:
        """
        Analyze image using Anthropic Claude 3.5 Sonnet for design domain
        
        Args:
            compressed_image: Compressed image bytes (JPEG format)
            domain: Teaching domain (default: "design")
            
        Returns:
            Dictionary containing:
            - visual_ref_id: Unique reference ID for this analysis
            - content_types: List of detected content types
            - design_elements: Dict with composition, colors, layout analysis
            - analysis_text: Full textual analysis
            
        Raises:
            AnalysisError: If analysis fails
            AnalysisTimeoutError: If analysis exceeds timeout
            
        Requirements: 4.1, 4.2, 4.5, 4.9
        """
        try:
            # Generate unique reference ID
            visual_ref_id = str(uuid.uuid4())
            
            # Convert image to base64
            image_base64 = base64.b64encode(compressed_image).decode('utf-8')
            
            # Construct design-specific prompt
            design_prompt = """Analyze this design work and provide detailed feedback.

Focus on:
1. Visual Hierarchy: Evaluate the arrangement and prominence of elements
2. Spacing & Alignment: Check padding, margins, and alignment consistency
3. Balance: Assess the distribution of visual weight across the composition
4. Color Analysis: Evaluate color palette, contrast ratios (check WCAG 2.1 AA compliance: 4.5:1 for normal text, 3:1 for large text)
5. Layout: Describe the overall layout structure and grid usage
6. Composition: Identify focal points, visual flow, and compositional techniques

Identify the content type (UI/UX design, graphic design, typography, illustration, etc.)

Provide structured feedback in this format:
- Content Types: [list types]
- Composition: [describe visual hierarchy, balance, focal points]
- Colors: [describe palette, contrast ratios, any WCAG issues]
- Layout: [describe structure, spacing, alignment]
- Design Principles Applied: [identify principles like proximity, repetition, contrast]
- Suggested Improvements: [specific actionable suggestions]"""
            
            self.logger.info(f"Starting Claude analysis for visual_ref_id: {visual_ref_id}")

            # Stay within the per-service request budget (Requirements 15.5, 15.6)
            await rate_limiter.acquire("anthropic")

            # Call Claude API with timeout
            try:
                response = await asyncio.wait_for(
                    self.anthropic_client.messages.create(
                        model="claude-3-5-sonnet-20241022",
                        max_tokens=500,
                        messages=[
                            {
                                "role": "user",
                                "content": [
                                    {
                                        "type": "image",
                                        "source": {
                                            "type": "base64",
                                            "media_type": "image/jpeg",
                                            "data": image_base64
                                        }
                                    },
                                    {
                                        "type": "text",
                                        "text": design_prompt
                                    }
                                ]
                            }
                        ]
                    ),
                    timeout=self.ANALYSIS_TIMEOUT_SECONDS
                )
            except asyncio.TimeoutError:
                self.logger.error(f"Claude analysis timed out after {self.ANALYSIS_TIMEOUT_SECONDS}s")
                raise AnalysisTimeoutError(
                    f"Visual analysis exceeded {self.ANALYSIS_TIMEOUT_SECONDS} seconds. "
                    "Please try again or use a simpler image."
                )
            
            # Bill the tokens the call reported (Requirements 15.7, 15.8)
            usage = getattr(response, "usage", None)
            cost_tracker.record(
                "claude",
                input_tokens=getattr(usage, "input_tokens", 0) if usage else 0,
                output_tokens=getattr(usage, "output_tokens", 0) if usage else 0,
            )

            # Extract analysis text
            analysis_text = response.content[0].text

            self.logger.info(f"Claude analysis completed for {visual_ref_id}")
            self.logger.debug(f"Analysis response: {analysis_text[:200]}...")
            
            # Parse the response to extract structured data
            content_types = self._extract_content_types(analysis_text)
            design_elements = self._extract_design_elements(analysis_text)
            
            result = {
                'visual_ref_id': visual_ref_id,
                'content_types': content_types,
                'design_elements': design_elements,
                'analysis_text': analysis_text,
                'model': 'claude-3-5-sonnet',
                'domain': domain
            }
            
            return result
            
        except AnalysisTimeoutError:
            raise
        except Exception as e:
            self.logger.error(f"Claude analysis failed: {str(e)}")
            raise AnalysisError(f"Design analysis failed: {str(e)}")
    
    def _extract_content_types(self, analysis_text: str) -> List[str]:
        """
        Extract content types from analysis text
        
        Args:
            analysis_text: Full analysis response
            
        Returns:
            List of identified content types
        """
        content_types = []
        
        # Look for common design content types
        text_lower = analysis_text.lower()
        
        if 'ui' in text_lower or 'ux' in text_lower or 'interface' in text_lower:
            content_types.append('ui_ux_design')
        if 'graphic' in text_lower or 'poster' in text_lower or 'flyer' in text_lower:
            content_types.append('graphic_design')
        if 'typography' in text_lower or 'typeface' in text_lower or 'font' in text_lower:
            content_types.append('typography')
        if 'illustration' in text_lower or 'drawing' in text_lower:
            content_types.append('illustration')
        if 'logo' in text_lower or 'branding' in text_lower:
            content_types.append('logo_branding')
        if 'web' in text_lower or 'website' in text_lower:
            content_types.append('web_design')
        
        # Always include design_element as a general category
        if 'design' in text_lower:
            content_types.append('design_element')
        
        # Default if nothing detected
        if not content_types:
            content_types.append('design_element')
        
        return content_types
    
    def _extract_design_elements(self, analysis_text: str) -> Dict[str, str]:
        """
        Extract structured design elements from analysis text
        
        Args:
            analysis_text: Full analysis response
            
        Returns:
            Dictionary with composition, colors, layout keys
        """
        design_elements = {
            'composition': '',
            'colors': '',
            'layout': '',
            'principles': '',
            'suggestions': ''
        }
        
        # Split by lines and process
        lines = analysis_text.split('\n')
        
        for line in lines:
            line = line.strip()
            if not line:
                continue
            
            line_lower = line.lower()
            
            # Check for section headers and extract content after colon
            if 'composition:' in line_lower:
                design_elements['composition'] = line.split(':', 1)[1].strip() if ':' in line else ''
            elif 'color' in line_lower and ':' in line:
                design_elements['colors'] = line.split(':', 1)[1].strip()
            elif 'layout:' in line_lower:
                design_elements['layout'] = line.split(':', 1)[1].strip()
            elif 'principle' in line_lower and ':' in line:
                design_elements['principles'] = line.split(':', 1)[1].strip()
            elif ('suggest' in line_lower or 'improve' in line_lower) and ':' in line:
                design_elements['suggestions'] = line.split(':', 1)[1].strip()
        
        # If sections not found, store full text in composition
        if not any(design_elements.values()):
            design_elements['composition'] = analysis_text
        
        return design_elements


# Global vision processor instance
vision_processor = VisionProcessor()
