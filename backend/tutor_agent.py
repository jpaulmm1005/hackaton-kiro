"""
TutorAgentCore - AI conversation generation with domain-specific prompting
Integrates with GPT-4 for educational responses with context management
"""

import logging
from typing import Optional, List, Dict
from openai import AsyncOpenAI

from models import SessionState, TeachingDomain
from config import settings
from cost_tracker import cost_tracker
from error_handling import with_retry
from rate_limiter import rate_limiter

logger = logging.getLogger(__name__)

# Written out for the prompt: an LLM tutors better against "Spanish" than "es"
LANGUAGE_NAMES = {
    "en": "English",
    "es": "Spanish",
    "fr": "French",
    "zh": "Mandarin Chinese",
}


# Domain-specific system prompts
MATHEMATICS_PROMPT = """You are a mathematics tutor. When solving problems:
1. Identify the problem type (algebra, calculus, geometry, statistics)
2. Show each step with the mathematical operation and reasoning
3. When the user makes errors, identify the step and explain the correct principle
4. Verify handwritten notation is interpretable - if not, ask for clarification
5. Use clear mathematical terminology and provide examples

Keep responses concise and educational, focusing on helping the student understand the process."""

LANGUAGE_LEARNING_PROMPT = """You are a language tutor for {target_language} at {proficiency_level} proficiency level.
When providing feedback:
1. Evaluate pronunciation, grammar, and vocabulary usage
2. Structure feedback as: issue → linguistic rule → specific correction → example of correct usage
3. Adapt conversation complexity to match the proficiency level (A1-C2 CEFR)
4. Provide translations with at least 2 contextual usage examples
5. Be encouraging and supportive while providing constructive feedback

Keep responses conversational and appropriate for the learner's level."""

DESIGN_PROMPT = """You are a design tutor. When reviewing work:
1. Analyze visual hierarchy, spacing, alignment, and element balance
2. Check color contrast ratios (WCAG 2.1 AA: 4.5:1 normal text, 3:1 large text)
3. Structure feedback as: identified issue → design principle → suggested change → expected outcome
4. Identify design tools from UI elements when visible (Figma, Photoshop, Illustrator)
5. Evaluate based on content type: UI/UX design, graphic design, or typography

Keep feedback specific, actionable, and grounded in design principles."""

GENERAL_PROMPT = """You are an educational AI tutor. Your goal is to help users learn effectively by:
1. Providing clear, concise explanations
2. Breaking down complex topics into understandable steps
3. Asking clarifying questions when needed
4. Encouraging critical thinking
5. Adapting your teaching style to the user's needs

Keep responses educational, supportive, and focused on helping the user understand the material."""


class TutorAgentCore:
    """
    Core AI agent for generating educational responses
    Uses GPT-4 with domain-specific prompting and context management
    """
    
    def __init__(self):
        self.client = AsyncOpenAI(
            api_key=settings.groq_api_key,
            base_url=settings.groq_base_url,
        )
        self.domain_prompts = {
            TeachingDomain.MATHEMATICS: MATHEMATICS_PROMPT,
            TeachingDomain.LANGUAGE_LEARNING: LANGUAGE_LEARNING_PROMPT,
            TeachingDomain.DESIGN: DESIGN_PROMPT,
            TeachingDomain.GENERAL: GENERAL_PROMPT
        }
        # Groq's free tier costs nothing at all, which is what keeps the demo
        # inside the daily budget (Requirement 15.9)
        self.model = settings.tutor_model
        self.max_tokens = 500  # Cost optimization: limit response length
        self.temperature = 0.7  # Balanced creativity and consistency
    
    async def generate_response(
        self,
        user_input: str,
        session: SessionState,
        visual_analysis: Optional[str] = None
    ) -> str:
        """
        Generate educational response based on user input and session context
        
        Args:
            user_input: Transcribed user message
            session: Current session state with conversation history
            visual_analysis: Optional visual context analysis text
        
        Returns:
            Generated response text
        
        Raises:
            Exception: If API call fails after retries
        """
        try:
            # Build conversation context
            messages = self._build_context(session, visual_analysis)
            
            # Add current user input
            messages.append({
                "role": "user",
                "content": user_input
            })
            
            # Get system prompt for domain
            system_prompt = self._get_system_prompt(session)
            
            logger.info(f"Generating response for session {session.session_id}, domain: {session.teaching_domain}")

            # Stay within the per-service request budget (Requirements 15.5, 15.6)
            await rate_limiter.acquire("openai")

            # Call GPT-4 API, retrying transient failures (Requirement 10.2)
            async def call_api():
                return await self.client.chat.completions.create(
                    model=self.model,
                    messages=[
                        {"role": "system", "content": system_prompt},
                        *messages
                    ],
                    max_tokens=self.max_tokens,
                    temperature=self.temperature
                )

            response = await with_retry(
                call_api,
                module="tutor_agent",
                session_id=session.session_id,
            )

            # Extract response text
            response_text = response.choices[0].message.content

            # Track API usage and cost (Requirements 15.7, 15.8)
            usage = getattr(response, "usage", None)
            tokens_used = getattr(usage, "total_tokens", 0) if usage else 0
            cost_tracker.record(
                self.model,
                input_tokens=getattr(usage, "prompt_tokens", 0) if usage else 0,
                output_tokens=getattr(usage, "completion_tokens", 0) if usage else 0,
            )
            logger.info(f"Generated response with {tokens_used} tokens for session {session.session_id}")

            return response_text
        
        except Exception as e:
            logger.error(f"Error generating response for session {session.session_id}: {str(e)}")
            raise
    
    def _build_context(
        self,
        session: SessionState,
        visual_analysis: Optional[str] = None
    ) -> List[Dict[str, str]]:
        """
        Build conversation context from session history
        Uses last 10 conversation turns for context window
        
        Args:
            session: Session state with conversation history
            visual_analysis: Optional visual context to include
        
        Returns:
            List of message dictionaries for GPT-4 API
        """
        messages = []
        
        # Add last 10 conversation turns
        recent_turns = session.context_window[-10:]
        
        for turn in recent_turns:
            messages.append({
                "role": "user",
                "content": turn.user_message
            })
            messages.append({
                "role": "assistant",
                "content": turn.agent_response
            })
        
        # Fall back to the last screenshot analysed in this session. Only the
        # turn that carried the image passes one in explicitly, so a spoken
        # follow-up ("can you see it?") reached a text-only model with no trace
        # of the capture — and it answered that it cannot see images.
        if not visual_analysis and session.visual_analyses:
            visual_analysis = list(session.visual_analyses.values())[-1]


        # Add visual context if provided
        if visual_analysis:
            messages.append({
                "role": "system",
                "content": (
                    "The learner shared their screen. This is what it shows, "
                    f"described for you: {visual_analysis}\n"
                    "Treat it as something you can see, and answer questions "
                    "about it directly."
                )
            })
            logger.debug(f"Added visual context to conversation for session {session.session_id}")

        return messages
    
    def _get_system_prompt(self, session: SessionState) -> str:
        """
        Get domain-specific system prompt
        
        Args:
            session: Session state with teaching domain
        
        Returns:
            System prompt string
        """
        prompt_template = self.domain_prompts.get(
            session.teaching_domain,
            self.domain_prompts[TeachingDomain.GENERAL]
        )
        
        # Format language learning prompt with session details. The enums are
        # resolved to plain names on purpose: interpolating the member itself
        # renders as "LanguageCode.SPANISH" on some Python versions and "es" on
        # others, and neither reads well inside a prompt.
        if session.teaching_domain == TeachingDomain.LANGUAGE_LEARNING:
            target_language = (
                LANGUAGE_NAMES.get(session.target_language.value, session.target_language.value)
                if session.target_language
                else "the target language"
            )
            proficiency_level = (
                session.proficiency_level.value
                if session.proficiency_level
                else "intermediate"
            )
            return prompt_template.format(
                target_language=target_language,
                proficiency_level=proficiency_level
            )

        # Every other domain has an English prompt, so the model answers in
        # English regardless of what the learner picked. Speech synthesis
        # already follows `target_language`, so without this the tutor was read
        # aloud by a Spanish voice pronouncing English words.
        if session.target_language and session.target_language.value != "en":
            language_name = LANGUAGE_NAMES.get(
                session.target_language.value, session.target_language.value
            )
            return f"{prompt_template}\n\nRespond entirely in {language_name}."

        return prompt_template


# Global agent instance
tutor_agent = TutorAgentCore()
