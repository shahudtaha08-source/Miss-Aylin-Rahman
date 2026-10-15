"""
Test script to fetch available models from OpenRouter API.
"""

import asyncio
import os
import sys
from pathlib import Path

# Add project root to path
ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import httpx


async def fetch_models():
    """Fetch available models from OpenRouter."""
    print("=" * 60)
    print("FETCHING AVAILABLE MODELS FROM OPENROUTER")
    print("=" * 60)
    
    # Use the API key from .env
    api_key = os.environ.get("OPENROUTER_API_KEY", "")
    
    try:
        async with httpx.AsyncClient() as client:
            response = await client.get(
                "https://openrouter.ai/api/v1/models",
                headers={
                    "Authorization": f"Bearer {api_key}",
                },
                timeout=30.0
            )
            
            print(f"\nStatus Code: {response.status_code}")
            
            if response.status_code == 200:
                data = response.json()
                models = data.get("data", [])
                print(f"Total models available: {len(models)}")
                
                # Search for Gemini models
                print("\n=== GEMINI MODELS ===")
                gemini_models = [m for m in models if 'gemini' in m.get('id', '').lower() or 'gemini' in m.get('name', '').lower()]
                for model in gemini_models[:10]:  # Show first 10
                    print(f"  ID: {model.get('id')}")
                    print(f"  Name: {model.get('name')}")
                    print(f"  Context Length: {model.get('context_length')}")
                    print()
                
                # Show some popular models
                print("\n=== POPULAR MODELS (first 10) ===")
                for model in models[:10]:
                    print(f"  ID: {model.get('id')}")
                    print(f"  Name: {model.get('name')}")
                    print()
                
            else:
                print(f"Error: {response.text}")
                
    except Exception as e:
        print(f"Error: {e}")
        import traceback
        traceback.print_exc()


if __name__ == "__main__":
    asyncio.run(fetch_models())
