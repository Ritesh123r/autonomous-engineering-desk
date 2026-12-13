"""Record the captioned product walkthrough and docs screenshots.

Usage (from the repo root):
    ../opspilot/.venv/bin/python scripts/record_demo.py [--headed] [--no-video] [--keep-webm]

Flags:
    --headed     show the browser window while recording
    --no-video   only capture screenshots (skips the ffmpeg encode)
    --keep-webm  keep the raw Playwright .webm next to the mp4 (docs/demo/raw.webm)

Outputs (overwritten on every run, so the script is idempotent):
    docs/demo/walkthrough.mp4, docs/demo/walkthrough.srt, docs/demo/CHAPTERS.md
    docs/screenshots/01-inbox.png ... 09-mobile.png

It starts its own server on port 8030 with a fresh temp DESK_DB, a temp copy of target_app and
DESK_LLM=off; data/desk.db and ports 8010/8020 are never touched. Captions are DOM elements
created with page.evaluate and styled via CSSOM (element.style), which the app's CSP allows.
"""

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parent.parent
DEMO = ROOT / "docs" / "demo"
SHOTS = ROOT / "docs" / "screenshots"
PORT = 8030
BASE = f"http://127.0.0.1:{PORT}"
FFMPEG = shutil.which("ffmpeg") or "/opt/homebrew/bin/ffmpeg"
BUG = "The collection dashboard is showing incorrect numbers."

OVERLAY_JS = """() => {
  if (document.getElementById('__demo_cap')) return;
  const cap = document.createElement('div');
  cap.id = '__demo_cap';
  Object.assign(cap.style, {position: 'fixed', left: '50%', bottom: '28px', transform: 'translateX(-50%)',
    maxWidth: '1100px', padding: '14px 26px', borderRadius: '12px', background: 'rgba(17,17,20,0.88)',
    color: '#fff', font: '600 22px/1.35 -apple-system, "Segoe UI", Inter, sans-serif', textAlign: 'center',
    zIndex: '2147483647', pointerEvents: 'none', boxShadow: '0 8px 30px rgba(0,0,0,0.35)',
    opacity: '0', transition: 'opacity 250ms ease', letterSpacing: '0.01em'});
  const chap = document.createElement('div');
  chap.id = '__demo_chap';
  Object.assign(chap.style, {position: 'fixed', left: '20px', bottom: '34px', padding: '6px 12px', borderRadius: '8px',
    background: 'rgba(17,17,20,0.75)', color: '#fff', font: '600 13px/1.2 -apple-system, "Segoe UI", sans-serif',
    zIndex: '2147483647', pointerEvents: 'none', opacity: '0', transition: 'opacity 250ms ease'});
  const cur = document.createElement('div');
  cur.id = '__demo_cur';
  Object.assign(cur.style, {position: 'fixed', left: '0px', top: '0px', width: '18px', height: '18px',
    marginLeft: '-9px', marginTop: '-9px', borderRadius: '50%', background: 'rgba(255,90,40,0.55)',
    border: '2px solid rgba(255,255,255,0.95)', boxShadow: '0 0 0 1px rgba(0,0,0,0.35)', zIndex: '2147483646',
    pointerEvents: 'none', transition: 'transform 120ms ease'});
  document.body.append(cap, chap, cur);
  const p = window.__demo_pos || {x: 720, y: 450};
  cur.style.left = p.x + 'px'; cur.style.top = p.y + 'px';
  document.addEventListener('mousemove', (e) => { window.__demo_pos = {x: e.clientX, y: e.clientY};
    cur.style.left = e.clientX + 'px'; cur.style.top = e.clientY + 'px'; }, true);
  document.addEventListener('mousedown', () => { cur.style.transform = 'scale(0.6)'; }, true);
  document.addEventListener('mouseup', () => { cur.style.transform = 'scale(1)'; }, true);
}"""


class Recorder:
    def __init__(self, page):
        self.page = page
        self.t0 = time.monotonic()
        self.caps = []  # (start, end, text)
        self.chapters = []  # (t, title)
        self.mouse = (720, 450)

    def now(self):
        return time.monotonic() - self.t0

    def overlay(self):
        self.page.evaluate(OVERLAY_JS)

    def wait(self, sec):
        self.page.wait_for_timeout(int(sec * 1000))

    def chapter(self, title):
        self.overlay()
        self.chapters.append((self.now(), title))
        self.page.evaluate("t => { const c = document.getElementById('__demo_chap'); c.textContent = t; c.style.opacity = '1'; }", title)

    def caption(self, text, hold=3.0):
        """Show a caption and keep it up for `hold` seconds while the caller's next actions can run after."""
        self.end_caption()
        self.overlay()
        self.page.evaluate("t => { const c = document.getElementById('__demo_cap'); c.textContent = t; c.style.opacity = '1'; }", text)
        self.caps.append([self.now(), None, text])
        self.wait(hold)

    def end_caption(self):
        if self.caps and self.caps[-1][1] is None:
            self.caps[-1][1] = self.now()
            self.page.evaluate("() => { const c = document.getElementById('__demo_cap'); if (c) c.style.opacity = '0'; }")

    def move_to(self, loc):
        loc.scroll_into_view_if_needed()
        box = loc.bounding_box()
        x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
        dist = ((x - self.mouse[0]) ** 2 + (y - self.mouse[1]) ** 2) ** 0.5
        self.page.mouse.move(x, y, steps=max(8, min(40, int(dist / 25))))
        self.mouse = (x, y)
        self.wait(0.25)

    def click(self, loc, pause=0.6):
        self.overlay()
        self.move_to(loc)
        loc.click()
        self.wait(pause)

    def type(self, loc, text, delay=38):
        self.click(loc, pause=0.2)
        loc.press_sequentially(text, delay=delay)
        self.wait(0.5)

    def shot(self, name, page=None):
        p = page or self.page
        p.evaluate("() => ['__demo_cap','__demo_chap','__demo_cur'].forEach(i => { const e = document.getElementById(i); if (e) e.style.visibility = 'hidden'; })")
        p.screenshot(path=str(SHOTS / name))
        p.evaluate("() => ['__demo_cap','__demo_chap','__demo_cur'].forEach(i => { const e = document.getElementById(i); if (e) e.style.visibility = 'visible'; })")


def srt_time(t):
    ms = int(round(t * 1000))
    return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02},{ms % 1000:03}"


def start_server(tmp):
    target = tmp / "target"
    shutil.copytree(ROOT / "target_app", target, ignore=shutil.ignore_patterns("__pycache__", "*.db"))
    env = dict(os.environ, DESK_DB=str(tmp / "desk.db"), DESK_TARGET=str(target), DESK_PORT=str(PORT),
               DESK_HOST="127.0.0.1", DESK_LLM="off")
    env.pop("ANTHROPIC_API_KEY", None)
    proc = subprocess.Popen([sys.executable, "-m", "desk", "serve"], cwd=ROOT, env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(100):
        try:
            with urllib.request.urlopen(BASE + "/api/health", timeout=1) as r:
                if r.status == 200:
                    return proc
        except OSError:
            time.sleep(0.1)
    proc.kill()
    raise SystemExit(f"server on :{PORT} did not become healthy (port in use?)")


def story(r, errors):
    page = r.page
    detail = page.locator("#detail")
    nxt = page.locator("#detail .next")
    btn = lambda name: page.get_by_role("button", name=name, exact=True)

    def state(v):
        expect(page.locator("#detail .d-meta .pill")).to_have_attribute("data-state", v, timeout=15000)

    def tab(name):
        r.click(page.locator(f'#detail [data-tab="{name}"]'), pause=0.8)
        return page.locator("#tabpanel")

    def actor(value):
        r.click(page.locator("#actor"), pause=0.2)
        page.keyboard.press("Escape")
        page.select_option("#actor", value)
        r.wait(0.8)

    def confirm(name):
        dialog = page.get_by_role("dialog")
        expect(dialog).to_be_visible()
        r.click(dialog.get_by_role("button", name=name, exact=True), pause=0.8)
        expect(page.locator("#dialogOverlay")).to_be_hidden()

    def scenario(name):
        r.click(page.locator(f'#scenarios [data-s="{name}"]'), pause=0.5)

    page.goto(BASE)
    expect(page.locator("#actor option")).to_have_count(4)
    r.overlay()
    r.wait(0.5)

    # 1 -------------------------------------------------------------------------------------------
    r.chapter("1 · Inbox")
    r.caption("Autonomous Engineering Desk: an AI teammate that turns requests into verified, approved changes.", 4)
    r.caption("A fresh desk starts empty. Let's load some demo data.", 2.8)
    r.click(page.locator("#list .list-empty [data-seed]"), pause=0.3)
    expect(page.locator("#toasts")).to_contain_text("Demo data loaded", timeout=20000)
    r.caption("A busy inbox: every request has a priority and an SLA clock.", 3.5)
    r.click(page.locator('#filters [data-fprio="P1"]'))
    r.caption("Filter chips narrow the queue, e.g. P1 only.", 2.8)
    r.click(page.locator("#filters [data-fclear]"))
    page.locator("body").press("j")
    r.caption("Keyboard first: j / k move through requests.", 1.2)
    for k in "jjk":
        page.locator("body").press(k)
        r.wait(0.7)
    r.wait(0.6)
    r.shot("01-inbox.png")

    # 2 -------------------------------------------------------------------------------------------
    r.chapter("2 · Intake")
    r.caption("⌘K opens the command palette. Run the Dashboard bug scenario.", 1.2)
    page.keyboard.press("Control+k")
    expect(page.locator("#paletteInput")).to_be_focused()
    page.locator("#paletteInput").press_sequentially("dashboard bug", delay=60)
    r.wait(1.2)
    page.keyboard.press("Enter")
    state("awaiting_approval")
    r.wait(1.2)
    r.caption("Now as Alex, the requester, let's report the problem ourselves.", 2.5)
    actor("alex:requester")
    r.click(page.locator("#newBtn"))
    r.type(page.locator("#newText"), BUG)
    r.click(btn("Create request"))
    state("clarifying")
    r.caption("The desk only asks what the context can't answer.", 3.2)
    r.type(page.locator("#answer"), "Finance shows a lower active total.")
    r.click(btn("Save"))
    expect(nxt).to_contain_text("Which screen or report")
    r.caption("Second question: which screen and who uses it.", 2.5)
    r.type(page.locator("#answer"), "Collections dashboard, supervisors.")
    r.click(btn("Save"))
    state("ready")
    r.caption("Requirements are clear. The request is ready for engineering.", 2.8)

    # 3 -------------------------------------------------------------------------------------------
    r.chapter("3 · Investigation")
    actor("sam:engineer")
    r.caption("Sam, the engineer, starts the investigation.", 2)
    r.click(btn("Investigate"))
    state("awaiting_approval")
    inv = tab("investigation")
    r.caption("A plan checklist and a timeline of every step the agent took.", 3.5)
    hyp = inv.locator(".hyp").first
    r.move_to(hyp)
    r.caption("Ranked hypotheses with confidence. Only one is confirmed by evidence.", 3.5)
    chips = inv.locator(".ev-chip")
    if chips.count():
        r.click(chips.first, pause=0.3)
        r.caption("Click a citation to jump to the exact evidence behind it.", 3.2)
    page.evaluate("window.scrollTo(0,0); document.querySelector('#detail').scrollTo(0,0)")
    r.wait(0.4)
    r.shot("02-investigation.png")

    # 4 -------------------------------------------------------------------------------------------
    r.chapter("4 · Change & tests")
    tab("change")
    r.caption("The proposed patch, with line numbers and a fingerprint.", 3.2)
    r.shot("03-change-diff.png")
    r.click(btn("Split"))
    r.caption("Press s or click Split for a side-by-side view.", 3)
    detail.focus()
    page.keyboard.press("s")
    r.wait(0.8)
    tab("tests")
    r.caption("The reproduction test fails before the patch. That's expected and proves the bug.", 3.8)

    # 5 -------------------------------------------------------------------------------------------
    r.chapter("5 · Approval")
    r.move_to(nxt)
    r.caption("The engineer can't approve their own change. It's waiting on an Approver.", 3.5)
    r.click(btn("Switch to Jordan"))
    expect(page.locator("#actor")).to_have_value("jordan:approver")
    r.caption("Jordan, the approver, reviews it.", 2.2)
    r.click(btn("Approve change"))
    expect(page.get_by_role("dialog")).to_contain_text("sha256:")
    r.caption("Approval binds to this exact patch fingerprint and expires.", 3.8)
    r.shot("04-approval-dialog.png")
    confirm("Confirm approval")
    expect(nxt).to_contain_text("Approved")
    actor("sam:engineer")
    r.caption("Back to Sam: apply the approved patch in a sandbox and run the tests.", 2.5)
    r.click(btn("Apply & test"))
    confirm("Confirm & run")
    state("pending_validation")
    tab("tests")
    r.caption("After the patch, every test passes.", 3.2)
    actor("alex:requester")
    r.caption("Only the original requester can confirm the outcome.", 2.5)
    r.click(btn("Confirm fixed"))
    state("closed")
    r.caption("Closed. Every stage of the lifecycle is complete.", 2.8)
    tab("activity")
    r.caption("The Activity tab is the full audit trail: who did what, and when.", 3.5)

    # 6 -------------------------------------------------------------------------------------------
    r.chapter("6 · Policy, not code")
    scenario("calling_policy")
    state("resolved_no_change")
    r.caption("Not every request needs code. This one is intended behaviour.", 3.2)
    tab("investigation")
    r.caption("Policy CP-12 is cited as evidence. Resolved with no change and no bypass.", 3.8)

    # 7 -------------------------------------------------------------------------------------------
    r.chapter("7 · Product work")
    scenario("productivity")
    state("awaiting_review")
    tab("prd")
    r.caption("Feature requests become a PRD, shown as a readable document.", 3.8)
    r.shot("05-prd.png")
    scenario("conflict")
    state("blocked")
    r.caption("Conflicting requirements block the work until the owner decides.", 3.2)
    actor("sam:engineer")
    r.click(btn("Switch to Casey"))
    r.type(page.locator("#decision"), "Show 90 days of payment history only.")
    r.click(btn("Record decision"))
    state("discovery")
    actor("sam:engineer")
    r.click(btn("Draft PRD"))
    state("awaiting_review")
    prd = tab("prd")
    expect(prd).to_contain_text("Show 90 days of payment history only.")
    r.move_to(prd.get_by_text("Show 90 days of payment history only.").first)
    r.caption("The new PRD carries the owner's decision as a linked constraint.", 3.8)

    # 8 -------------------------------------------------------------------------------------------
    r.chapter("8 · Honest failure")
    scenario("failed_patch")
    state("escalated")
    r.caption("When a patch fails its tests, the desk escalates honestly.", 3)
    tab("tests")
    r.caption("The failing test output is shown, nothing is hidden or retried silently.", 3.5)

    # 9 -------------------------------------------------------------------------------------------
    r.chapter("9 · Metrics & audit")
    r.click(page.locator('[data-nav="metrics"]'))
    expect(page.locator(".kpi").first).to_be_visible()
    r.wait(0.5)
    r.caption("Metrics: automation rate, SLA attainment and more, with charts.", 3.8)
    r.shot("06-metrics.png")
    r.click(page.locator('[data-nav="audit"]'))
    expect(page.locator("#page h1")).to_have_text("Audit")
    r.wait(0.6)
    r.caption("The audit log is a hash chain, verified end to end.", 3.8)
    r.shot("07-audit.png")
    r.click(page.locator('[data-nav="inbox"]'))
    r.click(page.locator("#themeToggle"))
    expect(page.locator("html")).to_have_attribute("data-theme", "dark")
    page.locator("body").press("j")
    r.caption("Dark mode included.", 2.5)
    r.shot("08-dark-inbox.png")
    r.caption("Nothing merges or reaches production without the right person. Every step is evidence.", 4.5)
    r.end_caption()
    r.wait(0.8)
    if errors:
        print("browser errors during recording:", *errors, sep="\n  ")


def mobile_shot(browser):
    ctx = browser.new_context(viewport={"width": 375, "height": 812}, device_scale_factor=1, color_scheme="light",
                              is_mobile=True, has_touch=True)
    page = ctx.new_page()
    page.goto(BASE)
    page.evaluate("() => { try { localStorage.setItem('desk.theme', 'light'); } catch (e) {} }")
    expect(page.locator("#actor option")).to_have_count(4)
    if page.locator("html").get_attribute("data-theme") == "dark":
        page.locator("#themeToggle").click()
    page.locator("#navToggle").click()
    page.locator('#scenarios [data-s="dashboard_bug"]').click()
    expect(page.locator("#detail .d-meta .pill")).to_have_attribute("data-state", "awaiting_approval")
    page.evaluate("() => document.querySelectorAll('#toasts > *').forEach(t => t.remove())")
    page.wait_for_timeout(600)
    page.screenshot(path=str(SHOTS / "09-mobile.png"))
    ctx.close()


def encode(webm, rec):
    mp4 = DEMO / "walkthrough.mp4"
    subprocess.run([FFMPEG, "-y", "-loglevel", "error", "-i", str(webm), "-r", "30", "-c:v", "libx264",
                    "-preset", "slow", "-crf", "23", "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-an",
                    str(mp4)], check=True)
    with open(DEMO / "walkthrough.srt", "w") as f:
        for i, (a, b, text) in enumerate(rec.caps, 1):
            f.write(f"{i}\n{srt_time(a)} --> {srt_time(b)}\n{text}\n\n")
    with open(DEMO / "CHAPTERS.md", "w") as f:
        f.write("# Walkthrough chapters\n\n`walkthrough.mp4` timestamps (captions: `walkthrough.srt`).\n\n")
        f.write("| Time | Section |\n|---|---|\n")
        for t, title in rec.chapters:
            f.write(f"| {int(t) // 60}:{int(t) % 60:02} | {title} |\n")
    return mp4


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--headed", action="store_true")
    ap.add_argument("--no-video", action="store_true")
    ap.add_argument("--keep-webm", action="store_true")
    args = ap.parse_args()
    DEMO.mkdir(parents=True, exist_ok=True)
    SHOTS.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="desk-demo-"))
    proc = start_server(tmp)
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=not args.headed)
            opts = dict(viewport={"width": 1440, "height": 900}, device_scale_factor=1, color_scheme="light")
            if not args.no_video:
                opts.update(record_video_dir=str(tmp / "video"), record_video_size={"width": 1440, "height": 900})
            ctx = browser.new_context(**opts)
            page = ctx.new_page()
            errors = []
            page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
            page.on("console", lambda m: m.type == "error" and "Failed to load resource" not in m.text and errors.append(m.text))
            rec = Recorder(page)
            try:
                story(rec, errors)
            except Exception:
                page.screenshot(path=str(tmp / "failure.png"))
                print("failure screenshot:", tmp / "failure.png")
                raise
            video = page.video
            ctx.close()
            mobile_shot(browser)
            browser.close()
            if not args.no_video:
                webm = Path(video.path())
                mp4 = encode(webm, rec)
                if args.keep_webm:
                    shutil.copy(webm, DEMO / "raw.webm")
                print(f"wrote {mp4} ({mp4.stat().st_size / 1e6:.1f} MB, {rec.now():.0f}s)")
    finally:
        proc.terminate()
        proc.wait(5)
    shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
