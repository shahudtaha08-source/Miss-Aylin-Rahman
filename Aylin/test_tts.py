"""
Independent test for ElevenLabs TTS provider.
Tests TTS independently of Discord integration.
"""

import asyncio
import sys
from pathlib import Path

# Add project root to path
ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from config.settings import Settings
from voice.elevenlabs_provider import ElevenLabsVoiceProvider
from voice.interface import VoiceRequest


async def test_elevenlabs_tts():
    """Test ElevenLabs TTS independently."""
    print("=" * 60)
    print("ELEVENLABS TTS INDEPENDENT TEST")
    print("=" * 60)

    try:
        # Load settings
        print("\n[1] Loading settings...")
        settings = Settings()
        
        if not settings.elevenlabs_api_key:
            print("   [ERROR] ELEVENLABS_API_KEY not configured")
            print("   [INFO] Set ELEVENLABS_API_KEY in .env to test TTS")
            return False
        
        print(f"   [OK] API Key: [CONFIGURED]")
        print(f"   [OK] Voice ID: {settings.elevenlabs_voice_id}")
        print(f"   [OK] Model: {settings.elevenlabs_model}")
        
        # Create provider
        print("\n[2] Creating ElevenLabs provider...")
        provider = ElevenLabsVoiceProvider(
            api_key=settings.elevenlabs_api_key,
            voice_id=settings.elevenlabs_voice_id,
            model=settings.elevenlabs_model,
            output_format=settings.elevenlabs_output_format,
        )
        print("   [OK] Provider created")
        
        # Check availability
        print("\n[3] Checking provider availability...")
        is_available = await provider.is_available()
        if not is_available:
            print("   [ERROR] Provider not available")
            return False
        print("   [OK] Provider is available")
        
        # Test synthesis
        print("\n[4] Testing TTS synthesis...")
        test_text = "Wa alaikum assalam jaan, kya kar rahe ho?"
        print(f"   Test text: '{test_text}'")
        
        voice_request = VoiceRequest(text=test_text)
        voice_response = await provider.synthesize(voice_request)
        
        print(f"   [OK] Audio generated: {voice_response.audio_path}")
        print(f"   [OK] Duration: {voice_response.duration_seconds:.2f}s")
        print(f"   [OK] Provider: {voice_response.provider}")
        
        # Verify audio file
        print("\n[5] Verifying audio file...")
        if voice_response.audio_path.exists():
            file_size = voice_response.audio_path.stat().st_size
            print(f"   [OK] File exists: {voice_response.audio_path}")
            print(f"   [OK] File size: {file_size} bytes")
            
            if file_size > 0:
                print("   [SUCCESS] Audio file is non-empty")
                success = True
            else:
                print("   [ERROR] Audio file is empty")
                success = False
        else:
            print("   [ERROR] Audio file does not exist")
            success = False
        
        # Cleanup
        print("\n[6] Cleaning up...")
        await provider.close()
        if voice_response.audio_path.exists():
            voice_response.audio_path.unlink()
            print("   [OK] Temporary audio file deleted")
        
        print("\n" + "=" * 60)
        if success:
            print("TEST PASSED: ElevenLabs TTS is working correctly")
        else:
            print("TEST FAILED: ElevenLabs TTS did not generate valid audio")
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
    result = asyncio.run(test_elevenlabs_tts())
    sys.exit(0 if result else 1)
