#Requires AutoHotkey v1.1.33+
#NoEnv
SendMode Input

#MaxHotkeysPerInterval 200
#HotkeyInterval 200

; Convert mouse wheel events into left clicks while Borderlands 2 is active,
; Scroll Lock is enabled, and the right mouse button is held down.
#If WinActive("ahk_exe Borderlands2.exe") && GetKeyState("ScrollLock", "T") && GetKeyState("RButton", "P")
WheelUp::Click
WheelDown::Click
#If
