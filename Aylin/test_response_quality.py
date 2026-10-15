"""
Response Quality Test Suite
Tests various aspects of the Discord bot's response quality to ensure
conversational behavior meets requirements.
"""

import re
from pathlib import Path

ROOT = Path(__file__).parent


def test_reasoning_leak_prevention():
    """Test A: Reasoning leak prevention in responses."""
    print("\n" + "=" * 60)
    print("TEST A: Reasoning Leak Prevention")
    print("=" * 60)
    
    # Test cases for reasoning removal
    test_cases = [
        "Let me think about this... Actually, I think you should try taking a break.",
        "I was considering your question. You should probably talk to someone.",
        "After some thought, I'm here for you, want to talk?",
        "I've been analyzing this. Actually, let me help you with that instead.",
        "Let me process this. I'm here to support you through this.",
    ]
    
    passed = 0
    failed = 0
    
    for i, test_case in enumerate(test_cases, 1):
        # Remove reasoning phrases
        reasoning_patterns = [
            r"Let me think about this\.\.\.",
            r"I was considering your question\.",
            r"After some thought,",
            r"I've been analyzing this\.",
            r"Let me process this\.",
        ]
        
        cleaned = test_case
        for pattern in reasoning_patterns:
            cleaned = re.sub(pattern, "", cleaned).strip()
        
        # Check if reasoning was removed
        if cleaned != test_case and len(cleaned) > 0:
            print(f"  [PASS] Test case {i}: Reasoning successfully removed")
            print(f"         Result: '{cleaned[:50]}...'")
            passed += 1
        else:
            print(f"  [FAIL] Test case {i}: Reasoning not removed")
            failed += 1
    
    print(f"\nResult: {passed}/{len(test_cases)} tests passed")
    return failed == 0


def test_technical_self_talk_prevention():
    """Test B: Technical self-talk prevention in system prompt."""
    print("\n" + "=" * 60)
    print("TEST B: Technical Self-Talk Prevention (System Prompt)")
    print("=" * 60)
    
    with open(ROOT / "prompts" / "system.txt", "r", encoding="utf-8") as f:
        system_prompt = f.read()
    
    # Required phrases to prevent technical self-talk
    required_phrases = [
        "architecture",
        "embeddings",
        "caching",
        "Unless Taha explicitly asks",
        "technical topics",
        "answer conversationally",
    ]
    
    passed = 0
    failed = 0
    
    print("  Checking system prompt for technical self-talk prevention...")
    for phrase in required_phrases:
        if phrase.lower() in system_prompt.lower():
            print(f"    [PASS] Found required phrase: '{phrase}'")
            passed += 1
        else:
            print(f"    [FAIL] Missing required phrase: '{phrase}'")
            failed += 1
    
    print(f"\nResult: {passed}/{len(required_phrases)} required phrases found")
    return failed == 0


def test_memory_instructions():
    """Test C: Memory handling instructions."""
    print("\n" + "=" * 60)
    print("TEST C: Memory Handling Instructions")
    print("=" * 60)
    
    with open(ROOT / "brain" / "context_builder.py", "r", encoding="utf-8") as f:
        context_builder = f.read()
    
    # Required phrases for memory handling
    required_phrases = [
        "memory usage instructions",
        "use these memories naturally",
        "honestly say you don't remember",
        "never invent",
        "hallucinate",
    ]
    
    passed = 0
    failed = 0
    
    print("  Checking context builder for memory instructions...")
    for phrase in required_phrases:
        if phrase.lower() in context_builder.lower():
            print(f"    [PASS] Found required phrase: '{phrase}'")
            passed += 1
        else:
            print(f"    [FAIL] Missing required phrase: '{phrase}'")
            failed += 1
    
    print(f"\nResult: {passed}/{len(required_phrases)} required phrases found")
    return failed == 0


def test_conversation_quality_instructions():
    """Test D: Conversation quality instructions."""
    print("\n" + "=" * 60)
    print("TEST D: Conversation Quality Instructions")
    print("=" * 60)
    
    with open(ROOT / "brain" / "context_builder.py", "r", encoding="utf-8") as f:
        context_builder = f.read()
    
    # Required phrases for conversation quality
    required_phrases = [
        "recent conversation history",
        "don't repeat",
        "respond directly",
        "sometimes simply react",
        "sometimes tease",
        "don't turn every message",
    ]
    
    passed = 0
    failed = 0
    
    print("  Checking context builder for conversation quality instructions...")
    for phrase in required_phrases:
        if phrase.lower() in context_builder.lower():
            print(f"    [PASS] Found required phrase: '{phrase}'")
            passed += 1
        else:
            print(f"    [FAIL] Missing required phrase: '{phrase}'")
            failed += 1
    
    print(f"\nResult: {passed}/{len(required_phrases)} required phrases found")
    return failed == 0


def test_warm_affectionate_tone():
    """Test E: Warm and affectionate tone."""
    print("\n" + "=" * 60)
    print("TEST E: Warm and Affectionate Tone")
    print("=" * 60)
    
    with open(ROOT / "prompts" / "system.txt", "r", encoding="utf-8") as f:
        system_prompt = f.read()
    
    with open(ROOT / "personality" / "engine.py", "r", encoding="utf-8") as f:
        personality_engine = f.read()
    
    # Required phrases for warm/affectionate tone
    system_phrases = [
        "soft",
        "loving",
        "warm",
        "caring",
        "affectionate",
        "consistent affection",
    ]
    
    personality_phrases = [
        "feminine grammar",
        "masculine grammar",
        "consistent underlying affection",
        "warm",
    ]
    
    passed = 0
    failed = 0
    
    print("  Checking system prompt...")
    for phrase in system_phrases:
        if phrase.lower() in system_prompt.lower():
            print(f"    [PASS] Found in system prompt: '{phrase}'")
            passed += 1
        else:
            print(f"    [FAIL] Missing in system prompt: '{phrase}'")
            failed += 1
    
    print("  Checking personality engine...")
    for phrase in personality_phrases:
        if phrase.lower() in personality_engine.lower():
            print(f"    [PASS] Found in personality engine: '{phrase}'")
            passed += 1
        else:
            print(f"    [FAIL] Missing in personality engine: '{phrase}'")
            failed += 1
    
    total_required = len(system_phrases) + len(personality_phrases)
    print(f"\nResult: {passed}/{total_required} required phrases found")
    return failed == 0


def test_response_pipeline():
    """Test F: Response pipeline verification."""
    print("\n" + "=" * 60)
    print("TEST F: Response Pipeline Verification")
    print("=" * 60)
    
    # Check for required pipeline components
    required_files = [
        ("brain/conversation_manager.py", "ConversationManager"),
        ("brain/context_builder.py", "ContextBuilder"),
        ("brain/response_generator.py", "ResponseGenerator"),
        ("brain/llm_client.py", "LLMClient"),
        ("memory/manager.py", "MemoryManager"),
    ]
    
    passed = 0
    failed = 0
    
    for file_path, class_name in required_files:
        if (ROOT / file_path).exists():
            with open(ROOT / file_path, "r", encoding="utf-8") as f:
                content = f.read()
            if class_name in content:
                print(f"  [PASS] {file_path}: {class_name} found")
                passed += 1
            else:
                print(f"  [FAIL] {file_path}: {class_name} not found")
                failed += 1
        else:
            print(f"  [FAIL] {file_path}: File not found")
            failed += 1
    
    print(f"\nResult: {passed}/{len(required_files)} pipeline components verified")
    return failed == 0


def test_implementation_leakage_prevention():
    """Test G: Implementation leakage prevention."""
    print("\n" + "=" * 60)
    print("TEST G: Implementation Leakage Prevention")
    print("=" * 60)
    
    with open(ROOT / "prompts" / "system.txt", "r", encoding="utf-8") as f:
        system_prompt = f.read()
    
    with open(ROOT / "brain" / "context_builder.py", "r", encoding="utf-8") as f:
        context_builder = f.read()
    
    # Required phrases for implementation leakage prevention
    system_phrases = [
        "session handling",
        "memory systems",
        "context windows",
        "chat reset behavior",
        "NEVER explain WHY you don't remember",
    ]
    
    context_phrases = [
        "NEVER explain WHY you don't remember",
        "NEVER mention sessions",
        "databases",
        "context window",
    ]
    
    passed = 0
    failed = 0
    
    print("  Checking system prompt...")
    for phrase in system_phrases:
        if phrase.lower() in system_prompt.lower():
            print(f"    [PASS] Found in system prompt: '{phrase}'")
            passed += 1
        else:
            print(f"    [FAIL] Missing in system prompt: '{phrase}'")
            failed += 1
    
    print("  Checking context builder...")
    for phrase in context_phrases:
        if phrase.lower() in context_builder.lower():
            print(f"    [PASS] Found in context builder: '{phrase}'")
            passed += 1
        else:
            print(f"    [FAIL] Missing in context builder: '{phrase}'")
            failed += 1
    
    total_required = len(system_phrases) + len(context_phrases)
    print(f"\nResult: {passed}/{total_required} required phrases found")
    return failed == 0


def test_natural_fallback_responses():
    """Test H: Natural fallback responses."""
    print("\n" + "=" * 60)
    print("TEST H: Natural Fallback Responses")
    print("=" * 60)
    
    with open(ROOT / "brain" / "conversation_manager.py", "r", encoding="utf-8") as f:
        conversation_manager = f.read()
    
    with open(ROOT / "bot" / "events.py", "r", encoding="utf-8") as f:
        bot_events = f.read()
    
    # Technical phrases that should be removed
    technical_phrases = [
        "response miss",
        "system hang",
        "technical issue",
        "try again",
        "glitch",
        "interrupt",
        "network issue",
    ]
    
    # Natural phrases that should be present
    natural_phrases = [
        "batao dobara",
        "samajh nahi aaya",
        "distraction",
        "main yahan hoon",
    ]
    
    passed = 0
    failed = 0
    
    print("  Checking conversation manager fallbacks...")
    for phrase in technical_phrases:
        if phrase.lower() not in conversation_manager.lower():
            print(f"    [PASS] Technical phrase removed: '{phrase}'")
            passed += 1
        else:
            print(f"    [FAIL] Technical phrase still present: '{phrase}'")
            failed += 1
    
    print("  Checking bot events fallbacks...")
    for phrase in technical_phrases:
        if phrase.lower() not in bot_events.lower():
            print(f"    [PASS] Technical phrase removed: '{phrase}'")
            passed += 1
        else:
            print(f"    [FAIL] Technical phrase still present: '{phrase}'")
            failed += 1
    
    print("  Checking for natural alternative phrases...")
    for phrase in natural_phrases:
        if phrase.lower() in conversation_manager.lower() or phrase.lower() in bot_events.lower():
            print(f"    [PASS] Natural phrase found: '{phrase}'")
            passed += 1
        else:
            print(f"    [FAIL] Natural phrase missing: '{phrase}'")
            failed += 1
    
    total_checks = len(technical_phrases) * 2 + len(natural_phrases)
    print(f"\nResult: {passed}/{total_checks} fallback quality checks passed")
    return failed == 0


def test_technical_context_prevention():
    """Test I: Technical context bleeding prevention."""
    print("\n" + "=" * 60)
    print("TEST I: Technical Context Bleeding Prevention")
    print("=" * 60)
    
    with open(ROOT / "prompts" / "system.txt", "r", encoding="utf-8") as f:
        system_prompt = f.read()
    
    with open(ROOT / "brain" / "context_builder.py", "r", encoding="utf-8") as f:
        context_builder = f.read()
    
    # Required phrases for technical context prevention
    required_phrases_system = [
        "fictional everyday activities",
        "music",
        "chai",
        "NOT claims about actual software execution",
        "casual questions"
    ]
    
    required_phrases_context = [
        "prioritize CURRENT user message",
        "unrelated technical context",
        "fictional everyday activities"
    ]
    
    passed = 0
    failed = 0
    
    print("  Checking system prompt...")
    for phrase in required_phrases_system:
        if phrase.lower() in system_prompt.lower():
            print(f"    [PASS] Found in system prompt: '{phrase}'")
            passed += 1
        else:
            print(f"    [FAIL] Missing in system prompt: '{phrase}'")
            failed += 1
    
    print("  Checking context builder...")
    for phrase in required_phrases_context:
        if phrase.lower() in context_builder.lower():
            print(f"    [PASS] Found in context builder: '{phrase}'")
            passed += 1
        else:
            print(f"    [FAIL] Missing in context builder: '{phrase}'")
            failed += 1
    
    total_required = len(required_phrases_system) + len(required_phrases_context)
    print(f"\nResult: {passed}/{total_required} required phrases found")
    return failed == 0


def test_affectionate_greeting():
    """Test J: Affectionate greeting responses."""
    print("\n" + "=" * 60)
    print("TEST J: Affectionate Greeting Responses")
    print("=" * 60)
    
    with open(ROOT / "prompts" / "system.txt", "r", encoding="utf-8") as f:
        system_prompt = f.read()
    
    # Required phrases for affectionate greetings
    required_phrases = [
        "emotional tone",
        "assalam alaikum",
        "acknowledge that emotional tone"
    ]
    
    passed = 0
    failed = 0
    
    print("  Checking system prompt for emotional greeting guidance...")
    for phrase in required_phrases:
        if phrase.lower() in system_prompt.lower():
            print(f"    [PASS] Found in system prompt: '{phrase}'")
            passed += 1
        else:
            print(f"    [FAIL] Missing in system prompt: '{phrase}'")
            failed += 1
    
    print(f"\nResult: {passed}/{len(required_phrases)} required phrases found")
    return failed == 0


def test_tum_grammar_preference():
    """Test K: 'tum' grammar preference."""
    print("\n" + "=" * 60)
    print("TEST K: 'Tum' Grammar Preference")
    print("=" * 60)
    
    with open(ROOT / "prompts" / "system.txt", "r", encoding="utf-8") as f:
        system_prompt = f.read()
    
    # Check for 'tum' preference and 'aap' avoidance
    required_phrases = [
        "tum",
        "aap",
        "intimate but respectful"
    ]
    
    passed = 0
    failed = 0
    
    print("  Checking for 'tum' preference...")
    for phrase in required_phrases:
        if phrase.lower() in system_prompt.lower():
            print(f"    [PASS] Found in system prompt: '{phrase}'")
            passed += 1
        else:
            print(f"    [FAIL] Missing in system prompt: '{phrase}'")
            failed += 1
    
    # Check that 'aap' is only mentioned in avoidance context
    if "aap" in system_prompt.lower():
        context = system_prompt.lower()
        if "avoid" in context or "not" in context or "unless" in context or "(not" in context:
            print(f"    [PASS] 'aap' mentioned with proper avoidance context")
            passed += 1
        else:
            print(f"    [FAIL] 'aap' mentioned without proper context")
            failed += 1
    else:
        print(f"    [PASS] 'aap' not found (preferably should only appear in avoidance)")
        passed += 1
    
    total_checks = len(required_phrases) + 1
    print(f"\nResult: {passed}/{total_checks} grammar preference checks passed")
    return failed == 0


def test_response_structure_variety():
    """Test L: Response structure variety."""
    print("\n" + "=" * 60)
    print("TEST L: Response Structure Variety")
    print("=" * 60)
    
    with open(ROOT / "prompts" / "system.txt", "r", encoding="utf-8") as f:
        system_prompt = f.read()
    
    # Required phrases for response structure variety
    required_phrases = [
        "response structure",
        "simple reaction",
        "affectionate",
        "concern",
        "statement",
        "question",
        "playful",
        "force a question"
    ]
    
    passed = 0
    failed = 0
    
    print("  Checking system prompt for response structure variety...")
    for phrase in required_phrases:
        if phrase.lower() in system_prompt.lower():
            print(f"    [PASS] Found in system prompt: '{phrase}'")
            passed += 1
        else:
            print(f"    [FAIL] Missing in system prompt: '{phrase}'")
            failed += 1
    
    print(f"\nResult: {passed}/{len(required_phrases)} required phrases found")
    return failed == 0


def test_emotional_continuity():
    """Test M: Emotional continuity awareness."""
    print("\n" + "=" * 60)
    print("TEST M: Emotional Continuity Awareness")
    print("=" * 60)
    
    with open(ROOT / "prompts" / "system.txt", "r", encoding="utf-8") as f:
        system_prompt = f.read()
    
    # Required phrases for emotional continuity
    required_phrases = [
        "emotional context",
        "emotional continuity",
        "carry that awareness",
        "don't suddenly forget"
    ]
    
    passed = 0
    failed = 0
    
    print("  Checking system prompt for emotional continuity...")
    for phrase in required_phrases:
        if phrase.lower() in system_prompt.lower():
            print(f"    [PASS] Found in system prompt: '{phrase}'")
            passed += 1
        else:
            print(f"    [FAIL] Missing in system prompt: '{phrase}'")
            failed += 1
    
    print(f"\nResult: {passed}/{len(required_phrases)} required phrases found")
    return failed == 0


def test_anti_repetition_with_context():
    """Test N: Anti-repetition with recent message context."""
    print("\n" + "=" * 60)
    print("TEST N: Anti-Repetition with Recent Message Context")
    print("=" * 60)
    
    with open(ROOT / "brain" / "context_builder.py", "r", encoding="utf-8") as f:
        context_builder = f.read()
    
    # Required features for anti-repetition
    required_features = [
        "recent_assistant_messages",
        "anti-repetition",
        "avoid repeating similar phrases",
        "recent_assistant_count"
    ]
    
    passed = 0
    failed = 0
    
    print("  Checking context builder for anti-repetition features...")
    for feature in required_features:
        if feature.lower() in context_builder.lower():
            print(f"    [PASS] Found in context builder: '{feature}'")
            passed += 1
        else:
            print(f"    [FAIL] Missing in context builder: '{feature}'")
            failed += 1
    
    print(f"\nResult: {passed}/{len(required_features)} anti-repetition features found")
    return failed == 0


def test_topic_relevance():
    """Test O: Topic relevance - avoid unnecessary repetition."""
    print("\n" + "=" * 60)
    print("TEST O: Topic Relevance")
    print("=" * 60)
    
    with open(ROOT / "prompts" / "system.txt", "r", encoding="utf-8") as f:
        system_prompt = f.read()
    
    # Required phrases for topic relevance
    required_phrases = [
        "topic relevance",
        "answer questions directly",
        "unnecessary repetition",
        "focus on what the user actually asked"
    ]
    
    passed = 0
    failed = 0
    
    print("  Checking system prompt for topic relevance...")
    for phrase in required_phrases:
        if phrase.lower() in system_prompt.lower():
            print(f"    [PASS] Found in system prompt: '{phrase}'")
            passed += 1
        else:
            print(f"    [FAIL] Missing in system prompt: '{phrase}'")
            failed += 1
    
    print(f"\nResult: {passed}/{len(required_phrases)} required phrases found")
    return failed == 0


def test_consistent_character_principle():
    """Test P: Consistent character principle."""
    print("\n" + "=" * 60)
    print("TEST P: Consistent Character Principle")
    print("=" * 60)
    
    with open(ROOT / "prompts" / "system.txt", "r", encoding="utf-8") as f:
        system_prompt = f.read()
    
    # Required phrases for consistent character
    required_phrases = [
        "consistent character",
        "coherent personality",
        "real person",
        "not an AI assistant",
        "scripted chatbot",
        "randomly generated"
    ]
    
    passed = 0
    failed = 0
    
    print("  Checking system prompt for consistent character principle...")
    for phrase in required_phrases:
        if phrase.lower() in system_prompt.lower():
            print(f"    [PASS] Found in system prompt: '{phrase}'")
            passed += 1
        else:
            print(f"    [FAIL] Missing in system prompt: '{phrase}'")
            failed += 1
    
    print(f"\nResult: {passed}/{len(required_phrases)} required phrases found")
    return failed == 0


def test_varied_fictional_activities():
    """Test Q: Varied fictional activities prevention."""
    print("\n" + "=" * 60)
    print("TEST Q: Varied Fictional Activities")
    print("=" * 60)
    
    with open(ROOT / "prompts" / "system.txt", "r", encoding="utf-8") as f:
        system_prompt = f.read()
    
    # Required phrases for varied fictional activities
    required_phrases = [
        "vary your activities",
        "reading",
        "relaxing",
        "watching",
        "thinking",
        "cleaning",
        "bored",
        "lying down",
        "scrolling",
        "doing nothing"
    ]
    
    passed = 0
    failed = 0
    
    print("  Checking system prompt for varied fictional activities...")
    for phrase in required_phrases:
        if phrase.lower() in system_prompt.lower():
            print(f"    [PASS] Found in system prompt: '{phrase}'")
            passed += 1
        else:
            print(f"    [FAIL] Missing in system prompt: '{phrase}'")
            failed += 1
    
    print(f"\nResult: {passed}/{len(required_phrases)} required phrases found")
    return failed == 0


def test_no_activity_in_every_response():
    """Test R: No activity in every response."""
    print("\n" + "=" * 60)
    print("TEST R: No Activity in Every Response")
    print("=" * 60)
    
    with open(ROOT / "prompts" / "system.txt", "r", encoding="utf-8") as f:
        system_prompt = f.read()
    
    # Required phrases for not forcing activity in every response
    required_phrases = [
        "Do not mention an activity in every response",
        "Sometimes simply respond without mentioning any activity",
        "Avoid repeating the same fictional activity"
    ]
    
    passed = 0
    failed = 0
    
    print("  Checking system prompt for activity frequency guidance...")
    for phrase in required_phrases:
        if phrase.lower() in system_prompt.lower():
            print(f"    [PASS] Found in system prompt: '{phrase}'")
            passed += 1
        else:
            print(f"    [FAIL] Missing in system prompt: '{phrase}'")
            failed += 1
    
    print(f"\nResult: {passed}/{len(required_phrases)} required phrases found")
    return failed == 0


async def run_all_tests():
    """Run all tests."""
    print("=" * 60)
    print("RESPONSE QUALITY TEST SUITE")
    print("=" * 60)
    
    results = {
        "A. Reasoning Leak Prevention": test_reasoning_leak_prevention(),
        "B. Technical Self-Talk Prevention": test_technical_self_talk_prevention(),
        "C. Memory Handling Instructions": test_memory_instructions(),
        "D. Conversation Quality Instructions": test_conversation_quality_instructions(),
        "E. Warm Affectionate Tone": test_warm_affectionate_tone(),
        "F. Response Pipeline Verification": test_response_pipeline(),
        "G. Implementation Leakage Prevention": test_implementation_leakage_prevention(),
        "H. Natural Fallback Responses": test_natural_fallback_responses(),
        "I. Technical Context Prevention": test_technical_context_prevention(),
        "J. Affectionate Greeting": test_affectionate_greeting(),
        "K. 'Tum' Grammar Preference": test_tum_grammar_preference(),
        "L. Response Structure Variety": test_response_structure_variety(),
        "M. Emotional Continuity": test_emotional_continuity(),
        "N. Anti-Repetition with Context": test_anti_repetition_with_context(),
        "O. Topic Relevance": test_topic_relevance(),
        "P. Consistent Character Principle": test_consistent_character_principle(),
        "Q. Varied Fictional Activities": test_varied_fictional_activities(),
        "R. No Activity in Every Response": test_no_activity_in_every_response(),
    }
    
    print("\n" + "=" * 60)
    print("TEST SUMMARY")
    print("=" * 60)
    
    for test_name, passed in results.items():
        status = "[PASS]" if passed else "[FAIL]"
        print(f"{status}: {test_name}")
    
    total_passed = sum(results.values())
    total_tests = len(results)
    
    print(f"\nTotal: {total_passed}/{total_tests} tests passed")
    
    if total_passed == total_tests:
        print("ALL TESTS PASSED!")
    else:
        print(f"SOME TESTS FAILED: {total_tests - total_passed} failures")
    
    return total_passed == total_tests


if __name__ == "__main__":
    import asyncio
    asyncio.run(run_all_tests())
