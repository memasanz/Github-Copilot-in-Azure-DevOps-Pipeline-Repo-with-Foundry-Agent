"""
PR reviewer: runs in an Azure DevOps PR pipeline, asks the GitHub Copilot SDK
(backed by Azure AI Foundry) to review the diff, and posts the review as a
PR comment via the Azure DevOps REST API.

Required env in Azure DevOps:
  Pipeline secrets / variable group:
    FOUNDRY_API_KEY, FOUNDRY_ENDPOINT, FOUNDRY_MODEL, [FOUNDRY_API_VERSION]
  Pipeline-provided (already present in PR builds):
    SYSTEM_COLLECTIONURI, SYSTEM_TEAMPROJECT, BUILD_REPOSITORY_ID,
    SYSTEM_PULLREQUEST_PULLREQUESTID, SYSTEM_PULLREQUEST_TARGETBRANCH,
    SYSTEM_ACCESSTOKEN  (must be mapped explicitly into env: in YAML)

Locally: run with a `.env` file; the script will print the review and skip
posting if SYSTEM_PULLREQUEST_PULLREQUESTID isn't set.
"""

import asyncio
import base64
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request

from dotenv import load_dotenv

load_dotenv()

from copilot import CopilotClient
from copilot.generated.session_events import (
    AssistantMessageData,
    SessionErrorData,
    SessionIdleData,
)
from copilot.session import PermissionHandler

from foundry_copilot import build_provider

MAX_DIFF_CHARS = 60_000

REVIEWER_PROMPT = """You are a senior software engineer performing a code review.
Review the pull-request diff below. Be concise, actionable, and skip nitpicks.

Respond in Markdown with these sections:
## Summary
One short paragraph describing what the PR does.
## Findings
A bulleted list of concrete issues (bugs, security, perf, correctness).
Cite file + line where possible. If none, write "No blocking issues found."
## Suggestions
Optional improvements (style/clarity/tests). Keep brief.

Diff:
```diff
{diff}
```
"""


def get_diff() -> str:
    target_ref = os.environ.get("SYSTEM_PULLREQUEST_TARGETBRANCH", "refs/heads/main")
    target = target_ref.replace("refs/heads/", "")
    try:
        subprocess.run(["git", "fetch", "--no-tags", "origin", target], check=True)
        merge_base = subprocess.run(
            ["git", "merge-base", f"origin/{target}", "HEAD"],
            check=True, capture_output=True, text=True,
        ).stdout.strip()
        diff = subprocess.run(
            ["git", "diff", f"{merge_base}..HEAD"],
            check=True, capture_output=True, text=True,
        ).stdout
    except subprocess.CalledProcessError as e:
        print(f"git failed: {e.stderr}", file=sys.stderr)
        raise
    if len(diff) > MAX_DIFF_CHARS:
        diff = diff[:MAX_DIFF_CHARS] + "\n...[diff truncated]..."
    return diff


async def review(diff: str) -> str:
    model = os.environ.get("FOUNDRY_MODEL", "gpt-4o")
    provider = build_provider()

    async with CopilotClient() as client:
        async with await client.create_session(
            on_permission_request=PermissionHandler.approve_all,
            model=model,
            provider=provider,
        ) as session:
            done = asyncio.Event()
            chunks: list[str] = []
            error: list[str] = []

            def on_event(event):
                data = event.data
                if isinstance(data, AssistantMessageData):
                    chunks.append(data.content)
                elif isinstance(data, SessionErrorData):
                    error.append(f"{data.error_type}: {data.message}")
                    done.set()
                elif isinstance(data, SessionIdleData):
                    done.set()

            session.on(on_event)
            await session.send(REVIEWER_PROMPT.format(diff=diff))
            await done.wait()
            if error and not chunks:
                raise RuntimeError(f"Copilot session error: {error[0]}")
            return "\n".join(chunks).strip()


def post_pr_comment(content: str) -> None:
    org_url = os.environ["SYSTEM_COLLECTIONURI"].rstrip("/")
    project = os.environ["SYSTEM_TEAMPROJECT"]
    repo_id = os.environ["BUILD_REPOSITORY_ID"]
    pr_id = os.environ["SYSTEM_PULLREQUEST_PULLREQUESTID"]
    token = os.environ["SYSTEM_ACCESSTOKEN"]

    url = (
        f"{org_url}/{project}/_apis/git/repositories/{repo_id}"
        f"/pullRequests/{pr_id}/threads?api-version=7.1-preview.1"
    )
    body = json.dumps({
        "comments": [{"parentCommentId": 0, "content": content, "commentType": 1}],
        "status": 1,
    }).encode("utf-8")
    auth = base64.b64encode(f":{token}".encode()).decode()
    req = urllib.request.Request(
        url,
        data=body,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Basic {auth}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req) as resp:
            print(f"Posted PR comment (HTTP {resp.status})")
    except urllib.error.HTTPError as e:
        print(f"Failed to post PR comment: HTTP {e.code} {e.read().decode()}", file=sys.stderr)
        raise


async def main() -> int:
    diff = get_diff()
    if not diff.strip():
        print("No diff to review.")
        return 0

    review_md = await review(diff)
    print("===== Review =====\n" + review_md + "\n==================")

    if os.environ.get("SYSTEM_PULLREQUEST_PULLREQUESTID"):
        body = f"### 🤖 Copilot SDK Review (via Azure AI Foundry)\n\n{review_md}"
        post_pr_comment(body)
    else:
        print("Not in a PR build — skipping comment post.")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
