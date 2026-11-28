"""Simple user-facing organizer for external/manufacturer-app captures."""
from __future__ import annotations
from pathlib import Path
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QCheckBox,QDialog,QFileDialog,QHBoxLayout,QLabel,QPushButton,QTextBrowser,QVBoxLayout
from .capture_assistant import ActionTimeline,AssociationState,UsbPcapBackend,import_capture,write_test_assets
from .managed_capture import CaptureScope,ManagedCaptureController,ManagedCaptureError,ManagedCaptureState


class ProtocolCaptureAssistantDialog(QDialog):
    def __init__(self,parent=None,*,target_name="Unsupported display",known_size=None,target_fingerprint=None,managed_controller=None):
        super().__init__(parent);self.setWindowTitle("Protocol Capture Assistant");self.setObjectName("protocolCaptureAssistant");self.resize(720,600);self.setMinimumSize(620,520)
        self.bundle=None;self.timeline=ActionTimeline();self.target_name=target_name;self.known_size=known_size;self.target_fingerprint=target_fingerprint
        self.managed=managed_controller or ManagedCaptureController();self.capture_timer=QTimer(self);self.capture_timer.setInterval(1000);self.capture_timer.timeout.connect(self._capture_tick)
        capability=UsbPcapBackend().capability();root=QVBoxLayout(self);root.setContentsMargins(22,20,22,20);root.setSpacing(12)
        title=QLabel("Protocol Capture Assistant");title.setObjectName("pageTitle");root.addWidget(title)
        intro=QLabel(f"Target: {target_name}\nONI will not send commands to this display. Capture traffic must come from Windows and the manufacturer's application.");intro.setWordWrap(True);intro.setObjectName("diagnosticSummary");root.addWidget(intro)
        self.instructions=QTextBrowser();self.instructions.setReadOnly(True);self.instructions.setPlainText(
            "1. Close the manufacturer's LCD application.\n2. ONI captures USB traffic only; it sends no test commands to the LCD.\n3. Start capture, then open the manufacturer application.\n4. Display ONI_CAPTURE_A, B and C when instructed.\n5. Stop manufacturer output, then stop capture.\n\n"
            f"Capture capability: {capability.state.value}\n{capability.reason}\n\nONI never installs capture or kernel drivers automatically.")
        root.addWidget(self.instructions,1)
        self.status=QLabel("No capture imported. Capture scope will be resolved and revalidated immediately before capture.");self.status.setWordWrap(True);self.status.setObjectName("muted");root.addWidget(self.status)
        self.privacy=QCheckBox("I understand that a controller-wide capture may include traffic from other USB devices.");root.addWidget(self.privacy)
        self.details_toggle=QPushButton("Show Capture Details");self.details_toggle.setCheckable(True);self.details_toggle.setAccessibleName("Show or hide capture scope details");root.addWidget(self.details_toggle)
        self.scope_details=QTextBrowser();self.scope_details.setReadOnly(True);self.scope_details.setVisible(False);self.scope_details.setMaximumHeight(105);root.addWidget(self.scope_details)
        self.details_toggle.toggled.connect(self.scope_details.setVisible)
        capture_actions=QHBoxLayout();self.start_capture=QPushButton("Start Managed Capture");self.start_capture.clicked.connect(self.start_managed_capture);capture_actions.addWidget(self.start_capture)
        self.stop_capture=QPushButton("Stop Capture");self.stop_capture.setEnabled(False);self.stop_capture.clicked.connect(self.stop_managed_capture);capture_actions.addWidget(self.stop_capture);capture_actions.addStretch();root.addLayout(capture_actions)
        confirmations=QHBoxLayout()
        for label,event in (("App Opened","manufacturer_app_opened"),("A Selected","test_asset_A_selected"),("B Selected","test_asset_B_selected"),("C Selected","test_asset_C_selected"),("Output Stopped","manufacturer_output_stopped")):
            button=QPushButton(label);button.clicked.connect(lambda _checked=False,value=event:self._confirm(value));confirmations.addWidget(button)
        root.addLayout(confirmations)
        actions=QHBoxLayout();actions.addStretch();self.assets_button=QPushButton("Save Test Images");self.assets_button.clicked.connect(self.save_test_images);actions.addWidget(self.assets_button);self.import_button=QPushButton("Import Existing Capture");self.import_button.setObjectName("primaryButton");self.import_button.clicked.connect(self.import_existing);actions.addWidget(self.import_button)
        done=QPushButton("Return to Support Package");done.clicked.connect(self.accept);actions.addWidget(done);root.addLayout(actions)

    def _confirm(self,event):
        self.timeline.record(event,confirmed=True);self.status.setText(f"Recorded: {event.replace('_',' ')}")

    def save_test_images(self,directory=None):
        selected=str(directory or QFileDialog.getExistingDirectory(self,"Save ONI Capture Test Images",str(Path.home()/"Downloads")))
        if not selected:return
        try:assets=write_test_assets(Path(selected),self.known_size)
        except OSError as exc:self.status.setText(f"Test images could not be saved: {type(exc).__name__}");return
        self.timeline.record("test_assets_prepared",confirmed=True,note=f"{len(assets)} deterministic local images")
        self.status.setText(f"Saved A/B/C test images and manifest to {selected}.")

    def import_existing(self,path=None):
        selected=str(path or QFileDialog.getOpenFileName(self,"Import USB Capture",str(Path.home()/"Downloads"),"Packet captures (*.pcap *.pcapng)")[0])
        if not selected:return
        try:self.bundle=import_capture(Path(selected),association=AssociationState.CAPTURE_ASSOCIATION_UNCERTAIN,timeline=self.timeline,size=self.known_size)
        except (OSError,ValueError) as exc:self.status.setText(f"Capture could not be validated: {type(exc).__name__}");return
        self.status.setText(f"Capture imported. Association: {self.bundle.analysis.association.value}. Result: {self.bundle.analysis.sufficiency.value}.\nRaw captures may contain unrelated USB traffic; review before public sharing.")

    def start_managed_capture(self):
        if self.target_fingerprint is None:
            self.status.setText("Automatic capture source could not be identified safely. Retry the scan or import an existing PCAP/PCAPNG.");return
        try:
            self.managed.timeline=self.timeline
            mapping=self.managed.prepare(self.target_fingerprint,privacy_acknowledged=self.privacy.isChecked());self.managed.start()
        except (OSError,ManagedCaptureError) as exc:
            self.status.setText(str(exc));return
        self.timeline=self.managed.timeline;self.start_capture.setEnabled(False);self.stop_capture.setEnabled(True);self.capture_timer.start()
        scope=self.managed.mapping.scope if self.managed.mapping else mapping.scope
        self.status.setText(self._capture_status(scope));self._update_scope_details()

    def _capture_status(self,scope):
        if scope is CaptureScope.TARGET_SPECIFIC:
            return "● Capture active — Selected display only"
        return "● Capture active — USB root hub\nMay contain traffic from other USB devices."

    def _update_scope_details(self):
        mapping=self.managed.mapping;resolution=self.managed.address_resolution
        values=[f"Scope: {mapping.scope.value if mapping else 'UNKNOWN'}",f"USBPcap source: {mapping.source.controller if mapping and mapping.source else 'Unavailable'}"]
        if resolution:
            values.extend((f"Transient address: {resolution.device_address if resolution.device_address is not None else 'Unavailable'}",
                f"Confidence: {resolution.confidence.value}",f"Revalidation: {self.managed.address_revalidation_result}",
                "Provenance: "+" → ".join(resolution.provenance)))
        if self.managed.fallback_reason:values.append("Fallback: "+self.managed.fallback_reason)
        self.scope_details.setPlainText("\n".join(values))

    def _capture_tick(self):
        try:
            result=self.managed.enforce_limits() if self.managed.state is ManagedCaptureState.CAPTURING else None
            current=self.managed.status()
            if result is not None:self._capture_completed(result)
            elif self.managed.state is ManagedCaptureState.CAPTURING:
                scope=self.managed.mapping.scope if self.managed.mapping else CaptureScope.UNKNOWN
                self.status.setText(f"{self._capture_status(scope)} — {current['elapsed_seconds']:.0f}s — {current['bytes']/1048576:.1f} MiB")
        except (OSError,ManagedCaptureError) as exc:self.capture_timer.stop();self.status.setText(f"Managed capture failed: {exc}")

    def stop_managed_capture(self):
        try:self._capture_completed(self.managed.stop())
        except (OSError,ManagedCaptureError) as exc:self.capture_timer.stop();self.status.setText(f"Managed capture failed: {exc}")

    def _capture_completed(self,bundle):
        self.capture_timer.stop();self.bundle=bundle;self.start_capture.setEnabled(True);self.stop_capture.setEnabled(False)
        self.status.setText(f"Capture result: {bundle.analysis.sufficiency.value}. Association: {bundle.analysis.association.value}.")

    def reject(self):
        self.capture_timer.stop()
        if self.managed.active or self.managed.state is ManagedCaptureState.READY:self.managed.cancel()
        super().reject()
