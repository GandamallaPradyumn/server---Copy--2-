
@echo off
title TGSRTC Automation Agent

cd /d "C:\Users\prady\OneDrive\Desktop\server"

echo ========================================
echo TGSRTC AUTOMATION STARTED
echo %date% %time%
echo ========================================

"C:\Program Files\Python313\python.exe" "C:\Users\prady\OneDrive\Desktop\server\tgsrtc_automation_agent.py" >> "C:\Users\prady\OneDrive\Desktop\server\automation_log.txt" 2>&1

echo ========================================
echo TGSRTC AUTOMATION COMPLETED
echo Exit Code: %ERRORLEVEL%
echo ========================================
