"""
Conversational Sequence Test Suite
Tests conversation continuity and context-aware responses across message sequences.
"""

import asyncio
from pathlib import Path
from unittest.mock import Mock, AsyncMock

from brain.llm_client import LLMClient
from brain.context_builder import ContextBuilder
from brain.conversation_manager import ConversationManager
from config.settings import Settings
from database.connection import DatabaseConnection
from database.models import UserProfile, ConversationMessage
from database.repositories.user_repo import UserRepository
from emotions.engine import EmotionEngine
from emotions.states import EmotionType, EmotionStateData
from memory.manager import MemoryManager
from personality.engine import PersonalityEngine

ROOT = Path(__file__).parent
TEST_DB_PATH = ROOT / "test_conversation.db"


async def setup_test_environment():
    """Setup test database and components."""
    if TEST_DB_PATH.exists():
        try:
            TEST_DB_PATH.unlink()
        except Exception:
            pass
    
    db = DatabaseConnection(TEST_DB_PATH)
    await db.connect()
    
    settings = Settings()
    # Ensure real LLM usage (disable mock)
    settings.debug_mode = False
    user_repo = UserRepository(db)

    # Create test user
    await user_repo.get_or_create(
        user_id=123456,
        username="taha",
        display_name="Taha",
    )

    # Create emotion engine
    emotion_engine = EmotionEngine(db, settings)
    
    # Create personality engine
    personality_engine = PersonalityEngine(settings.prompts_dir)
    
    # Create memory manager (without LLM dependencies for this test)
    memory_manager = MemoryManager(db, settings)
    
    # Create context builder
    context_builder = ContextBuilder()
    
    llm_client = LLMClient(settings)
    
    # Return components including llm_client
    return db, settings, user_repo, emotion_engine, personality_engine, memory_manager, context_builder, llm_client


async def cleanup_test_environment(db: DatabaseConnection):
    """Clean up test database."""
    await db.close()
    if TEST_DB_PATH.exists():
        try:
            TEST_DB_PATH.unlink()
        except Exception:
            pass


def test_fallback_affectionate_greeting():
    """Test that fallback responds affectionately to 'jaan'."""
    print("\n" + "=" * 60)
    print("TEST: Fallback Response to 'Jaan'")
    print("=" * 60)
    
    from brain.conversation_manager import ConversationManager
    
    response = ConversationManager._fallback_response("jaan")
    
    # Should NOT be customer-support phrases
    banned_phrases = [
        "Hi! Kya chal raha hai?",
        "Theek hai, continue karo.",
        "Main yahan hoon, sun rahi hoon.",
        "Kya chahiye?",
    ]
    
    for phrase in banned_phrases:
        if phrase in response:
            print(f"[FAIL] Found banned phrase: '{phrase}'")
            print(f"[FAIL] Response: '{response}'")
            return False
    
    # Should acknowledge affection
    affectionate_indicators = ["jaan", "ji", "sun rahi", "bolo"]
    has_affection = any(indicator in response.lower() for indicator in affectionate_indicators)
    
    if has_affection:
        print(f"[PASS] Response acknowledges affection")
        return True
    else:
        print(f"[FAIL] Response does not acknowledge affection")
        return False


def test_fallback_greeting():
    """Test that fallback responds warmly to 'Assalam alaikum jaan'."""
    print("\n" + "=" * 60)
    print("TEST: Fallback Response to 'Assalam alaikum jaan'")
    print("=" * 60)
    
    from brain.conversation_manager import ConversationManager
    
    response = ConversationManager._fallback_response("assalam alaikum jaan")
    
    # Should NOT be generic greeting
    banned_phrases = [
        "Hi! Kya chal raha hai?",
        "Theek hai, continue karo.",
    ]
    
    for phrase in banned_phrases:
        if phrase in response:
            print(f"[FAIL] Found banned phrase: '{phrase}'")
            print(f"[FAIL] Response: '{response}'")
            return False
    
    # Should acknowledge greeting + affection
    greeting_indicators = ["assalam", "wa alaikum", "jaan", "ji"]
    has_greeting = any(indicator in response.lower() for indicator in greeting_indicators)
    
    if has_greeting:
        print(f"[PASS] Response acknowledges greeting + affection")
        return True
    else:
        print(f"[FAIL] Response does not acknowledge greeting properly")
        return False


def test_fallback_not_generic():
    """Test that fallback does NOT use generic customer-support phrases."""
    print("\n" + "=" * 60)
    print("TEST: Fallback Does Not Use Customer-Support Phrases")
    print("=" * 60)
    
    from brain.conversation_manager import ConversationManager
    
    test_messages = [
        "jaan",
        "hello",
        "kuch nhi",
        "mood off hai",
        "kya kar rahe ho",
    ]
    
    banned_phrases = [
        "Hi! Kya chal raha hai?",
        "Theek hai, continue karo.",
        "Sorry, thoda delay ho gaya.",
        "Kya chahiye?",
        "Please try again.",
        "Phir se bolo.",
        "Main yahan hoon, sun rahi hoon.",
        "Continue karo.",
    ]
    
    all_passed = True
    for msg in test_messages:
        response = ConversationManager._fallback_response(msg)
        # Remove emojis for logging
        clean_response = response.encode('ascii', 'ignore').decode('ascii')
        for phrase in banned_phrases:
            if phrase in response:
                print(f"[FAIL] Message '{msg}' produced banned phrase: '{phrase}'")
                print(f"[FAIL] Response: '{clean_response}'")
                all_passed = False
                break
        else:
            print(f"[PASS] Message '{msg}' test passed (no banned phrases)")
    
    if all_passed:
        print("[PASS] No customer-support phrases found in any fallback")
        return True
    else:
        print("[FAIL] Some fallbacks contain customer-support phrases")
        return False


def test_system_prompt_context_first():
    """Test that system prompt has context-first response generation."""
    print("\n" + "=" * 60)
    print("TEST: System Prompt Has Context-First Instructions")
    print("=" * 60)
    
    system_prompt_path = ROOT / "prompts" / "system.txt"
    with open(system_prompt_path, "r", encoding="utf-8") as f:
        system_prompt = f.read()
    
    required_sections = [
        "Context-First Response Generation",
        "Relationship Continuity",
        "Banned Customer-Support Phrases",
        "Direct Response Requirement",
        "Emotional State Persistence",
    ]
    
    all_found = True
    for section in required_sections:
        if section in system_prompt:
            print(f"[PASS] Found section: '{section}'")
        else:
            print(f"[FAIL] Missing section: '{section}'")
            all_found = False
    
    if all_found:
        print("[PASS] All context-first sections found in system prompt")
        return True
    else:
        print("[FAIL] Some context-first sections missing from system prompt")
        return False


def test_system_prompt_banned_phrases():
    """Test that system prompt explicitly bans customer-support phrases."""
    print("\n" + "=" * 60)
    print("TEST: System Prompt Bans Customer-Support Phrases")
    print("=" * 60)
    
    system_prompt_path = ROOT / "prompts" / "system.txt"
    with open(system_prompt_path, "r", encoding="utf-8") as f:
        system_prompt = f.read()
    
    banned_phrases = [
        "Hi! Kya chal raha hai?",
        "Theek hai, continue karo.",
        "Main yahan hoon, sun rahi hoon.",
        "How can I help?",
    ]
    
    all_banned = True
    for phrase in banned_phrases:
        if phrase in system_prompt:
            print(f"[PASS] Banned phrase listed: '{phrase}'")
        else:
            print(f"[FAIL] Banned phrase not listed: '{phrase}'")
            all_banned = False
    
    if all_banned:
        print("[PASS] All customer-support phrases are banned in system prompt")
        return True
    else:
        print("[FAIL] Some customer-support phrases not banned in system prompt")
        return False


def test_context_builder_emotional_tracking():
    """Test that context builder tracks emotional context."""
    print("\n" + "=" * 60)
    print("TEST: Context Builder Tracks Emotional Context")
    print("=" * 60)
    
    context_builder_path = ROOT / "brain" / "context_builder.py"
    with open(context_builder_path, "r", encoding="utf-8") as f:
        context_builder = f.read()
    
    required_features = [
        "emotional context",
        "emotional_keywords",
        "mood off",
        "sad",
        "Maintain awareness",
    ]
    
    all_found = True
    for feature in required_features:
        if feature.lower() in context_builder.lower():
            print(f"[PASS] Found feature: '{feature}'")
        else:
            print(f"[FAIL] Missing feature: '{feature}'")
            all_found = False
    
    if all_found:
        print("[PASS] Context builder has emotional context tracking")
        return True
    else:
        print("[FAIL] Context builder missing emotional context tracking")
        return False


def test_conversation_manager_fallbacks():
    """Test that conversation manager fallbacks are relationship-focused."""
    print("\n" + "=" * 60)
    print("TEST: Conversation Manager Fallbacks Are Relationship-Focused")
    print("=" * 60)
    
    conversation_manager_path = ROOT / "brain" / "conversation_manager.py"
    with open(conversation_manager_path, "r", encoding="utf-8") as f:
        conversation_manager = f.read()
    
    # Check that old customer-support phrases are removed
    old_banned = [
        "Hi! Kya chal raha hai?",
        "Theek hai, continue karo.",
        "Sorry, thoda delay ho gaya.",
        "Kya chahiye?",
    ]
    
    has_old_phrases = any(phrase in conversation_manager for phrase in old_banned)
    
    if has_old_phrases:
        print("[FAIL] Old customer-support phrases still present in fallbacks")
        return False
    
    # Check that new relationship-focused phrases are present
    new_phrases = [
        "Wa alaikum assalam jaan",
        "Ji jaan",
        "Hmm jaan",
        "Uff... kya hua jaan",
    ]
    
    has_new_phrases = any(phrase in conversation_manager for phrase in new_phrases)
    
    if has_new_phrases:
        print("[PASS] New relationship-focused phrases present in fallbacks")
        return True
    else:
        print("[FAIL] New relationship-focused phrases not found in fallbacks")
        return False


async def run_all_sequence_tests():
    """Run all conversational sequence tests."""
    print("=" * 60)
    print("CONVERSATIONAL SEQUENCE TEST SUITE")
    print("=" * 60)
    
    results = {
        "Fallback Affectionate Greeting": test_fallback_affectionate_greeting(),
        "Fallback Greeting Response": test_fallback_greeting(),
        "Fallback No Customer-Support": test_fallback_not_generic(),
        "System Prompt Context-First": test_system_prompt_context_first(),
        "System Prompt Banned Phrases": test_system_prompt_banned_phrases(),
        "Context Builder Emotional Tracking": test_context_builder_emotional_tracking(),
        "Conversation Manager Fallbacks": test_conversation_manager_fallbacks(),
    }
    
    print("\n" + "=" * 60)
    print("SEQUENCE TEST SUMMARY")
    print("=" * 60)
    
    for test_name, passed in results.items():
        status = "[PASS]" if passed else "[FAIL]"
        print(f"{status}: {test_name}")
    
    total_passed = sum(results.values())
    total_tests = len(results)
    
    print(f"\nTotal: {total_passed}/{total_tests} tests passed")
    
    if total_passed == total_tests:
        print("ALL SEQUENCE TESTS PASSED!")
    else:
        print(f"SOME TESTS FAILED: {total_tests - total_passed} failures")
    
    return total_passed == total_tests


if __name__ == "__main__":
    asyncio.run(run_all_sequence_tests())
