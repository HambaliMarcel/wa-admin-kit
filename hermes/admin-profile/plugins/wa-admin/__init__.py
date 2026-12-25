"""WhatsApp sales/support admin for one Hermes profile (the "admin profile"). Everything about the business is in
business.yaml and SOUL.md / VOICE.md next to this profile's config.

Every WhatsApp DM that is not an owner is routed to this profile (gateway.profile_routes in the default profile).
This plugin:
  * keeps the profile tool-less: tools are stripped from every LLM request and any tool call is blocked;
  * logs each chat to leads.db (next to this profile's config) - who, when, what was said;
  * has the admin model write the reply from SOUL.md + VOICE.md, then polishes it (emoji, bubbles, artifacts) and
    sends it as 1-3 WhatsApp bubbles with human typing pauses;
  * after a chat pauses, asks a small model to place the lead in the funnel (cold / warm / hot), pull out the useful
    fields and spot abuse; recaps, owner questions and "deal ready" notices go to the owners' WhatsApp;
  * follows up personally after 24 h of silence (and once more for warm/hot), and runs a morning digest + morning
    update for anything the admin promised to check with the owners overnight;
  * reads the booking calendars every 30 minutes, so a taken date is never offered.
WhatsApp messages from here go straight to the local Baileys bridge (bridge_url), the same path the gateway uses.
leads.py in this folder prints the leads from a terminal.
"""
from . import base, bookings, followups, funnel, guard, models, reply, voice
from .followups import start_with_gateway
from .funnel import archive_test_lead
from .guard import dispatch_check, on_pre_gateway_dispatch
from .models import ADMIN_EFFORT, ADMIN_MODEL, on_post_api_request
from .reply import on_llm_request, on_pre_llm_call, on_pre_tool_call, on_transform_llm_output
from .voice import with_voice


def register(ctx) -> None:
    ctx.register_hook("pre_gateway_dispatch", on_pre_gateway_dispatch)
    ctx.register_middleware("llm_request", on_llm_request)
    ctx.register_hook("pre_tool_call", on_pre_tool_call)
    ctx.register_hook("pre_llm_call", on_pre_llm_call)
    ctx.register_hook("transform_llm_output", on_transform_llm_output)
    ctx.register_hook("post_api_request", on_post_api_request)
    start_with_gateway()                  # the calendars are read without waiting for a chat
