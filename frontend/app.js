const $ = (s) => document.querySelector(s);
const $$ = (s) => Array.from(document.querySelectorAll(s));
const COL = { 0: "#3ddc84", 1: "#f5c518", 2: "#ff8a1f", 3: "#ef4444" };
const VIEWS = ["front", "rear", "left", "right"];
const STAGE_FRIENDLY = {
  OBJECT_DETECTED: "MONITORING",
  POTENTIAL_HAZARD: "CAUTION",
  COLLISION_RISK_PREDICTED: "RISK PREDICTED",
  HIGH_PRIORITY_WARNING: "IMMEDIATE ACTION",
};
const NAMES = {
  front_collision: "Front collision risk — brake now",
  front_vehicle: "Vehicle approaching ahead",
  rear_collision: "Rear collision risk detected",
  rear_truck_fast: "Fast truck approaching from behind",
  side_collision: "Side collision risk detected",
  ped_ahead: "Pedestrian ahead",
  ped_risk: "Pedestrian in your path — brake now",
  ped_crossing_intent: "Pedestrian may be crossing ahead",
  two_front: "Two-wheeler ahead in your path",
  two_left: "Two-wheeler approaching from the left",
  two_right: "Two-wheeler approaching from the right",
  two_rear: "Two-wheeler approaching from behind",
  two_wheeler_cutin: "Two-wheeler moving into your path",
  blind_left: "Vehicle in left blind spot",
  blind_right: "Vehicle in right blind spot",
  pothole: "Pothole ahead — slow down",
  pothole_possible: "Possible pothole ahead (experimental)",
  speed_breaker: "Speed breaker ahead — reduce speed",
  crossing: "Pedestrian crossing ahead",
  road_damaged: "Damaged road section ahead",
  crack: "Road cracks detected (experimental)",
  waterlogging: "Waterlogging detected ahead",
  debris: "Road debris ahead",
  fallen_object: "Fallen object on road ahead",
  road_memory_ahead: "Previously recorded road hazard ahead",
  v2x_hazard: "Vehicle network hazard alert ahead",
  collision_predicted: "Possible collision risk predicted ahead",
  signal_red: "Traffic signal is RED",
  signal_yellow: "Traffic signal is YELLOW",
  signal_green: "Traffic signal is GREEN",
  sign_stop: "Stop sign ahead",
  low_visibility: "Low visibility — drive carefully",
  vis_unreliable: "Poor visibility — detection limited",
  obstacle: "Obstacle ahead — reduce speed",
  animal: "Animal on the road ahead",
  hard_brake: "Sudden hard braking detected",
  radar_front: "Radar: closing vehicle ahead",
  radar_rear: "Radar: fast vehicle behind",
  radar_left: "Radar: vehicle on left",
  radar_right: "Radar: vehicle on right",
  driver_attention: "Driver distraction indicator — focus on road",
  driver_drowsy: "Prolonged eye closure indicator",
  accident_detected: "Possible severe accident detected",
  manual_sos_activated: "Manual SOS activated",
  accident_verify: "Impact detected — confirm if safe",
  emergency_call_initiated: "Emergency call 112 initiated (test mode)",
  emergency_call_ended: "Emergency call ended",
  gps_unavailable: "GPS signal unavailable",
  network_unavailable: "Network unavailable — alerts queued",
};

// State
let S = null;
let selectedView = "front";
let camStream = null;
let drvStream = null;
let camTimer = null;
let drvTimer = null;
let camBusy = false;
let drvBusy = false;
let browserCamActive = false;
let serverImg = new Image();
let serverFrameReady = false;
let lastServerB64 = "";
let lastBrowserDet = { objects: [], hazards: [], w: 640, h: 480 };
let voiceOn = false;
let userPausedVoice = false;
let speaking = { pri: 0 };
let audioFail = false;
let lastEmAlertId = 0;
let gpsWatch = null;
let hazards = [];
let langsList = [];

const mainCanvas = $("#mainCanvas");
const mctx = mainCanvas.getContext("2d");
const camVideo = $("#camVideo");
const drvVideo = $("#drvVideo");
const capCanvas = document.createElement("canvas");
const capCtx = capCanvas.getContext("2d");
const drvCap = document.createElement("canvas");
const drvCapCtx = drvCap.getContext("2d");

const post = (u, b) => fetch(u, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(b || {}) }).then((r) => r.json());
const patchReq = (u, b) => fetch(u, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify(b || {}) }).then((r) => r.json());

// ---------- Navigation (5 clean sections) ----------
$$(".nav-btn").forEach((b) => {
  b.onclick = () => {
    $$(".nav-btn").forEach((x) => x.classList.remove("active"));
    $$(".page").forEach((p) => p.classList.remove("active"));
    b.classList.add("active");
    $("#page-" + b.dataset.page).classList.add("active");
    if (b.dataset.page === "memory") { pullHazards(); pullV2X(); }
    if (b.dataset.page === "emergency") { pullContacts(); pullIncidents(); }
  };
});

// ---------- WebSocket connection ----------
function connectWS() {
  const ws = new WebSocket((location.protocol === "https:" ? "wss://" : "ws://") + location.host + "/ws");
  ws.onmessage = (m) => {
    const d = JSON.parse(m.data);
    if (!d.views) return;
    S = d;
    renderState(d);
  };
  ws.onclose = () => setTimeout(connectWS, 1000);
}
connectWS();

// ---------- REAL LAPTOP WEBCAM (AUTO-START ON LAUNCH) ----------
function showCamNotice(title, msg) {
  $("#camNoticeTitle").textContent = title;
  $("#camNoticeMsg").textContent = msg;
  $("#camNotice").classList.remove("hidden");
}
function hideCamNotice() {
  $("#camNotice").classList.add("hidden");
}

async function startBrowserWebcam() {
  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
    showCamNotice(
      "Browser webcam unavailable",
      "Your browser blocked camera access (use http://localhost:8000 or HTTPS). You can also play the recorded sample clip below."
    );
    $("#srcPill").textContent = "WEBCAM UNAVAILABLE";
    return false;
  }
  stopBrowserWebcam(false);
  // Stop any recorded/backend stream on front so live webcam takes priority
  await post("/api/source", { view: "front", source: "" }).catch(() => {});
  $("#srcPill").textContent = "REQUESTING CAMERA...";
  try {
    let stream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ video: { width: { ideal: 640 }, height: { ideal: 480 } }, audio: false });
    } catch (e1) {
      stream = await navigator.mediaDevices.getUserMedia({ video: true, audio: false });
    }
    camStream = stream;
    camVideo.srcObject = stream;
    await camVideo.play();
    browserCamActive = true;
    selectedView = "front";
    localStorage.setItem("clearline_cam_pref", "browser");
    hideCamNotice();
    $("#srcPill").textContent = "FRONT · LIVE WEBCAM";
    startFrameSender();
    return true;
  } catch (err) {
    browserCamActive = false;
    let title = "Camera could not start";
    let msg = err && err.message ? err.message : "Check your camera settings.";
    if (err.name === "NotAllowedError" || err.name === "PermissionDeniedError") {
      title = "Camera permission denied";
      msg = "Allow camera permission for this site in Chrome (click the camera/lock icon in the address bar), then click Try Webcam Again.";
    } else if (err.name === "NotFoundError" || err.name === "DevicesNotFoundError") {
      title = "No webcam detected";
      msg = "No camera device was found on this computer. Connect a webcam or play the recorded sample clip.";
    } else if (err.name === "NotReadableError" || err.name === "TrackStartError") {
      title = "Camera is already in use";
      msg = "Another app or tab is using your webcam. Close it and click Restart Camera.";
    }
    $("#srcPill").textContent = "FRONT · UNAVAILABLE";
    showCamNotice(title, msg);
    return false;
  }
}

function stopBrowserWebcam(showMsg = true) {
  if (camTimer) { clearInterval(camTimer); camTimer = null; }
  if (camStream) {
    camStream.getTracks().forEach((t) => t.stop());
    camStream = null;
  }
  camVideo.srcObject = null;
  browserCamActive = false;
  post("/api/frame/front/clear").catch(() => {});
  if (showMsg && !(S && S.views && S.views.front && S.views.front.active && S.views.front.source_kind === "RECORDED")) {
    $("#srcPill").textContent = "CAMERA STOPPED";
    showCamNotice("Camera stopped", "Click Start Camera to resume your live laptop webcam, or load a recorded road clip.");
  }
}

function startFrameSender() {
  if (camTimer) clearInterval(camTimer);
  camTimer = setInterval(async () => {
    if (!browserCamActive || camBusy || !camVideo.videoWidth) return;
    camBusy = true;
    try {
      const w = 640;
      const h = Math.round(w * (camVideo.videoHeight / camVideo.videoWidth));
      capCanvas.width = w;
      capCanvas.height = h;
      capCtx.drawImage(camVideo, 0, 0, w, h);
      const blob = await new Promise((res) => capCanvas.toBlob(res, "image/jpeg", 0.72));
      if (blob) {
        const resp = await fetch("/api/frame/front", { method: "POST", body: blob });
        if (resp.ok) {
          const data = await resp.json();
          lastBrowserDet = { objects: data.objects || [], hazards: data.hazards || [], w: data.w || w, h: data.h || h };
        }
      }
    } catch (e) {
      // ignore transient network glitches
    } finally {
      camBusy = false;
    }
  }, 180); // ~5.5 FPS AI upload; preview itself runs at full 30-60 FPS in requestAnimationFrame!
}

// Smooth 60 FPS canvas loop for the main live display
function drawLoop() {
  const vw = mainCanvas.width, vh = mainCanvas.height;
  if (browserCamActive && selectedView === "front" && camVideo.readyState >= 2) {
    const w = 640, h = Math.round(w * (camVideo.videoHeight / camVideo.videoWidth));
    if (mainCanvas.width !== w || mainCanvas.height !== h) {
      mainCanvas.width = w; mainCanvas.height = h;
    }
    mctx.drawImage(camVideo, 0, 0, mainCanvas.width, mainCanvas.height);
    const lvl = S ? Math.min(3, S.level || 0) : 0;
    drawAROverlay(mctx, mainCanvas.width, mainCanvas.height, lastBrowserDet, lvl, S ? S.zones : null);
  } else if (S && S.views && S.views[selectedView] && S.views[selectedView].active && S.views[selectedView].jpeg) {
    const fv = S.views[selectedView];
    if (fv.jpeg !== lastServerB64) {
      lastServerB64 = fv.jpeg;
      serverImg.onload = () => { serverFrameReady = true; };
      serverImg.src = "data:image/jpeg;base64," + fv.jpeg;
    }
    if (serverFrameReady && serverImg.width) {
      if (mainCanvas.width !== fv.w || mainCanvas.height !== fv.h) {
        mainCanvas.width = fv.w; mainCanvas.height = fv.h;
      }
      mctx.drawImage(serverImg, 0, 0, mainCanvas.width, mainCanvas.height);
      const lvl = Math.min(3, S.level || 0);
      drawAROverlay(mctx, mainCanvas.width, mainCanvas.height, fv, lvl, S.zones);
    }
  } else if (!browserCamActive) {
    mctx.fillStyle = "#050605";
    mctx.fillRect(0, 0, vw, vh);
  }
  requestAnimationFrame(drawLoop);
}
requestAnimationFrame(drawLoop);

function drawAROverlay(ctx, W, H, data, lvl, zones) {
  // Subtle road corridor guide for FRONT view
  if (selectedView === "front") {
    const lo = 0.28 * W, hi = 0.72 * W, topL = 0.43 * W, topR = 0.57 * W, topY = 0.56 * H;
    const col = COL[lvl] || COL[0];
    ctx.strokeStyle = col + "99";
    ctx.lineWidth = 2;
    ctx.setLineDash([8, 8]);
    ctx.beginPath();
    ctx.moveTo(lo, H); ctx.lineTo(topL, topY);
    ctx.moveTo(hi, H); ctx.lineTo(topR, topY);
    ctx.stroke();
    ctx.setLineDash([]);
  }

  const sx = W / Math.max(1, data.w || W);
  const sy = H / Math.max(1, data.h || H);

  (data.objects || []).forEach((o) => {
    const x1 = o.bbox[0] * sx, y1 = o.bbox[1] * sy, x2 = o.bbox[2] * sx, y2 = o.bbox[3] * sy;
    const c = COL[o.level || 0] || "#d9dfda";
    const vul = o.group === "pedestrian" || o.group === "twowheeler";
    ctx.strokeStyle = o.level ? c : (vul ? "#f5c518" : "#d9dfda");
    ctx.lineWidth = o.level >= 2 ? 3 : 2;
    ctx.strokeRect(x1, y1, x2 - x1, y2 - y1);

    let label = `${o.label.toUpperCase()} ${Math.round(o.conf * 100)}%`;
    if (o.signal) label += ` · ${o.signal.toUpperCase()}`;
    ctx.font = "700 12px Segoe UI, Arial";
    const tw = ctx.measureText(label).width + 10;
    ctx.fillStyle = o.level ? c : "#0f1411e6";
    ctx.fillRect(x1, Math.max(0, y1 - 21), tw, 21);
    ctx.fillStyle = o.level >= 3 ? "#fff" : (o.level ? "#000" : "#eef3ef");
    ctx.fillText(label, x1 + 5, Math.max(14, y1 - 6));
  });

  (data.hazards || []).forEach((h) => {
    const x1 = h.bbox[0] * sx, y1 = h.bbox[1] * sy, x2 = h.bbox[2] * sx, y2 = h.bbox[3] * sy;
    const hc = h.type === "waterlogging" ? "#38bdf8" : (h.type === "speed_breaker" ? "#f5c518" : "#ff8a1f");
    ctx.strokeStyle = hc; ctx.lineWidth = 2; ctx.setLineDash([5, 4]);
    ctx.strokeRect(x1, y1, x2 - x1, y2 - y1); ctx.setLineDash([]);
    const txt = `${h.type.replace(/_/g, " ").toUpperCase()} (${h.origin === "model" ? "MODEL" : "EXPER."} ${Math.round(h.conf * 100)}%)`;
    ctx.font = "700 11px Segoe UI, Arial";
    ctx.fillStyle = hc;
    ctx.fillText(txt, x1 + 4, Math.min(H - 8, y1 + 15));
  });

  // Directional threat arrows when rear/side risk is elevated
  if (zones) {
    const arrow = (x, y, ang, zlvl, txt) => {
      if (!zlvl || zlvl < 2) return;
      ctx.save(); ctx.translate(x, y); ctx.rotate(ang);
      ctx.fillStyle = COL[zlvl];
      ctx.beginPath(); ctx.moveTo(0, -14); ctx.lineTo(11, 8); ctx.lineTo(0, 3); ctx.lineTo(-11, 8); ctx.closePath(); ctx.fill();
      ctx.restore();
      ctx.fillStyle = COL[zlvl]; ctx.font = "800 11px Segoe UI"; ctx.textAlign = "center";
      ctx.fillText(txt, x, y + 24); ctx.textAlign = "left";
    };
    arrow(W / 2, H - 72, Math.PI, zones.rear && zones.rear.level, "REAR RISK");
    arrow(34, H / 2, -Math.PI / 2, zones.left && zones.left.level, "LEFT");
    arrow(W - 34, H / 2, Math.PI / 2, zones.right && zones.right.level, "RIGHT");
  }
}

// ---------- Camera Buttons ----------
$("#startCamBtn").onclick = () => startBrowserWebcam();
$("#restartCamBtn").onclick = () => startBrowserWebcam();
$("#retryCamBtn").onclick = () => startBrowserWebcam();
$("#stopCamBtn").onclick = () => {
  stopBrowserWebcam(true);
  post("/api/source", { view: "front", source: "" }).catch(() => {});
};
async function loadSampleFront() {
  stopBrowserWebcam(false);
  hideCamNotice();
  const r = await post("/api/source", { view: "front", source: "demo_approach.mp4" });
  selectedView = "front";
  $("#srcPill").textContent = r.ok ? "FRONT · RECORDED SAMPLE" : "SAMPLE ERROR";
  if (r.ok) localStorage.setItem("clearline_cam_pref", "sample");
}
$("#useSampleBtn").onclick = loadSampleFront;
$("#quickSampleBtn").onclick = loadSampleFront;

// Optional Driver Attention Camera (explicit user permission only)
async function startDriverCam() {
  try {
    drvStream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "user", width: { ideal: 320 }, height: { ideal: 240 } }, audio: false });
    drvVideo.srcObject = drvStream;
    await drvVideo.play();
    $("#drvSetMsg").textContent = "Driver camera active (local processing only — frames are never stored).";
    if (drvTimer) clearInterval(drvTimer);
    drvTimer = setInterval(async () => {
      if (drvBusy || !drvVideo.videoWidth) return;
      drvBusy = true;
      try {
        drvCap.width = 320; drvCap.height = 240;
        drvCapCtx.drawImage(drvVideo, 0, 0, 320, 240);
        const blob = await new Promise((res) => drvCap.toBlob(res, "image/jpeg", 0.65));
        if (blob) await fetch("/api/frame/driver", { method: "POST", body: blob });
      } catch (e) {} finally { drvBusy = false; }
    }, 450);
  } catch (e) {
    $("#drvSetMsg").textContent = "Driver camera permission denied or unavailable.";
  }
}
function stopDriverCam() {
  if (drvTimer) { clearInterval(drvTimer); drvTimer = null; }
  if (drvStream) { drvStream.getTracks().forEach((t) => t.stop()); drvStream = null; }
  drvVideo.srcObject = null;
  post("/api/frame/driver/clear").catch(() => {});
  $("#drvSetMsg").textContent = "Driver camera disabled.";
}
$("#startDrvBtn").onclick = startDriverCam;
$("#stopDrvBtn").onclick = stopDriverCam;

// ---------- Render Live State ----------
function renderState(s) {
  const sev = s.severity_name || "NORMAL";
  const stageEl = $("#stage");
  stageEl.className = "stage sev-" + (s.emergency && s.emergency.mode === "EMERGENCY" ? "EMERGENCY" : sev);
  $("#sevBadge").textContent = s.emergency && s.emergency.mode === "EMERGENCY" ? "EMERGENCY" : sev;

  const isFallback = s.detector.startsWith("FALLBACK");
  const isLoading = s.detector.startsWith("LOADING");
  const aiLabel = isLoading ? "AI: Loading..." : (isFallback ? "AI: Limited (Model Missing)" : "AI: YOLOv8n Active");
  $("#aiPill").textContent = aiLabel;

  // Source pill honesty
  const fv = s.views[selectedView] || s.views.front;
  if (browserCamActive && selectedView === "front") {
    $("#srcPill").textContent = "FRONT · LIVE WEBCAM";
    hideCamNotice();
  } else if (fv.active) {
    $("#srcPill").textContent = `${selectedView.toUpperCase()} · ${fv.source_kind}`;
    hideCamNotice();
  }

  // Top compact status bar
  const gs = s.sensors.gps_status || "UNAVAILABLE";
  const netOn = !(s.cfg && s.cfg.network_available === false);
  const langName = (langsList.find((l) => l.code === (s.cfg && s.cfg.lang)) || {}).name || "English";
  $("#statusBar").innerHTML = [
    `<span class="sp ${s.views.front.active || browserCamActive ? "ok" : "warn"}"><i></i>Front camera: ${browserCamActive ? "LIVE" : (s.views.front.active ? s.views.front.source_kind : "OFF")}</span>`,
    `<span class="sp ${isFallback || isLoading ? "warn" : "ok"}"><i></i>${aiLabel}</span>`,
    `<span class="sp ${voiceOn && !(s.cfg && s.cfg.mute) ? "ok" : "warn"}"><i></i>Voice: ${voiceOn ? (s.cfg.mute ? "Muted" : langName) : "Off (click VOICE OFF)"}</span>`,
    `<span class="sp ${gs === "CONNECTED" ? "ok" : gs === "SIMULATED" ? "sim" : "bad"}"><i></i>GPS: ${gs}</span>`,
    `<span class="sp ${netOn ? "ok" : "bad"}"><i></i>Network: ${netOn ? "Online" : "Offline"}</span>`,
  ].join("");

  // Compact 4-direction pills (NO empty black boxes!)
  $("#dirStrip").innerHTML = VIEWS.map((v) => {
    const z = s.zones[v] || {};
    const live = (v === "front" && browserCamActive) || (s.views[v] && s.views[v].active);
    const label = live ? (v === "front" && browserCamActive ? "LIVE" : s.views[v].source_kind) : "NOT CONNECTED";
    const cls = z.level >= 3 ? "high" : (z.level >= 1 ? "warn" : (live ? "on" : ""));
    return `<button class="dir-pill ${cls}" onclick="pickView('${v}')">${v.toUpperCase()}: ${label}</button>`;
  }).join("");

  // Main warning banner & right safety card
  const top = s.top;
  const topMsg = s.emergency && s.emergency.mode === "EMERGENCY"
    ? "EMERGENCY MODE ACTIVE — SEE EMERGENCY SCREEN"
    : (top ? (NAMES[top.code] || top.code) : "All clear — monitoring road ahead");
  $("#mainBanner").textContent = topMsg;

  const sc = $("#safetyCard");
  sc.className = "card safety-card " + sev;
  $("#safetyState").textContent = sev;
  $("#safetyDesc").textContent = top ? `${topMsg} (${top.source === "CAMERA" ? "live camera" : top.source.toLowerCase()})` : "No immediate collision risks detected.";
  $("#riskStageBadge").textContent = STAGE_FRIENDLY[(s.predictive || {}).stage] || "MONITORING";

  // Active warnings list (deduplicated by code+zone)
  const sortedEv = [...s.events].sort((a, b) => b.priority - a.priority || b.level - a.level);
  const seen = new Set();
  const cleanEv = sortedEv.filter((e) => { if (seen.has(e.key)) return false; seen.add(e.key); return true; }).slice(0, 6);
  $("#eventsList").innerHTML = cleanEv.length
    ? cleanEv.map((e) => `<li class="l${e.level}"><strong>${NAMES[e.code] || e.code}</strong><span class="meta">${e.zone.toUpperCase()} &middot; ${e.source} &middot; ${Math.round(e.conf * 100)}% confidence</span></li>`).join("")
    : '<li class="l0"><strong>No active warnings</strong><span class="meta">Road monitoring is clear</span></li>';

  // Weather summary
  const w = (fv && fv.weather) || (s.views.front && s.views.front.weather);
  if (w) {
    const wc = w.visibility >= 60 ? "#3ddc84" : (w.visibility >= 35 ? "#f5c518" : "#ef4444");
    $("#visFill").style.width = w.visibility + "%";
    $("#visFill").style.background = wc;
    $("#wxBadge").textContent = w.reliable ? w.conditions[0] : "LOW VISIBILITY";
    $("#wxSummary").innerHTML = `<span>Visibility score</span><strong>${w.visibility}/100</strong><span>Conditions</span><strong>${w.conditions.join(", ")}</strong>`;
  } else {
    $("#wxBadge").textContent = "NO FEED";
    $("#wxSummary").innerHTML = `<span>Status</span><strong>Waiting for camera</strong>`;
  }

  // Driver attention summary
  const d = s.driver || {};
  $("#drvBadge").textContent = d.status || "OFF";
  $("#drvBadge").className = "mini-badge " + (d.status === "NORMAL" ? "ok" : (d.status === "WARNING" ? "bad" : ""));
  $("#drvSummary").textContent = d.message || "Optional driver camera is off.";

  // Quick voice/location card
  $("#quickVoiceStatus").textContent = audioFail ? "Unavailable" : (voiceOn ? (s.cfg.mute ? "Muted" : "Active") : "Off");
  $("#quickLang").textContent = langName;
  $("#quickGps").textContent = s.sensors.gps ? `${gs} (${s.sensors.gps.lat.toFixed(4)}, ${s.sensors.gps.lon.toFixed(4)})` : gs;

  // Alert log
  $("#logList").innerHTML = s.log.length
    ? s.log.map((a) => `<li class="l${a.level}"><strong>${a.text}</strong><span class="meta">${new Date(a.ts * 1000).toLocaleTimeString()} &middot; ${a.lang}</span></li>`).join("")
    : '<li class="l0">No alerts yet</li>';

  // Performance (measured only)
  const p = s.perf || {};
  $("#perfPanel").innerHTML = `
    <span>AI model</span><strong>${s.detector.slice(0, 32)}</strong>
    <span>Processing FPS</span><strong>${p.fps}</strong>
    <span>Detection time</span><strong>${p.detect_ms} ms</strong>
    <span>Alert latency</span><strong>${p.alert_latency_ms != null ? p.alert_latency_ms + " ms" : "No alert yet"}</strong>`;

  // Sync settings checkboxes safely
  if (s.cfg) {
    if (document.activeElement !== $("#vol")) $("#vol").value = s.cfg.volume;
    if (document.activeElement !== $("#rate")) $("#rate").value = s.cfg.speech_rate || 1.05;
    $("#mute").checked = !!s.cfg.mute;
    $("#sim").checked = !!s.cfg.sim_sensors;
    $("#heur").checked = !!s.cfg.heuristic_hazards;
    $("#memAlerts").checked = s.cfg.road_memory_alerts !== false;
    $("#testMode").checked = s.cfg.emergency_test_mode !== false;
    $("#netAvail").checked = s.cfg.network_available !== false;
    if (document.activeElement !== $("#webhookUrl")) $("#webhookUrl").value = s.cfg.emergency_webhook_url || "";
    if ($("#langSel").options.length > 0 && document.activeElement !== $("#langSel")) $("#langSel").value = s.cfg.lang || "en";
  }

  // Emergency overlay
  renderEmergencyOverlay(s);

  // Voice alerts
  (s.alerts || []).forEach((a) => {
    if (a.id > lastEmAlertId || a.priority < 5) {
      if (a.id > lastEmAlertId) lastEmAlertId = a.id;
      speak(a);
    }
  });
}

window.pickView = (v) => {
  selectedView = v;
  $("#srcView").value = v;
  if (v !== "front" && !(S && S.views && S.views[v] && S.views[v].active)) {
    showCamNotice(`${v.toUpperCase()} camera not connected`, "Your laptop has one webcam (used as FRONT). Attach another camera or recorded dashcam video in Settings.");
  } else if (v === "front" && browserCamActive) {
    hideCamNotice();
  }
};

// ---------- Emergency Mode (Automatic + Manual SOS) ----------
async function triggerManualSOS() {
  voiceOn = true;
  $("#voiceBtn").textContent = "VOICE ON";
  await post("/api/emergency/sos");
}
$("#sosBtn").onclick = triggerManualSOS;
$("#sosBtnPage").onclick = triggerManualSOS;

function renderEmergencyOverlay(s) {
  const em = s.emergency || {};
  const vo = $("#verifyOverlay"), eo = $("#emergencyOverlay");
  if (em.mode === "VERIFYING") {
    vo.classList.remove("hidden");
    $("#verifySec").textContent = Math.ceil(em.verify_remaining_s || 0);
  } else {
    vo.classList.add("hidden");
  }

  if (em.mode === "EMERGENCY" && em.active_incident) {
    const inc = em.active_incident;
    eo.classList.remove("hidden");
    $("#emHeadline").textContent = inc.headline || "SEVERE ACCIDENT DETECTED";
    $("#emSubtitle").textContent = inc.activation_mode === "MANUAL_SOS"
      ? "Occupant activated Emergency SOS."
      : `Possible ${(inc.accident_type || "collision").replace(/_/g, " ")} detected.`;
    $("#emTestPill").textContent = inc.simulated
      ? "TEST MODE — NO REAL 112 CALL PLACED"
      : "LIVE PLATFORM LIMITATION: USE PHONE DIALER LINK TO CALL 112";
    $("#emGpsStatus").textContent = inc.gps_status + (inc.gps_acc != null ? ` (±${Math.round(inc.gps_acc)}m)` : "");
    $("#emGpsCoords").textContent = inc.lat != null && inc.lon != null
      ? `${inc.lat.toFixed(6)}, ${inc.lon.toFixed(6)}`
      : "GPS unavailable — no live or saved coordinates.";
    const ml = $("#emMapLink");
    if (inc.map_link) { ml.href = inc.map_link; ml.classList.remove("hidden"); } else ml.classList.add("hidden");
    $("#emCallStatus").textContent = inc.call_status === "TEST_MODE_CALL_INITIATED" ? "Initiating (Test Mode)" : inc.call_status;
    $("#emCallNote").textContent = inc.call_note || "";
    const tl = $("#emTelLink");
    if (!inc.simulated) tl.classList.remove("hidden"); else tl.classList.add("hidden");
    const nl = inc.notifications || [];
    $("#emNotifList").innerHTML = nl.length
      ? nl.map((n) => `<li><b>${n.contact_name}</b> (${n.phone}) &mdash; <b>${n.status.toUpperCase()}</b> (${n.channel})</li>`).join("")
      : "<li>No emergency contacts configured yet. Add them in the Emergency tab.</li>";
    $("#emMeta").textContent = `Incident ID: ${inc.id} · Time: ${new Date(inc.ts * 1000).toLocaleString()} · Vehicle: ${inc.vehicle_id || "-"}`;
  } else {
    eo.classList.add("hidden");
  }
}

$("#cancelVerifyBtn").onclick = () => post("/api/emergency/cancel-verify");
$("#endCallBtn").onclick = async () => {
  const r = await post("/api/emergency/end-call", { reason: "Occupant pressed END CALL" });
  $("#crashNote").textContent = r.message || "Call ended.";
  pullIncidents();
};

// ---------- 10-Language Voice Engine ----------
function findBestVoice(tag) {
  if (!("speechSynthesis" in window)) return null;
  const vs = speechSynthesis.getVoices() || [];
  const exact = vs.find((v) => v.lang.toLowerCase() === tag.toLowerCase());
  if (exact) return { voice: exact, exact: true };
  const prefix = tag.split("-")[0].toLowerCase();
  const near = vs.find((v) => v.lang.toLowerCase().startsWith(prefix));
  return near ? { voice: near, exact: false } : null;
}
function checkVoiceAvailability() {
  const opt = $("#langSel").selectedOptions[0];
  if (!opt) return;
  const tag = opt.dataset.tag || "en-IN";
  const m = findBestVoice(tag);
  if (m) {
    $("#voiceAvailMsg").innerHTML = `<span style="color:#3ddc84">✓ Speech voice installed:</span> ${m.voice.name} (${m.voice.lang})`;
  } else {
    $("#voiceAvailMsg").innerHTML = `<span style="color:#f5c518">⚠ No ${tag} voice installed on this OS/browser.</span> On-screen text stays in ${opt.textContent}; audio falls back to English until you install the language voice pack.`;
  }
}
if ("speechSynthesis" in window) speechSynthesis.onvoiceschanged = checkVoiceAvailability;

function beep(pri) {
  try {
    const a = beep.ctx || (beep.ctx = new (window.AudioContext || window.webkitAudioContext)());
    const o = a.createOscillator(), g = a.createGain();
    o.frequency.value = pri >= 5 ? 1150 : (pri >= 4 ? 950 : 680);
    g.gain.value = 0.14 * (S ? S.cfg.volume : 1);
    o.connect(g); g.connect(a.destination);
    o.start(); o.stop(a.currentTime + (pri >= 4 ? 0.25 : 0.12));
  } catch (e) {}
}

function speak(a) {
  if (!voiceOn || (S && S.cfg && S.cfg.mute)) return;
  if (!("speechSynthesis" in window)) { audioFail = true; return; }
  if (a.priority > speaking.pri || !speechSynthesis.speaking) speechSynthesis.cancel();
  else if (a.priority < speaking.pri) return;
  if (a.priority >= 3) beep(a.priority);
  const reqTag = a.lang || "en-IN";
  const match = findBestVoice(reqTag);
  const text = (match || reqTag.startsWith("en")) ? a.text : (a.en_fallback || a.text);
  const u = new SpeechSynthesisUtterance(text);
  if (match) u.voice = match.voice;
  u.lang = match ? match.voice.lang : "en-IN";
  u.volume = S ? S.cfg.volume : 1;
  u.rate = S && S.cfg.speech_rate ? S.cfg.speech_rate : 1.05;
  u.onstart = () => (speaking = { pri: a.priority });
  u.onend = () => (speaking = { pri: 0 });
  u.onerror = () => { speaking = { pri: 0 }; };
  speechSynthesis.speak(u);
}

async function testVoice() {
  voiceOn = true; audioFail = false;
  $("#voiceBtn").textContent = "VOICE ON";
  const lang = $("#langSel").value || "en";
  const d = await (await fetch("/api/messages/" + lang)).json();
  speak({ text: d.messages.voice_test || "ClearLine HUD voice alerts are active.", en_fallback: "ClearLine HUD voice alerts are active.", priority: 3, lang: d.tag });
  checkVoiceAvailability();
}
$("#voiceBtn").onclick = () => {
  if (voiceOn) {
    voiceOn = false;
    userPausedVoice = true;
    $("#voiceBtn").textContent = "VOICE OFF";
  } else {
    userPausedVoice = false;
    testVoice();
  }
};
$("#testVoiceBtn").onclick = testVoice;

// ---------- Controls & Settings ----------
$("#langSel").onchange = (e) => { post("/api/config", { lang: e.target.value }); checkVoiceAvailability(); };
$("#vol").oninput = (e) => post("/api/config", { volume: +e.target.value });
$("#rate").oninput = (e) => post("/api/config", { speech_rate: +e.target.value });
$("#mute").onchange = (e) => post("/api/config", { mute: e.target.checked });
$("#sim").onchange = (e) => post("/api/config", { sim_sensors: e.target.checked });
$("#heur").onchange = (e) => post("/api/config", { heuristic_hazards: e.target.checked });
$("#memAlerts").onchange = (e) => post("/api/config", { road_memory_alerts: e.target.checked });
$("#testMode").onchange = (e) => post("/api/config", { emergency_test_mode: e.target.checked });
$("#netAvail").onchange = async (e) => { await post("/api/config", { network_available: e.target.checked }); pullIncidents(); };
$("#webhookUrl").onchange = (e) => post("/api/config", { emergency_webhook_url: e.target.value.trim() });
$("#toggleGpsOff").onclick = () => post("/api/gps/unavailable", { unavailable: !(S && S.sensors && S.sensors.gps_status === "UNAVAILABLE") });
$("#reloadModelBtn").onclick = async () => {
  const r = await post("/api/detector/reload");
  $("#setMsg").textContent = "AI detector: " + r.detector;
};
$("#quickGpsBtn").onclick = () => {
  if (!navigator.geolocation) return alert("Geolocation not supported in this browser");
  if (gpsWatch) navigator.geolocation.clearWatch(gpsWatch);
  gpsWatch = navigator.geolocation.watchPosition(
    (p) => post("/api/gps", { lat: p.coords.latitude, lon: p.coords.longitude, speed: p.coords.speed, acc: p.coords.accuracy }),
    (e) => alert("GPS error: " + e.message),
    { enableHighAccuracy: true }
  );
};

// Source picker (Settings tab)
const srcType = $("#srcType"), srcVal = $("#srcVal"), srcFile = $("#srcFile");
srcType.onchange = () => {
  srcVal.hidden = true; srcFile.hidden = true;
  if (srcType.value === "sample") { srcVal.hidden = false; srcVal.value = "demo_approach.mp4"; }
  if (srcType.value === "webcam") { srcVal.hidden = false; srcVal.placeholder = "0"; srcVal.value = "0"; }
  if (srcType.value === "url") { srcVal.hidden = false; srcVal.placeholder = "http://phone-ip:8080/video"; srcVal.value = ""; }
  if (srcType.value === "file") srcFile.hidden = false;
};
$("#srcGo").onclick = async () => {
  const view = $("#srcView").value;
  if (srcType.value === "browser" && view === "front") {
    const ok = await startBrowserWebcam();
    $("#srcMsg").textContent = ok ? "Live laptop webcam started." : "Could not open webcam.";
    return;
  }
  if (view === "front") stopBrowserWebcam(false);
  let r;
  if (srcType.value === "file") {
    if (!srcFile.files[0]) return ($("#srcMsg").textContent = "Choose a video file first.");
    const fd = new FormData(); fd.append("file", srcFile.files[0]);
    r = await (await fetch("/api/upload/" + view, { method: "POST", body: fd })).json();
  } else {
    r = await post("/api/source", { view, source: srcType.value === "stop" ? "" : srcVal.value });
  }
  $("#srcMsg").textContent = r.message || (r.ok ? "Updated." : "Failed.");
  if (r.ok) { selectedView = view; hideCamNotice(); }
};

// Crash simulation buttons
$$("[data-crash]").forEach((b) => {
  b.onclick = async () => {
    if (!userPausedVoice && !voiceOn) { voiceOn = true; $("#voiceBtn").textContent = "VOICE ON"; }
    const r = await post("/api/sim/crash", { type: b.dataset.crash });
    $("#crashNote").textContent = `Simulated IMU event triggered: ${r.type}`;
  };
});

// ---------- Road Memory & V2X ----------
async function pullHazards() {
  try { hazards = await (await fetch("/api/hazards")).json(); } catch (e) {}
  $("#memCount").textContent = hazards.length;
  $("#hzList").innerHTML = hazards.length ? hazards.map((h) => {
    const tsStr = new Date(((h.last_ts || h.ts) || 0) * 1000).toLocaleString();
    const sevStr = (h.severity || "medium").toUpperCase();
    return `
    <div class="mem-item">
      <div class="mem-head">
        <strong>${h.type.replace(/_/g, " ").toUpperCase()}</strong>
        <span class="mini-badge ${h.status === "verified" ? "ok" : ""}">${h.status.toUpperCase()} &middot; ${sevStr} &middot; ${Math.round(h.confidence * 100)}%</span>
      </div>
      <div class="small muted">${h.lat.toFixed(5)}, ${h.lon.toFixed(5)} &middot; ${h.gps_source} &middot; ${h.obs_count} obs &middot; ${h.unique_vehicles} vehicle(s) &middot; ${tsStr}</div>
      <div class="mem-actions">
        <button class="btn sm-btn" onclick="hzAct(${h.id},'verified')">Mark Verified</button>
        <button class="btn sm-btn" onclick="hzAct(${h.id},'dismissed')">Outdated / Dismiss</button>
        <button class="btn sm-btn danger-outline" onclick="hzDel(${h.id})">Delete</button>
      </div>
    </div>`;
  }).join("") : '<div class="small muted">No road hazards stored yet.</div>';
  drawMap();
}
window.hzAct = async (id, status) => { await patchReq("/api/hazards/" + id, { status }); pullHazards(); };
window.hzDel = async (id) => { await fetch("/api/hazards/" + id, { method: "DELETE" }); pullHazards(); };
$("#mvSimBtn").onclick = async () => {
  const r = await post("/api/hazards/multi-vehicle-sim", { type: "pothole", severity: "high" });
  $("#memMsg").textContent = r.ok ? `SIMULATED: Vehicle A + B independently verified pothole (${Math.round(r.vehicle_b.confidence * 100)}% confidence).` : (r.message || "No GPS available");
  pullHazards();
};
$("#pruneBtn").onclick = async () => { const r = await post("/api/hazards/prune-stale"); $("#memMsg").textContent = `Pruned ${r.pruned} stale unverified hazard(s).`; pullHazards(); };
$("#clearHzBtn").onclick = async () => { await fetch("/api/hazards", { method: "DELETE" }); pullHazards(); };

async function pullV2X() {
  const list = await (await fetch("/api/v2x")).json();
  $("#v2xList").innerHTML = list.length ? list.map((m) =>
    `<li class="l1"><strong>${m.msg_type} &mdash; ${m.sender_id}</strong><span class="meta">${m.signature_valid ? "Signature valid" : "Bad signature"} &middot; ${m.simulated ? "SIMULATED" : "LIVE"}</span></li>`
  ).join("") : '<li class="l0">No V2X messages yet</li>';
}
$("#v2xSimBtn").onclick = async () => { await post("/api/v2x/simulate"); pullV2X(); pullHazards(); };

function drawMap() {
  const c = $("#mapCanvas"), x = c.getContext("2d"), W = c.width, H = c.height;
  x.clearRect(0, 0, W, H);
  x.strokeStyle = "#1a221d"; x.lineWidth = 1;
  for (let i = 0; i < W; i += 40) { x.beginPath(); x.moveTo(i, 0); x.lineTo(i, H); x.stroke(); }
  for (let j = 0; j < H; j += 40) { x.beginPath(); x.moveTo(0, j); x.lineTo(W, j); x.stroke(); }
  const g = S && S.sensors && S.sensors.gps;
  $("#mapBadge").textContent = S && S.sensors ? S.sensors.gps_status : "UNAVAILABLE";
  if (!g) {
    x.fillStyle = "#ff8a1f"; x.font = "14px Segoe UI"; x.textAlign = "center";
    x.fillText("GPS UNAVAILABLE — NO LOCATION INVENTED", W / 2, H / 2); x.textAlign = "left";
    return;
  }
  const sc = 0.85;
  const toXY = (lat, lon) => [W / 2 + (lon - g.lon) * 111320 * Math.cos(g.lat * Math.PI / 180) * sc, H / 2 - (lat - g.lat) * 110540 * sc];
  x.strokeStyle = "#3ddc8433"; x.setLineDash([5, 5]); x.beginPath(); x.arc(W / 2, H / 2, 120 * sc, 0, 7); x.stroke(); x.setLineDash([]);
  const colr = { pothole: "#ff8a1f", speed_breaker: "#f5c518", road_damaged: "#ff3b30", debris: "#ff3b30", waterlogging: "#38bdf8", crack: "#fbbf24" };
  hazards.forEach((h) => {
    const [px, py] = toXY(h.lat, h.lon);
    if (px < -10 || py < -10 || px > W + 10 || py > H + 10) return;
    const hc = colr[h.type] || "#ff8a1f";
    if (h.status === "verified") { x.strokeStyle = "#3ddc84"; x.lineWidth = 2; x.beginPath(); x.arc(px, py, 11, 0, 7); x.stroke(); }
    x.fillStyle = hc; x.beginPath(); x.arc(px, py, 6, 0, 7); x.fill();
    x.fillStyle = "#eef2ef"; x.font = "11px Segoe UI";
    x.fillText(h.type.replace(/_/g, " ") + (h.gps_source === "SIMULATED" ? " (sim)" : ""), px + 12, py + 4);
  });
  x.fillStyle = "#3ddc84"; x.beginPath(); x.moveTo(W / 2, H / 2 - 12); x.lineTo(W / 2 + 9, H / 2 + 9); x.lineTo(W / 2 - 9, H / 2 + 9); x.closePath(); x.fill();
}

// ---------- Contacts & Incidents ----------
async function pullContacts() {
  const list = await (await fetch("/api/contacts")).json();
  $("#contactList").innerHTML = list.length ? list.map((c) =>
    `<li class="l0"><strong>${c.name} (${c.role}) &middot; ${c.phone}</strong><span class="meta">${c.relation || ""} ${c.vehicle_reg ? "· " + c.vehicle_model + " " + c.vehicle_reg : ""} <button class="btn sm-btn danger-outline" style="margin-left:8px" onclick="delContact(${c.id})">Remove</button></span></li>`
  ).join("") : '<li class="l0">No emergency contacts registered yet</li>';
}
window.delContact = async (id) => { await fetch("/api/contacts/" + id, { method: "DELETE" }); pullContacts(); };
$("#addContactBtn").onclick = async () => {
  const r = await post("/api/contacts", {
    name: $("#cName").value, phone: $("#cPhone").value, relation: $("#cRel").value,
    role: $("#cRole").value, vehicle_reg: $("#cVehReg").value, vehicle_model: $("#cVehModel").value,
  });
  $("#contactMsg").textContent = r.ok ? "Emergency contact saved." : (r.message || "Error");
  if (r.ok) { $("#cName").value = ""; $("#cPhone").value = ""; $("#cRel").value = ""; pullContacts(); }
};
$("#retryNotifBtn").onclick = async () => {
  const r = await post("/api/emergency/retry-notifications");
  $("#crashNote").textContent = r.reason ? `Cannot retry: ${r.reason}` : `Retried ${r.retried} queued notification(s).`;
  pullIncidents();
};
async function pullIncidents() {
  const list = await (await fetch("/api/incidents")).json();
  const notifs = await (await fetch("/api/notifications")).json();
  const byInc = {};
  notifs.forEach((n) => { (byInc[n.incident_id] = byInc[n.incident_id] || []).push(n); });
  $("#incList").innerHTML = list.length ? list.map((inc) => {
    const ns = byInc[inc.id] || [];
    return `<li class="${inc.severity === "SEVERE" || inc.severity === "CRITICAL" ? "l3" : "l1"}"><strong>${inc.accident_type.replace(/_/g, " ").toUpperCase()} &mdash; ${inc.call_status}</strong><span class="meta">${new Date(inc.ts * 1000).toLocaleString()} · GPS: ${inc.gps_status}${inc.lat != null ? ` (${inc.lat.toFixed(4)}, ${inc.lon.toFixed(4)})` : ""} · Notifications: ${ns.length ? ns.map((x) => x.status).join(", ") : "none"}</span></li>`;
  }).join("") : '<li class="l0">No incidents recorded</li>';
}

// ---------- Initial Boot ----------
async function boot() {
  try {
    const ld = await (await fetch("/api/languages")).json();
    langsList = ld.languages || [];
    $("#langSel").innerHTML = langsList.map((l) => `<option value="${l.code}" data-tag="${l.tag}">${l.name} — ${l.native} (${l.tag})</option>`).join("");
    $("#langSel").value = ld.current || "en";
    checkVoiceAvailability();
  } catch (e) {}
  try {
    const sc = await (await fetch("/api/scenarios")).json();
    $("#scenarioList").innerHTML = sc.map((x) =>
      `<button class="scen-btn ${x.group === "Emergency" ? "em" : ""}" data-sid="${x.id}"><span>${x.label}</span><small>${x.mode}</small></button>`
    ).join("");
    $$("[data-sid]").forEach((b) => {
      b.onclick = async () => {
        if (!userPausedVoice && !voiceOn) { voiceOn = true; $("#voiceBtn").textContent = "VOICE ON"; }
        const r = await post("/api/scenarios/" + b.dataset.sid);
        $("#scenMsg").textContent = r.message || "Triggered.";
        if (["pothole", "speed_breaker", "multi_vehicle", "memory_ahead"].includes(b.dataset.sid)) pullHazards();
        if (b.dataset.sid === "v2x_alert") pullV2X();
      };
    });
  } catch (e) {}
  pullHazards(); pullContacts(); pullIncidents();

  // AUTO-START REAL LAPTOP WEBCAM ON LAUNCH!
  const pref = localStorage.getItem("clearline_cam_pref");
  if (pref === "sample") {
    loadSampleFront();
  } else {
    startBrowserWebcam();
  }
}
boot();
