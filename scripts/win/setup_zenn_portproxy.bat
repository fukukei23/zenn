@echo off
REM zenn-metrics CDP portproxy setup (run as Administrator)
REM Idempotent / spec: docs/superpowers/specs/2026-12-15-zenn-metrics-cdp-collect-design.md

netsh interface portproxy delete v4tov4 listenport=9444 listenaddress=0.0.0.0 >nul 2>&1
netsh interface portproxy add v4tov4 listenport=9444 listenaddress=0.0.0.0 connectport=9445 connectaddress=127.0.0.1

netsh advfirewall firewall delete rule name="WSL-zenn-cdp" >nul 2>&1
netsh advfirewall firewall add rule name="WSL-zenn-cdp" dir=in action=allow protocol=TCP localport=9444 remoteip=172.16.0.0/12

netsh interface portproxy show all
echo.
echo === Setup done. Please note the portproxy list above ===
pause
