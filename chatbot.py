import math
import os
import re
import sqlite3

from dotenv import load_dotenv
from google import genai
from google.genai import types

load_dotenv(encoding="utf-8-sig")

client = genai.Client(
    api_key=os.environ["GEMINI_FDE_TALENT_HUNT_KEY"],
    http_options={"base_url": "https://fde-talent-hunt-geminikeys.onrender.com"},
)
MODEL = "gemini-3.5-flash-lite"
INPUT_PRICE, OUTPUT_PRICE = 0.30, 2.50  # USD per 1M tokens

# Split the Knowledge Base into overlapping sections of lines
with open("knowledge.txt", encoding="utf-8-sig") as f:
    lines = [line.strip() for line in f if line.strip()]
SECTIONS = ["\n".join(lines[i:i + 30]) for i in range(0, len(lines), 25)]


def words(text):
    return set(re.findall(r"[a-z0-9]+", text.lower()))


SECTION_WORDS = [words(s) for s in SECTIONS]


def select_sections(query, top=6):
    """Pick the sections that share the rarest words with the query."""
    scores = [0.0] * len(SECTIONS)
    for word in words(query):
        found = [i for i, sw in enumerate(SECTION_WORDS) if word in sw]
        for i in found:
            scores[i] += math.log(1 + len(SECTIONS) / len(found))
    best = sorted(range(len(SECTIONS)), key=lambda i: -scores[i])[:top]
    return "\n---\n".join(SECTIONS[i] for i in sorted(best))


db = sqlite3.connect("chat.db")
db.execute("CREATE TABLE IF NOT EXISTS messages (role TEXT, text TEXT)")
db.execute("CREATE TABLE IF NOT EXISTS usage (stage TEXT, input INT, output INT, cost REAL)")


def ask(stage, prompt, system):
    """Call Gemini and record the tokens and cost for this stage."""
    r = client.models.generate_content(
        model=MODEL,
        contents=prompt,
        config=types.GenerateContentConfig(system_instruction=system),
    )
    u = r.usage_metadata
    tokens_in = u.prompt_token_count or 0
    tokens_out = (u.candidates_token_count or 0) + (u.thoughts_token_count or 0)
    cost = (tokens_in * INPUT_PRICE + tokens_out * OUTPUT_PRICE) / 1_000_000
    db.execute("INSERT INTO usage VALUES (?,?,?,?)", (stage, tokens_in, tokens_out, cost))
    db.commit()
    print(f"  [{stage}] in={tokens_in} out={tokens_out} cost=${cost:.6f}")
    return r.text or ""


print("Alumnx AI Labs Assistant (type 'exit' to stop)")
while True:
    question = input("\nYou: ").strip()
    if question.lower() == "exit":
        break
    if not question:
        continue

    rows = db.execute("SELECT role, text FROM messages ORDER BY rowid DESC LIMIT 6").fetchall()
    history = "\n".join(f"{role}: {text}" for role, text in reversed(rows))

    try:
        keywords = ask(
            "search",
            f"Chat so far:\n{history}\n\nQuestion: {question}",
            "Reply with only search keywords and synonyms for the question, "
            "using the chat to resolve words like 'it' or 'that'.",
        )
        answer = ask(
            "answer",
            f"Knowledge Base:\n{select_sections(question + ' ' + keywords)}\n\n"
            f"Chat so far:\n{history}\n\nQuestion: {question}",
            "You are the Alumnx AI Labs assistant. Answer only from the Knowledge Base. "
            "If the answer is not there, say you don't have that information. "
            "A start date is the first date in a program schedule. Keep it short and clear.",
        )
    except Exception as e:
        print("Error:", e)
        continue

    print("Bot:", answer)
    db.execute("INSERT INTO messages VALUES (?,?)", ("user", question))
    db.execute("INSERT INTO messages VALUES (?,?)", ("assistant", answer))
    db.commit()
    total = db.execute("SELECT SUM(input), SUM(output), SUM(cost) FROM usage").fetchone()
    print(f"  [total so far] in={total[0]} out={total[1]} cost=${total[2]:.6f}")
