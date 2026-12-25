@echo off
mitmdump -q --ignore-hosts "^(.*?\.)?geetest\.com:443$" --mode local:BlueArchive.exe -s ba_forward.py
pause