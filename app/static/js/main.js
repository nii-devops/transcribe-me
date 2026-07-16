"use strict";

const ALLOWED = [
  "mp3", "wav", "m4a", "flac", "ogg", "oga",
  "aac", "wma", "opus", "webm", "mp4",
];

const $ = (id) => document.getElementById(id);
const CSRF = window.APP_CONFIG.csrfToken;

const dropzone = $("dropzone");
const fileInput = $("fileInput");
const uploadCard = $("uploadCard");
const progressCard = $("progressCard");
const resultCard = $("resultCard");
const toast = $("toast");
const adModal = $("adModal");

let pollTimer = null;
let account = { authenticated: false, is_pro: false };

/* ---------- Account state ---------- */
async function loadAccount() {
  try {
    const res = await fetch("/me");
    account = await res.json();
  } catch (_) {
    account = { authenticated: false, is_pro: false };
  }
  renderAccount();
}

function renderAccount() {
  const signIn = $("signInBtn");
  const userBox = $("accountUser");
  const quotaLine = $("quotaLine");
  const gate = $("signinGate");
  const uploadForm = $("uploadForm");

  if (!account.authenticated) {
    signIn.classList.remove("hidden");
    userBox.classList.add("hidden");
    quotaLine.classList.add("hidden");
    // Gate the uploader: no transcribing until signed in.
    if (gate) gate.classList.remove("hidden");
    if (uploadForm) uploadForm.classList.add("hidden");
    return;
  }

  // Authenticated: reveal the uploader, hide the gate.
  if (gate) gate.classList.add("hidden");
  if (uploadForm) uploadForm.classList.remove("hidden");
  signIn.classList.add("hidden");
  userBox.classList.remove("hidden");
  $("accountName").textContent = account.name || account.email;

  const badge = $("planBadge");
  const upgrade = $("upgradeBtn");
  if (account.is_pro) {
    badge.textContent = "Pro";
    badge.classList.add("pro");
    upgrade.classList.add("hidden");
    quotaLine.classList.add("hidden");
  } else {
    badge.textContent = "Free";
    badge.classList.remove("pro");
    upgrade.classList.remove("hidden");
    const rem = account.free_seconds_remaining ?? 0;
    const m = Math.floor(rem / 60), s = rem % 60;
    quotaLine.textContent =
      `Free plan · ${m}m ${s}s of transcription left this month`;
    quotaLine.classList.remove("hidden");
  }
}

/* ---------- File selection ---------- */
fileInput.addEventListener("change", () => {
  if (fileInput.files.length) handleFile(fileInput.files[0]);
});

["dragenter", "dragover"].forEach((evt) =>
  dropzone.addEventListener(evt, (e) => {
    e.preventDefault();
    dropzone.classList.add("dragover");
  })
);
["dragleave", "drop"].forEach((evt) =>
  dropzone.addEventListener(evt, (e) => {
    e.preventDefault();
    dropzone.classList.remove("dragover");
  })
);
dropzone.addEventListener("drop", (e) => {
  const files = e.dataTransfer.files;
  if (files && files.length) handleFile(files[0]);
});
dropzone.addEventListener("keydown", (e) => {
  if (e.key === "Enter" || e.key === " ") {
    e.preventDefault();
    fileInput.click();
  }
});

/* ---------- Validation ---------- */
function handleFile(file) {
  if (!account.authenticated) {
    showToast("Please sign in with Google to transcribe.");
    setTimeout(() => (window.location.href = "/auth/login"), 1200);
    return;
  }
  const ext = file.name.split(".").pop().toLowerCase();
  if (!ALLOWED.includes(ext)) {
    showToast(`Unsupported format “.${ext}”. Try: ${ALLOWED.join(", ")}`);
    return;
  }
  const maxBytes = (window.APP_CONFIG.maxMb || 500) * 1024 * 1024;
  if (file.size > maxBytes) {
    showToast(`File is too large. Maximum size is ${window.APP_CONFIG.maxMb} MB.`);
    return;
  }

  // Pro users skip the advert; free users must watch it first.
  if (account.is_pro) {
    uploadFile(file, null);
  } else {
    runAdThenUpload(file);
  }
}

/* ---------- Ad gate ---------- */
function runAdThenUpload(file) {
  adModal.classList.remove("hidden");
  let remaining = window.APP_CONFIG.adSeconds || 10;
  const countdown = $("adCountdown");
  const cancelBtn = $("adCancelBtn");
  countdown.textContent = `Your transcription unlocks in ${remaining}s…`;
  cancelBtn.disabled = false;

  let cancelled = false;
  const onCancel = () => { cancelled = true; closeAd(); };
  cancelBtn.onclick = onCancel;

  const timer = setInterval(async () => {
    remaining -= 1;
    if (cancelled) { clearInterval(timer); return; }
    if (remaining > 0) {
      countdown.textContent = `Your transcription unlocks in ${remaining}s…`;
      return;
    }
    clearInterval(timer);
    countdown.textContent = "Thanks! Starting…";
    try {
      const res = await fetch("/ad/complete", {
        method: "POST",
        headers: { "X-CSRFToken": CSRF },
      });
      const data = await res.json();
      closeAd();
      if (!res.ok) { showToast(data.error || "Could not verify the ad."); return; }
      uploadFile(file, data.ad_token || null);
    } catch (_) {
      closeAd();
      showToast("Network error. Please try again.");
    }
  }, 1000);
}

function closeAd() { adModal.classList.add("hidden"); }

/* ---------- Upload ---------- */
function uploadFile(file, adToken) {
  hideToast();
  showProgress(file.name, "Uploading…", 0);

  const form = new FormData();
  form.append("file", file);
  if (adToken) form.append("ad_token", adToken);

  const xhr = new XMLHttpRequest();
  xhr.open("POST", "/upload");
  xhr.setRequestHeader("X-CSRFToken", CSRF);

  xhr.upload.onprogress = (e) => {
    if (e.lengthComputable) {
      setProgress(Math.round((e.loaded / e.total) * 25), "Uploading…");
    }
  };

  xhr.onload = () => {
    let data = {};
    try { data = JSON.parse(xhr.responseText); } catch (_) {}
    if (xhr.status === 202 && data.job_id) {
      setProgress(26, "Transcribing…");
      pollStatus(data.job_id);
    } else {
      resetToUpload();
      if (data.quota_exceeded) {
        showToast(data.error);
        highlightUpgrade();
      } else if (data.login_required) {
        showToast("Please sign in again.");
        setTimeout(() => (window.location.href = "/auth/login"), 1200);
      } else {
        showToast(data.error || "Upload failed. Please try again.");
      }
    }
  };
  xhr.onerror = () => { resetToUpload(); showToast("Network error during upload."); };
  xhr.send(form);
}

/* ---------- Status polling ---------- */
function pollStatus(jobId) {
  clearInterval(pollTimer);
  pollTimer = setInterval(async () => {
    try {
      const res = await fetch(`/status/${jobId}`);
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || "Status check failed.");

      if (data.status === "processing") {
        const mapped = 26 + Math.round((data.progress / 100) * 73);
        setProgress(Math.min(99, mapped), "Transcribing…");
      } else if (data.status === "done") {
        clearInterval(pollTimer);
        setProgress(100, "Done");
        setTimeout(() => showResult(data), 400);
        loadAccount(); // refresh remaining quota
      } else if (data.status === "error") {
        clearInterval(pollTimer);
        resetToUpload();
        showToast(data.error || "Transcription failed.");
        loadAccount();
      }
    } catch (err) {
      clearInterval(pollTimer);
      resetToUpload();
      showToast(err.message);
    }
  }, 1200);
}

/* ---------- UI state ---------- */
function showProgress(name, status, pct) {
  uploadCard.classList.add("hidden");
  resultCard.classList.add("hidden");
  progressCard.classList.remove("hidden");
  $("progFileName").textContent = name;
  setProgress(pct, status);
}
function setProgress(pct, status) {
  $("progBar").style.width = pct + "%";
  $("progPct").textContent = pct + "%";
  if (status) $("progStatus").textContent = status;
}

function escapeHtml(str) {
  const div = document.createElement("div");
  div.textContent = str;
  return div.innerHTML;
}

function showResult(data) {
  const r = data.result;
  progressCard.classList.add("hidden");
  resultCard.classList.remove("hidden");

  const transcript = $("transcript");
  transcript.innerHTML = "";
  const lines = r.lines || [];
  if (!lines.length) {
    transcript.innerHTML = "<p>(No speech detected.)</p>";
  } else {
    for (const line of lines) {
      const p = document.createElement("p");
      if (line.speaker) {
        p.innerHTML =
          `<span class="speaker">${escapeHtml(line.speaker)}:</span> ` +
          escapeHtml(line.text);
      } else {
        p.textContent = line.text;
      }
      transcript.appendChild(p);
    }
  }

  const mins = Math.floor(r.duration / 60);
  const secs = Math.round(r.duration % 60).toString().padStart(2, "0");
  const conf = Math.round(r.language_probability * 100);
  $("resultMeta").textContent =
    `${data.filename} · ${mins}:${secs} · language: ${r.language.toUpperCase()} (${conf}% confidence)`;

  $("downloadBtn").href = `/download/${encodeURIComponent(r.transcript_file)}`;
  $("copyBtn").onclick = () => copyText(r.formatted_text || r.text);
  $("newBtn").onclick = resetToUpload;
}

function resetToUpload() {
  clearInterval(pollTimer);
  fileInput.value = "";
  progressCard.classList.add("hidden");
  resultCard.classList.add("hidden");
  uploadCard.classList.remove("hidden");
}

/* ---------- Upgrade / subscribe ---------- */
async function startUpgrade() {
  if (!account.authenticated) {
    window.location.href = "/auth/login";
    return;
  }
  if (account.is_pro) { showToast("You're already on Pro. 🎉"); return; }
  try {
    const res = await fetch("/billing/subscribe", {
      method: "POST",
      headers: { "X-CSRFToken": CSRF },
    });
    const data = await res.json();
    if (res.ok && data.authorization_url) {
      window.location.href = data.authorization_url;
    } else {
      showToast(data.error || "Could not start checkout.");
    }
  } catch (_) {
    showToast("Network error starting checkout.");
  }
}

function highlightUpgrade() {
  const p = $("pricing");
  if (p) p.scrollIntoView({ behavior: "smooth" });
}

/* ---------- Helpers ---------- */
function copyText(text) {
  navigator.clipboard.writeText(text).then(
    () => {
      const b = $("copyBtn");
      const prev = b.textContent;
      b.textContent = "Copied!";
      setTimeout(() => (b.textContent = prev), 1500);
    },
    () => showToast("Could not copy to clipboard.")
  );
}

let toastTimer = null;
function showToast(msg) {
  toast.textContent = msg;
  toast.classList.remove("hidden");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(hideToast, 5000);
}
function hideToast() { toast.classList.add("hidden"); }

/* ---------- Wire up ---------- */
$("upgradeBtn").addEventListener("click", startUpgrade);
$("pricingUpgradeBtn").addEventListener("click", startUpgrade);
$("adUpgradeBtn").addEventListener("click", () => { closeAd(); startUpgrade(); });
loadAccount();
