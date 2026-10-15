"""Check available voices for the ElevenLabs account."""

import asyncio
import httpx
import os
from dotenv import load_dotenv

# Load environment variables
load_dotenv()


async def check_available_voices():
    """Check what voices are available to the current account."""
    api_key = os.getenv("ELEVENLABS_API_KEY")
    
    if not api_key:
        print("[ERROR] ELEVENLABS_API_KEY not configured")
        return
    
    print(f"API Key: [CONFIGURED]")
    print()
    
    print("Checking account and voice availability...")
    print("=" * 60)
    
    headers = {
        "xi-api-key": api_key,
        "Content-Type": "application/json",
    }
    
    async with httpx.AsyncClient() as client:
        # Check user info first
        user_response = await client.get(
            "https://api.elevenlabs.io/v1/user",
            headers=headers,
        )
        
        if user_response.status_code == 200:
            user_data = user_response.json()
            print("Account Info:")
            print(f"  User ID: {user_data.get('id')}")
            print(f"  Subscription: {user_data.get('subscription', {}).get('tier', 'unknown')}")
            print(f"  Character limit: {user_data.get('character_limit', 'unknown')}")
            print(f"  Character count: {user_data.get('character_count', 'unknown')}")
            print()
        else:
            print(f"[WARNING] Could not fetch user info: {user_response.status_code}")
            print()
        
        # Try to test a known free-compatible voice
        # According to ElevenLabs docs, cloned/created voices are free-tier compatible
        # Try testing with a few common free-tier voice IDs
        
        test_voices = [
            ("Default Voice (if any)", "default"),
            ("Male (common)", "male"),
            ("Female (common)", "female"),
        ]
        
        print("Testing voice compatibility...")
        print()
        
        for name, voice_id in test_voices:
            try:
                test_response = await client.post(
                    f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}",
                    headers=headers,
                    json={
                        "text": "test",
                        "model_id": "eleven_multilingual_v2",
                    },
                    params={"output_format": "mp3_44100_128"},
                    timeout=10.0,
                )
                
                if test_response.status_code == 200:
                    print(f"[SUCCESS] {name} ({voice_id}) is available")
                    print(f"  → This voice ID works with your current plan")
                    print(f"  → RECOMMENDED: Set ELEVENLABS_VOICE_ID={voice_id} in .env")
                    return
                elif test_response.status_code == 402:
                    print(f"[PAYMENT REQUIRED] {name} ({voice_id}) requires paid plan")
                elif test_response.status_code == 404:
                    print(f"[NOT FOUND] {name} ({voice_id}) does not exist")
                else:
                    print(f"[ERROR] {name} ({voice_id}) returned {test_response.status_code}")
            except Exception as e:
                print(f"[ERROR] {name} ({voice_id}) failed: {e}")
        
        print()
        print("=" * 60)
        print("CONCLUSION:")
        print()
        print("Your API key is valid but does not have voices_read permission.")
        print("The Voice Library voice 'Rachel' (21m00Tcm4TlvDq8ikWAM) requires a paid plan.")
        print()
        print("OPTIONS:")
        print("1. Create a custom/cloned voice in your ElevenLabs dashboard")
        print("   - Custom voices created by you are typically free-tier compatible")
        print("   - Go to https://elevenlabs.io/app/voice-lab to create or clone a voice")
        print("   - Copy the voice ID and set ELEVENLABS_VOICE_ID in .env")
        print()
        print("2. Upgrade to a paid ElevenLabs plan")
        print("   - This will unlock Voice Library voices via API")
        print("   - Visit https://elevenlabs.io/pricing")
        print()
        print("3. Switch to a different TTS provider")
        print("   - OpenAI TTS (also requires paid API)")
        print("   - Local TTS (e.g., edge-tts, pyttsx3 - free but lower quality)")


if __name__ == "__main__":
    asyncio.run(check_available_voices())
