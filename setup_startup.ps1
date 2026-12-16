$WshShell = New-Object -ComObject WScript.Shell
$StartupFolder = [Environment]::GetFolderPath('Startup')
$ShortcutPath = Join-Path $StartupFolder 'WorklogApp.lnk'

# ⚠️ 2026-12-14 修两个坑:
#   ① 原先指向 C:\Users\Administrator\worklog-app —— 那是 12-13 的批量拷贝
#      快照(落后真实代码树 202 个文件、缺 79 个文件,含整个库存模块),
#      开机自启跑的是旧代码。真实工作目录 = D:\worklog-app
#      (见 CLAUDE.md「访问控制与启动安全」一节)。
#   ② 原来「先 Remove-Item 删掉再 CreateShortcut」会把 TargetPath 弄丢 ——
#      WScript.Shell 在同进程里删过再新建,Save() 后目标路径为空,
#      快捷方式成了「只有工作目录、没有目标」的废链接。
#      现在改成「就地覆盖」:不删,直接设属性再 Save()。
$WshShell = New-Object -ComObject WScript.Shell
$Shortcut = $WshShell.CreateShortcut($ShortcutPath)
$Shortcut.TargetPath = 'D:\worklog-app\start_server.bat'
$Shortcut.WorkingDirectory = 'D:\worklog-app'
$Shortcut.WindowStyle = 7
$Shortcut.Description = 'Worklog App Flask Server'
$Shortcut.Save()

# 自检:目标路径写不进去就直接报错,别留一个废快捷方式
$Check = $WshShell.CreateShortcut($ShortcutPath)
if (-not $Check.TargetPath) {
    throw "快捷方式写入失败:TargetPath 为空 —— $ShortcutPath"
}

Write-Host "Startup shortcut created: $ShortcutPath"
Write-Host "Target: $($Check.TargetPath)"
Write-Host "WorkingDirectory: $($Check.WorkingDirectory)"
