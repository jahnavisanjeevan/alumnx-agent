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

SCRIPT += """
<style>
body { background: #efeae2; }
header { position: relative; padding: 10px 14px 10px 66px; min-height: 40px; font-weight: 600; }
header::before { content: "A"; position: absolute; left: 14px; top: 10px; width: 40px; height: 40px;
  border-radius: 50%; background: #fff; color: #075e54; font-size: 22px; line-height: 40px; text-align: center; }
header small { font-weight: 400; font-size: 12px; }
#chat { background: radial-gradient(#d9d2c7 1.2px, transparent 1.3px) 0 0 / 22px 22px #efeae2; padding: 14px 18px; }
.msg { position: relative; font-size: 14.5px; line-height: 1.4; box-shadow: 0 1px 1px rgba(0,0,0,.15); }
.msg::before { content: ""; position: absolute; top: 0; left: -8px; border-top: 10px solid #fff; border-left: 8px solid transparent; }
.msg.user { background: #d9fdd3; border-top-right-radius: 0; }
.msg.assistant { border-top-left-radius: 0; }
.msg.user::before { left: auto; right: -8px; border-left: 0; border-top-color: #d9fdd3; border-right: 8px solid transparent; }
.msg.user::after { content: var(--tick); display: block; text-align: right; font-size: 11px; color: #34b7f1; letter-spacing: -3px; }
#form { background: transparent; align-items: center; }
#form input { border-radius: 24px; outline: none; }
#form button[type=button] { background: none; color: #54656f; font-size: 22px; padding: 0 6px; }
#form button:last-child { width: 46px; height: 46px; border-radius: 50%; padding: 0; font-size: 20px; background: #00a884; }
</style>
<script>
document.documentElement.style.setProperty("--tick", JSON.stringify(String.fromCharCode(10003, 10003)));
const send = document.querySelector("#form button:last-child");
send.textContent = String.fromCharCode(10148);
send.title = "Send";
</script>
"""

SCRIPT += """
<style>
#chat { min-height: 0; }
#chat[data-date]::before { content: attr(data-date); align-self: center; background: #fff; font-size: 12px; color: #54656f; padding: 4px 10px; border-radius: 8px; }
.msg[data-time]::after { content: attr(data-time); display: block; text-align: right; font-size: 11px; color: #667781; letter-spacing: 0; }
.msg.user[data-time]::after { content: attr(data-time) " " var(--tick); color: #3a9fd0; }
#form { gap: 8px; padding: 8px; flex-shrink: 0; }
.pill { flex: 1; min-width: 0; display: flex; align-items: center; background: #fff; border-radius: 26px; padding: 0 8px; }
#form .pill input { flex: 1; min-width: 0; border: 0; padding: 13px 8px; }
#form .pill button { background: none; border: 0; padding: 0 6px; font-size: 20px; cursor: pointer; }
.emojis { position: fixed; bottom: 70px; background: #fff; border-radius: 12px; padding: 8px; box-shadow: 0 2px 8px rgba(0,0,0,.2); }
.emojis button { background: none; border: 0; font-size: 22px; cursor: pointer; }
</style>
<script>
(() => {
  const icon = code => String.fromCodePoint(code);
  const showMessage = show;
  show = function (m) {
    const div = showMessage(m);
    const when = m.time ? new Date(m.time.replace(" ", "T") + "Z") : new Date();
    div.dataset.time = when.toLocaleTimeString([], {hour: "numeric", minute: "2-digit"});
    if (!chat.dataset.date) chat.dataset.date = when.toLocaleDateString([], {day: "numeric", month: "short", year: "numeric"});
    return div;
  };
  const make = (code, title, action) => {
    const b = document.createElement("button");
    b.type = "button"; b.textContent = icon(code); b.title = title; b.onclick = action;
    return b;
  };
  const clip = form.querySelector("button[type=button]");
  const send = form.querySelector("button:last-child");
  const panel = document.createElement("div");
  panel.className = "emojis"; panel.hidden = true;
  [128522, 128077, 128591, 127881, 128640, 129300].forEach(code =>
    panel.append(make(code, "Insert emoji", () => { box.value += icon(code); panel.hidden = true; refresh(); box.focus(); })));
  const pill = document.createElement("div");
  pill.className = "pill";
  const camera = make(128247, "Camera", () => alert("Photos are not supported. Please attach your resume as PDF or Word."));
  clip.title = "Attach resume (PDF or Word)";
  pill.append(make(128578, "Emoji", () => { panel.hidden = !panel.hidden; }), box, clip, camera);
  form.insertBefore(pill, send);
  document.body.append(panel);
  function refresh() {
    const typing = box.value.trim() !== "";
    send.textContent = icon(typing ? 10148 : 127908);
    send.title = typing ? "Send" : "Speak";
  }
  const Speech = window.SpeechRecognition || window.webkitSpeechRecognition;
  send.addEventListener("click", e => {
    if (box.value.trim()) return;
    e.preventDefault();
    if (!Speech) return alert("Voice typing works in Chrome.");
    const listener = new Speech();
    listener.lang = "en-IN";
    listener.onresult = r => { box.value = r.results[0][0].transcript; refresh(); };
    listener.onend = () => { box.placeholder = "Type a message"; };
    box.placeholder = "Listening...";
    listener.start();
  });
  box.addEventListener("input", refresh);
  form.addEventListener("submit", () => setTimeout(refresh, 0));
  refresh();
})();
</script>
"""

_register = register


def register(app, database):
    """Also send each saved message's time with the chat history."""
    _register(app, database)

    @app.after_request
    def add_times(response):
        if request.path == "/history" and response.status_code == 200:
            db = database()
            times = db.execute("SELECT time FROM messages WHERE user=? ORDER BY rowid",
                               (request.args["user"],)).fetchall()
            db.close()
            items = response.get_json()
            for item, row in zip(items, times):
                item["time"] = row[0]
            response.set_data(json.dumps(items))
        return response

SCRIPT += """
<style>
#chat { background: #efeae2 url("data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' width='180' height='180' fill='none' stroke='%23d8cfc2' stroke-width='1.6' stroke-linecap='round' stroke-linejoin='round'><path d='M14 16h30v20H28l-8 8v-8h-6z'/><path d='M92 12l5 10 11 2-8 8 2 11-10-5-10 5 2-11-8-8 11-2z'/><path d='M148 34c-12-9-16-16-11-21 4-4 9-2 11 2 2-4 7-6 11-2 5 5 1 12-11 21z'/><path d='M20 78h22v14a11 11 0 0 1-22 0zm22 3c9-2 9 12 0 10'/><path d='M78 88l36-16-12 34-8-12zm16 6l20-22'/><circle cx='150' cy='88' r='15'/><path d='M143 93q7 7 14 0M145 83v1M155 83v1'/><path d='M16 134q14-8 24 0 10-8 24 0v28q-14-8-24 0-10-8-24 0zm24 0v28'/><path d='M96 140v-14l18-4v14'/><circle cx='91' cy='140' r='5'/><circle cx='109' cy='136' r='5'/><rect x='134' y='132' width='34' height='24' rx='5'/><circle cx='151' cy='144' r='7'/><path d='M60 52l10 10M70 52L60 62M126 62h12M72 162h10M170 60v10'/></svg>"); }
header { padding-left: 90px; background: #075e54 url("data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='white' stroke-width='2.2' stroke-linecap='round'><path d='M20 12H5m6-7-7 7 7 7'/></svg>") 10px center / 22px no-repeat; }
header::before { left: 40px; }
#form button[title=Emoji], #form button[title=Camera], #form button[title^=Attach] { width: 36px; height: 44px; font-size: 0; background: center / 25px no-repeat; }
#form button[title=Emoji] { background-image: url("data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='%2354656f' stroke-width='1.8' stroke-linecap='round'><circle cx='12' cy='12' r='9.5'/><path d='M7.5 14q4.500 5 9 0M9 9v1M15 9v1'/></svg>"); }
#form button[title^=Attach] { background-image: url("data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='%2354656f' stroke-width='1.8' stroke-linecap='round'><path d='M17 7v10a5 5 0 0 1-10 0V6a3.5 3.5 0 0 1 7 0v10a2 2 0 0 1-4 0V7'/></svg>"); }
#form button[title=Camera] { background-image: url("data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='%2354656f'><path fill-rule='evenodd' d='M8.5 4h7l1.8 2.5H21a1.5 1.5 0 0 1 1.5 1.5v11a1.5 1.5 0 0 1-1.5 1.500H3A1.5 1.5 0 0 1 1.5 19V8A1.5 1.5 0 0 1 3 6.500h3.700zM12 8.500a4.500 4.500 0 1 0 0 9 4.500 4.500 0 1 0 0-9z'/></svg>"); }
#form button[title=Speak], #form button[title=Send] { width: 48px; height: 48px; flex-shrink: 0; font-size: 0; background: #008069 center / 24px no-repeat; }
#form button[title=Speak] { background-image: url("data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='white' stroke-width='2' stroke-linecap='round'><rect x='9' y='2.5' width='6' height='12' rx='3' fill='white'/><path d='M5.5 11a6.500 6.500 0 0 0 13 0M12 18v3.5'/></svg>"); }
#form button[title=Send] { background-image: url("data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='white'><path d='M3 20.500 21.500 12 3 3.500v6.600L15 12 3 13.900z'/></svg>"); }
</style>
"""

SCRIPT += """
<style>
#chat { background-size: 110px 110px; }
.msg small { display: none; }
.msg.open small { display: block; }
.msg.assistant:has(small) { cursor: pointer; }
.msg.assistant:has(small)[data-time]::after { content: "tap for details - " attr(data-time); }
</style>
<script>
chat.addEventListener("click", e => {
  if (e.target.closest("button, a")) return;
  const bubble = e.target.closest(".msg.assistant");
  if (bubble) bubble.classList.toggle("open");
});
</script>
"""

SCRIPT += """
<style>
.msg.assistant:has(small)[data-time]::after { content: attr(data-time); }
.msg.assistant:has(.fb) { margin-bottom: 36px; }
.msg .fb { position: absolute; top: calc(100% + 4px); margin: 0; width: 34px; height: 30px; padding: 0; border: 0; border-radius: 16px; background: #fff; box-shadow: 0 1px 2px rgba(0,0,0,.2); font-size: 17px; cursor: pointer; }
.msg .fb:nth-of-type(1) { left: 4px; }
.msg .fb:nth-of-type(2) { left: 42px; }
.msg .fb:nth-of-type(3) { left: 80px; }
.msg .fb.on { background: #c6f0d8; box-shadow: 0 0 0 2px #008069; }
</style>
"""

SCRIPT += """
<style>
.emojis { bottom: 72px; width: min(360px, 92vw); box-sizing: border-box; }
.emoji-tabs { display: flex; justify-content: space-between; border-bottom: 1px solid #ddd; padding-bottom: 4px; }
.emoji-grid { display: grid; grid-template-columns: repeat(8, 1fr); height: 240px; overflow-y: auto; align-content: start; }
.emojis button { font-size: 22px; padding: 4px 0; border-radius: 6px; }
.emojis button:hover, .emoji-tabs button.on { background: #e9edef; }
</style>
<script>
(() => {
  const panel = document.querySelector(".emojis");
  const isEmoji = new RegExp(String.fromCharCode(92) + "p{Emoji_Presentation}", "u");
  const groups = [
    [[128512, 128580], [129296, 129327], [129392, 129398]],
    [[128070, 128080], [129304, 129311], [128581, 128591], [128102, 128120], [128170, 128170]],
    [[128000, 128062], [129408, 129454], [127793, 127811]],
    [[127812, 127871], [129360, 129391]],
    [[127880, 127940], [127942, 127946], [128640, 128676], [127968, 127984]],
    [[128161, 128253], [128083, 128101]],
    [[128147, 128159], [129505, 129505], [11088, 11088], [10024, 10024], [9989, 9989], [10060, 10060], [128175, 128175]]
  ];
  const tabs = document.createElement("div");
  tabs.className = "emoji-tabs";
  const grid = document.createElement("div");
  grid.className = "emoji-grid";
  const button = (text, action) => {
    const b = document.createElement("button");
    b.type = "button"; b.textContent = text; b.onclick = action;
    return b;
  };
  const insert = emoji => {
    box.setRangeText(emoji, box.selectionStart, box.selectionEnd, "end");
    box.dispatchEvent(new Event("input"));
  };
  const open = (ranges, tab) => {
    grid.textContent = "";
    for (const [from, to] of ranges)
      for (let code = from; code <= to; code++) {
        const emoji = String.fromCodePoint(code);
        if (isEmoji.test(emoji)) grid.append(button(emoji, () => insert(emoji)));
      }
    [...tabs.children].forEach(t => t.classList.toggle("on", t === tab));
  };
  [128512, 128077, 128054, 127828, 9917, 128161, 10084].forEach((code, n) => {
    const tab = button(String.fromCodePoint(code), () => open(groups[n], tab));
    if (code === 10084) tab.textContent += String.fromCharCode(65039);
    tabs.append(tab);
  });
  panel.textContent = "";
  panel.append(tabs, grid);
  open(groups[0], tabs.firstChild);
  chat.addEventListener("click", () => { panel.hidden = true; });
  form.addEventListener("submit", () => { panel.hidden = true; });
})();
</script>
"""

SCRIPT += """
<style>
.emojis { bottom: 72px; width: min(360px, 92vw); box-sizing: border-box; }
.emoji-tabs { display: flex; justify-content: space-between; border-bottom: 1px solid #ddd; padding-bottom: 4px; }
.emoji-grid { display: grid; grid-template-columns: repeat(8, 1fr); height: 240px; overflow-y: auto; align-content: start; }
.emojis button { font-size: 22px; padding: 4px 0; border-radius: 6px; }
.emojis button:hover, .emoji-tabs button.on { background: #e9edef; }
</style>
<script>
(() => {
  const panel = document.querySelector(".emojis");
  const isEmoji = new RegExp(String.fromCharCode(92) + "p{Emoji_Presentation}", "u");
  const groups = [
    [[128512, 128580], [129296, 129327], [129392, 129398]],
    [[128070, 128080], [129304, 129311], [128581, 128591], [128102, 128120], [128170, 128170]],
    [[128000, 128062], [129408, 129454], [127793, 127811]],
    [[127812, 127871], [129360, 129391]],
    [[127880, 127940], [127942, 127946], [128640, 128676], [127968, 127984]],
    [[128161, 128253], [128083, 128101]],
    [[128147, 128159], [129505, 129505], [11088, 11088], [10024, 10024], [9989, 9989], [10060, 10060], [128175, 128175]]
  ];
  const tabs = document.createElement("div");
  tabs.className = "emoji-tabs";
  const grid = document.createElement("div");
  grid.className = "emoji-grid";
  const button = (text, action) => {
    const b = document.createElement("button");
    b.type = "button"; b.textContent = text; b.onclick = action;
    return b;
  };
  const insert = emoji => {
    box.setRangeText(emoji, box.selectionStart, box.selectionEnd, "end");
    box.dispatchEvent(new Event("input"));
  };
  const open = (ranges, tab) => {
    grid.textContent = "";
    for (const [from, to] of ranges)
      for (let code = from; code <= to; code++) {
        const emoji = String.fromCodePoint(code);
        if (isEmoji.test(emoji)) grid.append(button(emoji, () => insert(emoji)));
      }
    [...tabs.children].forEach(t => t.classList.toggle("on", t === tab));
  };
  [128512, 128077, 128054, 127828, 9917, 128161, 10084].forEach((code, n) => {
    const tab = button(String.fromCodePoint(code), () => open(groups[n], tab));
    if (code === 10084) tab.textContent += String.fromCharCode(65039);
    tabs.append(tab);
  });
  panel.textContent = "";
  panel.append(tabs, grid);
  open(groups[0], tabs.firstChild);
  chat.addEventListener("click", () => { panel.hidden = true; });
  form.addEventListener("submit", () => { panel.hidden = true; });
})();
</script>
"""

SCRIPT += """
<style>
header { cursor: pointer; }
header:not(.cost) #total { font-size: 0; }
header:not(.cost) #total::after { content: "online"; font-size: 12px; }
</style>
<script>
document.querySelector("header").addEventListener("click", e => e.currentTarget.classList.toggle("cost"));
</script>
"""

SCRIPT += """
<style>
header { cursor: pointer; }
header:not(.cost) #total { font-size: 0; }
header:not(.cost) #total::after { content: "online"; font-size: 12px; }
</style>
<script>
document.querySelector("header").addEventListener("click", e => e.currentTarget.classList.toggle("cost"));
</script>
"""

SCRIPT += """
<style>
body { margin: 0 auto; }
body header + div { display: none; }
body.list header + div { display: flex; flex-direction: column; position: fixed; z-index: 20; top: 0; bottom: 0; left: 0; right: 0; width: auto; max-width: 600px; margin: auto; background: #fff; padding: 0; gap: 0; }
body.list header + div button { order: -1; background: #008069; color: #fff; border: 0; border-radius: 0; padding: 14px; font-size: 16px; }
body.list header + div select { flex: 1; border: 0; font-size: 15px; }
body.list header + div option { padding: 14px; border-bottom: 1px solid #eee; }
</style>
<script>
(() => {
  const header = document.querySelector("header");
  const panel = header.nextElementSibling;
  panel.querySelector("select").size = 20;
  const close = document.createElement("button");
  close.type = "button";
  close.textContent = "Back to chat";
  close.onclick = () => document.body.classList.remove("list");
  panel.append(close);
  document.addEventListener("click", e => {
    if (!header.contains(e.target)) return;
    if (e.clientX - header.getBoundingClientRect().left > 36) return;
    e.stopPropagation();
    document.body.classList.add("list");
  }, true);
})();
</script>
"""

SCRIPT += """
<style>
body { margin: 0 auto !important; }
header + div { display: none !important; }
</style>
"""

SCRIPT += """
<style>
body { margin: 0 auto !important; }
body:not(.list) header + div { display: none !important; }
body.list header + div { display: flex !important; }
</style>
"""

SCRIPT += """
<style>
.dots { position: absolute; right: 6px; top: 50%; transform: translateY(-50%); background: none; border: 0; color: #fff; font-size: 24px; padding: 4px 12px; cursor: pointer; }
.menu { position: fixed; z-index: 30; background: #fff; border-radius: 8px; box-shadow: 0 3px 12px rgba(0,0,0,.25); padding: 6px 0; min-width: 210px; }
.menu button { display: block; width: 100%; text-align: left; background: none; color: #111b21; border: 0; border-radius: 0; padding: 11px 20px; font-size: 14.5px; cursor: pointer; }
.menu button:hover { background: #f0f2f5; }
</style>
<script>
(() => {
  const header = document.querySelector("header");
  const dots = document.createElement("button");
  dots.type = "button";
  dots.className = "dots";
  dots.title = "Menu";
  dots.textContent = String.fromCodePoint(8942);
  const menu = document.createElement("div");
  menu.className = "menu";
  menu.hidden = true;
  const item = (label, action) => {
    const b = document.createElement("button");
    b.type = "button";
    b.textContent = label;
    b.onclick = () => { menu.hidden = true; action(); };
    menu.append(b);
  };
  item("New chat", () => { localStorage.setItem("user", crypto.randomUUID()); location.reload(); });
  item("Previous chats", () => document.body.classList.add("list"));
  item("Search", () => {
    const word = (prompt("Search messages (leave empty to show all)") || "").toLowerCase();
    chat.querySelectorAll(".msg").forEach(m => { m.style.display = m.textContent.toLowerCase().includes(word) ? "" : "none"; });
  });
  item("Token usage and cost", () => header.classList.toggle("cost"));
  item("Export chat", () => {
    const link = document.createElement("a");
    link.href = URL.createObjectURL(new Blob([chat.innerText], {type: "text/plain"}));
    link.download = "chat.txt";
    link.click();
  });
  item("Dashboard", () => window.open("/dashboard", "_blank"));
  dots.onclick = e => {
    e.stopPropagation();
    const box = header.getBoundingClientRect();
    menu.style.top = box.bottom - 8 + "px";
    menu.style.right = window.innerWidth - box.right + 8 + "px";
    menu.hidden = !menu.hidden;
  };
  document.addEventListener("click", e => { if (!menu.contains(e.target)) menu.hidden = true; });
  header.append(dots);
  document.body.append(menu);
})();
</script>
"""

SCRIPT += """
<style>
.msg small, .msg.open small { display: none !important; }
.msg.assistant[data-time]::after { content: attr(data-time) !important; }
</style>
"""

_build = build


def build(rows):
    """Add stage-wise usage for recent questions to the dashboard."""
    asked, out = {}, []
    for user, role, text, info, time in rows:
        if role == "user":
            asked[user] = text
            continue
        for u in json.loads(info).get("usage", []):
            out.append((asked.get(user, "")[:60], u["stage"], u["input"], u["output"], f"${u['cost']:.6f}"))
    return _build(rows) + table("Stage-wise usage per question",
                                ("Question", "Stage", "Input", "Output", "Cost"), out[::-1][:30])

SCRIPT += """
<style>
.job { display: flex; gap: 10px; border: 1px solid #e9edef; border-radius: 8px; padding: 10px; margin: 6px 0; white-space: normal; }
.job .info { flex: 1; min-width: 0; }
.job b { display: block; color: #1a0dcc; }
.job .co, .job .more { font-size: 12px; color: #54656f; }
.job .more { margin-top: 4px; }
.job a { color: #1a0dcc; font-weight: 600; font-size: 12.5px; text-decoration: none; white-space: nowrap; align-self: center; }
</style>
<script>
(() => {
  const NL = String.fromCharCode(10);
  const el = (tag, name, text) => {
    const node = document.createElement(tag);
    node.className = name;
    node.textContent = text || "";
    return node;
  };
  function cards(div, text) {
    const keep = [...div.children].filter(n => n.matches("small, .fb"));
    div.textContent = "";
    for (const block of text.split(NL + NL)) {
      const lines = block.split(NL);
      const url = lines[lines.length - 1];
      if (lines.length < 2 || !url.startsWith("http")) { div.append(el("div", "", block)); continue; }
      const head = lines[0].slice(lines[0].indexOf(". ") + 2);
      const cut = head.lastIndexOf(" - ");
      const info = el("div", "info");
      info.append(el("b", "", cut > 0 ? head.slice(0, cut) : head), el("div", "co", cut > 0 ? head.slice(cut + 3) : ""));
      lines.slice(1, -1).filter(x => x !== "Missing: none").forEach(x => info.append(el("div", "more", x)));
      const link = el("a", "", "View Job " + String.fromCodePoint(8599));
      link.href = url; link.target = "_blank"; link.rel = "noopener";
      const card = el("div", "job");
      card.append(el("span", "", String.fromCodePoint(128188)), info, link);
      div.append(card);
    }
    div.append(...keep);
  }
  const previous = show;
  show = function (m) {
    const div = previous(m);
    if (m.role === "assistant" && m.text.includes("/jobs/")) setTimeout(() => { cards(div, m.text); chat.scrollTop = chat.scrollHeight; });
    return div;
  };
})();
</script>
"""


SCRIPT += """
<style>
#chat { scrollbar-width: none; padding-bottom: 84px !important; }
#chat::-webkit-scrollbar { display: none; }
body form#form { background: transparent !important; position: relative; z-index: 5; margin-top: -72px; padding: 8px 8px 12px; }
.pill, #form button[title=Speak], #form button[title=Send] { box-shadow: 0 2px 5px rgba(0,0,0,.2); }
.msg { border-radius: 18px; padding: 9px 16px; box-shadow: 1px 2px 4px rgba(0,0,0,.18); }
.msg.user { background: linear-gradient(#e6fbc8, #d3efb3); border-top-right-radius: 4px; }
.msg.assistant { background: linear-gradient(#ffffff, #eaf3f5); border-top-left-radius: 4px; }
.msg.user::before { border-top-color: #e6fbc8; }
</style>
"""

SCRIPT += """
<style>
.msg.user[data-time]::after { content: attr(data-time) !important; color: #667781 !important; padding-right: 20px; background: url("data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 18 12' fill='none' stroke='%2353bdeb' stroke-width='1.7' stroke-linecap='round' stroke-linejoin='round'><path d='M1 6.500 4.500 10 11.500 2M7.500 9 8.500 10 16.500 2'/></svg>") right center / 17px 12px no-repeat; }
</style>
"""

SCRIPT += """
<style>
.msg.user { background: #008069 !important; color: #fff; }
.msg.user::before { border-top-color: #008069 !important; }
.msg.user[data-time]::after { color: #fff !important; padding-right: 19px !important; background: url("data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 16 12' fill='none' stroke='white' stroke-width='1.6' stroke-linecap='round' stroke-linejoin='round'><path d='M1 6.500 4.500 10 11 2M6 9 7 10 14.500 2'/></svg>") right center / 16px 12px no-repeat !important; }
</style>
"""

SCRIPT += """
<style>
.msg.assistant { background: #fff !important; color: #111 !important; }
.msg.assistant::before { border-top-color: #fff !important; }
.msg.user { background: #d9fdd3 !important; color: #111 !important; }
.msg.user::before { border-top-color: #d9fdd3 !important; }
.msg { border-radius: 10px; }
.msg.user[data-time]::after { color: #667781 !important; padding-right: 19px !important; background: url("data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 16 12' fill='none' stroke='%2334b7f1' stroke-width='1.6' stroke-linecap='round' stroke-linejoin='round'><path d='M1 6.500 4.500 10 11 2M6 9 7 10 14.500 2'/></svg>") right center / 16px 12px no-repeat !important; }
</style>
"""

SCRIPT += """
<style>
.msg.user[data-time]::after { background: url("data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 16 11' fill='none' stroke='%2353bdeb' stroke-width='1.5' stroke-linecap='round' stroke-linejoin='round'><path d='M1.500 6 4.500 9 10.500 1.500M7 8.200 7.800 9 13.800 1.500'/></svg>") right center / 16px 11px no-repeat !important; }
</style>
"""

_before_conversations = build


def build(rows):
    """Add input, output and cost by stage for each conversation."""
    totals = {}
    for user, role, text, info, time in rows:
        if role == "assistant":
            for u in json.loads(info).get("usage", []):
                row = totals.setdefault((user[:8], u["stage"]), [0, 0, 0.0])
                row[0] += u["input"]
                row[1] += u["output"]
                row[2] += u["cost"]
    out = [(chat_id, stage, i, o, f"${c:.6f}") for (chat_id, stage), (i, o, c) in totals.items()]
    return _before_conversations(rows) + table(
        "Conversation usage by stage", ("ID", "Stage", "Input", "Output", "Cost"), out)
