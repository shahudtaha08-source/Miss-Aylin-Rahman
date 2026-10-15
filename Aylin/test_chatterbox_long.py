import sys
import traceback
try:
    from chatterbox import ChatterboxTTS
    print('IMPORT_OK')
    tts = ChatterboxTTS.from_pretrained(device='cpu')
    print('LOAD_OK')
    sys.exit(0)
except Exception as e:
    traceback.print_exc()
    sys.exit(1)
