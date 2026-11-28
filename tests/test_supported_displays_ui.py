import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from thermalright_lcd.gui import SupportedDisplaysDialog
from thermalright_lcd.devices.catalog import catalog_models
from thermalright_lcd.supported_displays import LiveDisplayState, catalog_live_states, filter_catalog_states


def app():
    return QApplication.instance() or QApplication([])


def test_catalog_search_and_truthful_status_categories():
    app()
    dialog = SupportedDisplaysDialog()
    all_rows = [dialog.models.item(i).text() for i in range(dialog.models.count())]
    assert any("Trofeo Vision 9.16" in row and "Verified" in row for row in all_rows)
    assert any("BeadaPanel" in row and "Experimental" in row for row in all_rows)
    assert any("Jonsbo DS339" in row and "Experimental" in row for row in all_rows)
    assert all("Detection Only" not in row for row in all_rows)
    dialog.search.setText("DS916")
    assert dialog.models.count() == 1
    assert "Jonsbo DS916" in dialog.models.item(0).text()
    dialog.search.setText("0416:5408")
    assert dialog.models.count() >= 1
    assert all("Thermalright" in dialog.models.item(i).text() for i in range(dialog.models.count()))
    dialog.close()


def test_catalog_is_read_only_and_does_not_create_connected_displays():
    app()
    dialog = SupportedDisplaysDialog()
    assert not hasattr(dialog, "display_lifecycle")
    assert not hasattr(dialog, "cards")
    dialog.close()


def test_verified_identifiers_are_model_specific_and_unique():
    verified=[item for item in catalog_models() if item.status=="Verified"]
    assert [(item.model,item.identifiers) for item in verified]==[
        ("Trofeo Vision 9.16 LCD",("0416:5408",)),
        ("Trofeo Vision LCD 6.86",("0416:5302",)),
    ]


def test_experimental_means_runtime_output_enabled_and_incomplete_stays_closed():
    rows=catalog_models();experimental=[item for item in rows if item.status=="Experimental"]
    assert experimental and all(item.output_enabled for item in experimental)
    for expected in ("BeadaPanel","JL LCD Device Family","Jonsbo DS916",'Thermaltake 6" LCD',"Phantom Gaming 360 LCD",'Universal Screen 8.8"'):
        assert any(expected in item.model and item.status=="Experimental" for item in rows)
    incomplete=[item for item in rows if item.status=="Unsupported / Incomplete"]
    assert incomplete and all(not item.output_enabled for item in incomplete)
    assert any("Jonsbo DS339" in item.model and item.output_enabled for item in experimental)
    assert not any("Detection Only" in item.status for item in rows)
    for key in ("trofeo-vision-916-v2","trofeo-vision-113","frozen-warframe-se","trofeo-vision-320"):
        item=next(row for row in rows if row.key==key)
        assert item.status=="Experimental" and item.output_enabled


def test_live_state_never_promotes_support_classification():
    models=catalog_models();live=(LiveDisplayState("physical-1","33c3:f101","Jonsbo DS916",True,True),)
    state=next(row for row in catalog_live_states(models,live) if row.model.key=="jonsbo-ds916")
    assert state.connected and state.active
    assert state.model.status=="Experimental"


def test_verified_connected_active_and_disconnected_states_are_independent():
    models=catalog_models();live=(LiveDisplayState("5408","0416:5408","Trofeo Vision 9.16 LCD",True,True),)
    rows=catalog_live_states(models,live);wide=next(row for row in rows if row.model.key=="trofeo-vision-916");compact=next(row for row in rows if row.model.key=="trofeo-vision-686")
    assert wide.connected and wide.active and wide.model.status=="Verified"
    assert not compact.connected and not compact.active and compact.model.status=="Verified"


def test_search_status_connected_filter_and_exact_vid_pid_matching():
    models=catalog_models();live=(LiveDisplayState("5302","0416:5302","Trofeo Vision LCD 6.86",True,False),LiveDisplayState("unknown","ffff:eeee","Mystery",True,True))
    rows=catalog_live_states(models,live)
    found=filter_catalog_states(rows,"0416:5302","Verified",True)
    assert len(found)==1 and found[0].model.key=="trofeo-vision-686" and found[0].connected and not found[0].active
    assert not any(row.connected for row in rows if "ffff:eeee" in row.model.identifiers)


def test_dialog_connected_only_refresh_disconnect_and_reconnect_without_duplicates():
    app();snapshot=[LiveDisplayState("5408","0416:5408","Trofeo Vision 9.16 LCD",True,False)]
    dialog=SupportedDisplaysDialog(live_state_provider=lambda:tuple(snapshot));dialog.connected_only.setChecked(True)
    assert dialog.models.count()==1 and "CONNECTED" in dialog.models.item(0).text()
    snapshot.clear();dialog.refresh_live_state();assert dialog.models.count()==0
    snapshot.append(LiveDisplayState("5408","0416:5408","Trofeo Vision 9.16 LCD",True,True));dialog.refresh_live_state()
    assert dialog.models.count()==1 and "ACTIVE" in dialog.models.item(0).text()
    dialog.refresh_live_state();assert dialog.models.count()==1
    dialog.close()


def test_verified_physical_validation_sentence_is_rendered_once():
    app();dialog=SupportedDisplaysDialog()
    row=next(index for index in range(dialog.models.count()) if dialog.models.item(index).data(Qt.UserRole).model.key=="trofeo-vision-916")
    dialog.models.setCurrentRow(row)
    assert dialog.details.text().count("Physically validated by the ONI project.")==1
    dialog.close()


def test_runtime_capability_states_are_truthful_and_explicit():
    app();dialog=SupportedDisplaysDialog()
    rows={dialog.models.item(index).data(Qt.UserRole).model.key:index for index in range(dialog.models.count())}
    dialog.models.setCurrentRow(rows["jonsbo-ds916"])
    assert "Experimental available — explicit confirmation required" in dialog.details.text()
    dialog.models.setCurrentRow(rows["thermalright-0418-5303"])
    assert "Unsupported — output unavailable" in dialog.details.text()
    dialog.close()
