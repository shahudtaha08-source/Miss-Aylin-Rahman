"""
Context Construction Test Suite
Tests that context is properly constructed for context-aware generation.
"""

import asyncio
import os
from pathlib import Path

from brain.context_builder import ContextBuilder
from brain.llm_client import LLMClient
from brain.response_generator import ResponseGenerator
from config.settings import Settings
from database.models import UserProfile, ConversationMessage
from emotions.states import EmotionStateData, EmotionType
from personality.engine import PersonalityEngine

ROOT = Path(__file__).parent


async def test_context_for_jaan():
    """Test context construction for affectionate 'jaan' message."""
    print("\n" + "=" * 60)
    print("CONTEXT TEST: Context for 'Jaan' Message")
    print("=" * 60)
    
    try:
        # Load settings
        settings = Settings()
        
        # Create components
        prompts_dir = ROOT / "prompts"
        personality_engine = PersonalityEngine(prompts_dir)
        context_builder = ContextBuilder()
        
        # Create test profile
        profile = UserProfile(
            user_id=123456,
            username="taha",
            display_name="Taha",
            current_mood="thoughtful",
            relationship_level=0.7,
            total_messages=10,
        )
        
        # Create emotion state
        emotion_state = EmotionStateData(
            primary=EmotionType.HAPPY,
            intensity=0.6,
        )
        
        # Create personality context
        personality_ctx = personality_engine.build_context(
            emotion=EmotionType.HAPPY,
            relationship_level=0.7,
            user_message="jaan",
        )
        
        # Build context with empty history (simulating fresh conversation)
        built = context_builder.build_chat_context(
            system_prompt=personality_engine.system_prompt,
            personality_context=personality_ctx,
            user_profile=profile,
            emotion_state=emotion_state,
            short_term_messages=[],
            relevant_memories=[],
            user_message="jaan",
        )
        
        print(f"[INFO] System prompt length: {len(built.messages[0].content)}")
        print(f"[INFO] Total messages: {len(built.messages)}")
        
        # Check system prompt for context-first instructions
        system_content = built.messages[0].content.lower()
        
        has_context_first = "context-first" in system_content or "current user message" in system_content
        has_banned_section = "banned customer-support phrases" in system_content
        
        if not has_banned_section:
            print("[FAIL] System prompt missing banned phrases section")
            return False
        
        if has_context_first:
            print("[PASS] System prompt has context-first instructions")
        else:
            print("[WARN] System prompt may not have strong context-first instructions")
        
        # Check that the user message is included
        user_message_included = any("jaan" in str(msg.content).lower() for msg in built.messages)
        
        if user_message_included:
            print("[PASS] User message included in context")
        else:
            print("[FAIL] User message not properly included in context")
            return False
        
        print("[PASS] Context construction verified for 'jaan' message")
        return True
            
    except Exception as e:
        print(f"[ERROR] End-to-end test failed: {e}")
        import traceback
        traceback.print_exc()
        return False


async def test_context_for_greeting():
    """Test context construction for 'Assalam alaikum jaan' greeting."""
    print("\n" + "=" * 60)
    print("CONTEXT TEST: Context for 'Assalam alaikum jaan' Message")
    print("=" * 60)
    
    try:
        settings = Settings()
        prompts_dir = ROOT / "prompts"
        personality_engine = PersonalityEngine(prompts_dir)
        context_builder = ContextBuilder()
        
        profile = UserProfile(
            user_id=123456,
            username="taha",
            display_name="Taha",
            current_mood="thoughtful",
            relationship_level=0.7,
            total_messages=10,
        )
        
        emotion_state = EmotionStateData(
            primary=EmotionType.HAPPY,
            intensity=0.6,
        )
        
        personality_ctx = personality_engine.build_context(
            emotion=EmotionType.HAPPY,
            relationship_level=0.7,
            user_message="assalam alaikum jaan",
        )
        
        built = context_builder.build_chat_context(
            system_prompt=personality_engine.system_prompt,
            personality_context=personality_ctx,
            user_profile=profile,
            emotion_state=emotion_state,
            short_term_messages=[],
            relevant_memories=[],
            user_message="assalam alaikum jaan",
        )
        
        # Check system prompt
        system_content = built.messages[0].content.lower()
        
        has_context_first = "context-first" in system_content or "current user message" in system_content
        has_banned_section = "banned customer-support phrases" in system_content
        
        if not has_banned_section:
            print("[FAIL] System prompt missing banned phrases section")
            return False
        
        if has_context_first:
            print("[PASS] System prompt has context-first instructions")
        else:
            print("[WARN] System prompt may not have strong context-first instructions")
        
        # Check that the user message is included
        user_message_included = any("assalam" in str(msg.content).lower() or "jaan" in str(msg.content).lower() for msg in built.messages)
        
        if user_message_included:
            print("[PASS] User message included in context")
        else:
            print("[FAIL] User message not properly included in context")
            return False
        
        print("[PASS] Context construction verified for 'assalam alaikum jaan' message")
        return True
            
    except Exception as e:
        print(f"[ERROR] End-to-end test failed: {e}")
        import traceback
        traceback.print_exc()
        return False


async def run_end_to_end_tests():
    """Run end-to-end LLM response tests."""
    print("=" * 60)
    print("CONTEXT CONSTRUCTION TEST SUITE")
    print("=" * 60)
    
    results = {
        "Context for 'Jaan'": await test_context_for_jaan(),
        "Context for 'Assalam alaikum jaan'": await test_context_for_greeting(),
    }
    
    print("\n" + "=" * 60)
    print("CONTEXT TEST SUMMARY")
    print("=" * 60)
    
    for test_name, passed in results.items():
        status = "[PASS]" if passed else "[FAIL]"
        print(f"{status}: {test_name}")
    
    total_passed = sum(results.values())
    total_tests = len(results)
    
    print(f"\nTotal: {total_passed}/{total_tests} tests passed")
    
    if total_passed == total_tests:
        print("ALL CONTEXT TESTS PASSED!")
    else:
        print(f"SOME TESTS FAILED: {total_tests - total_passed} failures")
    
    return total_passed == total_tests


if __name__ == "__main__":
    asyncio.run(run_end_to_end_tests())
