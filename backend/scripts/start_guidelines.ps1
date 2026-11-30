Set-Location "C:\BrandBridgeAI\BrandBridge_AI-guidelines\backend"
$env:PYTHONPATH = "."
$env:PYTHONIOENCODING = "utf-8"
$env:GUIDELINE_GEMINI_PER_DAY = "400"
& "C:\BrandBridgeAI\BrandBridge_AI\backend\.venv\Scripts\python.exe" -m scripts.guidelines_ai.generate run --brands published --until-done
