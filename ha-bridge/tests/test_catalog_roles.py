"""Role labels (docs/gtx2-bridge-reduced-role.md, #20) — clean partition, drift-locked."""
from gtx2_bridge import catalog


def test_role_is_a_clean_partition():
    node = set(catalog.node_delegated()); perm = set(catalog.bridge_permanent())
    host = set(catalog.host_commands()); allc = set(catalog.CATALOG)
    assert node | perm | host == allc, "every command must have exactly one role"
    assert node & perm == set() and node & host == set() and perm & host == set()


def test_node_delegated_is_the_pinned_set():
    assert set(catalog.node_delegated()) == {
        "find", "activate", "set-time", "weather", "sync-health",
        "dial-list", "dial-switch", "alarm-set"}


def test_fallback_only_equals_node_delegated():
    assert set(catalog.fallback_only_commands()) == set(catalog.node_delegated())


def test_notify_is_the_permanent_render_job():
    assert catalog.CATALOG["notify"].role == "render"
    assert catalog.CATALOG["notify"].fallback_only is False


def test_danger_stays_host_only_and_off_dashboard():
    for name in catalog.danger_commands():
        c = catalog.CATALOG[name]
        assert c.role == "host" and c.fallback_only is False and c.ha_expose is False


def test_manifest_exposes_roles():
    m = catalog.manifest()
    assert set(m["roles"]) == {"node", "bridge_permanent", "host"}
    assert m["fallback_only"] == catalog.fallback_only_commands()
    for c in m["commands"]:
        assert "role" in c and "fallback_only" in c
