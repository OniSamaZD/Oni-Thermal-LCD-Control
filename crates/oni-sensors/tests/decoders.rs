//! Decoders and semantic resolution match the Python sensor engine (fixtures from the Python app).
use oni_sensors::decode::{self, Record};
use oni_sensors::providers::{FixtureReader, Kind, MemorySource};
use oni_sensors::*;
use serde_json::Value as Json;

fn fx(name: &str) -> Vec<u8> { std::fs::read(format!("{}/tests/fixtures/{name}", env!("CARGO_MANIFEST_DIR"))).unwrap() }
fn expected() -> Json { serde_json::from_slice(&fx("expected.json")).unwrap() }

fn check(ours: &[Record], want: &Json, label: &str) {
    let want = want.as_array().unwrap();
    assert_eq!(ours.len(), want.len(), "{label} count");
    for (r, w) in ours.iter().zip(want) {
        assert_eq!(r.id, w["id"].as_str().unwrap(), "{label} id");
        assert_eq!(r.name, w["name"].as_str().unwrap(), "{label} name");
        assert_eq!(r.category, w["category"].as_str().unwrap(), "{label} category {}", r.id);
        assert_eq!(r.unit, w["unit"].as_str().unwrap(), "{label} unit");
        assert_eq!(r.canonical_key, w["canonical_key"].as_str().unwrap(), "{label} canonical {}", r.id);
        match (&r.value, &w["value"]) {
            (Value::Number(a), Json::Number(b)) => assert!((a - b.as_f64().unwrap()).abs() < 1e-4, "{label} value {}: {a} vs {b}", r.id),
            (Value::Text(a), Json::String(b)) => assert_eq!(a, b),
            (a, b) => panic!("{label} {}: {a:?} vs {b:?}", r.id),
        }
    }
}

#[test]
fn hwinfo_afterburner_rtss_aida64_coretemp_match_python() {
    let e = expected();
    let (hw, version, sensors, readings) = decode::hwinfo(&fx("hwinfo.bin")).unwrap();
    assert_eq!((version.as_str(), sensors, readings), ("2.3", 3, 9));
    check(&hw, &e["hwinfo"], "hwinfo");
    check(&decode::afterburner(&fx("afterburner.bin")).unwrap(), &e["afterburner"], "afterburner");
    check(&decode::rtss(&fx("rtss.bin")).unwrap(), &e["rtss"], "rtss");
    check(&decode::aida64(&String::from_utf8(fx("aida64.xml")).unwrap()).unwrap(), &e["aida64_rooted"], "aida64");
    check(&decode::core_temp(&fx("coretemp.bin")).unwrap(), &e["coretemp"], "coretemp");
    assert!(decode::afterburner(&[0xAD, 0xDE, 0, 0]).unwrap().is_empty(), "closing Afterburner");
}

#[test]
fn malformed_snapshots_fail_closed() {
    let mut hw = fx("hwinfo.bin");
    hw[40] = 200; // reading count beyond the buffer
    assert!(decode::hwinfo(&hw).is_err());
    let mut small = fx("hwinfo.bin");
    small[36..40].copy_from_slice(&100u32.to_le_bytes()); // element size below the v2 minimum
    assert!(decode::hwinfo(&small).is_err());
    assert!(decode::rtss(b"RTSS\0\0").is_err());
    assert!(decode::core_temp(&[0; 100]).is_err());
}

#[test]
fn semantic_aliases_resolve_like_python() {
    let e = expected();
    let values: Vec<SensorValue> = e["semantic_input"].as_array().unwrap().iter().map(|v| {
        let s = |k: &str| v[k].as_str().unwrap().to_string();
        let value = match &v["value"] { Json::Number(n) => Value::Number(n.as_f64().unwrap()), Json::String(t) => Value::Text(t.clone()), _ => Value::None };
        SensorValue::at(SensorDefinition { id: s("id"), provider: s("provider"), name: s("name"), category: s("category"), unit: s("unit"), canonical_key: s("canonical_key"), description: String::new() }, value, 0.0)
    }).collect();
    for (alias, want) in e["semantic"].as_object().unwrap() {
        let got = resolve_semantic_sensor(alias, &values).map(|v| v.definition.qualified_id());
        assert_eq!(got.as_deref(), want.as_str(), "alias {alias}");
    }
    let mut cache = SemanticResolverCache::default();
    let roles = vec![("t".to_string(), "cpu_temp".to_string())];
    assert_eq!(cache.resolve(&roles, &values)["t"].unwrap().id(), "0:1");
    cache.resolve(&roles, &values);
    assert_eq!(cache.rebuilds, 1);
}

#[test]
fn manager_merges_by_priority_dedups_and_reports_health() {
    struct Broken;
    impl Source for Broken {
        fn name(&self) -> &str { "AIDA64" }
        fn read(&mut self) -> Result<Vec<SensorValue>, PollError> { Err(PollError::Other("corrupt".into())) }
    }
    let hw = SensorProvider::new(Box::new(MemorySource::new(Kind::Hwinfo, Box::new(FixtureReader(fx("hwinfo.bin"))))));
    let ab = SensorProvider::new(Box::new(MemorySource::new(Kind::Afterburner, Box::new(FixtureReader(fx("afterburner.bin"))))));
    let missing = SensorProvider::new(Box::new(MemorySource::new(Kind::Rtss, Box::new(FixtureReader(Vec::new())))));
    let mut m = SensorManager::new(vec![ab, hw, missing, SensorProvider::new(Box::new(Broken))], false, 5.0);
    let snap = m.poll();
    assert_eq!(snap.values[0].provider(), "HWiNFO", "priority order");
    // "GPU temperature" (Afterburner) and HWiNFO's share canonical gpu.temperature: HWiNFO wins
    let temps: Vec<_> = snap.values.iter().filter(|v| v.definition.dedup_key() == "gpu.temperature").collect();
    assert_eq!(temps.len(), 1);
    assert_eq!(temps[0].provider(), "HWiNFO");
    let health: Vec<_> = snap.provider_status.iter().map(|s| (s.name.as_str(), s.health)).collect();
    assert_eq!(health, [("MSI Afterburner", ProviderHealth::Available), ("HWiNFO", ProviderHealth::Available), ("RTSS", ProviderHealth::Error), ("AIDA64", ProviderHealth::Error)]);
    let mut svc = CachedSensorService::new(vec![SensorProvider::new(Box::new(MemorySource::new(Kind::Hwinfo, Box::new(FixtureReader(fx("hwinfo.bin"))))))], std::time::Duration::from_secs(10), true, 5.0);
    svc.poll(false);
    svc.poll(false);
    assert_eq!(svc.poll_count, 1, "minimum interval honoured");
    svc.rescan();
    assert_eq!(svc.poll_count, 2);
}

#[test]
fn json_fixture_snapshots_are_accepted() {
    let mut src = MemorySource::new(Kind::Hwinfo, Box::new(FixtureReader(br#"{"sensors":[{"id":"a","name":"CPU Package Temperature","unit":"C","value":51.5}]}"#.to_vec())));
    let v = src.read().unwrap();
    assert_eq!((v[0].category(), v[0].value.clone()), ("CPU", Value::Number(51.5)));
}

#[test]
fn basic_provider_reports_cpu_and_memory() {
    let mut p = SensorProvider::new(Box::new(oni_sensors::providers::BasicSource::default()));
    let v = p.poll();
    assert!(v.iter().any(|x| x.id() == "cpu.total"));
    assert!(v.iter().any(|x| x.id() == "memory.used" && x.value.as_f64().is_some_and(|m| m > 0.0)));
}
