# Silent Capital Studio

Sheet -> ElevenLabs (Apps Script) -> Drive -> Windows app -> 1080x1920 motion Short.

## Folder layout
    C:\SilentCapital\
      dark_ambient.mp3
      Day01\
        Day01_Short1_voice.mp3          (downloaded automatically from the Drive link)
        short1_clips\   01_*.mp4 ...    (optional, sorted by name)
        short1_images\  01_*.jpg ...    (optional, sorted by name)
      Output\Day01_Short1_MOTION.mp4

If a Short has no clips/images, the app uses generic motion scenes (Day01_Short1 uses its
hand-built scenes). Name files 01_, 02_, 03_ ... to control scene order across both folders.
Scenes are split evenly across the script by word count.

## Setup
1. **Apps Script:** Sheet -> Extensions -> Apps Script -> paste apps_script/Code.gs.
   Set `SHEET_NAME` and `HEADERS` to match your tab. Project Settings -> Script properties:
   `ELEVENLABS_API_KEY`, `ELEVENLABS_VOICE_ID`. Set a row's Status to `READY`, then
   menu **Silent Capital -> Generate voiceovers**. It writes the Drive link and `AUDIO_DONE`.
2. **Windows:** `py -3.12 -m pip install -r requirements.txt`
3. **Sheet link for the app:** Sheet -> File -> Share -> Publish to web -> pick your tab ->
   CSV -> Publish. Paste the link into `config.json` (`sheet_csv_url`) or set the environment
   variable `SC_SHEET_CSV_URL`. (Anyone with that link can read the tab - don't publish
   secrets. Alternative: export the tab to CSV and set `local_sheet_csv`.)
4. Match `columns` in `config.json` to your header names.
5. Run `python studio.py`: Refresh -> select a row -> Render selected.

## Automatic clips (optional)
Put a free Pexels API key in `config.json` -> `pexels_api_key` (or env var `SC_PEXELS_API_KEY`).
Then select a row -> **Fetch clips** (or `python studio.py --cli fetch Day01_Short1`).
- One scene per line of the **Visual Prompts** cell (a `1.` / `Scene 1:` prefix is fine; also `|` or `;`).
  Keep each line to keywords like `dark boardroom golden chess pieces`.
- Clips are saved as `01_pexels_<id>.mp4 ...` in `short1_clips`. Your own file named `03_mine.mp4` replaces slot 3.
- Credits are written to `Output\credits\<id>_credits.txt` - paste them in your video description
  (Pexels asks you to credit them and the creator where you can).
- Free limits: 200 requests/hour, 20,000/month (a Short uses roughly 7-20).
- Set `clips.auto_fetch_on_render` to `true` to fetch automatically when a Short has no clips.

**Veo / Google AI Studio:** easiest is manual - generate in AI Studio, download, and save as
`Day01\short1_veo\hook.mp4` and `ending.mp4` (or `scene03.mp4`). Fetch copies them into place.
For API generation, edit `veo_hook.py`, `pip install google-genai`, set `google_ai_studio_api_key`
and `veo.enabled: true` (paid, billed per generation).
Keep keys out of anything you share: config.json holds them in plain text on your laptop.

## Standalone .exe (optional)
Run `build_exe.bat`, then use `dist\SilentCapitalStudio\SilentCapitalStudio.exe` (keep
config.json next to it). faster-whisper downloads its model on first render.
