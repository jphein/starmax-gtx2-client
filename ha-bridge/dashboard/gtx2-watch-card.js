/* ═══════════════════════════════════════════════════════════════════════════
 *  gtx2-watch-card.js — a custom Lovelace card for the Starmax GTX2
 * ═══════════════════════════════════════════════════════════════════════════
 *  Recreates the round-watch canvas render from the project site
 *  (smartwatch/site/index.html) as a live HA card driven by real entities.
 *  Draws the tri-ring activity face (steps · calories · distance) + center
 *  clock/steps/HR, a status header (name · fw · RSSI · battery · room), and a
 *  row of SAFE one-tap controls (Activate · Buzz · Sync). Dark/light follow the
 *  active HA theme; the accent palette matches the site (#7aa2f7 / #43d17a /
 *  #f5a623 / #f77c9a).
 *
 *  INSTALL (Lovelace resource):
 *    Settings → Dashboards → ⋮ → Resources → Add
 *      URL:  /local/gtx2-watch-card.js      (copy this file to /config/www/)
 *      Type: JavaScript Module
 *    (or, YAML-mode lovelace:)
 *      lovelace:
 *        resources:
 *          - url: /local/gtx2-watch-card.js
 *            type: module
 *
 *  USAGE — single watch:
 *    - type: custom:gtx2-watch-card
 *      slug: living            # entities resolved as sensor.gtx2_living_*, etc.
 *      name: Living-room GTX2  # optional label override
 *
 *  USAGE — whole fleet (auto-enumerates from the bridge registry):
 *    - type: custom:gtx2-watch-card
 *      mode: fleet
 *      registry: sensor.gtx2_bridge   # attributes.watches[] = [{slug,name,mac,
 *                                       #   rssi,connected,battery,firmware,activated}]
 *
 *  Optional: prefix (default "gtx2"), so entities are
 *    sensor.<prefix>_<slug>_<metric>  ·  button.<prefix>_<slug>_<action>
 *  Safe actions used: activate · buzz · sync_health.  NO destructive actions
 *  are ever called from this card — flashing/force live only in the gated
 *  Advanced view.
 * ═══════════════════════════════════════════════════════════════════════════ */

const PALETTE = {
  accent: "#7aa2f7", ok: "#43d17a", warn: "#f5a623", heart: "#f77c9a", spo2: "#6fd3e0",
};

class Gtx2WatchCard extends HTMLElement {
  setConfig(config) {
    this._config = {
      mode: "single",
      prefix: "gtx2",
      registry: "sensor.gtx2_bridge",
      goals: { steps: 8000, calories: 600, distance: 6 },
      ...config,
    };
    if (this._config.mode === "single" && !this._config.slug) {
      throw new Error("gtx2-watch-card: `slug` is required in single mode");
    }
    this._built = false;
  }

  set hass(hass) {
    this._hass = hass;
    this._render();
  }

  getCardSize() {
    if (this._config.mode !== "fleet") return 4;
    const n = this._watches().length || 1;
    return 2 + n * 3;
  }

  static getStubConfig() {
    return { mode: "fleet", registry: "sensor.gtx2_bridge" };
  }

  /* ---- data helpers ---- */
  _s(id) {
    const e = this._hass && this._hass.states[id];
    return e ? e.state : undefined;
  }
  _num(id, d = 0) {
    const v = parseFloat(this._s(id));
    return Number.isFinite(v) ? v : d;
  }
  _on(id) {
    return this._s(id) === "on";
  }
  _metric(slug, m) {
    return `sensor.${this._config.prefix}_${slug}_${m}`;
  }
  _btn(slug, a) {
    return `button.${this._config.prefix}_${slug}_${a}`;
  }

  _watches() {
    const c = this._config;
    if (c.mode === "fleet") {
      const reg = this._hass && this._hass.states[c.registry];
      const list = (reg && reg.attributes && reg.attributes.watches) || [];
      return list.map((w) => ({ activated: false, battery: null, ...w }));
    }
    // single: synthesize one watch record from entities
    const slug = c.slug;
    return [
      {
        slug,
        name: c.name || this._friendly(this._metric(slug, "battery")) || slug,
        mac: c.mac || this._attr(this._metric(slug, "battery"), "mac") || "",
        rssi: this._num(this._metric(slug, "rssi"), null),
        connected: this._on(`binary_sensor.${c.prefix}_${slug}_connected`),
        battery: this._num(this._metric(slug, "battery"), null),
        firmware: this._s(this._metric(slug, "firmware")) || "—",
        activated: this._on(`binary_sensor.${c.prefix}_${slug}_activated`),
      },
    ];
  }
  _friendly(id) {
    const e = this._hass && this._hass.states[id];
    return e && e.attributes && e.attributes.friendly_name;
  }
  _attr(id, a) {
    const e = this._hass && this._hass.states[id];
    return e && e.attributes && e.attributes[a];
  }

  /* ---- actions (SAFE only) ---- */
  _press(slug, action) {
    if (!this._hass) return;
    this._hass.callService("button", "press", {
      entity_id: this._btn(slug, action),
    });
  }
  _moreInfo(entityId) {
    const ev = new Event("hass-more-info", { bubbles: true, composed: true });
    ev.detail = { entityId };
    this.dispatchEvent(ev);
  }

  /* ---- render ---- */
  _render() {
    if (!this._hass) return;
    if (!this._built) this._build();
    const watches = this._watches();
    const host = this._panels;
    host.innerHTML = "";
    if (!watches.length) {
      host.innerHTML =
        `<div class="empty">No watches detected yet — waiting on <code>${this._config.registry}</code>.</div>`;
      return;
    }
    watches.forEach((w) => host.appendChild(this._watchPanel(w)));
  }

  _build() {
    const root = this.attachShadow ? (this.shadowRoot || this.attachShadow({ mode: "open" })) : this;
    const card = document.createElement("ha-card");
    card.innerHTML = `<style>${this._css()}</style><div class="wrap"></div>`;
    this._panels = card.querySelector(".wrap");
    root.innerHTML = "";
    root.appendChild(card);
    this._built = true;
  }

  _watchPanel(w) {
    const slug = w.slug;
    const el = document.createElement("div");
    el.className = "watch";
    const connected = w.connected;
    const batt = w.battery == null ? "—" : `${Math.round(w.battery)}%`;
    const battClass = w.battery == null ? "" : w.battery >= 30 ? "ok" : w.battery >= 10 ? "warn" : "bad";
    const room = this._s(this._metric(slug, "room"));
    const roomTxt = room && !["unknown", "unavailable", ""].includes(room) ? room : (connected ? "locating…" : "offline");
    const rssi = w.rssi == null ? "" : `${Math.round(w.rssi)} dBm`;

    el.innerHTML = `
      <div class="head">
        <div class="dot ${connected ? "live" : "off"}"></div>
        <div class="id">
          <b>${this._esc(w.name || slug)}</b>
          <span class="meta">${this._esc(w.firmware || "—")}${w.mac ? " · " + this._esc(this._maskMac(w.mac)) : ""}</span>
        </div>
        <div class="badges">
          ${w.activated ? '<span class="pill active">active</span>' : ""}
          <span class="pill ${connected ? "on" : "gone"}">${connected ? "connected" : "offline"}</span>
        </div>
      </div>
      <div class="body">
        <canvas class="face" width="360" height="360" aria-label="${this._esc(w.name || slug)} activity face"></canvas>
        <div class="side">
          <div class="stat"><span class="k">Battery</span><span class="v ${battClass}">${batt}</span></div>
          <div class="stat"><span class="k">Room</span><span class="v">${this._esc(roomTxt)}</span></div>
          <div class="stat"><span class="k">SpO₂</span><span class="v spo2">${this._fmt(this._metric(slug, "spo2"), "%")}</span></div>
          <div class="stat"><span class="k">Link</span><span class="v">${rssi || "—"}</span></div>
          <div class="ctl">
            ${!w.activated ? `<button class="b prim" data-a="activate">Activate</button>` : ""}
            <button class="b" data-a="buzz">Buzz</button>
            <button class="b" data-a="sync_health">Sync</button>
          </div>
        </div>
      </div>`;

    // wire safe actions
    el.querySelectorAll("button.b").forEach((btn) => {
      btn.addEventListener("click", () => this._press(slug, btn.dataset.a));
    });
    el.querySelector(".head").addEventListener("click", () => {
      const conn = `binary_sensor.${this._config.prefix}_${slug}_connected`;
      if (this._hass.states[conn]) this._moreInfo(conn);
    });

    // draw the round face
    const cv = el.querySelector("canvas.face");
    requestAnimationFrame(() => this._drawFace(cv, slug, w));
    return el;
  }

  _drawFace(cv, slug, w) {
    const ctx = cv.getContext("2d");
    const DPR = Math.min(window.devicePixelRatio || 1, 2);
    const S = 180;
    cv.width = S * DPR; cv.height = S * DPR;
    cv.style.width = S + "px"; cv.style.height = S + "px";
    ctx.scale(DPR, DPR);
    const C = S / 2;

    const steps = this._num(this._metric(slug, "steps"));
    const cal = this._num(this._metric(slug, "calories"));
    const dist = this._num(this._metric(slug, "distance"));
    const hr = this._num(this._metric(slug, "heart_rate"));
    const g = this._config.goals;

    // black watch bezel
    ctx.fillStyle = "#000";
    ctx.beginPath(); ctx.arc(C, C, C, 0, Math.PI * 2); ctx.fill();

    const ring = (r, pct, color) => {
      ctx.beginPath(); ctx.strokeStyle = "rgba(255,255,255,0.10)"; ctx.lineWidth = 11; ctx.lineCap = "round";
      ctx.arc(C, C, r, 0, Math.PI * 2); ctx.stroke();
      ctx.beginPath(); ctx.strokeStyle = color; ctx.lineWidth = 11; ctx.lineCap = "round";
      ctx.arc(C, C, r, -Math.PI / 2, -Math.PI / 2 + Math.PI * 2 * Math.min(pct, 1)); ctx.stroke();
    };
    ring(70, steps / g.steps, PALETTE.accent);
    ring(54, cal / g.calories, PALETTE.warn);
    ring(38, dist / g.distance, PALETTE.ok);

    const txt = (s, y, size, color, weight = 600) => {
      ctx.fillStyle = color; ctx.textAlign = "center"; ctx.textBaseline = "middle";
      ctx.font = `${weight} ${size}px ui-monospace, "SF Mono", Menlo, monospace`;
      ctx.fillText(s, C, y);
    };
    const now = new Date();
    const hh = String(now.getHours()).padStart(2, "0");
    const mm = String(now.getMinutes()).padStart(2, "0");
    txt(`${hh}:${mm}`, C - 22, 15, "#e8edf4", 600);
    txt(steps.toLocaleString(), C + 6, 34, "#fff", 700);
    txt("STEPS", C + 26, 9, "#8b98a9", 600);
    txt(`♥ ${hr || "—"}   ${Math.round(cal)} kcal`, C + 46, 10, "#8b98a9", 500);
  }

  _fmt(id, unit = "") {
    const v = this._s(id);
    if (v == null || ["unknown", "unavailable"].includes(v)) return "—";
    return `${Math.round(parseFloat(v))}${unit}`;
  }
  _maskMac(mac) {
    // PII-safe: show only the tail, e.g. "··:FE"
    const parts = String(mac).split(":");
    return parts.length >= 2 ? "··:" + parts[parts.length - 1].toUpperCase() : mac;
  }
  _esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  }

  _css() {
    return `
      ha-card{padding:14px 16px;border-radius:16px}
      .watch{border-top:1px solid var(--divider-color);padding:16px 0}
      .watch:first-child{border-top:none;padding-top:4px}
      .head{display:flex;align-items:center;gap:10px;cursor:pointer}
      .head .dot{width:9px;height:9px;border-radius:50%;flex:0 0 auto}
      .dot.live{background:${PALETTE.ok};box-shadow:0 0 0 3px ${PALETTE.ok}22}
      .dot.off{background:var(--disabled-text-color,#7e8ba3)}
      .id{flex:1;min-width:0}
      .id b{display:block;font-size:16px;font-weight:640;color:var(--primary-text-color);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
      .id .meta{font-family:ui-monospace,Menlo,monospace;font-size:11.5px;color:var(--secondary-text-color)}
      .badges{display:flex;gap:6px;flex:0 0 auto}
      .pill{font-family:ui-monospace,Menlo,monospace;font-size:10px;letter-spacing:.06em;text-transform:uppercase;padding:3px 8px;border-radius:999px;font-weight:600}
      .pill.on{color:${PALETTE.accent};background:${PALETTE.accent}1a}
      .pill.gone{color:var(--secondary-text-color);background:var(--divider-color)}
      .pill.active{color:${PALETTE.ok};background:${PALETTE.ok}1f}
      .body{display:flex;gap:18px;align-items:center;margin-top:12px;flex-wrap:wrap}
      .face{border-radius:50%;box-shadow:0 18px 34px -18px #000a, inset 0 0 0 3px #05070a;flex:0 0 auto}
      .side{flex:1 1 180px;min-width:170px;display:grid;grid-template-columns:1fr 1fr;gap:8px 14px}
      .stat{display:flex;flex-direction:column;gap:1px}
      .stat .k{font-family:ui-monospace,Menlo,monospace;font-size:10px;letter-spacing:.12em;text-transform:uppercase;color:var(--secondary-text-color)}
      .stat .v{font-family:ui-monospace,Menlo,monospace;font-size:16px;font-weight:600;color:var(--primary-text-color);font-variant-numeric:tabular-nums}
      .stat .v.ok{color:${PALETTE.ok}} .stat .v.warn{color:${PALETTE.warn}} .stat .v.bad{color:#e5484d}
      .stat .v.spo2{color:${PALETTE.spo2}}
      .ctl{grid-column:1 / -1;display:flex;gap:8px;flex-wrap:wrap;margin-top:4px}
      .b{font:inherit;font-size:13px;font-weight:600;padding:8px 14px;border-radius:10px;cursor:pointer;
         border:1px solid var(--divider-color);background:var(--secondary-background-color);color:var(--primary-text-color);
         transition:border-color .15s,transform .06s}
      .b:hover{border-color:${PALETTE.accent}} .b:active{transform:translateY(1px)}
      .b.prim{background:${PALETTE.accent}1a;border-color:${PALETTE.accent};color:${PALETTE.accent}}
      .empty{padding:18px;color:var(--secondary-text-color);font-size:14px}
      .empty code{font-family:ui-monospace,Menlo,monospace}
    `;
  }
}

customElements.define("gtx2-watch-card", Gtx2WatchCard);
window.customCards = window.customCards || [];
window.customCards.push({
  type: "gtx2-watch-card",
  name: "GTX2 Watch Card",
  description: "Live round-watch render + safe controls for the Starmax GTX2 (single or fleet).",
  preview: true,
});
console.info("%c GTX2-WATCH-CARD %c loaded ", "background:#7aa2f7;color:#0e1217;font-weight:700", "color:#7aa2f7");
