/**
 * SILENT CAPITAL - Sheet -> ElevenLabs -> Drive voiceover generator
 *
 * Credentials are NEVER in this file. Set them in:
 *   Apps Script editor -> Project Settings -> Script properties
 *     ELEVENLABS_API_KEY   = (your key)
 *     ELEVENLABS_VOICE_ID  = (voice id from ElevenLabs)
 *
 * Columns are found by their header name in Row 1, so column ORDER does not matter.
 * Each header accepts several names (first one found wins). Edit SHEET_NAME / HEADERS to match your tab.
 */
const CONFIG = {
  SHEET_NAME: 'Content_Plan',           // <-- your exact tab name
  HEADERS: {
    id: ['Short ID'],                   // e.g. Day01_Short1
    script: ['Script', 'Voiceover Script'],
    status: ['Status'],
    audioUrl: ['Audio Link', 'Audio Output Link'],
    voiceSettings: ['Voice Settings']   // optional column: JSON, e.g. {"stability":0.3,"speed":1.08}
  },
  STATUS_READY: 'READY',
  STATUS_WORKING: 'GENERATING',
  STATUS_DONE: 'AUDIO_DONE',
  DRIVE_FOLDER: 'Shorts_Audio',
  MODEL_ID: 'eleven_multilingual_v2',
  OUTPUT_FORMAT: 'mp3_44100_128',
  // Energetic, high-conviction delivery (lower stability = more expressive, higher style = more drive)
  DEFAULT_VOICE_SETTINGS: {
    stability: 0.40, similarity_boost: 0.80, style: 0.45, use_speaker_boost: true, speed: 1.05
  },
  MAX_ROWS_PER_RUN: 8,                  // keeps each run under Apps Script's 6-minute limit
  MAX_CHARS: 2500
};

function onOpen() {
  SpreadsheetApp.getUi()
    .createMenu('Silent Capital')
    .addItem('Generate voiceovers (READY rows)', 'generateReadyVoiceovers')
    .addToUi();
}

function generateReadyVoiceovers() {
  const lock = LockService.getScriptLock();
  if (!lock.tryLock(30000)) { notify_('Another run is in progress.'); return; }
  try {
    const props = PropertiesService.getScriptProperties();
    const apiKey = props.getProperty('ELEVENLABS_API_KEY');
    const voiceId = props.getProperty('ELEVENLABS_VOICE_ID');
    if (!apiKey || !voiceId) {
      notify_('Set ELEVENLABS_API_KEY and ELEVENLABS_VOICE_ID in Project Settings -> Script properties.');
      return;
    }
    const sheet = SpreadsheetApp.getActive().getSheetByName(CONFIG.SHEET_NAME);
    if (!sheet) {
      const tabs = SpreadsheetApp.getActive().getSheets().map(function (s) { return s.getName(); }).join(', ');
      notify_('Tab "' + CONFIG.SHEET_NAME + '" not found. Tabs in this file: ' + tabs + '. Edit CONFIG.SHEET_NAME.');
      return;
    }

    const data = sheet.getDataRange().getValues();
    const col = headerIndex_(data[0]);
    const folder = getFolder_(CONFIG.DRIVE_FOLDER);
    let done = 0, failed = 0;

    for (let r = 1; r < data.length && done + failed < CONFIG.MAX_ROWS_PER_RUN; r++) {
      const status = String(data[r][col.status] || '').trim().toUpperCase();
      if (status !== CONFIG.STATUS_READY) continue;
      const id = String(data[r][col.id] || '').trim();
      const text = cleanText_(data[r][col.script]);
      const row = r + 1;
      if (!id || !text) { sheet.getRange(row, col.status + 1).setValue('ERROR: missing ID or script'); failed++; continue; }
      if (text.length > CONFIG.MAX_CHARS) { sheet.getRange(row, col.status + 1).setValue('ERROR: script too long'); failed++; continue; }

      sheet.getRange(row, col.status + 1).setValue(CONFIG.STATUS_WORKING);
      SpreadsheetApp.flush();
      try {
        const settings = parseSettings_(col.voiceSettings >= 0 ? data[r][col.voiceSettings] : '');
        const blob = synthesize_(apiKey, voiceId, text, settings).setName(id + '_voice.mp3');
        const url = saveToDrive_(folder, blob);
        sheet.getRange(row, col.audioUrl + 1).setValue(url);
        sheet.getRange(row, col.status + 1).setValue(CONFIG.STATUS_DONE);
        done++;
      } catch (err) {
        sheet.getRange(row, col.status + 1).setValue('ERROR: ' + String(err.message || err).slice(0, 180));
        failed++;
      }
      Utilities.sleep(400);
    }
    notify_('Voiceovers done: ' + done + ' | failed: ' + failed);
  } finally {
    lock.releaseLock();
  }
}

function synthesize_(apiKey, voiceId, text, voiceSettings) {
  const url = 'https://api.elevenlabs.io/v1/text-to-speech/' + encodeURIComponent(voiceId) +
              '?output_format=' + CONFIG.OUTPUT_FORMAT;
  const res = UrlFetchApp.fetch(url, {
    method: 'post',
    contentType: 'application/json',
    headers: { 'xi-api-key': apiKey, 'Accept': 'audio/mpeg' },
    payload: JSON.stringify({ text: text, model_id: CONFIG.MODEL_ID, voice_settings: voiceSettings }),
    muteHttpExceptions: true
  });
  const code = res.getResponseCode();
  if (code !== 200) throw new Error('ElevenLabs HTTP ' + code + ': ' + res.getContentText().slice(0, 150));
  return res.getBlob();
}

function saveToDrive_(folder, blob) {
  const old = folder.getFilesByName(blob.getName());
  while (old.hasNext()) old.next().setTrashed(true);          // replace, don't duplicate
  const file = folder.createFile(blob);
  try {
    file.setSharing(DriveApp.Access.ANYONE_WITH_LINK, DriveApp.Permission.VIEW); // lets the Windows app download it
  } catch (e) { /* Workspace policy may block link sharing: copy the mp3 into the Day folder by hand */ }
  return file.getUrl();
}

function getFolder_(name) {
  const it = DriveApp.getFoldersByName(name);
  return it.hasNext() ? it.next() : DriveApp.createFolder(name);
}

function headerIndex_(headerRow) {
  const lower = headerRow.map(function (h) { return String(h).trim().toLowerCase(); });
  const out = {};
  Object.keys(CONFIG.HEADERS).forEach(function (k) {
    out[k] = -1;
    CONFIG.HEADERS[k].some(function (name) {
      const i = lower.indexOf(name.toLowerCase());
      if (i >= 0) { out[k] = i; return true; }
      return false;
    });
  });
  ['id', 'script', 'status', 'audioUrl'].forEach(function (k) {
    if (out[k] < 0) throw new Error('No header found for ' + k + ' (accepted: ' + CONFIG.HEADERS[k].join(' / ') + ') in Row 1');
  });
  return out;
}

function cleanText_(v) {
  return String(v || '').replace(/\r/g, '').replace(/[ \t]+/g, ' ').trim();
}

function parseSettings_(cell) {
  const base = JSON.parse(JSON.stringify(CONFIG.DEFAULT_VOICE_SETTINGS));
  if (!cell) return base;
  try { return Object.assign(base, JSON.parse(String(cell))); } catch (e) { return base; }
}

function notify_(msg) {
  try { SpreadsheetApp.getActive().toast(msg, 'Silent Capital', 8); } catch (e) {}
  console.log(msg);
}
