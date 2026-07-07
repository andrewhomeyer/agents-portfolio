# bo-voice — real-time voice agent with live database tools

A full-duplex voice agent built on [Pipecat](https://github.com/pipecat-ai/pipecat).
You talk to it in the browser; it answers in a natural voice and can look things up in a
live database mid-conversation.

## Pipeline

```
Browser  <->  WebSocket  <->  Pipecat pipeline:
    OpenAI Whisper (STT)
    -> Claude Haiku 4.5 (reasoning + live tool calls)
    -> Inworld / OpenAI (TTS)
<- WebSocket  <-  Browser plays audio
```

Voice activity detection is handled by Silero VAD, frames are serialized over the
WebSocket, and interruptions are allowed so the user can talk over the agent.

## Worth a look

- **Tool schemas and handlers** (`search_client`, `get_renewal_pipeline`,
  `search_mortgages`, and more). The agent gets real read tools against a Postgres-backed
  API and decides when to call them from natural speech.
- **The manual context-aggregator construction** (near the bottom of `main()`). In some
  Pipecat versions, `create_context_aggregator()` drops the `system` prompt when it
  converts an Anthropic context, so the model answers as a generic assistant. The fix is to
  build the user and assistant aggregators by hand around an `AnthropicLLMContext` that
  carries the system prompt and tools, which is what this file does. I ran into it in
  production, not in the docs.
- **Two selectable agent personalities** built from one shared core prompt, with different
  voices and speaking rates.

## Notes

- Secrets come from the environment only. Nothing is hardcoded.
- The broker persona is genericized for this portfolio. The engineering is unchanged.
- `pip install pipecat-ai[anthropic,openai,silero,inworld] aiohttp loguru python-dotenv`,
  set the API keys in `.env`, then `python bo_voice.py` and connect a WebSocket client.
