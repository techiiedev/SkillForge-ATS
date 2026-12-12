import asyncio
import logging
from typing import List
from google.genai import types
from google.genai.errors import APIError
from google.adk.agents.base_agent import BaseAgent
from google.adk.agents.llm_agent import Agent
from google.adk.runners import Runner

logger = logging.getLogger("skillforge.resilience")

# Ordered from highest capability to fastest/highest-quota fallback
FALLBACK_MODEL_CHAIN: List[str] = [
    "gemini-3.5-flash",
    "gemini-2.5-flash",
    "gemini-2.5-flash-lite",
]


def set_agent_tree_model(agent: BaseAgent, model_name: str) -> None:
    """Recursively updates the model across root, sequential, parallel, and loop sub-agents."""
    if isinstance(agent, Agent):
        agent.model = model_name
    if hasattr(agent, "sub_agents") and agent.sub_agents:
        for sub in agent.sub_agents:
            set_agent_tree_model(sub, model_name)
    # Also update any AgentTool-wrapped workers if attached
    if isinstance(agent, Agent) and agent.tools:
        for tool in agent.tools:
            if hasattr(tool, "agent") and isinstance(tool.agent, BaseAgent):
                set_agent_tree_model(tool.agent, model_name)


async def run_with_model_fallback(
    runner: Runner,
    root_agent: BaseAgent,
    user_id: str,
    session_id: str,
    prompt_text: str,
    models: List[str] = FALLBACK_MODEL_CHAIN,
) -> dict:
    """
    Executes an ADK turn with automatic model fallback and exponential backoff.
    If model #1 hits 429/503/quota limits, seamlessly switches to model #2, etc.
    """
    content = types.Content(role="user", parts=[types.Part(text=prompt_text)])
    last_error = None

    for idx, model_name in enumerate(models):
        try:
            set_agent_tree_model(root_agent, model_name)
            logger.info(f"[Session {session_id}] Attempting execution with model: {model_name}")

            final_reply = ""
            async for event in runner.run_async(
                user_id=user_id,
                session_id=session_id,
                new_message=content,
            ):
                if event.is_final_response() and event.content and event.content.parts:
                    final_reply = "".join(
                        p.text for p in event.content.parts if hasattr(p, "text") and p.text
                    )

            if final_reply.strip():
                return {
                    "reply": final_reply,
                    "model_used": model_name,
                    "fallback_triggered": idx > 0,
                }

        except APIError as api_err:
            last_error = api_err
            status_code = getattr(api_err, "code", None)
            logger.warning(
                f"[Model Fallback] {model_name} failed (status={status_code}): {api_err}. "
                f"Switching to next fallback model..."
            )
            # Brief backoff before switching models
            await asyncio.sleep(0.8 * (idx + 1))
            continue

        except Exception as exc:
            last_error = exc
            logger.warning(
                f"[Model Fallback] Unexpected error on {model_name}: {exc}. Trying next model..."
            )
            await asyncio.sleep(0.8 * (idx + 1))
            continue

    # Graceful degraded fallback response if ALL models in the chain are exhausted
    logger.error(f"All fallback models exhausted for session {session_id}. Last error: {last_error}")
    return {
        "reply": (
            "Our AI optimization engines are currently experiencing peak traffic across all fallback tiers. "
            "Your session data is safely saved—please retry your request in 30 seconds."
        ),
        "model_used": "none (graceful-degradation)",
        "fallback_triggered": True,
    }