"""ONI Celestial shell: install/remove, navigation, Studio controls, and LCD output continuity across theme switches."""
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtWidgets import QApplication, QPushButton, QToolButton
    HAS_QT = True
except ImportError:
    HAS_QT = False


class NullSender:
    enabled = True
    def __init__(self): self.frames = 0
    def __call__(self, frame): self.frames += 1; return frame.total_bytes
    def close(self): pass


@unittest.skipUnless(HAS_QT, "PySide6 unavailable")
class CelestialShellTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory(); self.senders = {}
        self.patches = [patch.dict(os.environ, {"LOCALAPPDATA": self.folder.name}),
                        patch("thermalright_lcd.gui.build_gui_sender", side_effect=lambda device: self.senders.setdefault(device, NullSender())),
                        # a modal box would block an off-screen test forever: fail loudly instead
                        patch("PySide6.QtWidgets.QMessageBox.critical", side_effect=lambda *a, **k: self.fail(f"message box: {a[1:3]}")),
                        patch("PySide6.QtWidgets.QMessageBox.warning", side_effect=lambda *a, **k: self.fail(f"message box: {a[1:3]}"))]
        for item in self.patches: item.start()
        from thermalright_lcd.gui import MainWindow
        self.window = MainWindow(); self.window.resize(1672, 941); self.window.show(); self.app.processEvents()

    def tearDown(self):
        self.window.shutdown(); self.window.deleteLater(); self.app.processEvents()
        # processEvents() outside an event loop does not run deferred deletes: without this every test leaked a whole
        # Celestial window (~2,500 widgets) and each later global stylesheet repolish touched all of them
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        for item in reversed(self.patches): item.stop()
        self.folder.cleanup()

    def pump(self, seconds=.05):
        end = time.monotonic() + seconds
        while time.monotonic() < end: self.app.processEvents(); time.sleep(.01)

    def test_theme_switch_installs_and_removes_the_shell_and_returns_borrowed_editor_widgets(self):
        w = self.window; editor = w.sensor_theme_editor
        parents = {name: getattr(editor, name).parentWidget() for name in ("canvas", "properties", "layers", "components", "theme_list")}
        w.set_theme("ONI Celestial"); self.pump()
        self.assertTrue(w.celestial_controller.active); self.assertFalse(w.sidebar.isVisible()); self.assertTrue(w.celestial_rail.isVisible())
        self.assertFalse(w.pages.isVisible())   # the classic page stack is hosted, untouched, inside the Celestial shell
        w.celestial_controller.navigate("studio"); self.pump(.2)
        self.assertIs(w.celestial_shell.stack.currentWidget(), w.celestial_studio)
        self.assertTrue(w.celestial_studio.isAncestorOf(editor.canvas))
        w.celestial_controller.navigate("home"); self.pump()
        for name, parent in parents.items(): self.assertIs(getattr(editor, name).parentWidget(), parent, name)
        w.celestial_controller.navigate("studio"); self.pump()
        w.set_theme("ONI Blue"); self.pump()
        self.assertFalse(w.celestial_controller.active); self.assertTrue(w.sidebar.isVisible()); self.assertFalse(hasattr(w, "celestial_studio"))
        for name, parent in parents.items(): self.assertIs(getattr(editor, name).parentWidget(), parent, name)
        # Leaving Celestial from the Display Studio lands on its classic equivalent, the Sensor Studio editor.
        self.assertTrue(w.pages.isVisible()); self.assertEqual(w.pages.currentIndex(), 2); self.assertIs(w.sensor_theme_workspace.stack.currentWidget(), editor)

    def test_every_rail_destination_and_studio_control_works(self):
        w = self.window; editor = w.sensor_theme_editor; editor.prompt_handler = lambda _a: "discard"
        w.set_theme("ONI Celestial"); self.pump()
        controller = w.celestial_controller
        for key in controller.NAV_PAGES:
            w.celestial_rail.buttons[key].click(); self.pump()
            self.assertIs(w.celestial_shell.stack.currentWidget(), controller.pages[key], key)   # Celestial-native page
            self.assertTrue(w.celestial_rail.buttons[key].isChecked(), key)
        for key in ("displays", "diagnostics"):   # also Celestial-native (no classic page is shown in Celestial)
            controller.navigate(key); self.pump()
            self.assertIs(w.celestial_shell.stack.currentWidget(), controller.pages[key], key); self.assertFalse(w.pages.isVisible(), key)
        w.select_page(8, open_dialog=False); self.pump()   # classic flows (e.g. "Manage") land on the Celestial equivalent
        self.assertIs(w.celestial_shell.stack.currentWidget(), controller.pages["displays"])
        panel = controller.pages["displays"].panels["0416:5408"]; panel.outputs.buttons["stopped"].click(); self.pump()
        self.assertEqual(w.card_by_id["0416:5408"].output_selector.currentData(), "stopped")
        panel.fits.buttons["Fill"].click(); self.assertEqual(w.card_by_id["0416:5408"].mode.currentText(), "Fill")
        panel.brightness.setValue(60); self.assertEqual(w.card_by_id["0416:5408"].brightness_slider.value(), 60)
        # Frame-rate menu: only rates this panel was physically measured to sustain, plus target / measured / max line.
        labels = [panel.fps.itemData(i) for i in range(panel.fps.count())]
        self.assertIn("40", labels); self.assertNotIn("50", labels); self.assertNotIn("60", labels)
        panel._fps_chosen(labels.index("20")); self.assertEqual(w.card_by_id["0416:5408"].fps.currentText(), "20")
        self.assertIn("Target 20 FPS", panel.rate_line.text()); self.assertIn("Panel max ~42.4 FPS", panel.rate_line.text())
        small = controller.pages["displays"].panels["0416:5302"]; small.quality.setCurrentText("Extreme FPS"); self.pump()
        self.assertIn("50", [small.fps.itemData(i) for i in range(small.fps.count())])
        small.quality.setCurrentText("Balanced"); self.pump()
        self.assertNotIn("40", [small.fps.itemData(i) for i in range(small.fps.count())])
        w.celestial_rail.buttons["studio"].click(); self.pump(.2)
        studio = w.celestial_studio; self.assertIs(w.celestial_shell.stack.currentWidget(), studio)
        calls = []
        with patch.object(editor, "open_theme", side_effect=lambda *a: calls.append("open")), \
             patch.object(editor, "new_project_from_media", side_effect=lambda *a, **k: calls.append("media")), \
             patch.object(editor, "import_background", side_effect=lambda *a: calls.append("import")), \
             patch.object(editor, "apply_to_display", side_effect=lambda *a: calls.append("apply")):
            for button in (studio.open_project, studio.from_media, studio.apply_button, studio.media_browse): button.click(); self.pump()
        self.assertEqual(calls, ["open", "media", "apply", "import"])
        with patch("thermalright_lcd.studio.page.QInputDialog.getText", return_value=("Celestial Test", True)), \
             patch("thermalright_lcd.studio.page.QInputDialog.getItem", side_effect=lambda _p, _t, _l, items, *a: (items[0], True)):
            studio.new_project.click(); self.pump()
        self.assertEqual(editor.document.theme.name, "Celestial Test")
        count = len(editor.document.theme.elements)
        rows = [studio.widget_list.item(i) for i in range(studio.widget_list.count()) if studio.widget_list.item(i).data(256) != "@media"]
        for row in rows: studio.widget_list.itemActivated.emit(row); self.pump()
        self.assertEqual(len(editor.document.theme.elements), count + len(rows))
        count += len(rows) - 1
        self.assertTrue(studio.undo.isEnabled()); studio.undo.click(); self.pump(); self.assertEqual(len(editor.document.theme.elements), count)
        studio.redo.click(); self.pump(); self.assertEqual(len(editor.document.theme.elements), count + 1)
        zoom = editor.zoom_label.text(); studio.zoom_in.click(); self.pump(); self.assertNotEqual(editor.zoom_label.text(), zoom)
        studio.zoom_out.click(); studio.fit.click(); self.pump()
        grid = editor.grid_toggle.isChecked(); studio.grid.click(); self.pump(); self.assertNotEqual(editor.grid_toggle.isChecked(), grid)
        for key, tab in studio.tabs.items(): tab.click(); self.pump(); self.assertTrue(tab.isChecked(), key)
        for key, tab in studio.inspector_tabs.items(): tab.click(); self.pump(); self.assertTrue(tab.isChecked(), key)
        studio.search.setText("gauge"); self.assertEqual([studio.widget_list.item(i).isHidden() for i in range(studio.widget_list.count())].count(False), 1); studio.search.clear()
        # Choosing the 6.86" target also switches the canvas; the editor asks whether to scale the layout.
        # The question is answered here ("Keep coordinates") so the modal box cannot block an off-screen run.
        asked = []
        def keep_coordinates(box):
            asked.append(box.text())
            for button in box.buttons():
                if button.text() == "Keep coordinates": button.click()
            return 0
        with patch("thermalright_lcd.studio.page.QMessageBox.exec", new=keep_coordinates):
            studio.target.setCurrentIndex(1)
        self.assertEqual(editor.apply_target.currentIndex(), 1); self.assertEqual(len(asked), 1)
        self.assertEqual(editor.document.theme.canvas.preset, "0416:5302")
        studio.refresh_rate.setCurrentIndex(0); self.assertEqual(editor.apply_fps.currentIndex(), 0)
        studio.fit_mode.setCurrentIndex(1); self.assertEqual(editor.background_fit.currentText(), "contain")
        studio.sensor_mode.setCurrentText("Missing Data"); self.assertEqual(editor.preview_mode.currentText(), "Missing Data")
        studio.preview_button.click(); self.pump(); self.assertEqual(editor.preview_mode.currentText(), "Live Sensors"); studio.preview_button.click()
        studio.refresh_status()
        for button in studio.findChildren(QPushButton) + studio.findChildren(QToolButton):
            self.assertTrue(button.text() or button.toolTip() or button.accessibleName(), button.objectName())

    def test_switching_theme_never_interrupts_lcd_media_output(self):
        import cv2, numpy as np
        w = self.window
        video = Path(self.folder.name) / "clip.mp4"; writer = cv2.VideoWriter(str(video), cv2.VideoWriter_fourcc(*"mp4v"), 24, (320, 120))
        for index in range(48): writer.write(np.full((120, 320, 3), (index * 5) % 255, np.uint8))
        writer.release()
        stored = w._sensor_theme_store().get("oni-apex-916"); card = w.card_by_id["0416:5408"]; card.load(video)
        w.apply_sensor_theme_overlay(stored.theme, stored.root, ("0416:5408",), 5); self.pump(1.0)
        scheduler = card.scheduler; sender = self.senders["0416:5408"]; self.assertIsNotNone(scheduler)
        for name in ("ONI Celestial", "ONI Blue", "ONI Celestial"):
            before = sender.frames; w.set_theme(name); self.pump(.6)
            self.assertIs(card.scheduler, scheduler); self.assertTrue(scheduler.is_active); self.assertGreater(sender.frames, before + 3, name)
        w.celestial_controller.navigate("studio"); self.pump(.6); before = sender.frames; self.pump(.6); self.assertGreater(sender.frames, before + 3)

    def test_every_celestial_button_does_something_and_there_is_no_sound_control(self):
        w = self.window; w.set_theme("ONI Celestial"); self.pump(); w.celestial_controller.navigate("studio"); self.pump(.2)
        studio = w.celestial_studio
        self.assertFalse(hasattr(studio, "mute")); self.assertFalse(hasattr(studio, "volume"))   # ONI has no audio output
        roots = (studio, studio.title_card, studio.target_panel, w.celestial_rail, w.celestial_controller.controls, *w.celestial_controller.pages.values())
        for root in roots:
            for button in root.findChildren(QPushButton):
                if button.parent() is not None and button.parent().inherits("QComboBox"): continue
                wired = sum(button.receivers(signal) for signal in ("2clicked()", "2clicked(bool)", "2toggled(bool)"))
                self.assertGreater(wired, 0, f"decorative button without a function: {button.text() or button.toolTip() or button.objectName()}")

    def test_loop_setting_is_saved_and_reaches_the_lcd_output(self):
        import cv2, numpy as np
        w = self.window; editor = w.sensor_theme_editor; editor.prompt_handler = lambda _a: "discard"
        video = Path(self.folder.name) / "clip.mp4"; writer = cv2.VideoWriter(str(video), cv2.VideoWriter_fourcc(*"mp4v"), 24, (320, 120))
        for index in range(24): writer.write(np.full((120, 320, 3), (index * 9) % 255, np.uint8))
        writer.release()
        w.set_theme("ONI Celestial"); self.pump(); w.celestial_controller.navigate("studio"); self.pump(.2)
        self.assertTrue(editor.new_project_from_media(video, "0416:5408")); self.pump(.3)
        studio = w.celestial_studio; self.assertTrue(studio.loop.isEnabled())
        studio.loop.setChecked(False); self.pump(.2)
        self.assertFalse(editor.document.theme.background_media_loop); self.assertFalse(studio.loop_button.isChecked())
        studio.loop_button.click(); self.pump(.2); self.assertTrue(editor.document.theme.background_media_loop); self.assertTrue(studio.loop.isChecked())
        studio.loop.setChecked(False); self.pump(.2)
        w._start_sensor_theme_output("0416:5408", editor.document.theme, editor.document.asset_root, 5, editor.document.theme.id, save=False)
        card = w.card_by_id["0416:5408"]; self.pump(.5)
        self.assertFalse(card.media_loop); self.assertFalse(card._scheduler_key[-1])
        studio.refresh_status(); self.assertIn("plays once", studio.lcd_rate.text())

    def test_character_art_keeps_its_aspect_ratio_and_face_at_every_window_size(self):
        from thermalright_lcd.celestial import ART_H, ART_W, HEADER_FACE_BOX, SCALE, BannerArt, scale_for
        cases = ((1280, 800), (1672, 941), (1920, 1080), (2560, 1440), (3840, 2160), (5120, 1440), (3440, 1440))
        for window_w, window_h in cases:
            SCALE.value = scale_for(window_w, window_h); art = BannerArt(round(190 * SCALE.value)); width = window_w - round(250 * SCALE.value)
            rect = art.art_geometry(width)
            self.assertAlmostEqual(rect.width() / rect.height(), ART_W / ART_H, places=3)          # uniform scale only, never stretched
            self.assertLessEqual(rect.height() / ART_H, BannerArt.MAX_ART_SCALE + 1e-6)              # never balloons / blurs on 4K
            face = (rect.left() + HEADER_FACE_BOX[0] * rect.width(), rect.top() + HEADER_FACE_BOX[1] * rect.height(),
                    rect.left() + HEADER_FACE_BOX[2] * rect.width(), rect.top() + HEADER_FACE_BOX[3] * rect.height())
            self.assertGreaterEqual(face[0], -.5, (window_w, window_h)); self.assertLessEqual(face[2], width + .5, (window_w, window_h))
            self.assertLessEqual(face[3], 190 * SCALE.value + .5, (window_w, window_h))                # the face ends above the title card / buttons
            if rect.width() < width: self.assertAlmostEqual(rect.left(), (width - rect.width()) / 2, places=3)   # wide: centred over the sky layer
        SCALE.value = 1.0
        self.assertEqual([scale_for(*size) for size in cases], [.9, 1.0, 1.1, 1.5, 2.2, 1.5, 1.5])

    def test_celestial_scales_with_the_window_and_rebuilds_without_touching_output(self):
        w = self.window; w.set_theme("ONI Celestial"); self.pump(); controller = w.celestial_controller
        rail_width = w.celestial_rail.width(); w.resize(2560, 1440); self.pump(.6)
        self.assertEqual(controller.scale, 1.5); self.assertGreater(w.celestial_rail.width(), rail_width * 1.4)
        controller.navigate("studio"); self.pump(.3); w.resize(1672, 941); self.pump(.6)
        self.assertEqual(controller.scale, 1.0); self.assertIs(w.celestial_shell.stack.currentWidget(), w.celestial_studio)   # same page after the rebuild
        self.assertTrue(w.celestial_studio.isAncestorOf(w.sensor_theme_editor.canvas))

    # ---- Supported Devices ------------------------------------------------------------------------------------------
    def _devices_page(self):
        w = self.window; w.set_theme("ONI Celestial"); self.pump(); controller = w.celestial_controller
        w.celestial_rail.buttons["devices"].click(); self.pump(.2)
        page = controller.pages["devices"]; self.assertIs(w.celestial_shell.stack.currentWidget(), page); return w, controller, page

    def test_supported_devices_is_in_the_rail_below_display_controls_and_lists_only_verified_models(self):
        from thermalright_lcd.celestial.shell import CelestialRail
        from thermalright_lcd.devices.catalog import catalog_models
        keys = [item[0] for item in CelestialRail.ITEMS]; self.assertEqual(keys.index("devices"), keys.index("displays") + 1)
        w, controller, page = self._devices_page(); self.assertTrue(w.celestial_rail.buttons["devices"].isChecked())
        verified = {identifier for model in catalog_models() if model.status == "Verified" for identifier in model.identifiers}
        self.assertEqual(set(page.cards), {"0416:5408", "0416:5302"}); self.assertEqual(set(page.cards), verified)   # one registry, no second list
        big, small = page.cards["0416:5408"], page.cards["0416:5302"]
        self.assertEqual(big.spec_values["resolution"][1].text(), "1920 × 462 px"); self.assertEqual(small.spec_values["resolution"][1].text(), "1280 × 480 px")
        self.assertIn("9.16", big.spec_values["size"][1].text()); self.assertIn("6.86", small.spec_values["size"][1].text())
        self.assertTrue(big.spec_values["connection"][1].text().startswith("WinUSB")); self.assertTrue(small.spec_values["connection"][1].text().startswith("HID"))
        self.assertIn("0416:5408", big.spec_values["usb"][1].text()); self.assertFalse(big.spec_values["firmware"][1].isVisible())   # no firmware data: no invented value
        def pills(card): return [widget.text() for widget in card._fps.findChildren(type(card.status)) if widget.objectName() == "celPill"]
        self.assertIn("1 FPS", pills(big)); self.assertIn("40 FPS", pills(big)); self.assertNotIn("50 FPS", pills(big))   # measured: 9.16 completes ~42.4
        self.assertIn("50 FPS", pills(small)); self.assertNotIn("60 FPS", pills(small))
        for card in (big, small): self.assertEqual(card.status.text().split(" ·")[0], "Connected")

    def test_selecting_a_device_never_sends_output_and_opens_its_display_controls(self):
        w, controller, page = self._devices_page(); card = w.card_by_id["0416:5302"]; sent = []
        with patch.object(card.session, "set_media", side_effect=lambda *a, **k: sent.append(a)), patch.object(card, "play", side_effect=lambda *a, **k: sent.append("play")):
            page.cards["0416:5302"].select_button.click(); self.pump(.2)
            self.assertEqual(controller.selected_display(), "0416:5302"); self.assertTrue(page.cards["0416:5302"].selected_badge.isVisible())
            self.assertFalse(page.cards["0416:5408"].selected_badge.isVisible()); self.assertEqual(page.cards["0416:5302"].select_button.text(), "Selected")
            page.cards["0416:5302"].controls_button.click(); self.pump(.2)
        self.assertEqual(sent, [])   # a UI choice only: no frame, no play
        self.assertIs(w.celestial_shell.stack.currentWidget(), controller.pages["displays"]); self.assertTrue(controller.pages["displays"].panels["0416:5302"].property("selected"))
        controller.navigate("home"); self.pump(.2); self.assertEqual(controller.pages["home"].selected, "0416:5302")   # one selection across pages
        w.resize(2560, 1440); self.pump(.7); self.assertEqual(controller.scale, 1.5); self.assertEqual(controller.selected_display(), "0416:5302")   # survives the rebuild

    def test_supported_devices_shows_disconnected_and_unverified_displays_and_refreshes(self):
        from thermalright_lcd.supported_displays import LiveDisplayState
        w, controller, page = self._devices_page()
        states = (LiveDisplayState("a", "0416:5408", "Trofeo Vision 9.16 LCD", True, False, "trofeo-vision-916"), LiveDisplayState("b", "1234:5678", "", True, False, ""))
        with patch.object(w, "_supported_display_live_states", return_value=states):
            page.refresh(); self.pump()
            small = page.cards["0416:5302"]
            self.assertEqual(small.status.text(), "Disconnected"); self.assertFalse(small.controls_button.isEnabled()); self.assertFalse(small.select_button.isEnabled())
            self.assertTrue(small.property("offline")); self.assertIn("expected", small.spec_values["connection"][1].text())
            self.assertEqual(len(page.unverified), 1); self.assertTrue(page.other_head.isVisible()); self.assertIn("not verified", page.summary.text())
            self.assertIn("1234:5678", " ".join(widget.text() for widget in page.unverified[0].findChildren(type(small.status))))
        with patch.object(w, "_supported_display_live_states", return_value=()):
            page.refresh(); self.pump(); self.assertEqual(page.cards["0416:5408"].status.text(), "Disconnected"); self.assertFalse(page.other_head.isVisible())
        with patch.object(w, "scan_for_displays", return_value=True) as scan:
            page.scan_button.click(); self.assertEqual(scan.call_count, 1)

    def test_supported_devices_lists_the_whole_catalog_with_classic_filters_details_and_tools(self):
        from thermalright_lcd.devices.catalog import catalog_models
        from thermalright_lcd.supported_displays import LiveDisplayState
        w, controller, page = self._devices_page(); browser = page.catalog; models = catalog_models()
        self.assertEqual(browser.list.count(), len(models))   # every model of the one catalog, nothing invented
        self.assertIn(f"{len(models)} catalog models", browser.summary.text())
        shown = {browser.list.item(i).data(0x0100).model.key for i in range(browser.list.count())}; self.assertEqual(shown, {model.key for model in models})
        browser.status_filter.setCurrentText("Experimental"); self.pump()
        self.assertEqual(browser.list.count(), sum(model.status == "Experimental" for model in models))
        browser.status_filter.setCurrentText("All"); browser.search.setText("trofeo-vision-686"); self.pump()   # catalog key: 0416:5302 is shared by 17 reference models
        self.assertEqual(browser.list.count(), 1); details = browser.details.text()
        browser.search.setText("0416:5302"); self.pump(); self.assertGreater(browser.list.count(), 1)   # VID:PID search finds every model on that identity
        browser.search.setText("trofeo-vision-686"); self.pump()
        for text in ("VID:PID", "0416:5302", "1280 × 480", "RUNTIME CAPABILITY", "Verified"): self.assertIn(text, details)
        browser.search.clear(); manufacturer = models[-1].manufacturer; browser.brand_filter.setCurrentText(manufacturer); self.pump()
        self.assertEqual(browser.list.count(), sum(model.manufacturer == manufacturer for model in models)); browser.brand_filter.setCurrentText("All manufacturers")
        states = (LiveDisplayState("a", "0416:5408", "Trofeo Vision 9.16 LCD", True, True, "trofeo-vision-916"),)
        with patch.object(w, "_supported_display_live_states", return_value=states):
            page.refresh(); self.pump(); browser.connected_only.setChecked(True); self.pump()
            self.assertEqual(browser.list.count(), 1); self.assertIn("ACTIVE", browser.list.item(0).text())
        browser.connected_only.setChecked(False)
        with patch("thermalright_lcd.help_add_display.HelpAddDisplayDialog.exec", return_value=0) as help_exec, patch.object(w, "open_display_manager") as manager:
            browser.help_button.click(); browser.connect_button.click()
        self.assertEqual(help_exec.call_count, 1); self.assertEqual(manager.call_count, 1)   # the existing tools, not copies

    def test_opening_supported_devices_does_not_interrupt_lcd_output(self):
        import cv2, numpy as np
        w = self.window; video = Path(self.folder.name) / "clip.mp4"; writer = cv2.VideoWriter(str(video), cv2.VideoWriter_fourcc(*"mp4v"), 24, (320, 120))
        for index in range(48): writer.write(np.full((120, 320, 3), (index * 5) % 255, np.uint8))
        writer.release(); card = w.card_by_id["0416:5408"]; card.load(video); card.play(); self.pump(.8)
        scheduler = card.scheduler; sender = self.senders["0416:5408"]; self.assertIsNotNone(scheduler)
        w, controller, page = self._devices_page(); before = sender.frames; self.pump(1.2)
        self.assertIs(card.scheduler, scheduler); self.assertTrue(scheduler.is_active); self.assertGreater(sender.frames, before + 5)
        self.assertIn("output active", page.cards["0416:5408"].status.text())
        page.cards["0416:5302"].select_button.click(); page.scan_button.click(); self.pump(.6); self.assertGreater(sender.frames, before + 8); card.stop()

    def test_supported_devices_layout_fits_every_window_size(self):
        from PySide6.QtWidgets import QLabel, QWidget
        w, controller, page = self._devices_page()
        for size in ((1280, 800), (1920, 1080), (2560, 1440), (5120, 1440)):
            w.resize(*size); self.pump(1.0); page = controller.pages["devices"]; controller.navigate("devices"); self.pump(.8)
            viewport = page.scroll.viewport().width(); rail = w.celestial_rail
            for card in page.cards.values():
                detail = (size, w.width(), controller.scale, page.width_units(), card._layout_mode, card.minimumSizeHint().width(), page.content.minimumSizeHint().width())
                self.assertLessEqual(card.width(), viewport, detail); self.assertGreater(card.width(), 300, detail)
                art = card.art.screen_rect(); self.assertAlmostEqual(art.width() / art.height(), card.definition.encoded_size[0] / card.definition.encoded_size[1], places=2)
                for text in card.findChildren(QLabel):
                    if text.isVisible() and not text.wordWrap() and text.text() and "<" not in text.text():
                        self.assertGreaterEqual(text.width() + 2, text.minimumSizeHint().width(), (size, text.text()))
            if size == (5120, 1440): self.assertEqual(page.mode(), "wide")   # two cards side by side
            self.assertEqual([card._layout_mode for card in page.cards.values()], [size != (1280, 800)] * 2, size)   # compact card on small windows
            last = max(button.geometry().bottom() for button in rail.buttons.values()); self.assertLessEqual(last, rail.height(), size)   # all ten destinations reachable

    # ---- cinematic Home, motion modes, transitions, native title areas ------------------------------------------------
    def _motion(self, mode):
        w = self.window; w.set_theme("ONI Celestial"); self.pump(); controller = w.celestial_controller
        controller.pages["settings"].set_motion(mode); self.pump(.3); return w, controller

    def test_motion_mode_is_saved_and_applied_without_touching_output(self):
        import json
        from thermalright_lcd.celestial.motion import MOTION, MODES, resolve
        w, controller = self._motion("Off"); self.assertEqual(w.settings.celestial_motion, "Off"); self.assertEqual(MOTION.mode, "Off")
        saved = json.loads((Path(self.folder.name) / "OniThermalLcd" / "settings.json").read_text(encoding="utf-8")); self.assertEqual(saved["celestial_motion"], "Off")
        self.assertEqual(controller.pages["settings"].motion.currentData(), "Off")   # the rebuilt page shows the saved mode
        controller.pages["settings"].set_motion("Full Cinematic"); self.pump(.3); self.assertEqual(MOTION.mode, "Full Cinematic")
        self.assertIn(resolve(""), MODES); self.assertEqual(resolve("bogus"), resolve(""))

    def test_home_is_a_parallax_scene_with_frosted_glass_over_the_original_artwork(self):
        from thermalright_lcd.celestial.cinematic import GlassFrame
        from thermalright_lcd.celestial.kit import BannerArt
        from thermalright_lcd.celestial.motion import MOTION
        w, controller = self._motion("Full Cinematic"); w.resize(1920, 1080); self.pump(.8); controller.navigate("home"); self.pump(.4)
        home = controller.pages["home"]; self.assertFalse(w.celestial_shell.banner.isVisible())   # the hero scrolls with the page
        self.assertIsInstance(home.scene.art, BannerArt); self.assertTrue(home.hero.property("celDrag"))
        frames = home.findChildren(GlassFrame); self.assertEqual(len(frames), 5)
        bar = home.scroll.verticalScrollBar(); self.assertGreater(bar.maximum(), 0)
        bar.setValue(bar.maximum() // 2); self.pump(.8)
        self.assertEqual(home.scene.art.y(), -round(bar.value() * MOTION.parallax)); self.assertLess(MOTION.parallax, 1.0)   # artwork moves slower than content
        self.assertTrue(all(frame.revealed for frame in frames if frame.visibleRegion().boundingRect().height() > 0))
        self.assertIsNotNone(home.scene.blurred())   # blurred once, cached
        cached = home.scene.blurred(); bar.setValue(0); self.pump(.2); self.assertIs(home.scene.blurred(), cached)
        controller.pages["settings"].set_motion("Off"); self.pump(.3); home = controller.pages["home"]; controller.navigate("home"); self.pump(.3)
        bar = home.scroll.verticalScrollBar(); bar.setValue(bar.maximum() // 2); self.pump(.1)
        self.assertEqual(home.scene.art.y(), -bar.value())   # Off: no parallax
        self.assertTrue(all(frame.graphicsEffect() is None for frame in home.findChildren(GlassFrame)))   # no reveal effects

    def test_page_transitions_crossfade_without_rebuilding_pages(self):
        w, controller = self._motion("Balanced"); pages = dict(controller.pages)
        controller.navigate("devices"); self.assertIsNotNone(controller.transition); self.pump(.5)
        self.assertIsNone(controller.transition); self.assertIs(w.celestial_shell.stack.currentWidget(), controller.pages["devices"])
        controller.navigate("monitor"); controller.navigate("settings"); self.pump(.5)   # a new navigation finishes the previous one
        self.assertIsNone(controller.transition); self.assertEqual({k: id(v) for k, v in controller.pages.items()}, {k: id(v) for k, v in pages.items()})
        rail = w.celestial_rail; self.pump(.4); self.assertEqual(rail.glow.geometry(), rail.buttons["settings"].geometry())   # animated selection glow
        controller.pages["settings"].set_motion("Off"); self.pump(.3); controller.navigate("home"); self.assertIsNone(controller.transition)

    def test_title_areas_are_native_drag_surfaces_and_controls_are_not(self):
        from thermalright_lcd.celestial.shell import is_drag_surface
        w = self.window; w.set_theme("ONI Celestial"); self.pump(); controller = w.celestial_controller
        controller.navigate("devices"); self.pump(.3)
        banner = w.celestial_shell.banner; title = banner.overlay.findChildren(QPushButton)
        self.assertTrue(is_drag_surface(banner.art)); self.assertTrue(is_drag_surface(w.celestial_rail.brand))
        self.assertTrue(title and not any(is_drag_surface(button) for button in title))
        self.assertFalse(is_drag_surface(controller.controls.maximize)); self.assertFalse(is_drag_surface(controller.pages["devices"].scan_button))
        controller.navigate("home"); self.pump(.3); home = controller.pages["home"]
        self.assertTrue(is_drag_surface(home.hero)); self.assertFalse(any(is_drag_surface(button) for button in home.hero.findChildren(QPushButton)))

if __name__ == "__main__":
    unittest.main()
