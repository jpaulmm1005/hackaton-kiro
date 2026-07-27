"""
Integration tests for domain prompting
Tests mathematics, language learning, design, and general domain responses
Tests context building with conversation history
Tests visual analysis integration

Validates Requirements 7.1-7.7, 8.1-8.7, 9.1-9.3
"""

import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from datetime import datetime

from tutor_agent import tutor_agent
from models import (
    SessionState, TeachingDomain, LanguageCode, ProficiencyLevel,
    ConversationTurn
)


class TestMathematicsDomain:
    """Test mathematics domain with various problem types"""
    
    @pytest.mark.asyncio
    async def test_algebra_problem_solving(self):
        """Test algebra problem identification and step-by-step solution"""
        # Requirement 7.1, 7.2
        session = SessionState(
            session_id="math-algebra-test",
            teaching_domain=TeachingDomain.MATHEMATICS
        )
        
        mock_response = MagicMock()
        mock_response.choices = [MagicMock()]
        mock_response.choices[0].message.content = (
            "This is an algebra problem. Let's solve 2x + 5 = 11 step by step:\n"
            "Step 1: Subtract 5 from both sides: 2x = 6\n"
            "Step 2: Divide both sides by 2: x = 3"
        )
        mock_response.usage.total_tokens = 120
        
        with patch.object(tutor_agent.client.chat.completions, 'create', new_callable=AsyncMock) as mock_create:
            mock_create.return_value = mock_response
            
            user_input = "Solve the equation 2x + 5 = 11"
            response = await tutor_agent.generate_response(user_input, session)
            
            # Verify response contains step-by-step solution
            assert "Step 1" in response or "step 1" in response.lower()
            assert "Step 2" in response or "step 2" in response.lower()
            
            # Verify system prompt uses mathematics domain
            call_messages = mock_create.call_args.kwargs["messages"]
            system_prompt = call_messages[0]["content"]
            assert "mathematics tutor" in system_prompt.lower()
    
    @pytest.mark.asyncio
    async def test_calculus_with_visual_context(self):
        """Test calculus problem with visual analysis integration"""
        # Requirement 7.1, 7.2, 4.9
        session = SessionState(
            session_id="math-calculus-test",
            teaching_domain=TeachingDomain.MATHEMATICS
        )
        
        visual_analysis = "Image contains calculus problem: derivative of x^3 + 2x^2"
        
        mock_response = MagicMock()
        mock_response.choices = [MagicMock()]
        mock_response.choices[0].message.content = (
            "I can see your calculus problem. To find the derivative of x^3 + 2x^2:\n"
            "Step 1: Apply power rule to x^3: 3x^2\n"
            "Step 2: Apply power rule to 2x^2: 4x\n"
            "Final answer: 3x^2 + 4x"
        )
        mock_response.usage.total_tokens = 140
        
        with patch.object(tutor_agent.client.chat.completions, 'create', new_callable=AsyncMock) as mock_create:
            mock_create.return_value = mock_response
            
            response = await tutor_agent.generate_response(
                user_input="Can you help me with this derivative?",
                session=session,
                visual_analysis=visual_analysis
            )
            
            # Verify visual context was included
            call_messages = mock_create.call_args.kwargs["messages"]
            visual_context_found = any(
                "Visual context analysis" in msg.get("content", "")
                for msg in call_messages
            )
            assert visual_context_found
            assert "calculus problem" in visual_analysis.lower()
            
            # Verify response references the visual content
            assert "derivative" in response.lower()
    
    @pytest.mark.asyncio
    async def test_geometry_problem_type(self):
        """Test geometry problem identification"""
        # Requirement 7.1
        session = SessionState(
            session_id="math-geometry-test",
            teaching_domain=TeachingDomain.MATHEMATICS
        )
        
        mock_response = MagicMock()
        mock_response.choices = [MagicMock()]
        mock_response.choices[0].message.content = (
            "This is a geometry problem about the Pythagorean theorem. "
            "For a right triangle: a^2 + b^2 = c^2"
        )
        mock_response.usage.total_tokens = 80
        
        with patch.object(tutor_agent.client.chat.completions, 'create', new_callable=AsyncMock) as mock_create:
            mock_create.return_value = mock_response
            
            response = await tutor_agent.generate_response(
                user_input="Explain the Pythagorean theorem",
                session=session
            )
            
            assert "geometry" in response.lower() or "triangle" in response.lower()
    
    @pytest.mark.asyncio
    async def test_statistics_problem_type(self):
        """Test statistics problem identification"""
        # Requirement 7.1
        session = SessionState(
            session_id="math-statistics-test",
            teaching_domain=TeachingDomain.MATHEMATICS
        )
        
        mock_response = MagicMock()
        mock_response.choices = [MagicMock()]
        mock_response.choices[0].message.content = (
            "This is a statistics problem. To calculate the mean: "
            "add all values and divide by the count."
        )
        mock_response.usage.total_tokens = 75
        
        with patch.object(tutor_agent.client.chat.completions, 'create', new_callable=AsyncMock) as mock_create:
            mock_create.return_value = mock_response
            
            response = await tutor_agent.generate_response(
                user_input="How do I calculate the mean of a dataset?",
                session=session
            )
            
            assert "mean" in response.lower() or "average" in response.lower()
    
    @pytest.mark.asyncio
    async def test_error_detection_in_student_work(self):
        """Test detection and correction of student errors"""
        # Requirement 7.5
        session = SessionState(
            session_id="math-error-test",
            teaching_domain=TeachingDomain.MATHEMATICS
        )
        
        visual_analysis = "Student work shows: 2x + 3 = 7, x = 4/2 = 2 (ERROR: should subtract 3 first)"
        
        mock_response = MagicMock()
        mock_response.choices = [MagicMock()]
        mock_response.choices[0].message.content = (
            "I see an error in your solution. In step 1, you should subtract 3 from both sides first. "
            "Correct approach: 2x + 3 = 7 → 2x = 4 → x = 2"
        )
        mock_response.usage.total_tokens = 95
        
        with patch.object(tutor_agent.client.chat.completions, 'create', new_callable=AsyncMock) as mock_create:
            mock_create.return_value = mock_response
            
            response = await tutor_agent.generate_response(
                user_input="Is my solution correct?",
                session=session,
                visual_analysis=visual_analysis
            )
            
            assert "error" in response.lower() or "correct" in response.lower()


class TestLanguageLearningDomain:
    """Test language learning domain with various proficiency levels"""
    
    @pytest.mark.asyncio
    async def test_spanish_beginner_level(self):
        """Test Spanish language learning at A1 beginner level"""
        # Requirement 8.1, 8.5, 8.6, 8.7
        session = SessionState(
            session_id="lang-spanish-a1-test",
            teaching_domain=TeachingDomain.LANGUAGE_LEARNING,
            target_language=LanguageCode.SPANISH,
            proficiency_level=ProficiencyLevel.A1
        )
        
        mock_response = MagicMock()
        mock_response.choices = [MagicMock()]
        mock_response.choices[0].message.content = (
            "Good effort! Let me help with your pronunciation. "
            "Issue: 'hola' should sound like 'OH-lah' not 'HOH-lah'. "
            "Rule: In Spanish, 'h' is silent. "
            "Correction: Practice saying 'OH-lah' without the 'h' sound. "
            "Example: 'Hola, ¿cómo estás?' (OH-lah, KOH-moh es-TAHS?)"
        )
        mock_response.usage.total_tokens = 110
        
        with patch.object(tutor_agent.client.chat.completions, 'create', new_callable=AsyncMock) as mock_create:
            mock_create.return_value = mock_response
            
            response = await tutor_agent.generate_response(
                user_input="I said 'hola' - how was my pronunciation?",
                session=session
            )
            
            # Verify system prompt includes language and proficiency
            call_messages = mock_create.call_args.kwargs["messages"]
            system_prompt = call_messages[0]["content"]
            assert "language tutor" in system_prompt.lower()
            assert "es" in system_prompt or "spanish" in system_prompt.lower()
            assert "A1" in system_prompt or "a1" in system_prompt.lower()
            
            # Verify feedback structure (issue → rule → correction → example)
            assert "issue" in response.lower() or "pronunciation" in response.lower()
            assert "rule" in response.lower() or "silent" in response.lower()
    
    @pytest.mark.asyncio
    async def test_french_intermediate_level(self):
        """Test French language learning at B2 intermediate level"""
        # Requirement 8.5, 8.6, 8.7
        session = SessionState(
            session_id="lang-french-b2-test",
            teaching_domain=TeachingDomain.LANGUAGE_LEARNING,
            target_language=LanguageCode.FRENCH,
            proficiency_level=ProficiencyLevel.B2
        )
        
        mock_response = MagicMock()
        mock_response.choices = [MagicMock()]
        mock_response.choices[0].message.content = (
            "Your grammar is quite good! "
            "Issue: You used 'je suis allé' but context requires past conditional. "
            "Rule: Past conditional uses 'serais/aurais' + past participle. "
            "Correction: 'je serais allé' (I would have gone). "
            "Example 1: 'Je serais allé au cinéma si j'avais le temps.' "
            "Example 2: 'Tu serais venu si tu avais su.'"
        )
        mock_response.usage.total_tokens = 125
        
        with patch.object(tutor_agent.client.chat.completions, 'create', new_callable=AsyncMock) as mock_create:
            mock_create.return_value = mock_response
            
            response = await tutor_agent.generate_response(
                user_input="Should I say 'je suis allé' or something else here?",
                session=session
            )
            
            # Verify system prompt reflects B2 level
            call_messages = mock_create.call_args.kwargs["messages"]
            system_prompt = call_messages[0]["content"]
            assert "B2" in system_prompt or "b2" in system_prompt.lower()
            
            # Verify response is adapted to intermediate complexity
            assert "conditional" in response.lower() or "grammar" in response.lower()
    
    @pytest.mark.asyncio
    async def test_translation_with_examples(self):
        """Test translation provides multiple contextual examples"""
        # Requirement 8.4
        session = SessionState(
            session_id="lang-translation-test",
            teaching_domain=TeachingDomain.LANGUAGE_LEARNING,
            target_language=LanguageCode.MANDARIN
        )
        
        mock_response = MagicMock()
        mock_response.choices = [MagicMock()]
        mock_response.choices[0].message.content = (
            "Translation: '谢谢' (xiè xie) means 'thank you'. "
            "Example 1: '谢谢你帮助我' (Thank you for helping me). "
            "Example 2: '谢谢老师' (Thank you, teacher)."
        )
        mock_response.usage.total_tokens = 90
        
        with patch.object(tutor_agent.client.chat.completions, 'create', new_callable=AsyncMock) as mock_create:
            mock_create.return_value = mock_response
            
            response = await tutor_agent.generate_response(
                user_input="How do I say 'thank you' in Chinese?",
                session=session
            )
            
            # Verify at least 2 examples provided
            assert "Example 1" in response or "example 1" in response.lower()
            assert "Example 2" in response or "example 2" in response.lower()
    
    @pytest.mark.asyncio
    async def test_grammar_evaluation(self):
        """Test evaluation of pronunciation, grammar, and vocabulary"""
        # Requirement 8.2, 8.3
        session = SessionState(
            session_id="lang-grammar-test",
            teaching_domain=TeachingDomain.LANGUAGE_LEARNING,
            target_language=LanguageCode.ENGLISH,
            proficiency_level=ProficiencyLevel.B1
        )
        
        mock_response = MagicMock()
        mock_response.choices = [MagicMock()]
        mock_response.choices[0].message.content = (
            "Let me evaluate your sentence. "
            "Grammar Issue: You said 'I goed to store'. "
            "Rule: The verb 'go' is irregular - past tense is 'went', not 'goed'. "
            "Correction: 'I went to the store' (note: also add 'the' before 'store'). "
            "Example: 'I went to the store yesterday.'"
        )
        mock_response.usage.total_tokens = 100
        
        with patch.object(tutor_agent.client.chat.completions, 'create', new_callable=AsyncMock) as mock_create:
            mock_create.return_value = mock_response
            
            response = await tutor_agent.generate_response(
                user_input="I goed to store. Is that correct?",
                session=session
            )
            
            # Verify feedback includes issue → rule → correction → example structure
            assert ("issue" in response.lower() or "grammar" in response.lower())
            assert "rule" in response.lower() or "irregular" in response.lower()
            assert "correction" in response.lower() or "went" in response.lower()
            assert "example" in response.lower()


class TestDesignDomain:
    """Test design domain responses and visual analysis"""
    
    @pytest.mark.asyncio
    async def test_design_hierarchy_analysis(self):
        """Test design analysis for visual hierarchy and spacing"""
        # Requirement 9.1
        session = SessionState(
            session_id="design-hierarchy-test",
            teaching_domain=TeachingDomain.DESIGN
        )
        
        visual_analysis = (
            "UI design with header, navigation menu, and content area. "
            "Visual hierarchy: Header size 24px, body text 16px. "
            "Spacing: Inconsistent margins between elements."
        )
        
        mock_response = MagicMock()
        mock_response.choices = [MagicMock()]
        mock_response.choices[0].message.content = (
            "Looking at your design: "
            "Issue: Inconsistent spacing disrupts visual flow. "
            "Principle: Consistent spacing creates rhythm and improves readability. "
            "Suggested change: Use 8px grid system (8px, 16px, 24px, 32px). "
            "Expected outcome: More cohesive, professional appearance."
        )
        mock_response.usage.total_tokens = 105
        
        with patch.object(tutor_agent.client.chat.completions, 'create', new_callable=AsyncMock) as mock_create:
            mock_create.return_value = mock_response
            
            response = await tutor_agent.generate_response(
                user_input="Can you review the spacing in my UI design?",
                session=session,
                visual_analysis=visual_analysis
            )
            
            # Verify system prompt is design-specific
            call_messages = mock_create.call_args.kwargs["messages"]
            system_prompt = call_messages[0]["content"]
            assert "design tutor" in system_prompt.lower()
            
            # Verify feedback structure: issue → principle → change → outcome
            assert "issue" in response.lower() or "spacing" in response.lower()
            assert "principle" in response.lower() or "consistent" in response.lower()
            assert "suggested" in response.lower() or "change" in response.lower()
    
    @pytest.mark.asyncio
    async def test_design_color_contrast(self):
        """Test design feedback on color contrast ratios"""
        # Requirement 9.2
        session = SessionState(
            session_id="design-contrast-test",
            teaching_domain=TeachingDomain.DESIGN
        )
        
        visual_analysis = (
            "Design contains text: light gray (#AAAAAA) on white background. "
            "Contrast ratio: 2.3:1 (below WCAG AA standards)"
        )
        
        mock_response = MagicMock()
        mock_response.choices = [MagicMock()]
        mock_response.choices[0].message.content = (
            "Issue: Text contrast ratio is 2.3:1, below WCAG 2.1 AA standards. "
            "Principle: Minimum 4.5:1 for normal text, 3:1 for large text. "
            "Suggested change: Use darker gray (#767676) for 4.5:1 ratio. "
            "Expected outcome: Improved readability and accessibility compliance."
        )
        mock_response.usage.total_tokens = 98
        
        with patch.object(tutor_agent.client.chat.completions, 'create', new_callable=AsyncMock) as mock_create:
            mock_create.return_value = mock_response
            
            response = await tutor_agent.generate_response(
                user_input="Is my text readable enough?",
                session=session,
                visual_analysis=visual_analysis
            )
            
            # Verify WCAG standards mentioned
            assert "wcag" in response.lower() or "contrast" in response.lower()
            assert "4.5" in response or "3:1" in response
    
    @pytest.mark.asyncio
    async def test_design_tool_recognition(self):
        """Test recognition of design tools from visual context"""
        # Requirement 9.5
        session = SessionState(
            session_id="design-tool-test",
            teaching_domain=TeachingDomain.DESIGN
        )
        
        visual_analysis = (
            "Screenshot shows Figma interface with layers panel on left, "
            "canvas in center, and properties panel on right."
        )
        
        mock_response = MagicMock()
        mock_response.choices = [MagicMock()]
        mock_response.choices[0].message.content = (
            "I can see you're working in Figma. "
            "For your component design, consider using auto-layout for consistent spacing."
        )
        mock_response.usage.total_tokens = 85
        
        with patch.object(tutor_agent.client.chat.completions, 'create', new_callable=AsyncMock) as mock_create:
            mock_create.return_value = mock_response
            
            response = await tutor_agent.generate_response(
                user_input="How can I improve this component?",
                session=session,
                visual_analysis=visual_analysis
            )
            
            # Verify tool was mentioned or visual context included
            call_messages = mock_create.call_args.kwargs["messages"]
            visual_msg_found = any(
                "figma" in msg.get("content", "").lower()
                for msg in call_messages
            )
            assert visual_msg_found or "figma" in response.lower()


class TestGeneralDomain:
    """Test general domain responses"""
    
    @pytest.mark.asyncio
    async def test_general_educational_response(self):
        """Test general domain provides educational support"""
        session = SessionState(
            session_id="general-test",
            teaching_domain=TeachingDomain.GENERAL
        )
        
        mock_response = MagicMock()
        mock_response.choices = [MagicMock()]
        mock_response.choices[0].message.content = (
            "Photosynthesis is the process plants use to convert light energy into chemical energy. "
            "Let me break it down: plants use sunlight, water, and CO2 to produce glucose and oxygen."
        )
        mock_response.usage.total_tokens = 80
        
        with patch.object(tutor_agent.client.chat.completions, 'create', new_callable=AsyncMock) as mock_create:
            mock_create.return_value = mock_response
            
            response = await tutor_agent.generate_response(
                user_input="What is photosynthesis?",
                session=session
            )
            
            # Verify general educational response
            assert len(response) > 0
            assert "photosynthesis" in response.lower()
            
            # Verify system prompt is general
            call_messages = mock_create.call_args.kwargs["messages"]
            system_prompt = call_messages[0]["content"]
            assert "educational" in system_prompt.lower() or "tutor" in system_prompt.lower()


class TestContextBuilding:
    """Test context building with conversation history across domains"""
    
    @pytest.mark.asyncio
    async def test_multi_turn_conversation_with_context(self):
        """Test conversation context is maintained across multiple turns"""
        # Requirement 5.2
        session = SessionState(
            session_id="context-multi-turn-test",
            teaching_domain=TeachingDomain.MATHEMATICS
        )
        
        mock_response = MagicMock()
        mock_response.choices = [MagicMock()]
        mock_response.choices[0].message.content = "Response content"
        mock_response.usage.total_tokens = 50
        
        with patch.object(tutor_agent.client.chat.completions, 'create', new_callable=AsyncMock) as mock_create:
            mock_create.return_value = mock_response
            
            # First turn
            await tutor_agent.generate_response("What is 2 + 2?", session)
            turn1 = ConversationTurn(
                user_message="What is 2 + 2?",
                agent_response="2 + 2 = 4",
                timestamp=datetime.utcnow()
            )
            session.add_turn(turn1)
            
            # Second turn
            await tutor_agent.generate_response("What about 3 + 3?", session)
            turn2 = ConversationTurn(
                user_message="What about 3 + 3?",
                agent_response="3 + 3 = 6",
                timestamp=datetime.utcnow()
            )
            session.add_turn(turn2)
            
            # Reload session not needed - using direct SessionState
            
            # Third turn referencing previous context
            await tutor_agent.generate_response("And what about the first one times 2?", session)
            
            # Verify context includes previous turns
            call_messages = mock_create.call_args.kwargs["messages"]
            conversation_text = " ".join([msg.get("content", "") for msg in call_messages])
            
            assert "2 + 2" in conversation_text or "4" in conversation_text
    
    @pytest.mark.asyncio
    async def test_visual_reference_in_context(self):
        """Test visual analysis is accessible in subsequent turns"""
        # Requirement 4.10, 5.2
        session = SessionState(
            session_id="context-visual-ref-test",
            teaching_domain=TeachingDomain.MATHEMATICS
        )
        
        visual_analysis = "Image shows quadratic formula: x = (-b ± √(b²-4ac)) / 2a"
        
        mock_response = MagicMock()
        mock_response.choices = [MagicMock()]
        mock_response.choices[0].message.content = "Response content"
        mock_response.usage.total_tokens = 60
        
        with patch.object(tutor_agent.client.chat.completions, 'create', new_callable=AsyncMock) as mock_create:
            mock_create.return_value = mock_response
            
            # First turn with visual
            await tutor_agent.generate_response(
                "Can you explain this formula?",
                session,
                visual_analysis=visual_analysis
            )
            
            turn1 = ConversationTurn(
                user_message="Can you explain this formula?",
                agent_response="The quadratic formula solves ax² + bx + c = 0",
                timestamp=datetime.utcnow(),
                visual_ref_id="visual-123"
            )
            session.add_turn(turn1)
            
            # Store visual analysis in session
            session.visual_analyses["visual-123"] = visual_analysis
            
            # Second turn referencing the formula
            await tutor_agent.generate_response(
                "Can you give me an example using that formula?",
                session
            )
            
            # Verify conversation history includes reference to formula
            call_messages = mock_create.call_args.kwargs["messages"]
            conversation_text = " ".join([msg.get("content", "") for msg in call_messages])
            
            assert "quadratic" in conversation_text.lower() or "formula" in conversation_text.lower()
    
    @pytest.mark.asyncio
    async def test_domain_switching_preserves_context(self):
        """Test switching domains preserves conversation context"""
        # Requirement 12.8
        session = SessionState(
            session_id="domain-switch-test",
            teaching_domain=TeachingDomain.MATHEMATICS
        )
        
        mock_response = MagicMock()
        mock_response.choices = [MagicMock()]
        mock_response.choices[0].message.content = "Response content"
        mock_response.usage.total_tokens = 50
        
        with patch.object(tutor_agent.client.chat.completions, 'create', new_callable=AsyncMock) as mock_create:
            mock_create.return_value = mock_response
            
            # Math conversation
            await tutor_agent.generate_response("What is calculus?", session)
            turn1 = ConversationTurn(
                user_message="What is calculus?",
                agent_response="Calculus is the study of change and motion",
                timestamp=datetime.utcnow()
            )
            session.add_turn(turn1)
            
            # Switch to language learning
            session.teaching_domain = TeachingDomain.LANGUAGE_LEARNING
            
            # New conversation in language domain
            await tutor_agent.generate_response("How do I say hello in Spanish?", session)
            
            # Verify context window still contains math conversation
            assert len(session.context_window) >= 1
            assert "calculus" in session.context_window[0].user_message.lower()


class TestVisualAnalysisIntegration:
    """Test visual analysis integration across domains"""
    
    @pytest.mark.asyncio
    async def test_mathematics_with_visual_equation(self):
        """Test mathematics domain with visual equation analysis"""
        # Requirement 7.1, 7.2, 4.4
        session = SessionState(
            session_id="visual-math-eq-test",
            teaching_domain=TeachingDomain.MATHEMATICS
        )
        
        visual_analysis = "Mathematical expressions: ∫x²dx, limit as x→0 of sin(x)/x"
        
        mock_response = MagicMock()
        mock_response.choices = [MagicMock()]
        mock_response.choices[0].message.content = (
            "I can see two problems. For the integral ∫x²dx, use power rule: x³/3 + C. "
            "For the limit, this is a famous limit that equals 1."
        )
        mock_response.usage.total_tokens = 110
        
        with patch.object(tutor_agent.client.chat.completions, 'create', new_callable=AsyncMock) as mock_create:
            mock_create.return_value = mock_response
            
            response = await tutor_agent.generate_response(
                "Can you help with these two problems?",
                session,
                visual_analysis=visual_analysis
            )
            
            # Verify visual analysis included
            call_messages = mock_create.call_args.kwargs["messages"]
            visual_found = any(
                "Visual context analysis" in msg.get("content", "") and
                "Mathematical expressions" in msg.get("content", "")
                for msg in call_messages
            )
            assert visual_found
    
    @pytest.mark.asyncio
    async def test_design_with_visual_layout(self):
        """Test design domain with visual layout analysis"""
        # Requirement 9.1, 9.7, 4.5
        session = SessionState(
            session_id="visual-design-layout-test",
            teaching_domain=TeachingDomain.DESIGN
        )
        
        visual_analysis = (
            "Graphic design composition: Central focal point (logo), "
            "surrounding text elements, asymmetric balance, "
            "color palette: blues and oranges creating contrast"
        )
        
        mock_response = MagicMock()
        mock_response.choices = [MagicMock()]
        mock_response.choices[0].message.content = (
            "Your composition has good focal point with the central logo. "
            "Issue: Asymmetric balance could be stronger. "
            "Principle: Use visual weight to balance asymmetry. "
            "Suggested change: Add secondary element on right side to counter left-heavy text. "
            "Expected outcome: More balanced composition with maintained visual interest."
        )
        mock_response.usage.total_tokens = 115
        
        with patch.object(tutor_agent.client.chat.completions, 'create', new_callable=AsyncMock) as mock_create:
            mock_create.return_value = mock_response
            
            response = await tutor_agent.generate_response(
                "How can I improve the balance in this design?",
                session,
                visual_analysis=visual_analysis
            )
            
            # Verify design-specific feedback
            assert "composition" in response.lower() or "balance" in response.lower()
            
            # Verify visual analysis was included
            call_messages = mock_create.call_args.kwargs["messages"]
            visual_found = any(
                "composition" in msg.get("content", "").lower()
                for msg in call_messages
            )
            assert visual_found
    
    @pytest.mark.asyncio
    async def test_language_with_visual_text(self):
        """Test language learning domain with visual text analysis"""
        # Requirement 8.1, 8.2
        session = SessionState(
            session_id="visual-lang-text-test",
            teaching_domain=TeachingDomain.LANGUAGE_LEARNING,
            target_language=LanguageCode.FRENCH,
            proficiency_level=ProficiencyLevel.A2
        )
        
        visual_analysis = "Student's written French text: 'Je suis alle a la magasin hier' (missing accents and gender agreement)"
        
        mock_response = MagicMock()
        mock_response.choices = [MagicMock()]
        mock_response.choices[0].message.content = (
            "Good attempt! Let me help correct this sentence. "
            "Issue 1: 'allé' needs accent - 'allé'. "
            "Issue 2: 'magasin' is masculine, so use 'au' not 'à la'. "
            "Correction: 'Je suis allé au magasin hier'. "
            "Example: 'Je suis allé au marché' (I went to the market)."
        )
        mock_response.usage.total_tokens = 105
        
        with patch.object(tutor_agent.client.chat.completions, 'create', new_callable=AsyncMock) as mock_create:
            mock_create.return_value = mock_response
            
            response = await tutor_agent.generate_response(
                "Can you check my French sentence?",
                session,
                visual_analysis=visual_analysis
            )
            
            # Verify feedback addresses grammar issues
            assert "accent" in response.lower() or "allé" in response
            assert "masculine" in response.lower() or "au" in response.lower()
            
            # Verify visual context was used
            call_messages = mock_create.call_args.kwargs["messages"]
            visual_found = any(
                "Visual context" in msg.get("content", "")
                for msg in call_messages
            )
            assert visual_found
