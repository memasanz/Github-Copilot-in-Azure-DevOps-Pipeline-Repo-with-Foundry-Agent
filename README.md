# Copilot CLI PR Reviewer (Azure AI Foundry + Azure DevOps)


![Copilot CLI PR Reviewer in action](image/screenshot.jpg)

Use the [GitHub Copilot CLI](https://docs.github.com/copilot/how-tos/copilot-cli)
in **BYOK mode** with your own [Azure AI Foundry](https://ai.azure.com/) model
to automatically review pull requests in **Azure Repos Git** and post the
review as a PR comment — driven entirely by a single pipeline YAML file, no
Python glue required.

## What's in here

| File | Purpose |
|------|---------|
| `azure-pipelines.yml` | Self-contained Azure DevOps pipeline: installs Copilot CLI, runs it against the PR diff in BYOK mode, posts the review back as a PR comment. |
| `foundry_copilot.py` | Optional local smoke test (**not used by the pipeline**): asks the Copilot Python SDK a question using a Foundry API key, so you can verify your endpoint/key/deployment before wiring up the pipeline. |
| `requirements.txt` | Dependencies for the local smoke test only (`github-copilot-sdk`, `python-dotenv`). The pipeline itself does not use Python. |
| `.env.example` | Template for local configuration. |

## Why this is useful

Code reviews are the highest-leverage place to catch bugs early, but they also
have a cost: humans don't always have time to look carefully at every PR.
This project gives you an automated "first-pass reviewer" that runs on every
pull request, so your team can focus its human attention on the comments that
matter.

What makes this setup specifically valuable:

- **Use your own model.** The GitHub Copilot CLI normally calls GitHub's model
  routing. By setting the `COPILOT_PROVIDER_*` env vars (BYOK mode), we point
  it at any OpenAI-compatible endpoint — in this case **Azure AI Foundry**.
  Your code, diffs, and prompts stay inside your Azure tenant; you control
  the model (e.g. `gpt-4o`, `gpt-5.x`, a Claude deployment, or a fine-tuned
  model) and the cost. No GitHub Copilot subscription required for the
  pipeline.
- **One file, no glue code.** The whole reviewer lives in
  `azure-pipelines.yml` — install the CLI, compute the diff, run
  `copilot -p` non-interactively, `curl` the result back to the PR. No
  Python script to maintain.
- **Runs natively in Azure DevOps.** No webhook server, no external service.
  A Build Validation policy fires the pipeline on every PR; the pipeline
  posts back to the PR via the built-in `System.AccessToken`.
- **Cheap to operate.** Diff-only reviews are short; the `max_chars=60000`
  truncation in the YAML caps worst-case token usage. Most PRs review in
  well under a dollar.

Good use cases:

- Catching obvious bugs / regressions before a human reviewer reads the PR.
- Enforcing repo-specific rules (style, security checklists, "did you add
  tests?") by editing the system prompt.
- Bootstrapping reviews in small teams where there's no second pair of eyes.
- Standardizing review *format* across the org (every PR gets the same
  Summary / Findings / Suggestions structure).

Things it is **not**:

- A replacement for human review on important changes.
- A merge gate by default — the pipeline posts a comment but doesn't approve
  or reject. (You can make it required via the branch policy if you want.)
- A linter. Use a real linter for style; use this for *semantic* review.

## How the pipeline works

Everything lives in `azure-pipelines.yml`. The relevant steps are:

1. **Install the Copilot CLI.** A Node.js 20 runtime is set up and
   `npm install -g @github/copilot` installs the CLI on the agent.
2. **Compute the diff.** A bash step runs
   `git fetch origin <target>` → `git merge-base` → `git diff` and writes the
   result to `pr.diff`. Only the *changes in this PR* are sent, and the diff
   is truncated at 60,000 chars to keep token usage predictable.
3. **Build the prompt.** The reviewer system prompt and the diff are
   concatenated into `prompt.md` — a single user message the CLI can consume.
4. **Configure BYOK and invoke the CLI.** Based on the shape of
   `FOUNDRY_ENDPOINT`, the step exports the right `COPILOT_PROVIDER_*`
   variables (see table below), then runs:
   ```bash
   copilot -p "$(cat prompt.md)" \
     --allow-all-tools \
     --deny-tool='shell' \
     --deny-tool='write' \
     --no-ask-user -s > review.md
   ```
   - `-p` puts the CLI in non-interactive prompt mode (exits when done).
   - `--allow-all-tools` skips per-tool approval prompts (safe on an
     ephemeral hosted agent).
   - `--deny-tool='shell'` / `--deny-tool='write'` shrink the
     prompt-injection blast radius: the diff is already inlined, so the
     agent has no reason to spawn shells or mutate the repo.
   - `--no-ask-user` disables the CLI's `ask_user` tool so it can't block
     waiting on a human.
   - `-s` (silent) prints only the final assistant response — perfect for
     piping into a file.

   BYOK endpoint detection mirrors what the old Python helper did:

   | Endpoint host | `COPILOT_PROVIDER_TYPE` | `COPILOT_PROVIDER_BASE_URL` |
   |---------------|-------------------------|------------------------------|
   | `*.openai.azure.com` | `azure` (uses `COPILOT_PROVIDER_AZURE_API_VERSION`) | the endpoint host as-is |
   | `*.services.ai.azure.com` | `openai` | endpoint + `/models` (Foundry's OpenAI-compatible route) |

5. **Post the comment.** A second bash step uses `jq` to JSON-escape the
   markdown, then `curl`s a `POST /pullRequests/{id}/threads` to the Azure
   DevOps REST API authenticated with `SYSTEM_ACCESSTOKEN` (the Build
   Service identity).

Other pipeline details worth knowing:
- `trigger: none` + `pr: none` — pushes don't run anything. The pipeline is
  driven entirely by a **Build Validation branch policy** (set up once in
  Azure DevOps), which is the supported way to do PR triggers in Azure
  Repos Git.
- `fetchDepth: 0` + `persistCredentials: true` — required so the diff step
  can see the target branch.
- `variables: - group: foundry-copilot` — pulls `FOUNDRY_API_KEY` etc. from
  a variable group in **Pipelines → Library** (kept out of source).
- `condition: eq(variables['Build.Reason'], 'PullRequest')` on the review
  and post steps — lets you manually run the pipeline for smoke-testing
  without burning tokens or posting a comment.
- `env:` block — Azure DevOps secret variables are **not** auto-exposed to
  scripts; they have to be mapped in explicitly. This is also where
  `System.AccessToken` is plumbed through so the REST call can authenticate.

### `foundry_copilot.py` — optional local smoke test
A small Python script that calls the same Foundry endpoint via the GitHub
Copilot Python SDK. Use it locally (`python foundry_copilot.py`) to verify
your key + endpoint + deployment name line up *before* committing the
pipeline. It is **not** used by the pipeline itself.

### Customizing for your team
- **Different review style:** edit the heredoc that writes `prompt.md` in
  `azure-pipelines.yml` (under "Review PR with Copilot CLI + Foundry").
- **Different model:** change `FOUNDRY_MODEL` in the variable group — no
  YAML change needed.
- **Different output (inline comments, PR status check, auto-fix PR):** the
  CLI exposes a tool-calling agent; you can either expand the prompt to ask
  for a specific machine-readable format and parse it in bash, or register
  an MCP server via `--additional-mcp-config` and let the agent call it.

## Prerequisites

- An **Azure AI Foundry** (or Azure OpenAI) resource with a model deployment.
- An **Azure DevOps** project with the code hosted in **Azure Repos Git**.
- Permissions in Azure DevOps to:
  - Create pipelines.
  - Edit branch policies.
  - Manage variable groups in the Library.
- (Optional, for the local smoke test only) **Python 3.10+** and `pip`. The
  pipeline itself only needs Node.js, which it installs.

---

## 1. Local setup (optional — verify your Foundry credentials work)

This step is **only** needed if you want to confirm your endpoint, key, and
deployment name are correct before pushing the pipeline. The pipeline itself
does not need Python.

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
3. When the **"Review PR with Copilot CLI + Foundry"** step finishes (~30–90s
   depending on the model), refresh the PR.

### 7f. Confirm the comment

A new top-level thread appears on the PR, titled:

> **### 🤖 Copilot CLI Review (via Azure AI Foundry)**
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
- Edit the reviewer prompt heredoc in `azure-pipelines.yml` to tune the
  review style; commit and push to test the new prompt.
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
azure-pipelines.yml
  1. npm install -g @github/copilot
  2. git fetch origin <target>; git diff <merge-base>..HEAD > pr.diff
  3. export COPILOT_PROVIDER_* (BYOK → Azure Foundry)
  4. copilot -p "$(cat prompt.md)" --allow-all-tools \
            --deny-tool=shell --deny-tool=write \
            --no-ask-user -s > review.md
  5. curl POST /pullRequests/{id}/threads  with SYSTEM_ACCESSTOKEN
```

Only the LLM calls go to your Foundry endpoint. GitHub Copilot's backend is
not contacted at all when BYOK is configured.

---

## Customizing the review

Edit the heredoc that writes `prompt.md` in `azure-pipelines.yml` (inside the
"Review PR with Copilot CLI + Foundry" step). You can change the sections,
ask for specific checks (security, performance, test coverage), require a
verdict line, etc.

To limit how much diff is sent, change the `max_chars=60000` line in the
same step.

---

## Troubleshooting

| Symptom | Likely cause |
|---------|--------------|
| CLI exits with HTTP 401 from the provider | Wrong `FOUNDRY_API_KEY`, wrong endpoint host, or wrong deployment name. Verify in the Azure portal under **Keys and Endpoint**. Run `python foundry_copilot.py` locally to confirm the same key/endpoint work. |
| `copilot: command not found` | The install step failed or Node isn't on PATH. Verify the `UseNode@1` and `npm install -g @github/copilot` steps ran. |
| Pipeline runs but no PR comment appears | Build Service is missing **Contribute to pull requests** permission (step 5), or `SYSTEM_ACCESSTOKEN` isn't mapped into `env:` (it is in the YAML — don't remove it). |
| `git diff` is empty in the pipeline | `fetchDepth: 0` isn't set on the `checkout` step — verify `azure-pipelines.yml` is unchanged. |
| Pipeline doesn't trigger on PR | Build Validation policy isn't attached to the target branch (step 6), or the policy is paused. |
| `pr:` trigger ignored | Expected — Azure Repos Git ignores the YAML `pr:` trigger. The branch policy is what fires PR builds. |
| CLI tries to log in to GitHub | `COPILOT_PROVIDER_BASE_URL` isn't set in the step's environment — BYOK mode didn't activate. Check the `export COPILOT_PROVIDER_*` block. |

---

## Security notes

- `FOUNDRY_API_KEY` must be marked **secret** in the variable group.
- The variable group should be authorized only for pipelines that need it.
- Treat any key that's ever been pasted into chat/logs as compromised —
  regenerate it from the Azure portal.
- Consider switching to **Workload Identity Federation** + Entra ID auth for
  Foundry instead of an API key for production use.
