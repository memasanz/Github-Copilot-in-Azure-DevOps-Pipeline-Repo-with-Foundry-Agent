"""
NOTE: This file is NOT used by the Azure DevOps pipeline. It is included
only as a standalone sample showing how to call the GitHub Copilot Python
SDK against an Azure AI Foundry endpoint.

Use the GitHub Copilot Python SDK with an Azure AI Foundry API key.

Prereqs:
    pip install github-copilot-sdk

Env vars:
    FOUNDRY_API_KEY      - your Azure AI Foundry / Azure OpenAI key
    FOUNDRY_ENDPOINT     - resource host, e.g. https://my-resource.openai.azure.com
                           (Azure OpenAI) or https://my-resource.services.ai.azure.com
                           (Foundry AI Services)
    FOUNDRY_MODEL        - deployment name, e.g. "gpt-4o" or "gpt-5"
    FOUNDRY_API_VERSION  - optional, defaults to 2024-10-21

Notes:
  * For *.openai.azure.com endpoints, use provider type "azure".
  * For Foundry AI Services endpoints exposing the OpenAI-compatible /models
    route (https://<resource>.services.ai.azure.com/models), use type "openai"
    and point base_url at that /models URL.
  * base_url is just the host for Azure type — do NOT append /openai/v1.
"""

import asyncio
import os

from dotenv import load_dotenv

load_dotenv(override=True)  # load .env file if present, override existing env vars

from copilot import CopilotClient
from copilot.generated.session_events import (
    AssistantMessageData,
    SessionErrorData,
    SessionIdleData,
)
from copilot.session import PermissionHandler


def build_provider() -> dict:
    endpoint = os.environ["FOUNDRY_ENDPOINT"].rstrip("/")
    api_key = os.environ["FOUNDRY_API_KEY"]
    api_version = os.environ.get("FOUNDRY_API_VERSION", "2024-10-21")

    if ".openai.azure.com" in endpoint:
        # Azure OpenAI resource
        return {
            "type": "azure",
            "base_url": endpoint,
            "api_key": api_key,
            "azure": {"api_version": api_version},
        }

    # Azure AI Foundry (AI Services) OpenAI-compatible route
    if not endpoint.endswith("/models"):
        endpoint = f"{endpoint}/models"
    return {
        "type": "openai",
        "base_url": endpoint,
        "api_key": api_key,
    }


async def ask(prompt: str) -> str:
    model = os.environ.get("FOUNDRY_MODEL", "gpt-4o")
    provider = build_provider()

    async with CopilotClient() as client:
        async with await client.create_session(
            on_permission_request=PermissionHandler.approve_all,
            model=model,
            provider=provider,
        ) as session:
            done = asyncio.Event()
            final: list[str] = []

            def on_event(event):
                data = event.data
                if isinstance(data, AssistantMessageData):
                    final.append(data.content)
                    print(data.content, flush=True)
                elif isinstance(data, SessionErrorData):
                    print(f"[ERROR] {data}", flush=True)
                elif isinstance(data, SessionIdleData):
                    done.set()

            session.on(on_event)
            await session.send(prompt)
            await done.wait()
            return "".join(final)


if __name__ == "__main__":
    asyncio.run(ask("In one sentence, what is the GitHub Copilot SDK?"))
