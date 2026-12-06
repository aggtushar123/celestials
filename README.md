# Alfred, by team Celestials

Alfred is a to-do list for customer success teams that talks to you and does the work.
It reads Slack, Gmail, Jira, the calendar and each customer's health score, turns what it
finds into ready steps, and waits for a yes before anything is created or sent.

This is our prototype for **Build with Gemini**, problem statement 02:
**Voice-Driven Agentic Workflow Automation**.

- **Demo video (2 min):** https://drive.google.com/file/d/1IU3zf0miq2mRlmZpeoJMS10DL5G6S9aM/view?usp=sharing
- **Working prototype:** https://revenact-web-605430842839.asia-south1.run.app (sign-in required)

## What the prototype does

1. **Talk to it.** A live voice conversation over the Gemini Live API, on the phone and on
   the web. Ask what needs you, cut in mid-sentence, and speak English, Hindi or Hinglish.
2. **It does the work across tools.** Alfred diagnoses why a customer went quiet, creates
   the Jira issue and replies in the Slack thread, as steps of one plan.
3. **Nothing happens until you say "confirm".** Every create or send waits for you.
4. **It works with other agents.** Alfred is registered in Gemini Enterprise as a custom
   agent over the A2A protocol, and during a diagnosis it asks a second agent, a news scout
   with Google Search grounding, over A2A.

The demo video shows two real runs: Jira issues KAN-6 and KAN-7 created by voice, with the
Slack replies sent.

## How it is built

| Part | Technology |
|---|---|
| Voice | Gemini Live API (`gemini-live-2.5-flash-native-audio`) on Vertex AI, with tool calling and barge-in |
| Agents | Alfred's agent card and JSON-RPC endpoint over A2A; a news scout agent over A2A |
| Backend | Django and Django REST Framework, Python 3.13, PostgreSQL |
| Frontend | React 19, TypeScript, Vite, Tailwind CSS |
| Hosting | Cloud Run, Cloud SQL, Vertex AI |

## Repository layout

```
react-ts-app/        Web app
revenact-backend/    API, agents and voice
```

Where to look in the backend:

| Path | What it holds |
|---|---|
| `revenact-backend/services/voice/` | The Gemini Live session and the tools Alfred can call by voice |
| `revenact-backend/services/a2a/` | Alfred's A2A agent card and JSON-RPC endpoint |
| `revenact-backend/services/scout/` | The news scout agent |
| `revenact-backend/services/agents/` | Planning and running multi-step work |
| `revenact-backend/services/connectors/` | Slack, Gmail, Jira and calendar connections |

The phone app lives in a separate repository and is not included here.

## Running it locally

Backend:

```bash
cd revenact-backend
cp .env.example .env
docker compose up --build
```

Frontend:

```bash
cd react-ts-app
cp .env.example .env
npm ci
npm run dev
```

Voice and the agents need a Google Cloud project with Vertex AI enabled, and the Slack,
Gmail and Jira steps need those accounts connected. Each folder has its own README with
the details.

## Tests

```bash
cd revenact-backend && python manage.py test --parallel auto --noinput
cd react-ts-app && npm test
```
