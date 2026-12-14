@echo off
REM zenn-metrics CDP収集用 portproxy 設定（管理者権限で実行すること）
REM 再適用可能（冪等）・spec: docs/superpowers/specs/2026-12-15-zenn-metrics-cdp-collect-design.md

REM 既存の同ポート設定を削除してから再登録（冪等化）
netsh interface portproxy delete v4tov4 listenport=9444 listenaddress=0.0.0.0 >nul 2>&1
netsh interface portproxy add v4tov4 listenport=9444 listenaddress=0.0.0.0 connectport=9445 connectaddress=127.0.0.1

REM ファイアウォール: WSLサブネット（172.16.0.0/12）からTCP 9444のみ許可
netsh advfirewall firewall delete rule name="WSL-zenn-cdp" >nul 2>&1
netsh advfirewall firewall add rule name="WSL-zenn-cdp" dir=in action=allow protocol=TCP localport=9444 remoteip=172.16.0.0/12

netsh interface portproxy show all
echo.
echo === 設定完了。この画面の portproxy 一覧を記録してください ===
pause
