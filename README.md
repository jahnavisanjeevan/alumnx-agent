# Alumnx AI Labs Assistant

A WhatsApp-style web agent for the Alumnx AI FDE Talent Hunt.

**Live app:** https://alumnx-agent-0039.onrender.com (free hosting: the first visit can take about a minute)

## Features
- Answers from the Alumnx Knowledge Base, shows the source sections, and says when it does not know
- Saved chat history
- Resume upload (PDF or .docx), job search through Alumnx Jobs MCP, and its own ranking with matched skills, missing skills and a reason
- Tokens and estimated cost for each stage, reply and conversation
- Happy / Neutral / Not happy feedback, with AI-evaluated sentiment when none is given
- Admin dashboard at `/dashboard` with question types, sentiment, usage, knowledge gaps and missing skills

## How it works
1. The Knowledge Base is split by its headings.
2. A routing call picks up to 3 sections and labels the question type and sentiment.
3. The answer call receives only those sections and recent chat.
4. For jobs, the MCP search results are re-ranked by the model. Only links returned by the portal are shown.

## Choices
- **Gemini 3.1 Flash-Lite:** low cost, and enough for short, well-defined tasks.
- **No vector database:** the Knowledge Base is small, so section titles are enough.
- **Flask and Render instead of the planned Next.js and Vercel:** one Python codebase was quicker to build and test in the time available.
- **Supabase Postgres:** history survives server restarts.

## Security and privacy
- Keys, the MCP link and the database URL are environment variables.
- The agent only calls the two job search tools, never `post_job`.
- Resume files are not saved. The first line (name), emails, phone numbers and links are removed before the text is sent out. This is basic pattern matching, so test with a made-up resume.
- The dashboard is password protected.

## Run locally
Python 3.11.

```
pip install -r requirements.txt
```

Create `.env`:

```
GEMINI_FDE_TALENT_HUNT_KEY=
ALUMNX_MCP_URL=
ADMIN_PASSWORD=
DATABASE_URL=
```

`DATABASE_URL` is optional; without it a local SQLite file is used.

```
python app.py
```

Open http://127.0.0.1:5050. The dashboard username is `admin`.

`app.py` is the web app, `dashboard.py` the feedback and analytics, `pg.py` the database connection, and `chatbot.py` an early terminal version.

## Limitations
- The app accepts 100 messages a day in total.
- Scanned (image-only) resumes cannot be read.
- Costs are estimates based on $0.25 per million input tokens and $1.50 per million output tokens.

## Changes from the submitted design
- Flask and Render instead of Next.js and Vercel.
- No user login; chats are tied to the browser. The dashboard has a password.
- One messages table, and fewer modules than planned.
- Chunks follow headings, so sizes vary and success stories share one chunk.
- Resume skills are analysed in the same call as job ranking.

Tap a reply to see its source, tokens and cost.

Stage-wise tokens and cost are on the dashboard. Source sections are recorded but hidden in the chat.

## Architecture

```mermaid
flowchart TD
    U[Web chat] --> F[Flask app]
    F -->|question| R[Router: Flash-Lite]
    R -->|search_knowledge_base| K[Up to 3 sections] --> A[Answer: Flash-Lite]
    R -->|search_jobs_by_keyword| J[Alumnx Jobs MCP]
    F -->|resume| J
    J --> N[Re-rank and explain: Flash-Lite]
    A --> D[(Supabase)]
    N --> D
    D --> B[Admin dashboard]
```

## Why these choices
- **Customer problem:** visitors need reliable answers about Alumnx and jobs that fit their resume.
- **Two small calls instead of sending everything:** the router picks only what the answer needs, which lowers cost.
- **No vector database:** the Knowledge Base is small and has clear headings.
- **Own ranking:** portal results are re-ranked, with matched skills, missing skills and a reason.
- **Code:** app.py (chat and jobs), extras.py (tools and retries), dashboard.py (analytics and interface), pg.py (database).
