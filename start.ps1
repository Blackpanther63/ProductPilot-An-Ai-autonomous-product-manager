Start-Process powershell -ArgumentList '-NoExit','-Command',"cd '$PWD'; uv run uvicorn app.main:app --reload"; Start-Sleep 5; uv run streamlit run frontend/app.py
