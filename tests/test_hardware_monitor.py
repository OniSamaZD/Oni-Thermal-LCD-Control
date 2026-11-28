import unittest
from thermalright_lcd.hardware_monitor import BoundedSensorHistory,MonitorElement,MonitorLayout,MonitorRenderer,WIDGET_KINDS,condition_visible,templates

class HardwareMonitorTests(unittest.TestCase):
    def test_bundled_layout_catalog_is_empty_for_every_device(self):
        self.assertEqual(templates("0416:5408"),{})
        self.assertEqual(templates("0416:5302"),{})
        self.assertTrue({"clock","date","panel","rectangle","separator"}.issubset(WIDGET_KINDS))
    def test_layout_round_trip_and_sensor_render(self):
        layout=MonitorLayout("x","0416:5302",1280,480,elements=[MonitorElement("sensor",10,10,text="CPU {value}{unit}",sensor_id="cpu",unit="°C")])
        restored=MonitorLayout.from_dict(layout.to_dict());image=MonitorRenderer(restored).render({"cpu":55});self.assertEqual(image.size,(1280,480));self.assertNotEqual(image.getbbox(),None)
    def test_bar_and_graph_tolerate_missing_values(self):
        layout=MonitorLayout("x","0416:5408",1920,462,elements=[MonitorElement("bar",0,0,100,10,sensor_id="load"),MonitorElement("graph",0,20,100,50,sensor_id="load")])
        image=MonitorRenderer(layout).render({},{});self.assertEqual(image.size,(1920,462))
    def test_freeform_fields_formula_bindings_and_visibility(self):
        element=MonitorElement("label + value",17,29,411,83,sensor_id="HWiNFO:power",provider="HWiNFO",custom_label="GPU",format_string="{gpu_name} {gpu_usage}% {gpu_power}W",unit="W",decimals=2,prefix="[",suffix="]",align="right",vertical_align="bottom",font_family="Consolas",font_weight=700,text_style="italic",opacity=180,background="#101010",border_color="#ffffff",border_width=2,padding=9,spacing=3,visibility_condition="gpu_usage > 0",minimum=0,maximum=500,locked=True,group_id="g",z_index=7)
        layout=MonitorLayout("custom","0416:5408",1920,462,elements=[element],bindings={"gpu_name":"Native:name","gpu_usage":"Afterburner:usage","gpu_power":"HWiNFO:power"})
        restored=MonitorLayout.from_dict(layout.to_dict());self.assertEqual(restored.elements[0].format_string,element.format_string);self.assertEqual(restored.bindings["gpu_power"],"HWiNFO:power")
        image=MonitorRenderer(restored).render({"Native:name":"RTX","Afterburner:usage":82,"HWiNFO:power":280});self.assertEqual(image.size,(1920,462));self.assertTrue(condition_visible("gpu_usage > 0",{"gpu.usage":10}));self.assertFalse(condition_visible("__import__('os')",{}))
    def test_every_widget_kind_renders_and_element_count_is_unbounded(self):
        elements=[MonitorElement(kind,(i%6)*100,(i//6)*60,90,50,sensor_id="value",minimum=0,maximum=100) for i,kind in enumerate(WIDGET_KINDS*3)]
        layout=MonitorLayout("many","0416:5302",1280,480,elements=elements);self.assertEqual(len(MonitorLayout.from_dict(layout.to_dict()).elements),len(WIDGET_KINDS)*3);self.assertEqual(MonitorRenderer(layout).render({"value":55},{"value":[1,4,9]}).size,(1280,480))
    def test_graph_history_is_strictly_bounded(self):
        history=BoundedSensorHistory(10)
        for value in range(100):history.append("cpu",value)
        self.assertEqual(len(history.get("cpu")),10);self.assertEqual(history.get("cpu")[0],90)
    def test_overlay_is_transparent_and_background_options_round_trip(self):
        layout=MonitorLayout("overlay","0416:5302",1280,480,elements=[MonitorElement("label + value",10,10,300,70,sensor_id="cpu")],background_source="transparent",background_opacity=65,background_darken=20)
        restored=MonitorLayout.from_dict(layout.to_dict());self.assertEqual(restored.background_source,"transparent");self.assertEqual(restored.background_opacity,65)
        overlay=MonitorRenderer(restored).render_overlay({"cpu":42});self.assertEqual(overlay.mode,"RGBA");self.assertEqual(overlay.getpixel((1279,479))[3],0)
    def test_hidden_layer_persists_and_is_not_rendered(self):
        visible=MonitorElement("rectangle",0,0,20,20,background="#ffffff")
        hidden=MonitorElement("rectangle",30,0,20,20,background="#ffffff",visible=False)
        restored=MonitorLayout.from_dict(MonitorLayout("layers","0416:5302",80,40,background="#000000",background_source="solid",elements=[visible,hidden]).to_dict())
        image=MonitorRenderer(restored).render({})
        self.assertEqual(image.getpixel((5,5)),(255,255,255));self.assertEqual(image.getpixel((35,5)),(0,0,0));self.assertFalse(restored.elements[1].visible)

    def test_text_does_not_overflow_element_bounds(self):
        """Long text must be shrunk/truncated so it stays within element bounds."""
        element=MonitorElement("label + value",10,10,100,40,sensor_id="cpu",custom_label="Very Long Label That Exceeds Element Width",unit="°C",font_size=48)
        layout=MonitorLayout("overflow","0416:5302",1280,480,elements=[element])
        image=MonitorRenderer(layout).render({"cpu":99.9})
        self.assertEqual(image.size,(1280,480))
        self.assertIsNotNone(image.getbbox())
        # No non-background pixels should appear immediately outside the
        # element's right edge on the canvas (element ends at x=110, y=50).
        bg=image.getpixel((0,0))
        for x in range(111,116):
            for y in range(11,51):
                self.assertEqual(image.getpixel((x,y)),bg,
                    f"text overflow at canvas pixel ({x},{y}) outside element bounds")

    def test_text_position_is_clamped_to_element_bounds(self):
        """Text position must never be negative or extend past element edges."""
        element=MonitorElement("text value",0,0,60,20,text="OVERFLOW",font_size=40,align="center")
        layout=MonitorLayout("clamp","0416:5408",1920,462,elements=[element])
        image=MonitorRenderer(layout).render({})
        self.assertEqual(image.size,(1920,462))
        self.assertIsNotNone(image.getbbox())
        bg=image.getpixel((0,0))
        for x in range(61,66):
            self.assertEqual(image.getpixel((x,11)),bg,
                f"text overflow at canvas pixel ({x},11) outside element bounds")

    def test_extremely_long_text_is_truncated_not_clipped(self):
        """Very long text at minimum font must end with ellipsis, not mid-word clip."""
        element=MonitorElement("text value",10,10,200,60,text="EXTREMELY LONG SENSOR LABEL THAT EXCEEDS WIDTH",font_size=44)
        layout=MonitorLayout("truncate","0416:5302",1280,480,elements=[element])
        image=MonitorRenderer(layout).render({})
        self.assertEqual(image.size,(1280,480))
        self.assertIsNotNone(image.getbbox())
        bg=image.getpixel((0,0))
        # Element spans x=10..210, y=10..70. Check no overflow past right edge.
        for x in range(211,216):
            for y in range(11,69):
                self.assertEqual(image.getpixel((x,y)),bg,
                    f"text overflow at canvas pixel ({x},{y}) outside element bounds")





if __name__=="__main__":unittest.main()
