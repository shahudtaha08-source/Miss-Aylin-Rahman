"""
Standalone test for LLMClient to verify OpenRouter API connectivity.
Run this independently of Discord to debug API issues.
"""

import asyncio
import sys
from pathlib import Path

# Add project root to path
ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from brain.llm_client import LLMClient, LLMMessage
from config.settings import Settings


async def test_openrouter_api():
    """Test OpenRouter API with a simple request."""
    print("=" * 60)
    print("STANDALONE OPENROUTER API TEST")
    print("=" * 60)
    
    try:
        # Load settings
        print("\n[1] Loading settings...")
        settings = Settings()
        print(f"   [OK] Base URL: {settings.openrouter_base_url}")
        print(f"   [OK] Model: {settings.openrouter_model}")
        print(f"   [OK] API Key: {settings.openrouter_api_key[:10]}...{settings.openrouter_api_key[-4:] if settings.openrouter_api_key else 'MISSING'}")
        print(f"   [OK] Temperature: {settings.openrouter_temperature}")
        print(f"   [OK] Max Tokens: {settings.openrouter_max_tokens}")
        
        if not settings.openrouter_api_key:
            print("   [ERROR] OPENROUTER_API_KEY is missing or empty!")
            return False
        
        # Create LLM client
        print("\n[2] Creating LLMClient...")
        client = LLMClient(settings)
        print("   [OK] LLMClient created successfully")
        
        # Prepare test messages
        print("\n[3] Preparing test messages...")
        test_messages = [
            LLMMessage(role="system", content="You are a test assistant. Reply with exactly: API_TEST_OK"),
            LLMMessage(role="user", content="Reply with exactly: API_TEST_OK"),
        ]
        print(f"   [OK] Prepared {len(test_messages)} messages")
        
        # Make API call
        print("\n[4] Calling OpenRouter API...")
        print(f"   -> Endpoint: {settings.openrouter_base_url}/chat/completions")
        print(f"   -> Model: {settings.openrouter_model}")
        print(f"   -> NOTE: If model is wrong, check .env file")
        
        response = await client.chat_completion(
            messages=test_messages,
            temperature=0.1,  # Low temperature for consistent response
            max_tokens=100,  # Increased to ensure complete response
        )
        
        print("\n[5] API Response received:")
        print(f"   [OK] Status: Success")
        print(f"   [OK] Model: {response.model}")
        print(f"   [OK] Content: '{response.content}'")
        print(f"   [OK] Prompt tokens: {response.prompt_tokens}")
        print(f"   [OK] Completion tokens: {response.completion_tokens}")
        
        # Verify response
        print("\n[6] Verifying response...")
        if "API_TEST_OK" in response.content:
            print("   [SUCCESS] Response contains expected text!")
            print(f"   [SUCCESS] Full response: {response.content}")
            success = True
        else:
            print(f"   [UNEXPECTED] Response does not contain 'API_TEST_OK'")
            print(f"   [UNEXPECTED] Got: {response.content}")
            success = False
        
        # Close client
        await client.close()
        print("\n[7] Client closed successfully")
        
        print("\n" + "=" * 60)
        if success:
            print("TEST PASSED: OpenRouter API is working correctly")
        else:
            print("TEST FAILED: OpenRouter API returned unexpected response")
        print("=" * 60)
        
        return success
        
    except Exception as e:
        print(f"\n[ERROR] {type(e).__name__}: {e}")
        import traceback
        traceback.print_exc()
        print("\n" + "=" * 60)
        print("TEST FAILED: Exception occurred")
        print("=" * 60)
        return False


if __name__ == "__main__":
    result = asyncio.run(test_openrouter_api())
    sys.exit(0 if result else 1)
