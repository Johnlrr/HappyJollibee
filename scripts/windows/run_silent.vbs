' Windows Silent Runner - Executes batch or command without flashing console window
Set WshShell = CreateObject("WScript.Shell")
If WScript.Arguments.Count = 0 Then
    WScript.Quit 1
End If

cmd = """" & WScript.Arguments(0) & """"
For i = 1 To WScript.Arguments.Count - 1
    cmd = cmd & " """ & WScript.Arguments(i) & """"
Next

WshShell.Run cmd, 0, False
