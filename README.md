# Copilot SDK PR Reviewer (Azure AI Foundry + Azure DevOps)

![Copilot SDK PR Reviewer in action](image/screenshot.jpg)

Use the [GitHub Copilot Python SDK](https://github.com/github/copilot-sdk) with
your own [Azure AI Foundry](https://ai.azure.com/) model to automatically
review pull requests in **Azure Repos Git** and post the review as a PR
comment.

## What's in here

| File | Purpose |
|------|---------|
| `foundry_copilot.py` | Minimal demo: ask the Copilot SDK a question using a Foundry API key. |
| `pr_review.py` | Pulls the PR diff, sends it to the Copilot SDK for review, posts the result as a PR comment. |
| `azure-pipelines.yml` | Azure DevOps pipeline that runs `pr_review.py` on every PR. |
| `requirements.txt` | Python dependencies (`github-copilot-sdk`, `python-dotenv`). |
| `.env.example` | Template for local configuration. |

## Prerequisites

- **Python 3.10+** (the SDK uses modern type syntax; 3.9 will not work).
- An **Azure AI Foundry** (or Azure OpenAI) resource with a model deployment.
- An **Azure DevOps** project with the code hosted in **Azure Repos Git**.
- Permissions in Azure DevOps to:
  - Create pipelines.
  - Edit branch policies.
  - Manage variable groups in the Library.

---

## 1. Local setup (verify it works against Foundry)

```powershell
# from the repo root
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

Copy-Item .env.example .env
# Open .env and fill in your real values:
#   FOUNDRY_API_KEY      = <key from Azure portal>
#   FOUNDRY_ENDPOINT     = https://<resource>.services.ai.azure.com
#                          (or https://<resource>.openai.azure.com)
#   FOUNDRY_MODEL        = <deployment name, e.g. gpt-4o>
#   FOUNDRY_API_VERSION  = 2024-10-21       # only matters for Azure OpenAI

python foundry_copilot.py
```

If you see the model's answer printed, you're good. A `401` means the key,
endpoint, or deployment name in `.env` is wrong.

> **Never commit `.env`** — it's in `.gitignore`.

---

## 2. Push the code to Azure Repos

If the repo isn't already in Azure DevOps, create it and push:

```powershell
git init
git add .
git commit -m "Initial commit: Copilot SDK PR reviewer"
git remote add origin https://dev.azure.com/<org>/<project>/_git/<repo>
git push -u origin main
```

---

## 3. Create the variable group for Foundry secrets

1. In Azure DevOps: **Pipelines → Library → + Variable group**.
2. Name it exactly **`foundry-copilot`** (this name is referenced in
   `azure-pipelines.yml`).
3. Add these variables:

   | Name | Value | Secret? |
   |------|-------|---------|
   | `FOUNDRY_API_KEY` | your Foundry key | 🔒 yes |
   | `FOUNDRY_ENDPOINT` | `https://<resource>.services.ai.azure.com` | no |
   | `FOUNDRY_MODEL` | deployment name (e.g. `gpt-4o`) | no |
   | `FOUNDRY_API_VERSION` | `2024-10-21` | no |

4. Click **Save**.

---

## 4. Create the pipeline

1. **Pipelines → New pipeline**.
2. Select **Azure Repos Git** → pick your repo.
3. Choose **Existing Azure Pipelines YAML file** → path **`/azure-pipelines.yml`**.
4. Click the dropdown next to **Run** → **Save** (do not run yet).
5. Open the pipeline → **Edit** → click into the **`foundry-copilot`** variable
   group reference once, when prompted **Authorize** to grant the pipeline
   access to the variable group.

---

## 5. Grant the build service permission to comment on PRs

The pipeline posts the review using the built-in `System.AccessToken`. That
token runs as the **Build Service** identity, which needs write access on the
repo.

1. **Project Settings → Repos → Repositories →** your repo → **Security** tab.
2. Find the identity **`<Project Name> Build Service (<org>)`**
   (and also **`Project Collection Build Service (<org>)`** if present).
3. Set the following to **Allow**:
   - **Contribute to pull requests**
   - **Read** (usually already allowed)
4. Save.

Without this, the pipeline will run but get **HTTP 403** when posting the
comment.

---

## 6. Add the Build Validation branch policy

This is what makes the pipeline run on every PR.

1. **Repos → Branches**.
2. Find your target branch (e.g. `main`). Click the **⋯** menu → **Branch policies**.
3. Scroll to **Build Validation** → click **+**.
4. Configure:
   - **Build pipeline:** the pipeline you created in step 4.
   - **Path filter:** *(leave blank)*
   - **Trigger:** **Automatic**
   - **Policy requirement:** **Required** (blocks merge until it runs) or
     **Optional** (runs but doesn't block).
   - **Build expiration:** *Immediately when the branch is updated*.
   - **Display name:** e.g. `Copilot PR Review`.
5. **Save**.

> If you don't see Branch policies, you lack **Edit policies** permission on
> that branch.

---

## 7. Try it out

Below is the full happy-path from a fresh clone to seeing the review comment.

### 7a. Clone the repo locally (if you haven't)

```powershell
git clone https://dev.azure.com/<org>/<project>/_git/<repo>
cd <repo>
```

### 7b. Create a feature branch and make a small change

```powershell
git checkout -b feature/test-copilot-reviewer

# make any change so there's something to review
Add-Content -Path README.md -Value "`n<!-- test change for Copilot reviewer -->"

git add README.md
git commit -m "Test: trigger Copilot PR reviewer"
```

### 7c. Push the branch

```powershell
git push -u origin feature/test-copilot-reviewer
```

The CLI output includes a "Create a pull request" URL — Ctrl+click it, or
follow step 7d.

### 7d. Open the Pull Request

**Option A — Web UI**

1. Open Azure DevOps → **Repos → Pull requests → New pull request**.
2. **Source:** `feature/test-copilot-reviewer` → **Target:** `main`.
3. Title/description: anything. Click **Create**.

**Option B — Azure CLI** (requires `az login` and `az extension add --name azure-devops`)

```powershell
az repos pr create `
  --repository <repo> `
  --source-branch feature/test-copilot-reviewer `
  --target-branch main `
  --title "Test: trigger Copilot PR reviewer" `
  --description "Smoke test for the Copilot SDK reviewer." `
  --org https://dev.azure.com/<org> `
  --project <project> `
  --open
```

### 7e. Watch the pipeline run

1. On the PR page, the **Checks / Status** section shows
   `Copilot PR Review` queued, then running.
2. Click it to see live logs from the pipeline.
3. When the **"Review PR with Copilot SDK + Foundry"** step finishes (~30–90s
   depending on the model), refresh the PR.

### 7f. Confirm the comment

A new top-level thread appears on the PR, titled:

> **🤖 Copilot SDK Review (via Azure AI Foundry)**
>
> ## Summary
> ...
> ## Findings
> ...
> ## Suggestions
> ...

### 7g. Iterate

- Push more commits to the same branch → the policy re-runs the pipeline and
  posts a **new** review comment for each update.
- Edit `REVIEWER_PROMPT` in `pr_review.py` to tune the review style; commit
  and push to test the new prompt.
- When done testing, **Abandon** the PR (don't merge) to keep `main` clean,
  or delete the branch afterwards.

---

## How it works

```
PR opened/updated
      │
      ▼
Branch policy triggers azure-pipelines.yml
      │
      ▼
pr_review.py
  1. git fetch origin <target>
  2. git diff <merge-base>..HEAD
  3. CopilotClient.create_session(provider = Azure Foundry, model = <deployment>)
  4. session.send( reviewer prompt + diff )
  5. Collect AssistantMessageData → Markdown review
  6. POST /pullRequests/{id}/threads  with SYSTEM_ACCESSTOKEN
```

The Copilot SDK still launches the bundled `copilot` CLI as a JSON-RPC server
under the hood; only the LLM calls go to your Foundry endpoint.

---

## Customizing the review

Edit the `REVIEWER_PROMPT` constant in `pr_review.py`. You can change the
sections, ask for specific checks (security, performance, test coverage),
require a verdict line, etc.

To limit how much diff is sent, change `MAX_DIFF_CHARS` (default 60,000).

---

## Troubleshooting

| Symptom | Likely cause |
|---------|--------------|
| `SessionErrorData ... HTTP 401` | Wrong `FOUNDRY_API_KEY`, wrong endpoint host, or wrong deployment name. Verify in the Azure portal under **Keys and Endpoint**. |
| Pipeline runs but no PR comment appears | Build Service is missing **Contribute to pull requests** permission (step 5), or `SYSTEM_ACCESSTOKEN` isn't mapped into `env:` (it is in the YAML — don't remove it). |
| `unsupported operand type(s) for \|` import error | Your Python is < 3.10. Recreate the venv with `py -3.12 -m venv .venv`. |
| `git diff` is empty in the pipeline | `fetchDepth: 0` isn't set on the `checkout` step — verify `azure-pipelines.yml` is unchanged. |
| Pipeline doesn't trigger on PR | Build Validation policy isn't attached to the target branch (step 6), or the policy is paused. |
| `pr:` trigger ignored | Expected — Azure Repos Git ignores the YAML `pr:` trigger. The branch policy is what fires PR builds. |

---

## Security notes

- `FOUNDRY_API_KEY` must be marked **secret** in the variable group.
- The variable group should be authorized only for pipelines that need it.
- Treat any key that's ever been pasted into chat/logs as compromised —
  regenerate it from the Azure portal.
- Consider switching to **Workload Identity Federation** + Entra ID auth for
  Foundry instead of an API key for production use.

<!-- test change for Copilot reviewer -->
