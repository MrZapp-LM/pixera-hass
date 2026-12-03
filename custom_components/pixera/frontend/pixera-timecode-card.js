/*
 * Pixera timecode card for Home Assistant.
 *
 * Shows a Pixera timeline's timecode and the countdown to the next cue,
 * running smoothly in the browser: the values are extrapolated from the
 * media player's position and timestamp, so Home Assistant itself sees no
 * state change while the timeline plays. Lists all cues; tapping one jumps
 * there (pixera.apply_cue). Optional play / pause / stop buttons.
 *
 * type: custom:pixera-timecode-card
 * entity: media_player.pixera_..._timeline_1
 * name: Show            # optional
 * show_cues: true       # optional, default true
 * show_controls: true   # optional, default true
 */

const VERSION = "0.4.0";

export function framesToTimecode(frames, fps) {
  const base = Math.max(1, Math.round(fps || 25));
  const total = Math.max(0, Math.floor(frames));
  const ff = total % base;
  const sec = Math.floor(total / base);
  const pad = (n) => String(n).padStart(2, "0");
  return `${pad(Math.floor(sec / 3600))}:${pad(Math.floor(sec / 60) % 60)}:${pad(sec % 60)}:${pad(ff)}`;
}

/** Current position in seconds, extrapolated while playing. */
export function positionNow(stateObj, nowMs = Date.now()) {
  const a = stateObj.attributes || {};
  let pos = Number(a.media_position) || 0;
  if (stateObj.state === "playing" && a.media_position_updated_at) {
    pos += Math.max(0, (nowMs - Date.parse(a.media_position_updated_at)) / 1000);
  }
  return pos;
}

export function nextCue(cues, pos) {
  return (cues || []).find((c) => typeof c.seconds === "number" && c.seconds > pos + 1e-6) || null;
}

export function currentCue(cues, pos) {
  let current = null;
  for (const c of cues || []) {
    if (typeof c.seconds === "number" && c.seconds <= pos + 1e-6) current = c;
  }
  return current;
}

class PixeraTimecodeCard extends HTMLElement {
  setConfig(config) {
    if (!config || !config.entity) throw new Error("Set 'entity' to a Pixera media player");
    this._config = { show_cues: true, show_controls: true, ...config };
    this._built = false;
  }

  static getStubConfig(hass) {
    const entity = Object.keys(hass.states).find(
      (id) => id.startsWith("media_player.") && hass.states[id].attributes.fps !== undefined
    );
    return { entity: entity || "media_player.pixera" };
  }

  getCardSize() {
    const cues = this._stateObj?.attributes?.cues?.length || 0;
    return 3 + (this._config?.show_cues ? Math.min(cues, 8) : 0);
  }

  set hass(hass) {
    this._hass = hass;
    const stateObj = hass.states[this._config.entity];
    const changed = stateObj !== this._stateObj;
    this._stateObj = stateObj;
    if (!this._built) this._build();
    if (changed) this._renderStatic();
    this._renderTime();
    this._ensureLoop();
  }

  connectedCallback() {
    this._ensureLoop();
  }

  disconnectedCallback() {
    if (this._raf) cancelAnimationFrame(this._raf);
    this._raf = null;
  }

  _build() {
    this.attachShadow({ mode: "open" });
    this.shadowRoot.innerHTML = `
      <style>
        ha-card { padding: 16px; }
        .head { display: flex; justify-content: space-between; align-items: baseline; gap: 8px; }
        .name { font-size: 1.1em; font-weight: 500; }
        .state { color: var(--secondary-text-color); font-size: 0.9em; text-transform: uppercase; letter-spacing: .05em; }
        .tc { font-family: ui-monospace, "SF Mono", Menlo, Consolas, monospace; font-variant-numeric: tabular-nums;
              font-size: 2.6em; font-weight: 600; line-height: 1.2; margin: 8px 0 4px; }
        .cd { display: flex; justify-content: space-between; gap: 8px; color: var(--secondary-text-color);
              font-variant-numeric: tabular-nums; }
        .cd .v { font-family: ui-monospace, "SF Mono", Menlo, Consolas, monospace; color: var(--primary-text-color); }
        .controls { display: flex; gap: 8px; margin-top: 12px; }
        .controls button { flex: 1; }
        button { font: inherit; cursor: pointer; border: 1px solid var(--divider-color);
                 background: var(--card-background-color); color: var(--primary-text-color);
                 border-radius: 8px; padding: 8px; }
        button:hover { background: var(--secondary-background-color); }
        button:disabled { opacity: .5; cursor: default; }
        .cues { list-style: none; margin: 12px 0 0; padding: 0; border-top: 1px solid var(--divider-color); }
        .cues li button { width: 100%; display: grid; grid-template-columns: 4em 1fr auto; gap: 8px;
                          text-align: left; border: none; border-radius: 6px; padding: 8px 6px; }
        .cues li button.current { background: var(--secondary-background-color); font-weight: 600; }
        .cues .num { color: var(--secondary-text-color); font-variant-numeric: tabular-nums; }
        .cues .t { font-family: ui-monospace, "SF Mono", Menlo, Consolas, monospace; color: var(--secondary-text-color); }
        .empty { color: var(--secondary-text-color); padding: 8px 6px; }
        .warn { color: var(--error-color); }
      </style>
      <ha-card>
        <div class="head"><span class="name"></span><span class="state"></span></div>
        <div class="tc">--:--:--:--</div>
        <div class="cd"><span class="next"></span><span class="v countdown"></span></div>
        <div class="controls">
          <button data-svc="media_play" title="Play">▶︎ Play</button>
          <button data-svc="media_pause" title="Pause">❚❚ Pause</button>
          <button data-svc="media_stop" title="Stop">■ Stop</button>
        </div>
        <ul class="cues"></ul>
      </ha-card>`;
    const root = this.shadowRoot;
    this._el = {
      name: root.querySelector(".name"),
      state: root.querySelector(".state"),
      tc: root.querySelector(".tc"),
      next: root.querySelector(".next"),
      countdown: root.querySelector(".countdown"),
      controls: root.querySelector(".controls"),
      cues: root.querySelector(".cues"),
    };
    this._el.controls.addEventListener("click", (ev) => {
      const svc = ev.target.closest("button")?.dataset.svc;
      if (svc) this._hass.callService("media_player", svc, { entity_id: this._config.entity });
    });
    this._el.cues.addEventListener("click", (ev) => {
      const btn = ev.target.closest("button[data-index]");
      if (!btn) return;
      const cue = this._stateObj?.attributes?.cues?.[Number(btn.dataset.index)];
      if (!cue) return;
      const data = { entity_id: this._config.entity };
      if (cue.number) data.cue_number = cue.number;
      else data.cue = cue.name;
      this._hass.callService("pixera", "apply_cue", data);
    });
    this._built = true;
  }

  _renderStatic() {
    const s = this._stateObj;
    const el = this._el;
    if (!s) {
      el.name.textContent = this._config.entity;
      el.state.innerHTML = `<span class="warn">not found</span>`;
      el.cues.innerHTML = "";
      return;
    }
    const a = s.attributes;
    el.name.textContent = this._config.name || a.media_title || a.friendly_name || this._config.entity;
    el.state.textContent = s.state === "idle" ? "stopped" : s.state;
    el.controls.style.display = this._config.show_controls ? "" : "none";
    const unavailable = s.state === "unavailable";
    for (const b of el.controls.querySelectorAll("button")) b.disabled = unavailable;

    el.cues.style.display = this._config.show_cues ? "" : "none";
    const cues = a.cues || [];
    if (!cues.length) {
      el.cues.innerHTML = `<li class="empty">No cues</li>`;
    } else {
      el.cues.innerHTML = cues
        .map(
          (c, i) => `<li><button data-index="${i}" ${unavailable ? "disabled" : ""}>
            <span class="num"></span><span class="label"></span><span class="t"></span></button></li>`
        )
        .join("");
      el.cues.querySelectorAll("button").forEach((btn, i) => {
        btn.querySelector(".num").textContent = cues[i].number || "";
        btn.querySelector(".label").textContent = cues[i].name || "";
        btn.querySelector(".t").textContent = cues[i].timecode || "";
        btn.title = `Jump to cue ${cues[i].number || ""} ${cues[i].name || ""}`.trim();
      });
    }
    this._lastCurrent = undefined;
  }

  _renderTime() {
    const s = this._stateObj;
    const el = this._el;
    if (!s || s.state === "unavailable") {
      el.tc.textContent = "--:--:--:--";
      el.next.textContent = "";
      el.countdown.textContent = "";
      return;
    }
    const fps = Number(s.attributes.fps) || 25;
    const pos = positionNow(s);
    el.tc.textContent = framesToTimecode(pos * fps, fps);
    const cues = s.attributes.cues || [];
    const next = nextCue(cues, pos);
    if (next) {
      el.next.textContent = `Next: ${[next.number, next.name].filter(Boolean).join(" ")}`;
      el.countdown.textContent = "−" + framesToTimecode((next.seconds - pos) * fps, fps);
    } else {
      el.next.textContent = cues.length ? "No further cue" : "";
      el.countdown.textContent = "";
    }
    const current = currentCue(cues, pos);
    const idx = current ? cues.indexOf(current) : -1;
    if (idx !== this._lastCurrent) {
      el.cues.querySelectorAll("button[data-index]").forEach((b) =>
        b.classList.toggle("current", Number(b.dataset.index) === idx)
      );
      this._lastCurrent = idx;
    }
  }

  _ensureLoop() {
    const playing = this._stateObj?.state === "playing";
    if (!playing || !this.isConnected || this._raf) return;
    const fps = Math.min(25, Number(this._stateObj.attributes.fps) || 25);
    const interval = 1000 / fps;
    let last = 0;
    const step = (t) => {
      this._raf = null;
      if (this._stateObj?.state !== "playing" || !this.isConnected) {
        this._renderTime();
        return;
      }
      if (t - last >= interval) {
        last = t;
        this._renderTime();
      }
      this._raf = requestAnimationFrame(step);
    };
    this._raf = requestAnimationFrame(step);
  }
}

if (!customElements.get("pixera-timecode-card")) {
  customElements.define("pixera-timecode-card", PixeraTimecodeCard);
  window.customCards = window.customCards || [];
  window.customCards.push({
    type: "pixera-timecode-card",
    name: "Pixera timecode",
    description: "Running timecode, countdown to the next cue and a cue list to jump to.",
    documentationURL: "https://github.com/MrZapp-LM/pixera-hass",
  });
  console.info(`%c PIXERA-TIMECODE-CARD %c ${VERSION} `, "background:#333;color:#fff", "");
}
