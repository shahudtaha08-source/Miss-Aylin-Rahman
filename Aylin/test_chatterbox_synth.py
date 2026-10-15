import sys
try:
    from chatterbox import ChatterboxTTS
    import torchaudio as ta
    tts = ChatterboxTTS.from_pretrained(device='cpu')
    wav = tts.generate('Hello, this is a real synthesis test.')
    out_path = 'chatterbox_real_test.wav'
    ta.save(out_path, wav, tts.sr)
    print('OK', out_path)
    sys.exit(0)
except Exception as e:
    import traceback
    traceback.print_exc()
    sys.exit(1)
