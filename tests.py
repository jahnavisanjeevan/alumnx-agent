"""Fixed questions and a made-up resume. Run: python tests.py (uses a little API credit)."""
import io
import os
import uuid

os.environ["DATABASE_URL"] = ""  # keep test chats out of the live database

from docx import Document

from app import app

client, user, results = app.test_client(), str(uuid.uuid4()), []


def check(name, ok, detail=""):
    results.append(ok)
    print("PASS" if ok else "FAIL", "-", name, "" if ok else detail[:200])


for question, expected in [
    ("What programs does Alumnx AI Labs offer?", "Mentorship"),
    ("When does the AI FDE Accelerator start?", "18"),
    ("How much is it with placement support?", "25,000"),
    ("Who founded Alumnx AI Labs?", "Vijender"),
    ("What is the capital of France?", "don't have"),
]:
    reply = client.post("/chat", json={"user": user, "text": question}).get_json()
    text = reply.get("text") or reply.get("error", "")
    check(question, expected.lower() in text.lower(), text)

resume = Document()
for line in ["Test Candidate", "B.Tech in Computer Science, 2026", "Skills: Python, SQL, Flask, RAG, MCP",
             "Experience: 6-month software engineering internship", "Looking for: AI Engineer roles in India"]:
    resume.add_paragraph(line)
data = io.BytesIO()
resume.save(data)
data.seek(0)
reply = client.post("/upload", data={"user": user, "file": (data, "test.docx")}).get_json()
text = reply.get("text") or reply.get("error", "")
check("Made-up resume returns job links", "alumnx.com/jobs" in text, text)

bad = client.post("/upload", data={"user": user, "file": (io.BytesIO(b"hello"), "test.txt")})
check("Wrong file type is rejected", bad.status_code == 400)
print(f"{sum(results)}/{len(results)} passed")