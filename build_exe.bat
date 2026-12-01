@echo off
REM Builds dist\SilentCapitalStudio\SilentCapitalStudio.exe (untested on your machine - see README)
py -3.12 -m pip install -r requirements.txt pyinstaller
py -3.12 -m PyInstaller --noconfirm --clean --windowed --name SilentCapitalStudio ^
  --collect-all faster_whisper --collect-all ctranslate2 --collect-all av ^
  --collect-all tokenizers --collect-all onnxruntime --collect-all huggingface_hub ^
  --collect-all moviepy --collect-all imageio --collect-all imageio_ffmpeg ^
  studio.py
copy /Y config.json dist\SilentCapitalStudio\config.json
echo.
echo Done. Run dist\SilentCapitalStudio\SilentCapitalStudio.exe
pause
