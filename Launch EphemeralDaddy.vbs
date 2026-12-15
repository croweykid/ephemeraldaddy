Option Explicit
' EphemeralDaddy source launcher for Windows 10/11.
' Runs under Windows Script Host, before Python or Qt is installed.
Dim sh, fs, root, logPath, env, lockPath, ownsLock, progress
Set sh = CreateObject("WScript.Shell")
Set fs = CreateObject("Scripting.FileSystemObject")
Set env = sh.Environment("Process")
ownsLock = False
Set progress = Nothing
If WScript.Arguments.Count > 0 Then
    If WScript.Arguments(0) = "--setup-status" Then
        MsgBox "Preparing your personal observatory..." & vbCrLf & vbCrLf & _
            "Installing Python packages. EphemeralDaddy will open automatically when setup finishes." & vbCrLf & _
            "You may dismiss this message; setup will continue.", vbInformation, "EphemeralDaddy | First light"
        WScript.Quit 0
    End If
End If

root = fs.GetParentFolderName(WScript.ScriptFullName)
sh.CurrentDirectory = root
If Not fs.FileExists(fs.BuildPath(root, "requirements.txt")) Or _
   Not fs.FileExists(fs.BuildPath(root, "ephemeraldaddy\gui\bootstrap.py")) Then
    MsgBox "Extract the entire EphemeralDaddy download, then open this launcher inside that folder.", vbExclamation, "EphemeralDaddy"
    WScript.Quit 1
End If

' All subprocesses use the checkout as their working directory. Never expand
' inherited Python settings into a different environment.
On Error Resume Next
env.Remove "PYTHONHOME"
env.Remove "PYTHONPATH"
env.Remove "PYLAUNCHER_ALLOW_INSTALL"
Err.Clear
On Error GoTo 0
env("PYTHONUNBUFFERED") = "1"
env("PYTHON_MANAGER_AUTOMATIC_INSTALL") = "false"

Dim logDir, logFile, logName
logDir = fs.BuildPath(root, ".logs")
On Error Resume Next
If Not fs.FolderExists(logDir) Then fs.CreateFolder logDir
logName = "startup-windows-" & fs.GetTempName & ".log"
logPath = fs.BuildPath(logDir, logName)
Set logFile = fs.CreateTextFile(logPath, False)
If Err.Number <> 0 Then
    Err.Clear
    MsgBox "EphemeralDaddy needs a writable folder. Extract it into Documents or another folder you own and try again.", vbExclamation, "EphemeralDaddy"
    WScript.Quit 1
End If
On Error GoTo 0
logFile.WriteLine "EphemeralDaddy Windows launcher: " & Now
logFile.Close
env("EPHEMERALDADDY_STARTUP_LOG") = logPath

' Lock only environment preparation, not the running application.
lockPath = fs.BuildPath(logDir, "windows-setup.lock")
On Error Resume Next
fs.CreateFolder lockPath
If Err.Number <> 0 Then
    Err.Clear
    MsgBox "Another setup may be running. If it has stopped, remove .logs\windows-setup.lock and reopen the launcher.", vbExclamation, "EphemeralDaddy"
    WScript.Quit 1
End If
On Error GoTo 0
ownsLock = True

Dim venv, python, base, candidate, createEnv, stamp, signature, needsInstall
venv = ""
For Each candidate In Array("venv", ".venv", ".venv-windows")
    If UsableEnvironment(candidate) Then
        venv = candidate
        Exit For
    End If
Next
createEnv = (venv = "")
If createEnv Then
    For Each candidate In Array("venv", ".venv", ".venv-windows")
        If Not fs.FolderExists(candidate) And Not fs.FileExists(candidate) Then
            venv = candidate
            Exit For
        End If
    Next
    If venv = "" Then Fail "All local environment folders exist but are unusable. Rename one of venv, .venv or .venv-windows in File Explorer, then retry."
    base = FindPython()
    Do While base = ""
        Dim choice
        choice = MsgBox("Python 3.11 is needed to start EphemeralDaddy." & vbCrLf & vbCrLf & _
            "YES: Open the official Python 3.11.9 downloads page. Choose the Windows installer (64-bit), complete the installation, then click Retry on the next dialog." & vbCrLf & _
            "NO: Check again if Python was just installed." & vbCrLf & _
            "CANCEL: Exit setup.", vbYesNoCancel + vbInformation, "EphemeralDaddy | Python setup")
        If choice = vbCancel Then Finish 0
        If choice = vbYes Then
            sh.Run "https://www.python.org/downloads/release/python-3119/", 1, False
            If MsgBox("Install Python using the downloaded installer, then select Retry.", vbRetryCancel + vbInformation, "EphemeralDaddy | Python setup") = vbCancel Then Finish 0
        End If
        base = FindPython()
    Loop
End If

python = Quote(venv & "\Scripts\python.exe")
stamp = venv & "\.ephemeraldaddy-windows-requirements"
signature = ReadText("requirements.txt")
If Not createEnv Then signature = signature & vbCrLf & ReadText(venv & "\pyvenv.cfg")
needsInstall = True
If Not createEnv Then
    If fs.FileExists(stamp) Then
        needsInstall = (ReadText(stamp) <> signature)
    End If
End If

If needsInstall Then
    If MsgBox("Welcome to EphemeralDaddy." & vbCrLf & vbCrLf & _
        "Let's assemble your personal observatory. Setup installs packages into a local Python environment and may need an internet connection." & vbCrLf & vbCrLf & _
        "Your existing charts and settings will not be removed. Continue?", _
        vbOKCancel + vbInformation, "EphemeralDaddy | Set up & launch") <> vbOK Then Finish 0

    ' A second GUI process provides status while this process waits for setup.
    ' Its exact process handle is retained so no unrelated process is stopped.
    On Error Resume Next
    Set progress = sh.Exec(Quote(WScript.FullName) & " " & Quote(WScript.ScriptFullName) & " --setup-status")
    On Error GoTo 0

    If createEnv Then
        If RunLogged(base & " -m venv " & Quote(venv)) <> 0 Then Fail "Python could not create a virtual environment."
    End If
    env("VIRTUAL_ENV") = fs.BuildPath(root, venv)
    env("PATH") = fs.BuildPath(root, venv & "\Scripts") & ";" & env("PATH")
    If RunLogged(python & " -m pip install --disable-pip-version-check --no-input --prefer-binary -r requirements.txt") <> 0 Then Fail "Package installation failed. Check your internet connection and the setup log, then reopen the launcher to retry."
    If RunLogged(python & " -m pip check") <> 0 Then Fail "Some installed packages have incompatible dependencies. The setup log contains details."
    ' Stamp only after successful setup; failed installs are retried.
    Dim handle
    On Error Resume Next
    Set handle = fs.CreateTextFile(stamp, True)
    If Err.Number <> 0 Then
        Err.Clear
        On Error GoTo 0
        Fail "Setup finished but its completion record could not be written."
    End If
    signature = ReadText("requirements.txt") & vbCrLf & ReadText(venv & "\pyvenv.cfg")
    handle.Write signature
    handle.Close
    If Err.Number <> 0 Then
        Err.Clear
        On Error GoTo 0
        Fail "The setup completion record could not be saved."
    End If
    On Error GoTo 0
    StopProgress
End If

env("VIRTUAL_ENV") = fs.BuildPath(root, venv)
If Not needsInstall Then env("PATH") = fs.BuildPath(root, venv & "\Scripts") & ";" & env("PATH")
' The environment's executable is invoked explicitly; activation is unnecessary.
ReleaseLock
Dim exitCode
exitCode = RunLogged(python & " -m ephemeraldaddy.gui.bootstrap")
If exitCode <> 0 Then Fail "EphemeralDaddy exited with code " & exitCode & "."
Finish 0

Function Quote(value)
    Quote = Chr(34) & value & Chr(34)
End Function

Function ReadText(path)
    Dim stream
    On Error Resume Next
    Set stream = fs.OpenTextFile(path, 1, False)
    If Err.Number <> 0 Then
        Err.Clear
        On Error GoTo 0
        Fail "Could not read " & path & "."
    End If
    ReadText = ""
    If Not stream.AtEndOfStream Then ReadText = stream.ReadAll
    stream.Close
    If Err.Number <> 0 Then
        Err.Clear
        On Error GoTo 0
        Fail "Could not read " & path & "."
    End If
    On Error GoTo 0
End Function

Function RunLogged(command)
    Dim line, rc
    ' Only fixed arguments and validated executable paths reach cmd.exe.
    ' Relative log/venv paths avoid interpolating the user's checkout path.
    line = Quote(sh.ExpandEnvironmentStrings("%ComSpec%")) & " /d /v:off /s /c " & _
        Quote(command & " >> " & Quote(".logs\" & logName) & " 2>&1")
    On Error Resume Next
    rc = sh.Run(line, 0, True)
    If Err.Number <> 0 Then
        Err.Clear
        rc = 1
    End If
    On Error GoTo 0
    RunLogged = rc
End Function

Function UsableEnvironment(folder)
    Dim exe
    exe = folder & "\Scripts\python.exe"
    UsableEnvironment = False
    If Not fs.FileExists(exe) Or Not fs.FileExists(folder & "\pyvenv.cfg") Then Exit Function
    If RunLogged(Quote(exe) & " -c " & Quote("import sys; assert sys.version_info >= (3,11) and sys.prefix != sys.base_prefix")) <> 0 Then Exit Function
    If RunLogged(Quote(exe) & " -m pip --version") <> 0 Then Exit Function
    UsableEnvironment = True
End Function

Function FindPython()
    Dim key, location, executable, programFiles
    FindPython = ""
    ' Python.org installers register their exact install path (PEP 514).
    For Each key In Array("HKCU\Software\Python\PythonCore\3.11\InstallPath\ExecutablePath", _
        "HKLM\Software\Python\PythonCore\3.11\InstallPath\ExecutablePath", _
        "HKLM\Software\WOW6432Node\Python\PythonCore\3.11\InstallPath\ExecutablePath")
        location = ""
        On Error Resume Next
        location = sh.RegRead(key)
        Err.Clear
        On Error GoTo 0
        If ValidPython(location) Then
            FindPython = Quote(location)
            Exit Function
        End If
    Next
    programFiles = sh.ExpandEnvironmentStrings("%ProgramFiles%")
    For Each executable In Array(sh.ExpandEnvironmentStrings("%LocalAppData%") & "\Programs\Python\Python311\python.exe", _
        programFiles & "\Python311\python.exe", "C:\Python311\python.exe")
        If ValidPython(executable) Then
            FindPython = Quote(executable)
            Exit Function
        End If
    Next
    ' Support the traditional launcher and Python Install Manager when present.
    If RunLogged("py -3.11 -c " & Quote("import sys, venv, ensurepip; assert sys.version_info[:2] == (3,11)")) = 0 Then FindPython = "py -3.11"
End Function

Function ValidPython(executable)
    ValidPython = False
    If Len(executable) = 0 Then Exit Function
    If InStr(executable, "%") > 0 Or InStr(executable, Chr(34)) > 0 Then Exit Function
    If Not fs.FileExists(executable) Then Exit Function
    ValidPython = (RunLogged(Quote(executable) & " -c " & Quote("import sys, venv, ensurepip; assert sys.version_info[:2] == (3,11)")) = 0)
End Function

Sub StopProgress()
    On Error Resume Next
    If Not (progress Is Nothing) Then
        If progress.Status = 0 Then progress.Terminate
        Set progress = Nothing
    End If
    On Error GoTo 0
End Sub

Sub ReleaseLock()
    On Error Resume Next
    If ownsLock Then
        fs.DeleteFolder lockPath, False
        ownsLock = False
    End If
    On Error GoTo 0
End Sub

Sub Finish(code)
    StopProgress
    ReleaseLock
    WScript.Quit code
End Sub

Sub Fail(message)
    StopProgress
    ReleaseLock
    If MsgBox(message & vbCrLf & vbCrLf & _
        "Your chart database has not been removed." & vbCrLf & _
        "Open the diagnostic log?", vbYesNo + vbExclamation, "EphemeralDaddy | Startup problem") = vbYes Then
        On Error Resume Next
        sh.Run "notepad.exe " & Quote(logPath), 1, False
        On Error GoTo 0
    End If
    WScript.Quit 1
End Sub
