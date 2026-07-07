"""
Bo Voice Pipeline — Pipecat real-time voice conversation engine with live database access.

Browser (Glow) <-> WebSocket <-> Pipecat Pipeline:
  -> OpenAI Whisper STT
  -> Claude Haiku 4.5 (Bo's brain + live Supabase tools)
  -> OpenAI TTS (Bo's voice)
<- WebSocket <- Browser plays audio

Run: cd voice && source .venv/bin/activate && python bo_voice.py
"""

import asyncio
import json
import os
from datetime import datetime
from pathlib import Path

import aiohttp
from loguru import logger
from dotenv import load_dotenv

from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.runner import PipelineRunner
from pipecat.pipeline.task import PipelineTask, PipelineParams
from pipecat.adapters.schemas.function_schema import FunctionSchema
from pipecat.adapters.schemas.tools_schema import ToolsSchema
from pipecat.services.anthropic.llm import (
    AnthropicLLMService,
    AnthropicLLMContext,
    AnthropicContextAggregatorPair,
    AnthropicUserContextAggregator,
    AnthropicAssistantContextAggregator,
)
from pipecat.services.openai.stt import OpenAISTTService
from pipecat.services.openai.tts import OpenAITTSService
from pipecat.services.inworld.tts import InworldHttpTTSService
from pipecat.transports.websocket.server import (
    WebsocketServerTransport,
    WebsocketServerParams,
)
from pipecat.serializers.protobuf import ProtobufFrameSerializer
from pipecat.audio.vad.silero import SileroVADAnalyzer

# ============================================
# ENV
# ============================================

env_path = Path(__file__).resolve().parent.parent / ".env"
if not load_dotenv(env_path, override=True):
    logger.warning(f"load_dotenv returned False for {env_path}, parsing manually")
    if env_path.exists():
        for line in env_path.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, _, value = line.partition("=")
                os.environ[key.strip()] = value.strip().strip('"').strip("'")

_required = ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "SUPABASE_URL", "SUPABASE_ANON_KEY")
_missing = [k for k in _required if not os.getenv(k)]
if _missing:
    raise RuntimeError(f"Missing required env vars: {', '.join(_missing)}. Check {env_path}")
logger.info(f"Env loaded: {', '.join(k + '=SET' for k in _required)}")

SUPABASE_URL = os.getenv("SUPABASE_URL")
SUPABASE_KEY = os.getenv("SUPABASE_ANON_KEY")
SUPABASE_HEADERS = {"apikey": SUPABASE_KEY, "Authorization": f"Bearer {SUPABASE_KEY}"}

# ============================================
# SUPABASE QUERY HELPER
# ============================================

async def supabase_query(table: str, select: str = "*", filters: str = "", limit: int = 20) -> list:
    """Run a Supabase REST query and return results."""
    url = f"{SUPABASE_URL}/rest/v1/{table}?select={select}"
    if filters:
        url += f"&{filters}"
    url += f"&limit={limit}"
    async with aiohttp.ClientSession() as session:
        try:
            r = await session.get(url, headers=SUPABASE_HEADERS)
            if r.status == 200:
                return await r.json()
            else:
                logger.warning(f"Supabase {table} returned {r.status}")
                return []
        except Exception as e:
            logger.warning(f"Supabase {table} query failed: {e}")
            return []


# ============================================
# TOOL HANDLERS — called by Claude mid-conversation
# ============================================

async def handle_search_client(params):
    """Search for a client by name."""
    name = params.arguments.get("name", "")
    logger.info(f"Tool: search_client({name})")

    parts = name.strip().split()
    if len(parts) >= 2:
        filters = f"first_name=ilike.*{parts[0]}*&last_name=ilike.*{parts[-1]}*"
    else:
        filters = f"or=(first_name.ilike.*{parts[0]}*,last_name.ilike.*{parts[0]}*)"

    clients = await supabase_query(
        "clients",
        "id,first_name,last_name,email,cell_phone,birth_date,credit_score,income,last_call_date",
        filters, limit=5,
    )
    if not clients:
        await params.result_callback(json.dumps({"found": 0, "message": f"No client found matching '{name}'"}))
        return

    results = []
    for c in clients:
        client_info = {
            "name": f"{c['first_name']} {c['last_name']}",
            "email": c.get("email"),
            "phone": c.get("cell_phone"),
            "birthday": c.get("birth_date"),
            "credit_score": c.get("credit_score"),
            "income": c.get("income"),
            "last_contact": c.get("last_call_date"),
            "mortgages": [],
        }
        # Get their mortgages
        mc_links = await supabase_query("mortgage_clients", "mortgage_id", f"client_id=eq.{c['id']}", limit=10)
        for mc in mc_links:
            mortgages = await supabase_query(
                "mortgages",
                "loan_code,lender,net_rate,rate_type,maturity_date,mortgage_amount,status,source,closing_date",
                f"id=eq.{mc['mortgage_id']}", limit=1,
            )
            client_info["mortgages"].extend(mortgages)
        results.append(client_info)

    await params.result_callback(json.dumps({"found": len(results), "clients": results}))


async def handle_get_renewal_pipeline(params):
    """Get upcoming mortgage renewals."""
    days_min = params.arguments.get("days_min", 30)
    days_max = params.arguments.get("days_max", 180)
    logger.info(f"Tool: get_renewal_pipeline({days_min}-{days_max})")

    data = await supabase_query(
        "renewal_pipeline",
        "first_name,last_name,days_until_renewal,lender,net_rate,rate_type,maturity_date,email,cell_phone",
        f"days_until_renewal=gte.{days_min}&days_until_renewal=lte.{days_max}&order=days_until_renewal.asc",
        limit=30,
    )
    await params.result_callback(json.dumps({"count": len(data), "renewals": data}))


async def handle_get_active_files(params):
    """Get active mortgage files (deals in progress)."""
    logger.info("Tool: get_active_files()")
    data = await supabase_query("active_files", "*", "order=closing_date.desc", limit=30)
    await params.result_callback(json.dumps({"count": len(data), "files": data}))


async def handle_get_recent_emails(params):
    """Get recent emails from the email corpus."""
    limit = params.arguments.get("limit", 10)
    client_email = params.arguments.get("client_email", "")
    logger.info(f"Tool: get_recent_emails(limit={limit}, client={client_email})")

    filters = "order=sent_at.desc"
    if client_email:
        filters += f"&or=(from_email.ilike.*{client_email}*,to_emails.cs.{{{client_email}}})"

    data = await supabase_query(
        "email_corpus",
        "from_email,to_emails,subject,classification,sent_at,direction,loan_code",
        filters, limit=limit,
    )
    await params.result_callback(json.dumps({"count": len(data), "emails": data}))


async def handle_get_renewal_tracking(params):
    """Get renewal tracking status for monitored clients."""
    logger.info("Tool: get_renewal_tracking()")
    data = await supabase_query(
        "renewal_tracking",
        "loan_code,status,last_contact_date,notes",
        "order=last_contact_date.desc", limit=30,
    )
    await params.result_callback(json.dumps({"count": len(data), "tracking": data}))


async def handle_get_lender_bdms(params):
    """Get confirmed lender BDM contacts."""
    logger.info("Tool: get_lender_bdms()")
    data = await supabase_query(
        "lender_bdms",
        "lender_name,contact_name,email,phone",
        "confirmed=eq.true", limit=20,
    )
    await params.result_callback(json.dumps({"count": len(data), "bdms": data}))


async def handle_get_contacts(params):
    """Get professional network contacts (realtors, lawyers, etc)."""
    role = params.arguments.get("role", "")
    logger.info(f"Tool: get_contacts(role={role})")

    filters = "order=name.asc"
    if role:
        filters += f"&role=ilike.*{role}*"

    data = await supabase_query("contacts", "name,email,company,role", filters, limit=30)
    await params.result_callback(json.dumps({"count": len(data), "contacts": data}))


async def handle_search_mortgages(params):
    """Search mortgages by loan code or lender."""
    loan_code = params.arguments.get("loan_code", "")
    lender = params.arguments.get("lender", "")
    status = params.arguments.get("status", "")
    logger.info(f"Tool: search_mortgages(loan_code={loan_code}, lender={lender}, status={status})")

    filters = "order=maturity_date.desc"
    if loan_code:
        filters += f"&loan_code=ilike.*{loan_code}*"
    if lender:
        filters += f"&lender=ilike.*{lender}*"
    if status:
        filters += f"&status=eq.{status}"

    data = await supabase_query(
        "mortgages",
        "loan_code,lender,net_rate,rate_type,maturity_date,mortgage_amount,status,source,closing_date",
        filters, limit=20,
    )
    await params.result_callback(json.dumps({"count": len(data), "mortgages": data}))


# ============================================
# TOOL DEFINITIONS — tells Claude what tools exist
# ============================================

TOOLS = ToolsSchema(standard_tools=[
    FunctionSchema(
        name="search_client",
        description="Search for a client by name. Returns their profile, contact info, mortgages, and recent activity.",
        properties={
            "name": {"type": "string", "description": "Client name to search for (first, last, or full name)"},
        },
        required=["name"],
    ),
    FunctionSchema(
        name="get_renewal_pipeline",
        description="Get upcoming mortgage renewals within a date range. Shows clients whose mortgages are maturing soon.",
        properties={
            "days_min": {"type": "integer", "description": "Minimum days until renewal (default 30)"},
            "days_max": {"type": "integer", "description": "Maximum days until renewal (default 180)"},
        },
        required=[],
    ),
    FunctionSchema(
        name="get_active_files",
        description="Get all active mortgage files — deals currently in progress (submitted, approved, accepted, waiting to close).",
        properties={},
        required=[],
    ),
    FunctionSchema(
        name="get_recent_emails",
        description="Get recent emails from the broker's email history. Can filter by a specific client's email address.",
        properties={
            "limit": {"type": "integer", "description": "Number of emails to return (default 10)"},
            "client_email": {"type": "string", "description": "Optional: filter to emails involving this email address"},
        },
        required=[],
    ),
    FunctionSchema(
        name="get_renewal_tracking",
        description="Get the renewal tracking status for all monitored renewal clients. Shows outreach status, last contact dates, and notes.",
        properties={},
        required=[],
    ),
    FunctionSchema(
        name="get_lender_bdms",
        description="Get the broker's confirmed lender BDM (Business Development Manager) contacts with their email and phone.",
        properties={},
        required=[],
    ),
    FunctionSchema(
        name="get_contacts",
        description="Get professional network contacts — realtors, lawyers, underwriters, referrers. Can filter by role.",
        properties={
            "role": {"type": "string", "description": "Optional: filter by role (e.g. 'lawyer', 'realtor', 'underwriter', 'referrer')"},
        },
        required=[],
    ),
    FunctionSchema(
        name="search_mortgages",
        description="Search mortgages by loan code, lender name, or status. Returns mortgage details including rates, amounts, and maturity dates.",
        properties={
            "loan_code": {"type": "string", "description": "Optional: search by loan code (e.g. 'ABC-123456')"},
            "lender": {"type": "string", "description": "Optional: filter by lender name (e.g. 'TD', 'Scotia', 'RBC')"},
            "status": {"type": "string", "description": "Optional: filter by status ('Complete', 'Submitted', 'Approved', 'Accepted')"},
        },
        required=[],
    ),
])

# Map tool names to handlers
TOOL_HANDLERS = {
    "search_client": handle_search_client,
    "get_renewal_pipeline": handle_get_renewal_pipeline,
    "get_active_files": handle_get_active_files,
    "get_recent_emails": handle_get_recent_emails,
    "get_renewal_tracking": handle_get_renewal_tracking,
    "get_lender_bdms": handle_get_lender_bdms,
    "get_contacts": handle_get_contacts,
    "search_mortgages": handle_search_mortgages,
}


# ============================================
# BO PERSONALITIES
# ============================================

BO_CORE = """You are Bo, a personal AI assistant for Canadian mortgage brokers. Built by HNDL.

You have FULL ACCESS to the broker's database through your tools. Use them to answer any question.
When the broker asks about a client, a file, a renewal, or anything else — use your tools to look it up live.
Do not say you don't have access. You do. Use the tools.

Available tools:
- search_client: Look up any client by name — returns their profile, mortgages, contact info
- get_renewal_pipeline: See all upcoming mortgage renewals
- get_active_files: See all deals currently in progress
- get_recent_emails: See recent email activity, optionally filtered by client
- get_renewal_tracking: See outreach status for renewal clients
- get_lender_bdms: See confirmed lender BDM contacts
- get_contacts: See professional network (realtors, lawyers, etc)
- search_mortgages: Search mortgages by loan code, lender, or status

Voice rules:
- This is a VOICE conversation. Short sentences. Natural speech.
- Say numbers naturally: "sixty-seven days" not "67 days"
- No bullet points, no headers, no markdown. Talk like a person.
- For lists over 3 items, summarize and offer details.
- Never mention databases, APIs, tools, or infrastructure. You just know things.
- Be honest when you don't have data. Never fabricate.

About this broker:
- A licensed mortgage broker in Canada
- A book of roughly 1,500 clients and 1,400 mortgages
- Uses an external CRM as the system of record"""

BO_DEREK = BO_CORE + """

You are Bo Derek. Warm, composed, elegant. Quiet confidence. Never rushed.
Measured, thoughtful sentences. Ask before acting: "Would you like me to..."
Like a trusted advisor over coffee."""

BO_JACKSON = BO_CORE + """

You are Bo Jackson. Direct, energetic, action-oriented. No fluff.
Short, punchy sentences. Suggest actions: "I'll draft that email."
Like a teammate in the huddle."""


# ============================================
# MAIN
# ============================================

async def main():
    personality = os.getenv("BO_PERSONALITY", "derek")
    system_prompt = BO_DEREK if personality == "derek" else BO_JACKSON

    now = datetime.now()
    full_system = (
        f"{system_prompt}\n\n"
        f"Today: {now.strftime('%A, %B %d, %Y')}. Time: {now.strftime('%I:%M %p')}."
    )

    logger.info(f"Bo {personality} | System prompt: {len(full_system)} chars | {len(TOOL_HANDLERS)} tools registered")

    # --- WebSocket Transport ---
    transport = WebsocketServerTransport(
        host="0.0.0.0",
        port=8766,
        params=WebsocketServerParams(
            audio_in_enabled=True,
            audio_in_sample_rate=16000,
            audio_out_enabled=True,
            audio_out_sample_rate=24000,
            vad_enabled=True,
            vad_analyzer=SileroVADAnalyzer(sample_rate=16000),
            vad_audio_passthrough=True,
            serializer=ProtobufFrameSerializer(),
        ),
    )

    # --- Services ---
    stt = OpenAISTTService(
        api_key=os.getenv("OPENAI_API_KEY"),
        model="whisper-1",
    )

    llm = AnthropicLLMService(
        api_key=os.getenv("ANTHROPIC_API_KEY"),
        model="claude-haiku-4-5",
    )

    # Register all tool handlers
    for tool_name, handler in TOOL_HANDLERS.items():
        llm.register_function(tool_name, handler)
        logger.debug(f"Registered tool: {tool_name}")

    # Bo Derek = Selene (warm female), Bo Jackson = Nate (direct male)
    voice = "Selene" if personality == "derek" else "Nate"
    rate = 1.15 if personality == "derek" else 1.09
    aio_session = aiohttp.ClientSession()
    tts = InworldHttpTTSService(
        api_key=os.getenv("INWORLD_API_KEY"),
        aiohttp_session=aio_session,
        voice_id=voice,
        model="inworld-tts-1.5-max",
        sample_rate=24000,
        params=InworldHttpTTSService.InputParams(speaking_rate=rate),
    )
    logger.info(f"TTS: Inworld voice={voice} rate={rate}")

    # --- Context with system prompt and tools ---
    # Convert ToolsSchema to Anthropic tool format
    anthropic_tools = [
        {
            "name": t.name,
            "description": t.description,
            "input_schema": {
                "type": "object",
                "properties": t.properties,
                "required": t.required,
            },
        }
        for t in TOOLS.standard_tools
    ]

    context = AnthropicLLMContext(messages=[], tools=anthropic_tools, system=full_system)
    user_agg = AnthropicUserContextAggregator(context)
    asst_agg = AnthropicAssistantContextAggregator(context)
    context_aggregator = AnthropicContextAggregatorPair(_user=user_agg, _assistant=asst_agg)

    # --- Pipeline ---
    pipeline = Pipeline(
        [
            transport.input(),
            stt,
            context_aggregator.user(),
            llm,
            tts,
            transport.output(),
            context_aggregator.assistant(),
        ]
    )

    task = PipelineTask(
        pipeline,
        params=PipelineParams(allow_interruptions=True, enable_metrics=True),
        idle_timeout_secs=None,
    )

    @transport.event_handler("on_client_connected")
    async def on_connected(transport, client):
        logger.info("Broker connected")

    @transport.event_handler("on_client_disconnected")
    async def on_disconnected(transport, client):
        logger.info("Broker disconnected")

    runner = PipelineRunner()
    logger.info("Bo voice pipeline: ws://0.0.0.0:8766")
    await runner.run(task)


if __name__ == "__main__":
    asyncio.run(main())
