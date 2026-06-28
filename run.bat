cd /d "%~dp0"
call .venv\Scripts\activate.bat
streamlit run tracker\dashboard\app.py --server.headless false
pause
