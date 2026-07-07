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

## What's worth looking at

- **Tool schemas and handlers** (`search_client`, `get_renewal_pipeline`,
  `search_mortgages`, and more). The agent is given real read tools against a
  Postgres-backed API and decides when to call them from natural speech.
- **The manual context-aggregator construction** (near the bottom of `main()`).
  Pipecat's `create_context_aggregator()` silently drops the `system` prompt when
  converting an Anthropic context in some versions, which makes the model answer as
  a generic assistant. The fix is to build the user and assistant aggregators by hand
  around an `AnthropicLLMContext` that carries the system prompt and tools. This file
  does exactly that. It is the kind of framework-level bug you only find by operating
  the thing, not just building it.
- **Two selectable agent personalities** built from one shared core prompt, with
  different voices and speaking rates.

## Notes

- Secrets come from the environment only. Nothing is hardcoded.
- The broker persona has been genericized for this portfolio. The engineering is
  unchanged.
- `pip install pipecat-ai[anthropic,openai,silero,inworld] aiohttp loguru python-dotenv`,
  set the API keys in `.env`, then `python bo_voice.py` and connect a WebSocket client.
