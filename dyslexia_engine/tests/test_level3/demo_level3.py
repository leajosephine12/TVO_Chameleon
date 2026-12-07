"""
demo_level3.py
Builds demo_level3.html: a before / after view of what Level 3 does to a page.

It runs the real engine (only adaptation_engine.analyze and adaptation_engine.apply), accepts every
recommendation the way a reviewer who clicked "accept all" would, and writes one self-contained HTML file.

Run from dyslexia_engine/:
  uv run --env-file .env python demo_level3.py                    # all rules (L3.2 flowcharts need the model)
  uv run python demo_level3.py --rules L3.1,L3.3                  # no model needed
  MODEL_MOCK=1 uv run python tests/test_level3/demo_level3.py                    # mock model (flowchart labels are fake)
  uv run python demo_level3.py --html my_page.html                # use your own page instead of the sample

Then open demo_level3.html in a browser (the script tries to open it for you).
"""
import argparse
import html as html_lib
import webbrowser
from pathlib import Path

from app import adaptation_engine as engine

RULE_NAMES = {"L3.1": "Table of contents", "L3.2": "Flowchart", "L3.3": "Visual signpost"}

SAMPLE_PAGE = """<!DOCTYPE html>
<html lang="en">
<head><meta charset="utf-8"><title>Setting Up Your Student Account</title></head>
<body>
<main>
<h1>Setting Up Your Student Account</h1>
<p>Welcome to the university. This guide explains how to create and use your student account, choose your
courses, pay your fees and find help. Each section can be read on its own, so you can return to the part
that you need at any time during the year.</p>

<h2>Before you start</h2>
<p>You will need your student number, a valid email address and a phone number that can receive text
messages. Your student number is printed on your acceptance letter and on the welcome email that the
admissions office sent to you in the summer. Keep both of them close, because the registration page will
ask you to type the number exactly as it appears.</p>
<p><strong>Warning:</strong> Do not share your password with anyone, including staff. The help desk will
never ask you for it.</p>

<h2>Creating the account</h2>
<p>Follow these steps in order to create your account. The whole process takes about ten minutes.</p>
<ol>
  <li>Open the registration page and select "Create account".</li>
  <li>Enter your student number and email address.</li>
  <li>If your details are found, check your email for a confirmation code.</li>
  <li>If no code arrives within five minutes, request a new code.</li>
  <li>Enter the code, then choose a password.</li>
  <li>Log in with your new password.</li>
</ol>

<h2>Choosing your courses</h2>
<p>When you are logged in, open the Courses tab. Each course shows its schedule, its room and its instructor,
and many of them list the books that you will need. Select the courses that you want and press Save. You can
change your choices until the registration deadline, and your timetable updates every time you save.</p>
<p><strong>Tip:</strong> Save your choices often so that you do not lose your work.</p>
<p>Some courses have a limited number of places. Popular courses fill quickly, so it is a good idea to choose
a few alternatives as well. Your academic adviser can help you to build a timetable that fits your programme
and leaves enough time for study, meals and travel between buildings.</p>

<h2>Paying your fees</h2>
<p>Fees are shown on the Payments tab. You can pay by card or by bank transfer. Payments made by bank transfer
take up to three working days to appear on your account, while card payments appear straight away. A receipt
is sent to your university email address each time that a payment is recorded.</p>
<p><strong>Important:</strong> Fees must be paid by 30 September or your courses will be removed.</p>
<p>Students who need more time can ask the finance office about a payment plan. Plans spread the cost over
several months and there is no charge for setting one up.</p>

<h2>Moving around campus</h2>
<p>The main library, the student centre and the lecture halls are all within a ten minute walk of each other.
Maps are posted at every entrance and a free shuttle runs between the north and south car parks every fifteen
minutes on weekdays. Accessible routes are marked in blue on the printed map and on the campus website.</p>

<h2>Getting help</h2>
<p>If you have problems, contact the help desk. The help desk is open on weekdays from nine to five. You can
also visit the office in person during those hours, or send a message through your account.</p>
<p><strong>Note:</strong> Bring your student card when you visit the office in person.</p>
<p><a href="registration-form.pdf" download>Download the registration form (PDF)</a></p>
</main>
</body>
</html>"""

# Level 3 adds elements with these classes but does not ship the styling; a real site brings its own.
# This small stylesheet is only here so the demo is readable.
BASE_CSS = """
<style>
  body { font: 17px/1.6 system-ui, sans-serif; max-width: 42rem; margin: 0 auto; padding: 1rem 1.25rem 3rem; color: #1f2933; background: #fff; }
  h1 { font-size: 1.7rem; line-height: 1.25; } h2 { font-size: 1.3rem; margin-top: 2rem; }
  nav.genui-toc { border: 1px solid #cbd2d9; background: #f5f7fa; border-radius: 8px; padding: .75rem 1.25rem; margin: 1rem 0 1.5rem; }
  nav.genui-toc .genui-toc-title { font-weight: 700; margin: 0 0 .25rem; }
  nav.genui-toc ul { margin: .25rem 0; padding-left: 1.25rem; }
  .genui-icon { font-size: 1.1em; margin-right: .1em; }
  figure.genui-flowchart { margin: 1rem 0 1.5rem; padding: 1rem; border: 1px solid #cbd2d9; border-radius: 8px; }
  figure.genui-flowchart figcaption { font-size: .85rem; color: #52606d; margin-top: .5rem; text-align: center; }
  html.hl nav.genui-toc, html.hl figure.genui-flowchart { outline: 3px dashed #d9480f; outline-offset: 4px; }
  html.hl .genui-icon { background: #ffe066; border-radius: 4px; padding: 0 .15em; }
</style>
"""

DEMO_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Level 3 demo</title>
<style>
  :root { --ink:#1f2933; --muted:#52606d; --line:#d9e2ec; --bg:#f0f4f8; --card:#fff; --accent:#0b6bcb; }
  * { box-sizing: border-box; }
  body { margin: 0; font: 16px/1.5 system-ui, sans-serif; color: var(--ink); background: var(--bg); }
  header, section.wrap { max-width: 1280px; margin: 0 auto; padding: 1rem 1.25rem; }
  h1 { margin: .5rem 0 .25rem; font-size: 1.6rem; } h2 { font-size: 1.1rem; margin: 0 0 .5rem; }
  p.lead { margin: 0; color: var(--muted); max-width: 60rem; }
  .stats { display: flex; gap: .75rem; flex-wrap: wrap; margin-top: 1rem; }
  .stat { background: var(--card); border: 1px solid var(--line); border-radius: 10px; padding: .6rem 1rem; min-width: 8rem; }
  .stat b { display: block; font-size: 1.5rem; }
  .card { background: var(--card); border: 1px solid var(--line); border-radius: 10px; padding: 1rem; margin-bottom: 1rem; }
  table { width: 100%; border-collapse: collapse; font-size: .92rem; }
  th, td { text-align: left; padding: .45rem .5rem; border-bottom: 1px solid var(--line); vertical-align: top; }
  th { color: var(--muted); font-weight: 600; }
  .chip { display: inline-block; font-size: .78rem; font-weight: 700; padding: .1rem .5rem; border-radius: 999px; background: #e3f2fd; color: #0b4f8a; white-space: nowrap; }
  .ok { color: #1b7f3b; font-weight: 600; } .skip { color: #b42318; font-weight: 600; }
  .note { background: #fff8e1; border: 1px solid #ffe08a; border-radius: 8px; padding: .6rem .8rem; margin-top: 1rem; }
  .bar { display: flex; align-items: center; gap: 1rem; margin-bottom: .5rem; }
  .bar label { cursor: pointer; }
  .cols { display: grid; grid-template-columns: 1fr 1fr; gap: 1rem; }
  .col h3 { margin: 0 0 .4rem; font-size: 1rem; }
  iframe { width: 100%; height: 80vh; min-height: 560px; border: 1px solid var(--line); border-radius: 10px; background: #fff; }
  @media (max-width: 900px) { .cols { grid-template-columns: 1fr; } }
</style>
</head>
<body>
<header>
  <h1>Level 3: structure and media</h1>
  <p class="lead">Level 3 adds a table of contents (L3.1), flowcharts for processes (L3.2) and icons for notes, tips and warnings (L3.3).
  It never rewrites a sentence: every original word stays on the page. Below, every recommendation was accepted.</p>
  <div class="stats">
    <div class="stat"><b>__N_RECS__</b>recommendations</div>
    <div class="stat"><b>__N_APPLIED__</b>applied</div>
    <div class="stat"><b>__N_SKIPPED__</b>skipped</div>
  </div>
  __NOTES__
</header>

<section class="wrap">
  <div class="card">
    <h2>What the engine recommended</h2>
    <table>
      <thead><tr><th>Rule</th><th>Where</th><th>Suggestion</th><th>Result</th></tr></thead>
      <tbody>__ROWS__</tbody>
    </table>
  </div>

  <div class="bar">
    <label><input type="checkbox" id="hl" checked> Highlight what Level 3 added</label>
  </div>
  <div class="cols">
    <div class="col"><h3>Before</h3><iframe id="before" title="Before" srcdoc="__BEFORE__"></iframe></div>
    <div class="col"><h3>After Level 3</h3><iframe id="after" title="After Level 3" srcdoc="__AFTER__"></iframe></div>
  </div>
</section>

<script>
  const after = document.getElementById("after");
  const box = document.getElementById("hl");
  function sync() {
    const d = after.contentDocument;
    if (d && d.documentElement) d.documentElement.classList.toggle("hl", box.checked);
  }
  after.addEventListener("load", sync);
  box.addEventListener("change", sync);
</script>
</body>
</html>
"""


def _style(page: str) -> str:
    """Add the demo stylesheet to a page so the added elements are readable."""
    return page.replace("</head>", BASE_CSS + "</head>", 1) if "</head>" in page else BASE_CSS + page


def _run(page: str, rules: set[str] | None):
    notes = []
    try:
        result = engine.analyze(3, html=page, enabled_rules=rules)
    except Exception as e:
        # Only L3.2 calls a model. If it fails for any reason (no model configured, model unreachable, or the
        # mock having no reply for the flowchart task: a KeyError), carry on with the rules that need no model.
        fallback = {"L3.1", "L3.3"} if rules is None else rules - {"L3.2"}
        if (rules is not None and "L3.2" not in rules) or not fallback:
            raise
        notes.append(
            f"Flowcharts (L3.2) could not run ({type(e).__name__}: {e}). "
            "Add a real model in .env to see them. Showing the other rules only."
        )
        result = engine.analyze(3, html=page, enabled_rules=fallback)
    accepted = []
    for rec in result.recommendations:
        rec = rec.model_copy(deep=True)
        rec.status = "accepted"
        accepted.append(rec)
    out = engine.apply(3, html=page, accepted=accepted)
    return result, accepted, out, notes


def _rows(accepted, out) -> str:
    applied = set(out.applied)
    reasons = {s.id: s.reason for s in out.skipped}
    rows = []
    for r in accepted:
        rule = str(r.evidence).split(":")[0].strip()
        if r.id in applied:
            status = '<span class="ok">applied</span>'
        else:
            status = f'<span class="skip">skipped</span><br>{html_lib.escape(reasons.get(r.id, ""))}'
        where = "whole page" if r.block_id == "page" else html_lib.escape(r.block_id)
        rows.append(
            f'<tr><td><span class="chip">{html_lib.escape(rule)}</span><br>{html_lib.escape(RULE_NAMES.get(rule, ""))}</td>'
            f"<td>{where}</td><td>{html_lib.escape(r.suggestion)}</td><td>{status}</td></tr>"
        )
    return "\n".join(rows) or '<tr><td colspan="4">No recommendations for this page.</td></tr>'


def main() -> None:
    ap = argparse.ArgumentParser(description="Build a before/after demo page for Level 3.")
    ap.add_argument("--html", help="path to an HTML page to adapt (default: a built-in sample page)")
    ap.add_argument("--rules", help="comma-separated rule ids, e.g. L3.1,L3.3 (default: all)")
    ap.add_argument("--out", default="demo_level3.html", help="output file (default: demo_level3.html)")
    ap.add_argument("--no-open", action="store_true", help="do not open the result in a browser")
    args = ap.parse_args()

    page = Path(args.html).read_text(encoding="utf-8") if args.html else SAMPLE_PAGE
    rules = {r.strip() for r in args.rules.split(",") if r.strip()} if args.rules else None

    result, accepted, out, notes = _run(page, rules)

    demo = (
        DEMO_TEMPLATE
        .replace("__N_RECS__", str(len(accepted)))
        .replace("__N_APPLIED__", str(len(out.applied)))
        .replace("__N_SKIPPED__", str(len(out.skipped)))
        .replace("__NOTES__", "".join(f'<div class="note">{html_lib.escape(n)}</div>' for n in notes))
        .replace("__ROWS__", _rows(accepted, out))
        .replace("__BEFORE__", html_lib.escape(_style(page), quote=True))
        .replace("__AFTER__", html_lib.escape(_style(out.html), quote=True))
    )
    path = Path(args.out).resolve()
    path.write_text(demo, encoding="utf-8")
    print(f"{len(accepted)} recommendations, {len(out.applied)} applied, {len(out.skipped)} skipped")
    for n in notes:
        print("note:", n)
    print("wrote", path)
    if not args.no_open:
        webbrowser.open(path.as_uri())


if __name__ == "__main__":
    main()