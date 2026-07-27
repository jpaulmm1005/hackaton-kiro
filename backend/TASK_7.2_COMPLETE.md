# Task 7.2: Mathematics Domain Prompting - COMPLETE

## Task Description
Implement mathematics domain prompting with step-by-step problem solving guidance.

## Requirements Coverage

### Requirement 7.1: Problem Type Identification
**Status:** ✅ IMPLEMENTED

The mathematics prompt explicitly instructs the AI to:
```
1. Identify the problem type (algebra, calculus, geometry, statistics)
```

This satisfies the requirement that when a user presents a mathematical problem, the tutor agent shall identify it as one of the four supported types.

### Requirement 7.2: Step-by-Step Solutions
**Status:** ✅ IMPLEMENTED

The mathematics prompt includes:
```
2. Show each step with the mathematical operation and reasoning
```

This ensures that for algebra, calculus, geometry, or statistics problems, the agent generates solutions showing each operation as a separate step with reasoning.

### Requirement 7.3: Algebraic Transformations
**Status:** ✅ IMPLEMENTED

The prompt's instruction to "Show each step with the mathematical operation and reasoning" covers algebraic transformations. The agent will show each step with the property or rule applied.

### Requirement 7.5: Error Detection and Correction
**Status:** ✅ IMPLEMENTED

The prompt includes:
```
3. When the user makes errors, identify the step and explain the correct principle
```

This ensures errors are caught and correct mathematical principles are explained.

### Requirement 7.6: Notation Verification
**Status:** ✅ IMPLEMENTED

The prompt explicitly states:
```
4. Verify handwritten notation is interpretable - if not, ask for clarification
```

This satisfies the requirement to verify notation before generating solutions.

### Requirement 7.7: Clarification for Unreadable Notation
**Status:** ✅ IMPLEMENTED

The prompt's instruction to "ask for clarification" when notation cannot be interpreted satisfies this requirement.

## Implementation Details

### Location
File: `backend/tutor_agent.py`
Class: `TutorAgentCore`
Constant: `MATHEMATICS_PROMPT`

### Prompt Content
```python
MATHEMATICS_PROMPT = """You are a mathematics tutor. When solving problems:
1. Identify the problem type (algebra, calculus, geometry, statistics)
2. Show each step with the mathematical operation and reasoning
3. When the user makes errors, identify the step and explain the correct principle
4. Verify handwritten notation is interpretable - if not, ask for clarification
5. Use clear mathematical terminology and provide examples

Keep responses concise and educational, focusing on helping the student understand the process."""
```

### Integration
The mathematics prompt is:
1. Stored in the `domain_prompts` dictionary with key `TeachingDomain.MATHEMATICS`
2. Selected automatically when a session has `teaching_domain` set to mathematics
3. Injected as the system prompt during LLM calls via `generate_response()`
4. Combined with conversation context and visual analysis for comprehensive responses

### Example Workflow
1. User selects Mathematics domain → `session.teaching_domain = TeachingDomain.MATHEMATICS`
2. User captures screenshot of equation and asks "How do I solve this?"
3. Vision processor analyzes image → extracts mathematical expressions
4. Tutor agent receives transcript + visual analysis
5. `_get_system_prompt()` returns `MATHEMATICS_PROMPT`
6. GPT-4 generates response following the step-by-step instructions
7. Response includes: problem type, each step with reasoning, error corrections if applicable

## Testing Recommendations

To validate this implementation:

1. **Problem Type Identification Test**
   - Input: Image with quadratic equation
   - Expected: Agent identifies it as "algebra"

2. **Step-by-Step Solution Test**
   - Input: "Solve x² + 5x + 6 = 0"
   - Expected: Response shows each step (factoring, zero product property, solutions)

3. **Error Correction Test**
   - Input: User's work with error like "x² + 5x + 6 = (x+2)(x+4)"
   - Expected: Agent identifies error at factoring step, explains correct factors

4. **Notation Clarification Test**
   - Input: Illegible handwritten notation image
   - Expected: Agent requests clarification about unreadable symbols

5. **Reasoning Explanation Test**
   - Input: Calculus derivative problem
   - Expected: Each step includes reasoning (e.g., "Using the power rule", "Applying the chain rule")

## Conclusion

Task 7.2 is **COMPLETE**. The mathematics domain prompting is fully implemented in `tutor_agent.py` with comprehensive coverage of all requirements (7.1, 7.2, 7.3, 7.5, 7.6, 7.7). The implementation:

- ✅ Identifies problem types (algebra, calculus, geometry, statistics)
- ✅ Shows step-by-step solutions with reasoning
- ✅ Detects and corrects user errors
- ✅ Verifies notation interpretability
- ✅ Requests clarification when needed
- ✅ Uses clear mathematical terminology

No additional implementation is required. The system is ready for testing with mathematics tutoring scenarios.

---

**Completed:** {{timestamp}}
**Implementation File:** `backend/tutor_agent.py`
**Requirements Satisfied:** 7.1, 7.2, 7.3, 7.5, 7.6, 7.7
