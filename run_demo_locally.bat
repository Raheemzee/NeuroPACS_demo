@echo off
REM Try the online-demo mode on this PC before putting it on Render.
REM Then open http://127.0.0.1:5000 and sign in as  demo-admin / ChangeMe-123
cd /d "%~dp0"
set NEUROMPR_DEMO=1
set NEUROMPR_DATA_DIR=%~dp0demo_test_data
set NEUROMPR_DATASET_ROOTS=demo_data
set NEUROMPR_DEMO_USERS=demo-admin:ChangeMe-123:admin:Demo administrator
set NEUROMPR_DEMO_EXPIRES=2030-12-31
set NEUROMPR_DEMO_CONTACT=you@example.com
set NEUROMPR_GZIP=always
echo.
echo   Online-demo test: open http://127.0.0.1:5000 and sign in as demo-admin / ChangeMe-123
echo   (close this window to stop it)
echo.
python app.py
pause
