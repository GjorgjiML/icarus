"""Stage 6: comms transcription with faster-whisper (M1).

Defaults: model large-v3 (fp16 CUDA) / large-v3-turbo ("fast"), language="en", vad_filter=True,
condition_on_previous_text=False, word_timestamps=True, initial_prompt + hotwords from vocab for the map.
"""
