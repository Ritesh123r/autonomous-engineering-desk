"""Browser end-to-end tests. Needs Playwright + Chromium:  pip install playwright && playwright install chromium
Run:  python -m unittest tests.e2e.test_ui -v     (not part of the default stdlib-only suite)
Set E2E_SHOTS=/some/dir to save screenshots.

Any page error or console error fails the test, except Chromium's "Failed to load resource" line, which is
logged for expected 4xx responses (role checks, validation) and for optional endpoints that may 404
(/api/health, /api/metrics, /api/verify, /api/requests/{id}/stream) on older backends.
"""

import os
import shutil
import tempfile
import threading
import unittest
from dataclasses import replace
from pathlib import Path

from desk.api.server import create_server
from desk.app.service import Desk
from desk.config import ROOT, Settings

try:
    from playwright.sync_api import expect, sync_playwright
except ImportError:  # pragma: no cover
    sync_playwright = None

BUG = "The collection dashboard is showing incorrect numbers."


@unittest.skipIf(sync_playwright is None, "playwright not installed")
class UiEndToEnd(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        target = cls.tmp / "target"
        shutil.copytree(ROOT / "target_app", target, ignore=shutil.ignore_patterns("__pycache__", "*.db"))
        desk = Desk(cls.tmp / "desk.db", target)
        cls.server = create_server(replace(Settings.from_env(), port=0), desk)
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()
        cls.shots = os.environ.get("E2E_SHOTS")

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()
        cls.server.shutdown()
        cls.server.server_close()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self):
        self.ctx = self.browser.new_context(viewport={"width": 1280, "height": 900}, color_scheme="light")
        self.page = self.ctx.new_page()
        self.errors = []
        self.page.on("pageerror", lambda e: self.errors.append(f"pageerror: {e}"))
        self.page.on(
            "console",
            lambda m: m.type == "error" and "Failed to load resource" not in m.text and self.errors.append(m.text),
        )
        self.page.goto(self.base)
        expect(self.page.locator("#actor option")).to_have_count(4)

    def tearDown(self):
        if self.shots:
            Path(self.shots).mkdir(parents=True, exist_ok=True)
            self.page.screenshot(path=f"{self.shots}/{self._testMethodName}.png", full_page=True)
        self.ctx.close()
        self.assertEqual(self.errors, [], "browser errors")

    # ---- helpers
    @property
    def next(self):
        return self.page.locator("#detail .next")

    def as_(self, actor):
        self.page.select_option("#actor", actor)

    def btn(self, name):
        return self.page.get_by_role("button", name=name, exact=True)

    def click(self, name):
        self.btn(name).click()

    def confirm(self, name):
        dialog = self.page.get_by_role("dialog")
        expect(dialog).to_be_visible()
        dialog.get_by_role("button", name=name, exact=True).click()
        expect(self.page.locator("#dialogOverlay")).to_be_hidden()

    def state(self, value):
        expect(self.page.locator("#detail .d-meta .pill")).to_have_attribute("data-state", value)

    def toast(self, text):
        expect(self.page.locator("#toasts")).to_contain_text(text)

    def tab(self, name):
        self.page.locator(f'#detail [data-tab="{name}"]').click()
        expect(self.page.locator(f'#detail [data-tab="{name}"]')).to_have_attribute("aria-selected", "true")
        return self.page.locator("#tabpanel")

    def narrow(self):
        return self.page.viewport_size["width"] <= 1080

    def scenario(self, name):
        if self.narrow():
            self.page.locator("#navToggle").click()
        self.page.locator(f'#scenarios [data-s="{name}"]').click()

    def new_request(self, text):
        self.page.locator("#newBtn").click()
        self.page.fill("#newText", text)
        self.click("Create request")

    def server_says(self, path, actor, body=None):
        """POST straight to the API as `actor` and return the error text (server-side role enforcement)."""
        rid = self.page.locator("#detail .id-chip").inner_text().strip()
        return self.page.evaluate(
            """async ([url, actor, body]) => {
                const r = await fetch(url, {method: 'POST', headers: {'Content-Type': 'application/json', 'X-Actor': actor}, body: JSON.stringify(body)});
                const d = await r.json(); return r.status + ' ' + (d.error || '');
            }""",
            [f"/api/requests/{rid}/{path}", actor, body or {}],
        )

    def overflow(self):
        return self.page.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")

    def create_bug_ready_for_approval(self):
        self.as_("alex:requester")
        self.new_request(BUG)
        self.state("clarifying")
        self.page.fill("#answer", "Finance shows a lower active total.")
        self.click("Save")
        expect(self.next).to_contain_text("Which screen or report")
        self.page.fill("#answer", "Collections dashboard, supervisors.")
        self.click("Save")
        self.state("ready")
        self.as_("sam:engineer")
        self.click("Investigate")
        self.state("awaiting_approval")

    # ---- cases
    def test_00_empty_state_offers_demo_data(self):
        empty = self.page.locator("#list .list-empty")
        expect(empty).to_contain_text("Your inbox is empty")
        expect(empty.locator("[data-s-empty]")).to_have_count(5)
        empty.locator("[data-seed]").click()
        self.toast("Demo data loaded")
        self.assertGreaterEqual(self.page.locator("#list .row[data-id]").count(), 5)
        expect(self.page.locator("#countInbox")).not_to_have_text("")

    def test_01_bug_happy_path_with_role_enforcement(self):
        self.create_bug_ready_for_approval()
        inv = self.tab("investigation")
        expect(inv).to_contain_text("Confirmed")
        expect(inv).to_contain_text("ledger.accounts by status")
        expect(self.tab("change")).to_contain_text("status = 'active'")
        expect(self.tab("tests")).to_contain_text("FAIL")
        # The engineer cannot approve: the UI hides the action and the server refuses it anyway.
        expect(self.next).to_contain_text("Waiting on Approver")
        expect(self.btn("Approve change")).to_have_count(0)
        self.assertIn("requires role approver", self.server_says("approve", "sam:engineer"))
        self.state("awaiting_approval")
        self.click("Switch to Jordan")
        expect(self.page.locator("#actor")).to_have_value("jordan:approver")
        self.click("Approve change")
        expect(self.page.get_by_role("dialog")).to_contain_text("sha256:")
        self.confirm("Confirm approval")
        expect(self.next).to_contain_text("Approved")
        self.as_("sam:engineer")
        self.click("Apply & test")
        self.confirm("Confirm & run")
        self.state("pending_validation")
        expect(self.tab("tests")).to_contain_text("PASS")
        expect(self.btn("Confirm fixed")).to_have_count(0)  # only the requester may validate
        expect(self.next).to_contain_text("Waiting on Requester")
        self.assertIn("Only the original requester", self.server_says("validate", "sam:engineer", {"accepted": True}))
        self.as_("alex:requester")
        self.click("Confirm fixed")
        self.state("closed")
        expect(self.tab("activity")).to_contain_text("outcome validated")
        expect(self.page.locator("#detail .stepper .step-done")).to_have_count(6)

    def test_02_reopen_returns_to_ready(self):
        self.create_bug_ready_for_approval()
        self.as_("jordan:approver")
        self.click("Approve change")
        self.confirm("Confirm approval")
        self.click("Apply & test")
        self.confirm("Confirm & run")
        self.state("pending_validation")
        self.as_("alex:requester")
        self.click("Reopen")
        self.state("ready")

    def test_03_fault_injection_escalates_and_retries(self):
        self.create_bug_ready_for_approval()
        self.as_("jordan:approver")
        self.click("Approve change")
        self.confirm("Confirm approval")
        self.click("Apply with fault injection")
        self.confirm("Run with fault")
        self.state("escalated")
        expect(self.next).to_contain_text("Tests failed")
        expect(self.page.locator("#detail .stepper .step-blocked")).to_have_count(1)
        self.as_("sam:engineer")
        self.click("Send back for investigation")
        self.state("ready")

    def test_04_scenario_calling_policy(self):
        self.scenario("calling_policy")
        self.state("resolved_no_change")
        expect(self.tab("investigation")).to_contain_text("CP-12")
        expect(self.next.locator("button")).to_have_count(0)
        expect(self.tab("change")).to_contain_text("No change")

    def test_05_scenario_productivity_prd_review(self):
        self.scenario("productivity")
        self.state("awaiting_review")
        prd = self.tab("prd")
        expect(prd).to_contain_text("12.6")
        expect(prd.locator("pre")).to_have_count(0)  # rendered as a document, not JSON
        self.as_("sam:engineer")
        expect(self.btn("Approve PRD")).to_have_count(0)
        expect(self.next).to_contain_text("Waiting on Owner")
        self.assertIn("requires role owner", self.server_says("review", "sam:engineer", {"approved": True}))
        self.as_("casey:owner")
        self.click("Approve PRD")
        self.state("closed")

    def test_06_scenario_conflict_resolution(self):
        self.scenario("conflict")
        self.state("blocked")
        self.as_("sam:engineer")
        expect(self.page.locator("#decision")).to_have_count(0)
        self.assertIn("requires role owner", self.server_says("resolve", "sam:engineer", {"decision": "x"}))
        self.click("Switch to Casey")
        self.page.fill("#decision", "Show 90 days of payment history only.")
        self.click("Record decision")
        self.state("discovery")
        self.as_("sam:engineer")
        self.click("Draft PRD")
        self.state("awaiting_review")
        expect(self.tab("prd")).to_contain_text("Show 90 days of payment history only.")

    def test_07_scenario_failed_patch(self):
        self.scenario("failed_patch")
        self.state("escalated")
        expect(self.tab("investigation")).to_contain_text("Fault injection")
        expect(self.tab("tests")).to_contain_text("FAIL")

    def test_08_scenario_dashboard_bug_and_raise_conflict_from_ui(self):
        self.scenario("dashboard_bug")
        self.state("awaiting_approval")
        self.scenario("productivity")
        self.state("awaiting_review")
        self.page.get_by_text("Raise a requirements conflict").click()
        self.page.fill("#ca", "Agents see everything")
        self.page.fill("#cb", "Agents see nothing")
        self.click("Raise conflict")
        self.state("blocked")
        expect(self.next).to_contain_text("Agents see nothing")

    def test_09_validation_errors_and_request_list(self):
        self.page.locator("#newBtn").click()
        self.click("Create request")
        self.toast("A request description is required")
        expect(self.page.get_by_role("dialog")).to_be_visible()  # stays open so nothing typed is lost
        self.page.fill("#newText", BUG)
        self.click("Create request")
        self.state("clarifying")
        self.click("Save")
        self.toast("An answer is required")
        # The new request is the selected row (list order can tie on second-precision timestamps).
        selected = self.page.locator("#list .row.selected[data-id]")
        expect(selected).to_contain_text(BUG)
        rid = selected.get_attribute("data-id")
        self.scenario("calling_policy")
        self.state("resolved_no_change")
        self.page.locator(f'#list .row[data-id="{rid}"]').click()
        self.state("clarifying")
        expect(self.page.locator(f'#list .row[data-id="{rid}"]')).to_have_attribute("aria-selected", "true")

    def test_10_hostile_input_is_escaped(self):
        self.new_request('<img src=x onerror="window.__xss=1"> dashboard is wrong')
        self.state("clarifying")
        self.page.keyboard.press("Control+k")
        self.page.fill("#paletteInput", "dashboard is wrong")
        self.page.keyboard.press("Escape")
        self.assertIsNone(self.page.evaluate("window.__xss"))
        expect(self.page.locator("#detail h1")).to_contain_text("<img")
        expect(self.page.locator("#list .row.selected .row-title")).to_contain_text("<img")

    def test_11_mobile_layout_has_no_horizontal_scroll(self):
        self.page.set_viewport_size({"width": 375, "height": 800})
        self.scenario("dashboard_bug")
        self.state("awaiting_approval")
        self.tab("change")
        self.assertLessEqual(self.overflow(), 0)
        self.tab("investigation")
        self.assertLessEqual(self.overflow(), 0)
        self.page.locator("#detail [data-back]").click()
        expect(self.page.locator("#list")).to_be_visible()
        self.assertLessEqual(self.overflow(), 0)
        self.page.goto(self.base + "/#/metrics")
        expect(self.page.locator(".kpi").first).to_be_visible()
        self.assertLessEqual(self.overflow(), 0)

    def test_12_actor_choice_persists_on_reload(self):
        self.as_("casey:owner")
        self.page.reload()
        expect(self.page.locator("#actor")).to_have_value("casey:owner")
        expect(self.page.locator("#actorAvatar")).to_have_text("C")

    def test_13_failed_action_keeps_input_and_reenables_buttons(self):
        self.scenario("conflict")
        self.state("blocked")
        self.as_("casey:owner")
        held = []  # hold the request open until the in-flight state has been checked
        self.page.route("**/api/requests/*/resolve", lambda route: held.append(route))
        self.page.fill("#decision", "Keep this text")
        # Two clicks in the same tick: the second must be ignored (no double submit).
        self.page.evaluate("() => { const b = document.querySelector('[data-act=resolve]'); b.click(); b.click(); }")
        expect(self.page.locator("#detail")).to_have_attribute("aria-busy", "true")
        expect(self.btn("Record decision")).to_be_disabled()
        expect(self.page.locator('#scenarios [data-s="conflict"]')).to_be_disabled()
        for _ in range(40):
            if held:
                break
            self.page.wait_for_timeout(50)
        self.assertEqual(len(held), 1)
        held[0].fulfill(status=403, content_type="application/json", body='{"error": "Simulated: requires role owner"}')
        self.toast("requires role owner")
        expect(self.page.locator("#decision")).to_have_value("Keep this text")
        expect(self.page.locator("#detail")).to_have_attribute("aria-busy", "false")
        expect(self.btn("Record decision")).to_be_enabled()
        expect(self.page.locator('#scenarios [data-s="conflict"]')).to_be_enabled()
        self.assertEqual(len(held), 1)

    def test_14_mobile_selected_request_in_first_viewport(self):
        self.page.set_viewport_size({"width": 375, "height": 700})
        for _ in range(3):
            self.scenario("calling_policy")
            self.state("resolved_no_change")
        self.scenario("dashboard_bug")
        self.state("awaiting_approval")
        box = self.page.locator("#detail h1").bounding_box()
        self.assertGreaterEqual(box["y"], 0)
        self.assertLess(box["y"] + box["height"], 700)  # bounding_box is viewport-relative
        self.assertLessEqual(self.overflow(), 0)

    def test_15_activity_summarises_events_and_tabs_are_accessible(self):
        self.scenario("dashboard_bug")
        self.state("awaiting_approval")
        expect(self.page.get_by_role("tablist")).to_be_visible()
        act = self.tab("activity")
        expect(self.page.get_by_role("tab", name="Activity")).to_have_attribute("aria-selected", "true")
        expect(act).to_contain_text("ledger.accounts by status")
        expect(act).to_contain_text("reproduction before patch · FAIL")
        expect(act.locator(".act-day").first).to_be_visible()  # grouped by day
        # Arrow keys move between tabs (roving tabindex), wrapping at the ends.
        self.page.get_by_role("tab", name="Activity").focus()
        self.page.keyboard.press("ArrowRight")
        expect(self.page.get_by_role("tab", name="Overview")).to_have_attribute("aria-selected", "true")
        expect(self.page.get_by_role("tab", name="Overview")).to_be_focused()
        # Number keys switch tabs too.
        self.page.locator("#detail").focus()
        self.page.keyboard.press("4")
        expect(self.page.get_by_role("tab", name="Tests")).to_have_attribute("aria-selected", "true")

    # ---- new UI capabilities
    def test_16_command_palette_navigates_and_runs_actions(self):
        self.page.keyboard.press("Control+k")
        palette = self.page.get_by_role("dialog", name="Command palette")
        expect(palette).to_be_visible()
        expect(self.page.locator("#paletteInput")).to_be_focused()
        self.page.keyboard.type("calling")
        expect(self.page.locator("#paletteList .pal-item").first).to_contain_text("Calling policy")
        self.page.keyboard.press("Enter")
        expect(palette).to_be_hidden()
        self.state("resolved_no_change")
        self.page.keyboard.press("Control+k")
        self.page.keyboard.type("go metrics")
        self.page.keyboard.press("Enter")
        expect(self.page).to_have_url(f"{self.base}/#/metrics")
        expect(self.page.locator(".kpi").first).to_be_visible()
        # Escape closes without running anything.
        self.page.keyboard.press("Control+k")
        expect(palette).to_be_visible()
        self.page.keyboard.press("Escape")
        expect(palette).to_be_hidden()

    def test_17_j_k_keyboard_navigation(self):
        self.scenario("calling_policy")
        self.state("resolved_no_change")
        self.scenario("productivity")
        self.state("awaiting_review")
        self.page.goto(self.base + "/#/inbox")
        rows = self.page.locator("#list .row[data-id]")
        expect(rows.nth(1)).to_be_visible()
        selected = self.page.locator('#list .row[aria-selected="true"]')
        chip = self.page.locator("#detail .id-chip")
        self.page.locator("body").press("j")
        expect(selected).to_have_count(1)
        first = selected.get_attribute("data-id")
        expect(chip).to_have_text(first)
        self.page.locator("body").press("j")
        expect(selected).not_to_have_attribute("data-id", first)
        second = selected.get_attribute("data-id")
        expect(chip).to_have_text(second)
        self.page.locator("body").press("k")
        expect(selected).to_have_attribute("data-id", first)
        expect(chip).to_have_text(first)
        # "/" focuses the filter; typing filters the list.
        self.page.locator("body").press("/")
        expect(self.page.locator("#search")).to_be_focused()
        self.page.keyboard.type("productivity")
        expect(rows.first).to_contain_text("productivity")

    def test_18_metrics_screen_renders_kpis_and_charts(self):
        self.scenario("dashboard_bug")
        self.page.locator('[data-nav="metrics"]').click()
        expect(self.page.locator("#page h1")).to_have_text("Metrics")
        expect(self.page.locator(".kpi")).to_have_count(8)
        expect(self.page.locator(".kpis")).to_contain_text("Automation rate")
        expect(self.page.locator(".kpis")).to_contain_text("SLA attainment")
        expect(self.page.locator('svg.chart[role="img"]').first).to_be_visible()
        expect(self.page.locator("svg.chart title").first).not_to_have_text("")
        self.page.locator('[data-nav="audit"]').click()
        expect(self.page.locator("#page h1")).to_have_text("Audit")
        expect(self.page.locator("#page")).to_contain_text("request created")

    def test_19_diff_viewer_line_numbers_and_split_toggle(self):
        self.scenario("dashboard_bug")
        self.tab("change")
        expect(self.page.locator(".diff-file")).to_have_count(2)
        expect(self.page.locator(".diff-file-head").first).to_contain_text("dashboard.py")
        expect(self.page.locator(".diff tr.d-add").first).to_be_visible()
        nums = self.page.locator(".diff td.ln").all_inner_texts()
        self.assertIn("9", nums)
        expect(self.page.locator(".fp-chip")).to_contain_text("sha256:")
        self.click("Split")
        expect(self.page.locator("table.diff-split").first).to_be_visible()
        self.page.locator("#detail").focus()
        self.page.keyboard.press("s")
        expect(self.page.locator("table.diff-unified").first).to_be_visible()

    def test_20_dark_mode_toggle_persists(self):
        html = self.page.locator("html")
        self.page.locator("#themeToggle").click()
        expect(html).to_have_attribute("data-theme", "dark")
        bg = self.page.evaluate("getComputedStyle(document.body).backgroundColor")
        self.assertEqual(bg, "rgb(18, 17, 16)")
        self.page.reload()
        expect(html).to_have_attribute("data-theme", "dark")
        self.page.locator("#themeToggle").click()
        expect(html).to_have_attribute("data-theme", "light")

    def test_21_shortcut_sheet_and_composer_keys(self):
        self.page.locator("body").press("?")
        dialog = self.page.get_by_role("dialog")
        expect(dialog).to_contain_text("Keyboard shortcuts")
        self.page.keyboard.press("Escape")
        expect(dialog).to_be_hidden()
        self.page.locator("body").press("c")
        expect(self.page.locator("#newText")).to_be_focused()
        self.page.keyboard.type(BUG)
        self.page.keyboard.press("Control+Enter")
        self.state("clarifying")
        # "a" runs the next action: with an empty answer it focuses the field instead of submitting.
        self.page.locator("#detail").focus()
        self.page.keyboard.press("a")
        expect(self.page.locator("#answer")).to_be_focused()

    def test_22_investigation_evidence_chips_and_priority_sla(self):
        """Needs backend fields: hypothesis supports[] and request priority/sla. Skips the parts it cannot check."""
        self.scenario("dashboard_bug")
        self.state("awaiting_approval")
        view = self.page.evaluate(
            "async () => (await fetch('/api/requests/' + document.querySelector('#detail .id-chip').textContent.trim())).json()"
        )
        inv = self.tab("investigation")
        expect(inv.locator(".ev").first).to_be_visible()
        expect(inv.locator(".hyp").first).to_be_visible()
        chips = inv.locator(".ev-chip")
        if chips.count():
            ref = chips.first.get_attribute("data-ev-ref")
            chips.first.click()
            expect(self.page.locator(f"#ev-{ref}")).to_have_class("ev flash")
        if view.get("priority"):
            expect(self.page.locator("#detail .d-meta .prio")).to_contain_text(view["priority"])
            expect(self.page.locator("#list .row.selected .prio")).to_be_visible()
        if (view.get("sla") or {}).get("state"):
            expect(self.page.locator("#detail .d-meta .sla")).to_be_visible()
        if not chips.count() or not view.get("priority"):
            self.skipTest("backend does not yet send hypothesis citations and/or priority/SLA")
