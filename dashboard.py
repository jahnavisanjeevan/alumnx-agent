"""Feedback buttons and admin analytics dashboard."""
import json
import os
from collections import Counter
from html import escape

from flask import Response, jsonify, request

CHOICES = ("Happy", "Neutral", "Not happy")

SCRIPT = """
<style>.fb{margin:6px 4px 0 0;padding:2px 8px;font-size:18px;background:#eee;color:#111}
.fb.on{background:#075e54;color:#fff}</style>
<script>
function addButtons() {
  for (const div of chat.querySelectorAll(".msg.assistant")) {
    if (!div.querySelector("small") || div.querySelector(".fb")) continue;
    const text = [...div.childNodes].filter(n => n.nodeName !== "SMALL").map(n => n.textContent).join("");
    for (const value of ["Happy", "Neutral", "Not happy"]) {
      const b = document.createElement("button");
      b.type = "button"; b.className = "fb"; b.textContent = String.fromCodePoint({Happy: 128522, Neutral: 128528, "Not happy": 128577}[value]); b.title = value;
      b.onclick = async () => {
        const r = await fetch("/feedback", {method: "POST",
          headers: {"Content-Type": "application/json"},
          body: JSON.stringify({user, text, value})});
        if (!r.ok) return;
        div.querySelectorAll(".fb").forEach(x => x.classList.toggle("on", x === b));
      };
      div.append(b);
    }
  }
}
new MutationObserver(addButtons).observe(chat, {childList: true});
addButtons();
</script>
"""


def table(title, head, rows):
    cells = lambda row, tag: "".join(f"<{tag}>{escape(str(c))}</{tag}>" for c in row)
    body = "".join(f"<tr>{cells(r, 'td')}</tr>" for r in rows)
    return f"<h3>{title}</h3><table><tr>{cells(head, 'th')}</tr>{body}</table>"


def share(counter):
    total = sum(counter.values()) or 1
    return [(k, v, f"{100 * v / total:.0f}%") for k, v in counter.most_common()]


def build(rows):
    types, moods, sources, skills = Counter(), Counter(), Counter(), Counter()
    days, talks, gaps, recent, question = {}, {}, [], [], {}
    for user, role, text, info, time in rows:
        if role == "user":
            question[user] = text
            continue
        i = json.loads(info)
        usage = i.get("usage", [])
        t_in = sum(u["input"] for u in usage)
        t_out = sum(u["output"] for u in usage)
        cost = sum(u["cost"] for u in usage)
        source = "Human Provided" if i.get("feedback") else "AI Evaluated"
        mood = i.get("feedback") or i.get("sentiment", "Neutral")
        asked = question.get(user, "")
        types[i.get("category", "Other")] += 1
        moods[(source, mood)] += 1
        sources[source] += 1
        skills.update(s.strip() for s in i.get("missing", []))
        if i.get("gap"):
            gaps.append((asked,))
        for store, key in ((days, time[:10]), (talks, user[:8])):
            row = store.setdefault(key, [0, 0, 0.0])
            row[0] += 1
            row[1] += t_in + t_out
            row[2] += cost
        recent.append((asked[:80], mood, source, f"{t_in} / {t_out}", f"${cost:.5f}"))
    money = lambda d: [(k, q, t, f"${c:.5f}") for k, (q, t, c) in d.items()]
    queries = sum(v[0] for v in talks.values())
    tokens = sum(v[1] for v in talks.values())
    total = sum(v[2] for v in talks.values())
    mood_rows = [(s, m, n) for (s, m), n in sorted(moods.items())]
    return (
        "<!doctype html><meta charset='utf-8'><title>Agent Analytics</title>"
        "<style>body{font-family:system-ui;max-width:900px;margin:auto;padding:16px}"
        "table{border-collapse:collapse;width:100%}td,th{border:1px solid #ccc;padding:6px;"
        "text-align:left}th{background:#075e54;color:#fff}</style>"
        "<h2>Agent Analytics Dashboard</h2>"
        f"<p><b>Conversations:</b> {len(talks)} | <b>Queries:</b> {queries} | "
        f"<b>Tokens:</b> {tokens} | <b>Estimated cost:</b> ${total:.5f}</p>"
        + table("Question types", ("Type", "Count", "Share"), share(types))
        + table("Feedback source", ("Source", "Count", "Share"), share(sources))
        + table("Sentiment: human vs AI", ("Source", "Sentiment", "Count"), mood_rows)
        + table("Usage by day (UTC)", ("Day", "Queries", "Tokens", "Cost"), money(days))
        + table("Conversations", ("ID", "Queries", "Tokens", "Cost"), money(talks))
        + table("Knowledge gaps", ("Unanswered question",), gaps[-20:])
        + table("Skills often missing", ("Skill", "Jobs"), skills.most_common(10))
        + table("Recent questions", ("Question", "Sentiment", "Source", "Tokens in / out", "Cost"),
                recent[::-1][:20])
    )


def register(app, database):
    @app.after_request
    def add_feedback_buttons(response):
        if request.path == "/":
            response.set_data(response.get_data(as_text=True) + SCRIPT)
        return response

    @app.post("/feedback")
    def feedback():
        data = request.json
        if data.get("value") not in CHOICES:
            return jsonify(error="bad value"), 400
        db = database()
        row = db.execute("SELECT rowid, info FROM messages WHERE user=? AND role='assistant' "
                         "AND text=? ORDER BY rowid DESC", (data["user"], data["text"])).fetchone()
        if row:
            info = json.loads(row[1])
            info["feedback"] = data["value"]
            db.execute("UPDATE messages SET info=? WHERE rowid=?", (json.dumps(info), row[0]))
            db.commit()
        db.close()
        return jsonify(ok=bool(row)), 200 if row else 404

    @app.get("/dashboard")
    def dashboard():
        password = os.environ.get("ADMIN_PASSWORD")
        auth = request.authorization
        if not password or not auth or auth.password != password:
            return Response("Login required", 401, {"WWW-Authenticate": 'Basic realm="Admin"'})
        db = database()
        rows = db.execute("SELECT user, role, text, info, time FROM messages ORDER BY rowid").fetchall()
        db.close()
        return build(rows)
    @app.before_request
    def daily_limit():
        from datetime import datetime, timezone
        if request.path not in ("/chat", "/upload"):
            return None
        db = database()
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        used = db.execute("SELECT count(*) FROM messages WHERE role=? AND time>=?", ("user", today)).fetchone()[0]
        db.close()
        if used >= 100:
            return jsonify(error="Daily message limit reached. Please try again tomorrow."), 429

SCRIPT += """
<script>
(() => {
  const ids = JSON.parse(localStorage.getItem("chats") || "[]");
  if (!ids.includes(user)) ids.push(user);
  localStorage.setItem("chats", JSON.stringify(ids));
  const bar = document.createElement("div");
  bar.style.cssText = "display:flex;gap:8px;padding:8px;background:#064c44";
  const list = document.createElement("select");
  list.style.cssText = "flex:1;min-width:0;padding:6px";
  const add = document.createElement("button");
  add.type = "button";
  add.textContent = "New chat";
  add.style.padding = "6px 12px";
  const go = id => { localStorage.setItem("user", id); location.reload(); };
  add.onclick = () => go(crypto.randomUUID());
  list.onchange = () => go(list.value);
  bar.append(list, add);
  document.querySelector("header").after(bar);
  ids.forEach((id, n) => {
    const option = new Option("New chat", id, false, id === user);
    list.prepend(option);
    fetch("/history?user=" + id).then(r => r.json()).then(h => {
      const first = h.find(m => m.role === "user");
      if (first) option.textContent = first.text.slice(0, 32);
    });
  });
})();
</script>
"""

SCRIPT += """
<style>
@media (min-width: 850px) {
  body { margin: 0 auto 0 250px; }
  header + div { position: fixed; top: 0; bottom: 0; left: 0; width: 230px; flex-direction: column; }
  header + div button { order: -1; }
  header + div select { border: 0; border-radius: 6px; font-size: 14px; }
  header + div option { padding: 10px 6px; }
}
</style>
<script>
if (window.innerWidth >= 850) document.querySelector("header + div select").size = 20;
</script>
"""
